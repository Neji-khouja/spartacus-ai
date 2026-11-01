import sqlite3, time
import sqlite3, time
from pathlib import Path

DB = str(Path(__file__).resolve().parent.parent / "spartacus.db")

def _conn():
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS prefs (keyword TEXT PRIMARY KEY, weight REAL DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS feedback (ts REAL, keyword TEXT, delta REAL, note TEXT)")
    return c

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