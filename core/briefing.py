import os
import re
from datetime import date, datetime

from core.config import CONFIG

BRIEFINGS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "briefings")

# the "Sources" heading the briefing ends with, e.g. "**Sources**", "## Sources" or "Sources:"
SOURCES_HEADING = re.compile(r"^\W*Sources\W*$", re.M | re.I)

def briefing_path(day: date | None = None) -> str:
    return os.path.join(BRIEFINGS_DIR, f"{(day or date.today()).isoformat()}.md")

def _prompt() -> str:
    today = date.today().isoformat()
    now = datetime.now()
    part_of_day = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
    return (f"Prepare my briefing for {today}. It is {now:%H:%M} local time, so greet me with "
            f"'Good {part_of_day}'. Use the tools, requesting all the tool calls you need at once. "
            f"1) Weather in {CONFIG['city']}. "
            f"2) The top 3 stories from yesterday for each of: {', '.join(CONFIG['topics'])}, "
            f"respecting my saved preferences. "
            f"3) Latest quotes for: {', '.join(CONFIG['watchlist'])}, with prices exactly as the tool formats them. "
            "Write short plain sections under 250 words, with no tables, so it can be read aloud. "
            "After the briefing, add a 'Sources' section listing the source name and link for each "
            "story you mentioned, plus the weather and stock data providers. Use only links returned by the tools.")

def stream_briefing(force: bool = False):
    """Yield today's briefing in pieces: the saved file if there is one (instant),
    otherwise generate it with the model, streaming as it's written, and save it."""
    path = briefing_path()
    if not force and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            yield f.read()
        return
    from core.agent import make_chat     # imported here: core.agent imports the briefing tool
    full = ""
    for piece in make_chat(briefing_tool=False).send_message_stream(_prompt()):
        full += piece
        yield piece
    if not full.strip():
        return                            # don't save an empty briefing: the next request would reuse it
    os.makedirs(BRIEFINGS_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(full)

def without_sources(text: str) -> str:
    """The part of a briefing worth reading aloud: everything before the Sources section."""
    m = SOURCES_HEADING.search(text)
    return text[:m.start()] if m else text
