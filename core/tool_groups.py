"""Which tools each request carries.

Sending all ~45 tool descriptions with every request costs about 3,500 tokens, and Groq allows
8,000 tokens a minute: two requests and you wait. So a request carries a few tools that are
always useful, plus the groups its words point to ("send", "inbox" -> email tools), plus the
groups used in the last two turns (so "yes" or "change the subject" still has the email tools).
If the model needs something else it calls enable_tools, and the group is added for the rest
of the request."""
import re

ALWAYS = ["web_search", "current_time", "get_weather", "get_stock_quote", "enable_tools"]

GROUPS = {
    "news": (r"\bnews|brief|headline|stor(y|ies)|article|topic|\blike|dislike|prefer|more of|less of",
             ["get_news", "get_briefing", "like_topic", "dislike_topic", "like_story", "dislike_story",
              "show_preferences"]),
    "legal": (r"\blaws?\b|legal|lawyer|court|tribunal|contract|\brights?\b|penal|illegal|allowed to|\bloi\b|"
              r"code (of|du|des)|tunisian",
              ["ask_legal"]),
    "email": (r"e-?mail|mail|inbox|send|sent|draft|subject|attach|\bbody\b|reply|recipient|contact|address|"
              r"message|sender",
              ["unread_summary", "search_mail", "find_file", "draft_email", "update_draft", "show_draft",
               "delete_draft", "send_draft", "get_send_status", "find_contact", "list_contacts",
               "add_contact", "add_sender_to_contacts", "connect_google"]),
    "calendar": (r"calendar|agenda|schedule|meeting|event|appointment|busy|\bfree\b|\bplans?\b|"
                 r"what do i have|reschedule|move (it|my|the)",
                 ["get_agenda", "next_event", "find_events", "create_event", "update_event", "delete_event",
                  "connect_google"]),
    "notes": (r"\bnotes?\b|todo|to-do|to do|\blists?\b|shopping|\btasks?\b|tick|write (this|that|it) down",
              ["add_note", "read_notes", "search_notes", "update_note", "delete_note", "add_todo",
               "list_todos", "complete_todo", "remove_todo"]),
    "reminders": (r"remind|timer|alarm|wake me|countdown|in \d+ (minutes?|hours?)",
                  ["set_timer", "set_reminder", "list_reminders", "update_reminder", "cancel_reminder"]),
    "pc": (r"\bopen|launch|\bstart\b|volume|mute|louder|quieter|softer|pause|\bplay\b|resume|skip|"
           r"next song|previous|battery|memory|browser|website|\bsite\b|on google|show me|\.com\b",
           ["open_app", "open_site", "search_browser", "media", "system_status"]),
}

_requested: set = set()      # groups the model asked for with enable_tools during the current request


def enable_tools(group: str) -> dict:
    """Make more tools available for this request, when none of your current tools can do what the
    user asks. group is one of: news, legal, email, calendar, notes, reminders, pc."""
    g = group.lower().strip()
    if g not in GROUPS:
        return {"error": f"Unknown group '{group}'.", "groups": sorted(GROUPS)}
    _requested.add(g)
    return {"enabled": g, "tools": GROUPS[g][1], "next": "Call the tool you need now."}


def groups_for(text: str) -> set:
    return {g for g, (pattern, _) in GROUPS.items() if re.search(pattern, text, re.I)}


def start_request():
    _requested.clear()


def requested() -> set:
    return set(_requested)


def tool_names(groups: set) -> list:
    names = list(ALWAYS)
    for g in sorted(groups):
        names += [n for n in GROUPS[g][1] if n not in names]
    return names


def grouped(name: str) -> bool:
    return name in ALWAYS or any(name in members for _, members in GROUPS.values())
