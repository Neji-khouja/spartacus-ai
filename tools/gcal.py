import difflib
import re
import time
from datetime import datetime, timedelta
import dateparser
from core import confirm
from core.google import service, GoogleNotReady

_ASKED: dict = {}      # confirmation key -> (start time read out, when it was asked)

def _fmt(ev: dict) -> dict:
    s = ev["start"]
    if "dateTime" in s:
        when = datetime.fromisoformat(s["dateTime"]).astimezone().strftime("%a %d %b, %H:%M")
    else:
        when = datetime.fromisoformat(s["date"]).strftime("%a %d %b") + ", all day"
    out = {"when": when, "title": ev.get("summary", "(no title)")}
    if ev.get("location"):
        out["where"] = ev["location"]
    return out

def _events(start: datetime, end: datetime, limit: int):
    svc = service("calendar", "v3")
    res = svc.events().list(calendarId="primary", timeMin=start.isoformat(), timeMax=end.isoformat(),
                            singleEvents=True, orderBy="startTime", maxResults=limit).execute()
    return res.get("items", [])

def get_agenda(days: int = 1) -> dict:
    """The user's Google Calendar events from now through the next N days (1 = today only, 2 = today and
    tomorrow, 7 = the week). Use for 'what do I have today / tomorrow / this week'."""
    days = max(1, min(int(days), 14))
    now = datetime.now().astimezone()
    end = (now + timedelta(days=days - 1)).replace(hour=23, minute=59, second=59)
    try:
        items = _events(now, end, 15)
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't read the calendar: {type(e).__name__}"}
    events = [_fmt(e) for e in items]
    if not events:
        return {"days": days, "events": [], "note": "Nothing scheduled."}
    return {"days": days, "count": len(events), "events": events}

def next_event() -> dict:
    """The next upcoming event on the user's Google Calendar. Use for 'what's my next meeting / event'."""
    now = datetime.now().astimezone()
    try:
        items = _events(now, now + timedelta(days=30), 1)
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't read the calendar: {type(e).__name__}"}
    return _fmt(items[0]) if items else {"note": "Nothing scheduled in the next 30 days."}

def create_event(title: str, when: str, duration_minutes: int = 60) -> dict:
    """Add a calendar event. 'when' is the user's own words ('Friday 10am'). Needs a spoken yes: the first
    call returns a summary to read out; it's created only after the yes."""
    start = dateparser.parse(when, settings={"PREFER_DATES_FROM": "future"})
    if not start:
        return {"error": f"I couldn't understand the time '{when}'. Ask for something like 'tomorrow at 3pm'."}
    start = start.astimezone()
    if start < datetime.now().astimezone():
        return {"error": "That time has already passed. Ask for a future time."}
    minutes = max(5, min(int(duration_minutes), 720))
    # the key is your words, not the time: "in 20 minutes" gives a new time at each call, so the yes never
    # matched the question. The time you said yes to is the one read out with the question.
    # the words with spaces and punctuation dropped: "10 AM" the first time and "10am" after the yes are the same
    key = f"event:{re.sub(r'[^a-z0-9]', '', title.lower())}|{re.sub(r'[^a-z0-9]', '', when.lower())}|{minutes}"
    asked = _ASKED.get(key)
    if asked and time.time() - asked[1] < confirm.EXPIRES and asked[0] > datetime.now().astimezone():
        start = asked[0]
    end = start + timedelta(minutes=minutes)
    summary = f"{title} on {start.strftime('%A %d %B at %H:%M')} for {minutes} minutes"
    held = confirm.gate(key, summary)
    if held:
        _ASKED[key] = (start, time.time())
        return held
    _ASKED.pop(key, None)
    try:
        ev = service("calendar", "v3").events().insert(calendarId="primary", body={
            "summary": title, "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}).execute()
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't create the event: {type(e).__name__}"}
    if ev.get("status") != "confirmed":            # what Google returns is the proof it was saved
        return {"error": "Google didn't confirm the event was saved. Check the calendar."}
    return {"created": summary}


# ---------------------------------------------------------------- find, move, delete
LAST: list = []      # the events last found, so "move the second one" or "delete it" knows which


def _words(s: str) -> list:
    return re.findall(r"[^\W_]{2,}", s.lower())


def _title_score(query: str, title: str) -> float:
    """How well spoken words match an event title, forgiving speech-recognition spelling."""
    q, t = _words(query), _words(title)
    if not q or not t:
        return 0.0
    return sum(max(difflib.SequenceMatcher(None, w, h).ratio() for h in t) for w in q) / len(q)


def _day_range(when: str):
    day = dateparser.parse(when, settings={"PREFER_DATES_FROM": "future"})
    if not day:
        return None
    start = day.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def find_events(query: str = "", when: str = "") -> dict:
    """Find events by title words ('dentist') and/or a day ('Friday'); with neither, the next 10.
    Results are numbered ('the second one')."""
    global LAST
    now = datetime.now().astimezone()
    if when.strip():
        rng = _day_range(when)
        if not rng:
            return {"error": f"I couldn't understand the day '{when}'."}
        start, end = rng
    else:
        start, end = now, now + timedelta(days=60)
    try:
        items = _events(start, end, 50)
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't read the calendar: {type(e).__name__}"}
    if query.strip():
        items = [e for e in items if _title_score(query, e.get("summary", "")) >= 0.75]
    LAST = items[:10]
    if not LAST:
        return {"events": [], "note": "No matching events."}
    return {"events": [{"number": i + 1, **_fmt(e)} for i, e in enumerate(LAST)]}


def _pick(match: str):
    """-> (event, None) or (None, error). match is a number from the last list or title words."""
    m = match.strip()
    if m.isdigit() and LAST:
        i = int(m) - 1
        return (LAST[i], None) if 0 <= i < len(LAST) else (None, {"error": f"Pick 1 to {len(LAST)}."})
    pool = [e for e in LAST if _title_score(m, e.get("summary", "")) >= 0.75] if LAST else []
    if not pool:
        found = find_events(query=m)
        if "error" in found:
            return None, found
        pool = LAST
    if len(pool) == 1:
        return pool[0], None
    if not pool:
        return None, {"error": f"No upcoming event matches '{match}'."}
    return None, {"error": "More than one event matches: ask the user which one.",
                  "events": [{"number": LAST.index(e) + 1, **_fmt(e)} for e in pool if e in LAST]}


def update_event(match: str, new_title: str = "", new_when: str = "", duration_minutes: int = 0) -> dict:
    """Move or rename an event. match = title words or its number from the last list; pass only what
    changes (new_when in the user's words). Needs a spoken yes: the first call returns a summary to read out."""
    ev, err = _pick(match)
    if err:
        return err
    body, changes = {}, []
    if new_title.strip():
        body["summary"] = new_title.strip()
        changes.append(f"rename it to '{new_title.strip()}'")
    old_start = datetime.fromisoformat(ev["start"].get("dateTime") or ev["start"]["date"]).astimezone()
    old_end = datetime.fromisoformat(ev["end"].get("dateTime") or ev["end"]["date"]).astimezone()
    minutes = int(duration_minutes) or int((old_end - old_start).total_seconds() // 60)
    start = old_start
    if new_when.strip():
        start = dateparser.parse(new_when, settings={"PREFER_DATES_FROM": "future"})
        if not start:
            return {"error": f"I couldn't understand the time '{new_when}'."}
        start = start.astimezone()
        changes.append(f"move it to {start.strftime('%A %d %B at %H:%M')}")
    if new_when.strip() or duration_minutes:
        body["start"] = {"dateTime": start.isoformat()}
        body["end"] = {"dateTime": (start + timedelta(minutes=minutes)).isoformat()}
        if duration_minutes:
            changes.append(f"make it {minutes} minutes")
    if not body:
        return {"error": "Nothing to change: give a new title, time or duration."}
    summary = f"For '{ev.get('summary', '(no title)')}' ({_fmt(ev)['when']}): " + ", ".join(changes)
    held = confirm.gate(f"update-event:{ev['id']}|{sorted(body.items())}", summary)
    if held:
        return held
    try:
        out = service("calendar", "v3").events().patch(calendarId="primary", eventId=ev["id"], body=body).execute()
    except Exception as e:
        return {"error": f"Couldn't change the event: {type(e).__name__}"}
    LAST[:] = [out if e["id"] == ev["id"] else e for e in LAST]    # later summaries show the new time
    return {"updated": summary, "now": _fmt(out)}


def delete_event(match: str) -> dict:
    """Delete an event. match = title words or its number from the last list. Needs the user's spoken
    yes: the first call returns a summary to read out."""
    ev, err = _pick(match)
    if err:
        return err
    summary = f"Delete '{ev.get('summary', '(no title)')}' on {_fmt(ev)['when']}"
    held = confirm.gate(f"delete-event:{ev['id']}", summary)
    if held:
        return held
    try:
        svc = service("calendar", "v3")
        svc.events().delete(calendarId="primary", eventId=ev["id"]).execute()
        gone = svc.events().get(calendarId="primary", eventId=ev["id"]).execute().get("status") == "cancelled"
    except Exception as e:
        return {"error": f"Couldn't delete the event: {type(e).__name__}"}
    return {"deleted": summary} if gone else {"error": "Google didn't confirm the deletion. Check the calendar."}
