from core.memory import update_preference, get_preferences

def like_topic(keyword: str) -> str:
    """Record that the user wants MORE of a topic. Pass ONE short keyword or name
    (e.g. 'iran', 'AI', 'nvidia'), not a phrase. Call again for several keywords."""
    update_preference(keyword, +1.0, "like")
    return f"Noted: more {keyword}."

def dislike_topic(keyword: str) -> str:
    """Record that the user wants LESS of a topic. Pass ONE short keyword or name
    (e.g. 'iran', 'crypto'), not a phrase. Call again for several keywords."""
    update_preference(keyword, -1.0, "dislike")
    return f"Noted: less {keyword}."

def show_preferences() -> dict:
    """Show the user's current learned topic preferences."""
    return get_preferences()