"""Which tools each request carries.

Sending all ~45 tool descriptions with every request costs about 3,500 tokens, and Groq allows
8,000 tokens a minute: two requests and you wait. So a request carries a few tools that are
always useful, plus the groups its words point to ("send", "inbox" -> email tools), plus the
groups used in the last two turns (so "yes" or "change the subject" still has the email tools).
If the model needs something else it calls enable_tools, and the group is added for the rest
of the request."""
import re

ALWAYS = ["web_search", "enable_tools"]    # the time is in the system prompt

GROUPS = {
    # "like" only counts as a preference ("I like...", "more like this"), not as in "weather like?"
    "news": (r"\bnews|brief|headline|stor(y|ies)|article|topic|\bi (really |also )?(like|love|enjoy)\b|"
             r"\bmore like\b|\blike (this|that|the) (one|story|article|topic)|dislike|prefer|more of|less of",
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
           r"next song|previous|battery|memory|browser|website|\bsite\b|google|show me|\.com\b|youtube|"
           r"\btype\b|\bwrite\b|notepad|\bsongs?\b|music|playlist|\bvideos?\b|\bwatch\b|listen to|spotify|linkedin|\bmaps?\b|amazon|wikipedia",
           ["open_app", "open_site", "search_browser", "search_site", "play_youtube", "media", "type_text",
            "system_status", "current_time"]),
    "weather": (r"weather|forecast|rain|umbrella|temperature|degrees|sunny|cloud|wind|snow|storm|"
                r"\bhot\b|\bcold\b|\bwarm\b|humid|jacket|what should i wear",
                ["get_weather"]),
    "stocks": (r"stocks?\b|shares?\b|share price|nasdaq|ticker|market|invest|\bnvda\b|\baapl\b|\bmsft\b|"
               r"\btesla\b|\bnvidia\b|how much is .* (worth|trading)",
                ["get_stock_quote"]),
    # the MCP servers' tools (config.yaml): long descriptions, so only when asked for
    "computer": (r"\bclick|\btype\b|\bscroll|\bscreen\b|\bwindows?\b|\bpress\b|shortcut|\bmouse\b|keyboard|"
                 r"\bdesktop\b|\bapps?\b|\bclose\b|minimi[sz]e|maximi[sz]e|switch to|"
                 r"\b(my|the|your) (computer|pc|laptop)\b|screenshot|\bcmd\b|command (line|prompt)|terminal|"
                 r"what do you see|look at (my|the)",
                 ["windows__App", "windows__Snapshot", "windows__Click", "windows__Type", "windows__Scroll",
                  "windows__Shortcut", "windows__Wait", "windows__WaitFor"]),
    "web": (r"https?:|www\.|\b[\w-]+\.(com|org|net|io|tn|fr|gov|edu|ai|dev|co|me|info)\b|\burl\b|\blinks?\b|"
            r"web ?(page|site)|\bpage\b|\bsite\b",
            ["fetch__fetch"]),
}

_requested: set = set()      # groups the model asked for with enable_tools during the current request


def enable_tools(group: str) -> dict:
    """Make more tools available for this request, when none of your current tools can do what the
    user asks. group is one of: news, legal, email, calendar, notes, reminders, pc, weather, stocks,
    computer (see, click and type on the screen), web (read a web page)."""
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
