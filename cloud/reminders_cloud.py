"""Timers and reminders for the cloud copy. Same tools and wording as tools/reminders.py, but kept in
Firestore instead of SQLite. cloud/app.py's /tick endpoint (called every minute by Cloud Scheduler)
sends the ones that are due to Telegram."""
import time
from datetime import datetime, timedelta

import dateparser

from cloud import store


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


def _parse_when(when: str):
    """'tomorrow at 9am', 'in 2 hours' -> timestamp, or None. A bare time that has already passed
    today ('at 8' said at 10:00) means tomorrow. Uses the server's clock: TZ must be Africa/Tunis."""
    now = datetime.now()
    dt = dateparser.parse(when, settings={"PREFER_DATES_FROM": "future", "RELATIVE_BASE": now,
                                          "RETURN_AS_TIMEZONE_AWARE": False})
    if dt is None:
        return None
    if dt <= now and dt.date() == now.date() and not any(w in when.lower() for w in ("today", "ago")):
        dt += timedelta(days=1)
    return dt.timestamp()


def _rows():
    """(id, text, kind, due) for the pending items, soonest first."""
    rows = [(rid, d.get("text", ""), d.get("kind", "reminder"), d.get("due", 0.0))
            for rid, d in store.pending_reminders()]
    return sorted(rows, key=lambda r: r[3])


def _match(rows, match: str):
    """The pending items `match` points to: words of their text, or 'timer' / 'reminder'.
    If nothing fits and only one item is pending, that one."""
    m = match.lower().strip()
    found = [r for r in rows if m and r[1] and m in r[1].lower()]
    found = found or [r for r in rows if m and r[2] in m]
    return found or (rows[:1] if len(rows) == 1 else [])


def set_timer(minutes: float, label: str = "") -> dict:
    """Start a countdown timer for a duration ('in ten minutes'); for a clock time or date use set_reminder.
    minutes can be fractional (0.5 = 30 seconds). label is optional ('pasta')."""
    if not 0 < minutes <= 7 * 24 * 60:
        return {"error": "A timer must be between a few seconds and 7 days."}
    due = time.time() + minutes * 60
    rid = store.add_reminder({"due": due, "text": label.strip(), "kind": "timer",
                              "status": "pending", "created": time.time()})
    return {"set": True, "id": rid, "rings": when_text(due), "label": label}


def set_reminder(text: str, when: str) -> dict:
    """Remind the user at a clock time or date (for a plain duration use set_timer). text = what to remind
    ('call the bank'). when = the user's own words ('tomorrow at 9am', 'Monday at 18:00')."""
    due = _parse_when(when)
    if due is None:
        return {"error": f"I couldn't understand the time '{when}'. Ask for something like "
                         "'in 30 minutes' or 'tomorrow at 9am'."}
    if due <= time.time() + 5:
        return {"error": "That time has already passed. Ask the user for a time in the future."}
    rid = store.add_reminder({"due": due, "text": text.strip(), "kind": "reminder",
                              "status": "pending", "created": time.time()})
    return {"set": True, "id": rid, "rings": when_text(due), "text": text}


def list_reminders() -> list[dict]:
    """List the pending timers and reminders, soonest first."""
    return [{"kind": k, "text": t, "rings": when_text(d)} for _, t, k, d in _rows()]


def update_reminder(match: str, when: str) -> dict:
    """Move a pending reminder or timer to a new time. match = a few words of it; when = the user's
    words for the new time ('tomorrow at 9am', 'in an hour')."""
    due = _parse_when(when)
    if due is None:
        return {"error": f"I couldn't understand the time '{when}'."}
    if due <= time.time() + 5:
        return {"error": "That time has already passed. Ask for a time in the future."}
    found = _match(_rows(), match)
    if len(found) != 1:
        if not found:
            return {"error": f"No pending timer or reminder matches '{match}'."}
        return {"error": "More than one matches: ask the user which one.",
                "candidates": [r[1] or r[2] for r in found]}
    store.update_reminder(found[0][0], {"due": due})
    return {"moved": found[0][1] or found[0][2], "rings": when_text(due)}


def cancel_reminder(match: str, confirmed: bool = False) -> dict:
    """Cancel a pending timer or reminder. Pass a few words of its text, or 'timer' for an unnamed timer.
    The first call (confirmed false) cancels nothing and returns ask_the_user: ask the user exactly that
    question and wait. Only after the user answers yes, call again with confirmed true."""
    found = _match(_rows(), match)
    if len(found) != 1:
        if not found:
            return {"error": f"No pending timer or reminder matches '{match}'."}
        return {"error": "More than one matches: ask the user which one.",
                "candidates": [r[1] or r[2] for r in found]}
    rid, text, kind, due = found[0]
    if not confirmed:
        return {"ask_the_user": f"Cancel '{text or kind}', due {when_text(due)}?"}
    store.update_reminder(rid, {"status": "cancelled"})
    return {"cancelled": text or kind}


# ------------------------------------------------------------------ used by /tick, not by the model
def pop_due(now: float | None = None) -> list[dict]:
    """Mark every due timer/reminder as fired and return them."""
    now = time.time() if now is None else now
    due = [r for r in _rows() if r[3] <= now]
    for rid, *_ in due:
        store.update_reminder(rid, {"status": "fired"})
    return [{"id": rid, "kind": kind, "text": text, "due": d} for rid, text, kind, d in due]


def announcement(item: dict) -> str:
    if item["kind"] == "timer":
        return f"Your {item['text']} timer is done." if item["text"] else "Your timer is done."
    return f"Reminder: {item['text']}."
