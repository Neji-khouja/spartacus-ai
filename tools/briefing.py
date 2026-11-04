from core.briefing import stream_briefing

def get_briefing() -> str:
    """Get today's briefing: weather, the top news stories per topic, and stock quotes, with sources.
    Use it when the user asks for their briefing, and FIRST for any question about today's or
    yesterday's news: it's saved once a day, so it's much faster than get_news."""
    return "".join(stream_briefing())
