"""Things the assistant starts by itself, without being asked:
  - a spoken heads-up shortly before a calendar event (start_meeting_watcher)
  - an offer of the briefing the first time you wake it in the morning (should_offer_briefing)
"""
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from core import memory
from core.config import CONFIG
from core.google import service, GoogleNotReady

LEAD_MINUTES = CONFIG.get("meeting_alert_minutes", 15)
BRIEFING_OFFER = CONFIG.get("morning_briefing", True)
OFFER_HOURS = tuple(CONFIG.get("briefing_offer_hours", [5, 12]))
CHECK_EVERY = 30        
REFRESH_EVERY = 300     
NOT_READY_RETRY = 3600  


def _conn():
    c = sqlite3.connect(memory.DB)
    c.execute("CREATE TABLE IF NOT EXISTS announced_events (key TEXT PRIMARY KEY, ts REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS proactive_state (key TEXT PRIMARY KEY, value TEXT)")
    return c


# heads-up before events
def _upcoming(minutes: int) -> list:
    """Timed events starting in the next `minutes`, as dicts. All-day events, cancelled and declined ones,
    and 'working location' markers are skipped."""
    now = datetime.now().astimezone()
    res = service("calendar", "v3").events().list(
        calendarId="primary", timeMin=now.isoformat(), timeMax=(now + timedelta(minutes=minutes)).isoformat(),
        singleEvents=True, orderBy="startTime", maxResults=10).execute()
    out = []
    for ev in res.get("items", []):
        start = (ev.get("start") or {}).get("dateTime")
        if not start or ev.get("status") == "cancelled" or ev.get("eventType") == "workingLocation":
            continue
        me = [a for a in ev.get("attendees", []) if a.get("self")]
        if me and me[0].get("responseStatus") == "declined":
            continue
        out.append({"key": f"{ev.get('id')}|{start}", "title": ev.get("summary") or "an event",
                    "start": datetime.fromisoformat(start).timestamp(), "where": ev.get("location") or ""})
    return out


def _first_time(key: str) -> bool:
    """True the first time this event is announced; remembered across restarts so it is never said twice."""
    c = _conn()
    try:
        cur = c.execute("INSERT OR IGNORE INTO announced_events(key, ts) VALUES(?, ?)", (key, time.time()))
        c.execute("DELETE FROM announced_events WHERE ts < ?", (time.time() - 2 * 86400,))
        c.commit()
        return cur.rowcount == 1
    finally:
        c.close()


def meeting_line(item: dict, now: float | None = None) -> str:
    """What to say about an event. Worked out when it's SPOKEN (an alert held during a conversation is still
    right). Empty if the event started more than 5 minutes ago: not worth announcing any more."""
    mins = round((item["start"] - (time.time() if now is None else now)) / 60)
    if mins < -5:
        return ""
    lead = "is starting now" if mins <= 0 else "starts in 1 minute" if mins == 1 else f"starts in {mins} minutes"
    line = f"Heads up: {item['title']} {lead}"
    where = item.get("where", "").split(",")[0].strip()
    if where and len(where) <= 40:
        line += f", at {where}"
    return line + "."


def start_meeting_watcher(callback):
    """In a background thread, call callback(item) once for each calendar event that is LEAD_MINUTES or less
    away. Fine to start when Google isn't connected: it says so once and tries again later."""
    if not LEAD_MINUTES:
        return

    def run():
        events, fetched, warned = [], 0.0, False
        while True:
            try:
                if time.time() - fetched >= REFRESH_EVERY:
                    events = _upcoming(LEAD_MINUTES + 10)
                    fetched, warned = time.time(), False
                now = time.time()
                for item in events:
                    if 0 < item["start"] - now <= LEAD_MINUTES * 60 and _first_time(item["key"]):
                        callback(item)
            except GoogleNotReady as e:
                if not warned:
                    print(f"[proactive] meeting heads-up is off until Google is connected: {e}", flush=True)
                    warned = True
                fetched = time.time() + NOT_READY_RETRY - REFRESH_EVERY
            except Exception as e:               # a dropped connection: just try again at the next refresh
                print(f"[proactive] calendar check failed: {type(e).__name__}", flush=True)
                fetched = time.time()
            time.sleep(CHECK_EVERY)

    threading.Thread(target=run, daemon=True, name="meeting-watcher").start()


# morning briefing offer
def should_offer_briefing(now: datetime | None = None) -> bool:
    """True once per day, on the first wake-up between the offer hours. Calling it counts as offering."""
    if not BRIEFING_OFFER:
        return False
    now = now or datetime.now()
    if not OFFER_HOURS[0] <= now.hour < OFFER_HOURS[1]:
        return False
    today = now.date().isoformat()
    c = _conn()
    try:
        row = c.execute("SELECT value FROM proactive_state WHERE key = 'briefing_offered'").fetchone()
        if row and row[0] == today:
            return False
        c.execute("INSERT OR REPLACE INTO proactive_state(key, value) VALUES('briefing_offered', ?)", (today,))
        c.commit()
        return True
    finally:
        c.close()


YES = re.compile(r"^\W*(yes|yeah|yep|yup|sure|ok(ay)?|please|go ahead|go on|do it|why not|of course|"
                 r"absolutely|alright)\b", re.I)
NO = re.compile(r"^\W*(no|nope|nah|not now|not today|later|skip( it)?|maybe later)\b", re.I)


def offer_reply(text: str) -> str:
    """'yes', 'no', or 'other' (a real request, which is then handled normally). Only short answers count as
    yes/no, so "no, what's the weather" is not thrown away as a "no"."""
    if len(text.split()) <= 4:
        if YES.match(text):
            return "yes"
        if NO.match(text):
            return "no"
    return "other"