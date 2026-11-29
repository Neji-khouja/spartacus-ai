"""The small card that grows out of the orb while Spartacus talks about a tool's result: the weather, the
emails, the calendar, stock prices, timers and reminders, a legal answer's sources. Called after every
tool (core/agent.py); ui/orb_overlay.py draws the card. Only what the card shows is sent."""
import time

from ui import orb_signal

ROWS = 4


def _email(name, result):
    emails = result.get("emails") or []
    people = [e for e in emails if e.get("kind") == "person"]
    shown = (people or emails)[:ROWS]
    rest = {}
    for e in emails:
        if e not in shown:
            rest[e.get("kind", "other")] = rest.get(e.get("kind", "other"), 0) + 1
    title = f"{len(emails)} unread" if name == "unread_summary" else f"{len(emails)} found"
    if result.get("note", "").startswith("There are more"):
        title = title.replace(f"{len(emails)} ", f"{len(emails)}+ ")
    return "email", {"title": title, "rows": [{"from": e["from"], "subject": e["subject"]} for e in shown],
                     "rest": rest}


def _calendar(name, args, result):
    if name == "create_event":
        return "calendar", {"title": "Added to your calendar", "rows": [], "text": result["created"]}
    events = [result] if name == "next_event" and result.get("title") else result.get("events") or []
    days = int(args.get("days", 1) or 1) if name == "get_agenda" else 0
    title = {"next_event": "Next event", "find_events": "Found"}.get(
        name, "Today" if days == 1 else f"Next {days} days")
    rows = []
    for e in events[:ROWS + 1]:
        day, _, hour = e.get("when", "").partition(", ")
        rows.append({"when": hour if days == 1 and hour else e.get("when", ""), "title": e.get("title", "")})
    return "calendar", {"title": title, "rows": rows, "text": "" if rows else "Nothing scheduled",
                        "more": max(0, len(events) - len(rows))}


def build(name: str, args: dict, result):
    """(kind, data) for the card this tool's result gets, or None."""
    if isinstance(result, dict) and (result.get("error") or result.get("needs_confirmation")):
        return None                            # nothing to show, or not done yet ("Shall I go ahead?")
    if name == "get_weather":
        now, today = result.get("current", {}), result.get("today", {})
        return "weather", {"city": result.get("city", ""), "temp": now.get("temperature_2m"),
                           "code": now.get("weather_code", 0), "day": now.get("is_day", 1),
                           "high": today.get("temperature_2m_max"), "low": today.get("temperature_2m_min"),
                           "rain": today.get("precipitation_probability_max")}
    if name in ("unread_summary", "search_mail"):
        return _email(name, result)
    if name in ("get_agenda", "next_event", "find_events", "create_event"):
        return _calendar(name, args, result)
    if name == "get_stock_quote":
        return "stocks", {"rows": [{"symbol": result["symbol"], "price": result["close"],
                                    "change": result["change_pct"]}]}
    if name == "set_timer":
        return "timer", {"label": args.get("label") or "", "due": time.time() + float(args["minutes"]) * 60}
    if name in ("set_reminder", "update_reminder"):
        text = result.get("text") or result.get("moved") or ""
        return "reminders", {"title": "Reminder set" if name == "set_reminder" else "Moved",
                             "rows": [{"text": text, "when": result.get("rings", "")}]}
    if name == "list_reminders":
        rows = [{"text": r.get("text") or r.get("kind", ""), "when": r.get("rings", "")} for r in result[:ROWS]]
        return "reminders", {"title": "Coming up", "rows": rows, "text": "" if rows else "Nothing pending"}
    if name == "ask_legal":
        return "legal", {"mode": "fast" if result.get("note") else "agent", "status": result.get("status", ""),
                         "sources": [s.get("label", "") for s in result.get("sources") or []][:3],
                         "warning": (result.get("warnings") or [""])[0]}
    return None


def show(name: str, args: dict, result):
    """Send this tool's card to the orb. Never lets a card problem disturb the answer."""
    try:
        made = build(name, args or {}, result)
        if made:
            orb_signal.card(*made)
    except Exception as e:
        print(f"  [card] {name}: {type(e).__name__}", flush=True)
