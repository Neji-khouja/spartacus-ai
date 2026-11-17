"""Notes and to-do / shopping lists, stored in the same SQLite file as everything else."""
import re
import sqlite3
import time
from datetime import datetime

from core import memory, confirm


def _conn():
    c = sqlite3.connect(memory.DB)
    c.execute("CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, "
              "kind TEXT, list TEXT, text TEXT, done INTEGER DEFAULT 0)")
    return c

def _words(s: str) -> set:
    return {w for w in re.findall(r"\w+", s.lower()) if len(w) >= 3}

def _find(rows, match: str):
    """rows: (id, text). Substring match first; otherwise the rows sharing the most words with `match`."""
    m = match.lower().strip()
    exact = [r for r in rows if m and m in r[1].lower()]
    if exact:
        return exact
    mw = _words(match)
    scored = [(len(mw & _words(r[1])), r) for r in rows]
    best = max((s for s, _ in scored), default=0)
    return [r for s, r in scored if s == best and s > 0]

def add_note(text: str) -> str:
    """Save a free-text note for the user ('note that the meeting is moved to Friday')."""
    c = _conn()
    c.execute("INSERT INTO notes(ts, kind, list, text) VALUES(?, 'note', '', ?)", (time.time(), text.strip()))
    c.commit(); c.close()
    return "Note saved."

def read_notes(count: int = 5) -> list[dict]:
    """Read back the user's most recent notes, newest first."""
    c = _conn()
    rows = c.execute("SELECT ts, text FROM notes WHERE kind='note' ORDER BY ts DESC LIMIT ?",
                     (max(1, min(int(count), 20)),)).fetchall()
    c.close()
    return [{"date": datetime.fromtimestamp(ts).strftime("%a %d %b"), "note": t} for ts, t in rows]

def add_todo(text: str, list_name: str = "todo") -> str:
    """Add an item to a list. list_name is 'todo' (default) or another list such as 'shopping'."""
    name, text = list_name.lower().strip() or "todo", text.strip()
    c = _conn()
    dup = c.execute("SELECT 1 FROM notes WHERE kind='todo' AND list=? AND done=0 AND lower(text)=?",
                    (name, text.lower())).fetchone()
    if not dup:
        c.execute("INSERT INTO notes(ts, kind, list, text) VALUES(?, 'todo', ?, ?)", (time.time(), name, text))
        c.commit()
    c.close()
    return f"'{text}' is already on your {name} list." if dup else f"Added '{text}' to your {name} list."

def list_todos(list_name: str = "todo") -> dict:
    """Read out the open items of a list ('todo' by default, or e.g. 'shopping')."""
    name = list_name.lower().strip() or "todo"
    c = _conn()
    rows = c.execute("SELECT text FROM notes WHERE kind='todo' AND list=? AND done=0 ORDER BY ts", (name,)).fetchall()
    c.close()
    return {"list": name, "count": len(rows), "items": [r[0] for r in rows]}

def _open_items(name: str):
    c = _conn()
    rows = c.execute("SELECT id, text FROM notes WHERE kind='todo' AND list=? AND done=0", (name,)).fetchall()
    return c, rows

def complete_todo(match: str, list_name: str = "todo") -> dict:
    """Tick off an item the user finished. Pass a few words from the item."""
    name = list_name.lower().strip() or "todo"
    c, rows = _open_items(name)
    found = _find(rows, match)
    if len(found) == 1:
        c.execute("UPDATE notes SET done=1 WHERE id=?", (found[0][0],)); c.commit(); c.close()
        return {"done": found[0][1]}
    c.close()
    if not found:
        return {"error": f"Nothing on your {name} list matches '{match}'."}
    return {"error": "More than one item matches: ask the user which one.", "candidates": [r[1] for r in found]}

def remove_todo(match: str, list_name: str = "todo") -> dict:
    """Delete an item from a list for good. Needs the user's spoken yes: the first call returns a
    summary to read out."""
    name = list_name.lower().strip() or "todo"
    c, rows = _open_items(name)
    found = _find(rows, match)
    if len(found) != 1:
        c.close()
        if not found:
            return {"error": f"Nothing on your {name} list matches '{match}'."}
        return {"error": "More than one item matches: ask the user which one.", "candidates": [r[1] for r in found]}
    held = confirm.gate(f"todo:{found[0][0]}", f"Delete '{found[0][1]}' from your {name} list")
    if held:
        c.close()
        return held
    c.execute("DELETE FROM notes WHERE id=?", (found[0][0],)); c.commit(); c.close()
    return {"removed": found[0][1]}

def _notes():
    c = _conn()
    return c, c.execute("SELECT id, text FROM notes WHERE kind='note' ORDER BY ts DESC").fetchall()


def search_notes(query: str) -> list[dict]:
    """Find the user's notes containing these words ('meeting', 'wifi password'), newest first."""
    c, rows = _notes()
    found = _find(rows, query)
    out = {r[0] for r in found}
    dated = c.execute("SELECT id, ts, text FROM notes WHERE kind='note' ORDER BY ts DESC").fetchall()
    c.close()
    return [{"date": datetime.fromtimestamp(ts).strftime("%a %d %b"), "note": t}
            for i, ts, t in dated if i in out][:10]


def update_note(match: str, new_text: str) -> dict:
    """Replace the text of a note. match = a few words of the note to change."""
    c, rows = _notes()
    found = _find(rows, match)
    if len(found) != 1:
        c.close()
        if not found:
            return {"error": f"No note matches '{match}'."}
        return {"error": "More than one note matches: ask the user which one.", "candidates": [r[1] for r in found]}
    c.execute("UPDATE notes SET text=?, ts=? WHERE id=?", (new_text.strip(), time.time(), found[0][0]))
    c.commit(); c.close()
    return {"was": found[0][1], "now": new_text.strip()}


def delete_note(match: str) -> dict:
    """Delete a note for good. match = a few words of it. Needs the user's spoken yes: the first call
    returns a summary to read out."""
    c, rows = _notes()
    found = _find(rows, match)
    if len(found) != 1:
        c.close()
        if not found:
            return {"error": f"No note matches '{match}'."}
        return {"error": "More than one note matches: ask the user which one.", "candidates": [r[1] for r in found]}
    held = confirm.gate(f"note:{found[0][0]}", f"Delete the note '{found[0][1]}'")
    if held:
        c.close()
        return held
    c.execute("DELETE FROM notes WHERE id=?", (found[0][0],)); c.commit(); c.close()
    return {"deleted": found[0][1]}
