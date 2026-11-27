"""Timers and reminders. They live in SQLite, so they survive closing the app; a background thread
(start_watcher) hands the due ones to voice_agent, which speaks them when no conversation is going on."""
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import dateparser

from core import memory, confirm


def _conn():
    c = sqlite3.connect(memory.DB)
    c.execute("CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, due REAL, "
              "text TEXT, kind TEXT, status TEXT DEFAULT 'pending', created REAL)")
    return c

def when_text(ts: float, now: float | None = None) -> str:
    """'in 12 minutes', 'today at 21:30', 'tomorrow at 09:00', 'Tuesday at 09:00'."""
    now = time.time() if now is None else now
    d = ts - now
    if d < 3600:
        m = max(1, round(d / 60))
        return f"in {m} minute{'s' if m != 1 else ''}"
    when, today = datetime.fromtimestamp(ts), datetime.fromtimestamp(now).date()
    day = ("today" if when.date() == today else "tomorrow" if when.date() == today + timedelta(days=1)
           else when.strftime("%A"))
    return f"{day} at {when:%H:%M}"

def set_timer(minutes: float, label: str = "") -> dict:
    """Start a countdown timer for a duration ('in ten minutes'); for a clock time or date use set_reminder.
    minutes can be fractional (0.5 = 30 seconds). label is optional ('pasta')."""
    if not 0 < minutes <= 7 * 24 * 60:
        return {"error": "A timer must be between a few seconds and 7 days."}
    due = time.time() + minutes * 60
    c = _conn()
    cur = c.execute("INSERT INTO reminders(due, text, kind, created) VALUES(?, ?, 'timer', ?)",
                    (due, label.strip(), time.time()))
    c.commit(); c.close()
    return {"set": True, "id": cur.lastrowid, "rings": when_text(due), "label": label}

def set_reminder(text: str, when: str) -> dict:
    """Remind the user at a clock time or date (for a plain duration use set_timer). text = what to remind
    ('call the bank'). when = the user's own words ('tomorrow at 9am', 'Monday at 18:00')."""
    due = _parse_when(when)
    if due is None:
        return {"error": f"I couldn't understand the time '{when}'. Ask for something like "
                         "'in 30 minutes' or 'tomorrow at 9am'."}
    if due <= time.time() + 5:
        return {"error": "That time has already passed. Ask the user for a time in the future."}
    c = _conn()
    cur = c.execute("INSERT INTO reminders(due, text, kind, created) VALUES(?, ?, 'reminder', ?)",
                    (due, text.strip(), time.time()))
    c.commit(); c.close()
    return {"set": True, "id": cur.lastrowid, "rings": when_text(due), "text": text}

def list_reminders() -> list[dict]:
    """List the pending timers and reminders, soonest first."""
    c = _conn()
    rows = c.execute("SELECT kind, text, due FROM reminders WHERE status='pending' ORDER BY due").fetchall()
    c.close()
    return [{"kind": k, "text": t, "rings": when_text(d)} for k, t, d in rows]

def _parse_when(when: str):
    """'tomorrow at 9am', 'in 2 hours' -> timestamp, or None. A bare time that has already passed
    today ('at 8' said at 10:00) means tomorrow."""
    now = datetime.now()
    dt = dateparser.parse(when, settings={"PREFER_DATES_FROM": "future", "RELATIVE_BASE": now,
                                          "RETURN_AS_TIMEZONE_AWARE": False})
    if dt is None:
        return None
    if dt <= now and dt.date() == now.date() and not any(w in when.lower() for w in ("today", "ago")):
        dt += timedelta(days=1)
    return dt.timestamp()


def _match(rows, match: str):
    """The pending items `match` points to: words of their text, or 'timer' / 'reminder' ('the timer').
    If nothing fits and only one item is pending, that one ('remove the twenty minutes' for an unnamed timer)."""
    m = match.lower().strip()
    found = [r for r in rows if m and r[1] and m in r[1].lower()]
    found = found or [r for r in rows if m and r[2] in m]
    return found or (rows[:1] if len(rows) == 1 else [])


def update_reminder(match: str, when: str) -> dict:
    """Move a pending reminder or timer to a new time. match = a few words of it; when = the user's
    words for the new time ('tomorrow at 9am', 'in an hour')."""
    due = _parse_when(when)
    if due is None:
        return {"error": f"I couldn't understand the time '{when}'."}
    if due <= time.time() + 5:
        return {"error": "That time has already passed. Ask for a time in the future."}
    c = _conn()
    rows = c.execute("SELECT id, text, kind, due FROM reminders WHERE status='pending'").fetchall()
    found = _match(rows, match)
    if len(found) != 1:
        c.close()
        if not found:
            return {"error": f"No pending timer or reminder matches '{match}'."}
        return {"error": "More than one matches: ask the user which one.", "candidates": [r[1] or r[2] for r in found]}
    c.execute("UPDATE reminders SET due=? WHERE id=?", (due, found[0][0])); c.commit(); c.close()
    return {"moved": found[0][1] or found[0][2], "rings": when_text(due)}


def cancel_reminder(match: str) -> dict:
    """Cancel a pending timer or reminder. Pass a few words of its text, or 'timer' for an unnamed timer.
    Needs the user's spoken yes: the first call returns a summary to read out."""
    c = _conn()
    rows = c.execute("SELECT id, text, kind, due FROM reminders WHERE status='pending'").fetchall()
    found = _match(rows, match)
    if len(found) != 1:
        c.close()
        if not found:
            return {"error": f"No pending timer or reminder matches '{match}'."}
        return {"error": "More than one matches: ask the user which one.", "candidates": [r[1] or r[2] for r in found]}
    r = found[0]
    held = confirm.gate(f"cancel:{r[0]}", f"Cancel '{r[1] or r[2]}', due {when_text(r[3])}")
    if held:
        c.close()
        return held
    c.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (r[0],)); c.commit(); c.close()
    return {"cancelled": r[1] or r[2]}

# ---------------------------------------------------------------- used by voice_agent, not by the model
def pop_due(now: float | None = None) -> list[dict]:
    """Mark every due timer/reminder as fired and return them."""
    now = time.time() if now is None else now
    c = _conn()
    rows = c.execute("SELECT id, kind, text, due FROM reminders WHERE status='pending' AND due <= ? ORDER BY due",
                     (now,)).fetchall()
    for r in rows:
        c.execute("UPDATE reminders SET status='fired' WHERE id=?", (r[0],))
    c.commit(); c.close()
    return [{"id": i, "kind": k, "text": t, "due": d} for i, k, t, d in rows]

def announcement(items: list[dict], missed: bool = False) -> str:
    """What to say aloud for one or more due items."""
    parts = []
    for it in items:
        if it["kind"] == "timer":
            parts.append(f"Your {it['text']} timer is done." if it["text"] else "Your timer is done.")
        else:
            parts.append(f"Reminder: {it['text']}.")
    text = " ".join(parts)
    return f"While I was off, you missed {'a reminder' if len(items) == 1 else 'some reminders'}. {text}" if missed else text

def start_watcher(on_due, poll: float = 1.0) -> threading.Thread:
    """Every `poll` seconds, call on_due(list_of_due_items) if anything has come due."""
    def loop():
        while True:
            try:
                due = pop_due()
                if due:
                    on_due(due)
            except Exception as e:
                print(f"  [reminders] watcher error: {type(e).__name__}: {e}", flush=True)
            time.sleep(poll)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t