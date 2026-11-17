import hashlib
import sqlite3
import time
from pathlib import Path

import numpy as np

DB = str(Path(__file__).resolve().parent.parent / "spartacus.db")


def _conn():
    c = sqlite3.connect(DB)
    # original keyword preferences: kept as the baseline for the evaluation
    c.execute("CREATE TABLE IF NOT EXISTS prefs (keyword TEXT PRIMARY KEY, weight REAL DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS feedback (ts REAL, keyword TEXT, delta REAL, note TEXT)")
    # embedding-based preferences
    c.execute("CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, title TEXT, summary TEXT, "
              "source TEXT, topic TEXT, link TEXT, emb BLOB, first_seen REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS shown (ts REAL, item_id TEXT, topic TEXT, rank INTEGER, "
              "mode TEXT, explore INTEGER, score REAL, why TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS votes (ts REAL, item_id TEXT, text TEXT, emb BLOB, "
              "label REAL, kind TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS labels (ts REAL, item_id TEXT, title TEXT, topic TEXT, "
              "emb BLOB, label INTEGER)")
    return c


# ---------------------------------------------------------------- keyword baseline (unchanged)
def update_preference(keyword: str, delta: float, note: str = ""):
    kw = keyword.lower().strip()
    c = _conn()
    c.execute("INSERT INTO prefs(keyword, weight) VALUES(?, ?) "
              "ON CONFLICT(keyword) DO UPDATE SET weight = weight + ?", (kw, delta, delta))
    c.execute("INSERT INTO feedback VALUES(?, ?, ?, ?)", (time.time(), kw, delta, note))
    c.commit(); c.close()


def get_preferences() -> dict:
    c = _conn()
    rows = c.execute("SELECT keyword, weight FROM prefs ORDER BY weight DESC").fetchall()
    c.close()
    return dict(rows)


def score(text: str) -> float:
    t = text.lower()
    return sum(w for k, w in get_preferences().items() if k in t)


# ---------------------------------------------------------------- embeddings
def _blob(v) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def _vec(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)


def item_id(link: str, title: str) -> str:
    return hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:16]


def get_embeddings(items: list[dict]) -> np.ndarray:
    """Embeddings for news items, shape (n, d). Items are stored, so each one is embedded only once."""
    from core import embeddings
    if not items:
        return np.zeros((0, 0), dtype=np.float32)
    ids = [item_id(i.get("link", ""), i["title"]) for i in items]
    c = _conn()
    have = {}
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        q = ",".join("?" * len(part))
        for row_id, emb in c.execute(f"SELECT id, emb FROM items WHERE id IN ({q})", part):
            have[row_id] = _vec(emb)
    missing = [k for k in range(len(items)) if ids[k] not in have]
    if missing:
        vecs = embeddings.embed([embeddings.item_text(items[k]) for k in missing])
        now = time.time()
        for k, v in zip(missing, vecs):
            have[ids[k]] = v
            it = items[k]
            c.execute("INSERT OR IGNORE INTO items VALUES(?,?,?,?,?,?,?,?)",
                      (ids[k], it["title"], (it.get("summary") or "")[:300], it.get("source", ""),
                       it.get("topic", ""), it.get("link", ""), _blob(v), now))
        c.commit()
    c.close()
    return np.stack([have[i] for i in ids])


def log_shown(topic: str, rows: list[dict], mode: str):
    """Remember what get_news returned (rank 0 = first). Used by like_story and the 7-day comparison."""
    c = _conn()
    now = time.time()
    for rank, r in enumerate(rows):
        c.execute("INSERT INTO shown VALUES(?,?,?,?,?,?,?,?)",
                  (now, item_id(r.get("link", ""), r["title"]), topic, rank, mode,
                   int(bool(r.get("explore"))), float(r.get("score", 0.0)), r.get("why", "")))
    c.commit(); c.close()


def recent_shown(hours: float = 72) -> list[dict]:
    """Stories get_news returned recently, newest first: [{id, title, emb}]."""
    c = _conn()
    rows = c.execute("SELECT i.id, i.title, i.emb FROM shown s JOIN items i ON i.id = s.item_id "
                     "WHERE s.ts > ? GROUP BY i.id ORDER BY MAX(s.ts) DESC",
                     (time.time() - hours * 3600,)).fetchall()
    c.close()
    return [{"id": r[0], "title": r[1], "emb": _vec(r[2])} for r in rows]


def recent_shown_embs(minutes: float, exclude_topic: str):
    """Embeddings of stories shown in the last few minutes under OTHER topics (None if none).
    Used so one briefing doesn't read the same story under politics and again under business."""
    c = _conn()
    rows = c.execute("SELECT DISTINCT i.emb FROM shown s JOIN items i ON i.id = s.item_id "
                     "WHERE s.ts > ? AND s.topic != ?", (time.time() - minutes * 60, exclude_topic)).fetchall()
    c.close()
    return np.stack([_vec(r[0]) for r in rows]) if rows else None


def add_vote(text: str, emb, label: float, kind: str, item_id_: str | None = None):
    """label > 0 = more of this, < 0 = less. kind: 'topic' or 'story'."""
    c = _conn()
    c.execute("INSERT INTO votes VALUES(?,?,?,?,?,?)", (time.time(), item_id_, text, _blob(emb), label, kind))
    c.commit(); c.close()


def get_votes():
    """None if there are no votes yet, else (vectors (n,d), labels (n,), timestamps (n,), texts)."""
    c = _conn()
    rows = c.execute("SELECT ts, text, emb, label FROM votes ORDER BY ts").fetchall()
    c.close()
    if not rows:
        return None
    return (np.stack([_vec(r[2]) for r in rows]), np.array([r[3] for r in rows], dtype=np.float32),
            np.array([r[0] for r in rows], dtype=np.float64), [r[1] for r in rows])


def list_votes(limit: int = 20) -> list[tuple[str, float]]:
    c = _conn()
    rows = c.execute("SELECT text, label FROM votes ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()
    c.close()
    return rows


# ---------------------------------------------------------------- labels (only for the evaluation)
def add_label(item: dict, emb, liked: bool):
    c = _conn()
    c.execute("INSERT INTO labels VALUES(?,?,?,?,?,?)",
              (time.time(), item_id(item.get("link", ""), item["title"]), item["title"],
               item.get("topic", ""), _blob(emb), int(liked)))
    c.commit(); c.close()


def labeled_ids() -> set:
    c = _conn()
    rows = c.execute("SELECT item_id FROM labels").fetchall()
    c.close()
    return {r[0] for r in rows}


def get_labels() -> list[dict]:
    c = _conn()
    rows = c.execute("SELECT ts, title, topic, emb, label FROM labels ORDER BY ts").fetchall()
    c.close()
    return [{"ts": r[0], "title": r[1], "topic": r[2], "emb": _vec(r[3]), "label": r[4]} for r in rows]