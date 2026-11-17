import numpy as np
from core import embeddings, memory
from core.memory import update_preference, get_preferences

TOPIC_STRENGTH = 1.5   # a one-word topic sits further from headlines in vector space, so it gets more weight
STORY_STRENGTH = 1.0
MIN_MATCH = 0.25       # below this similarity we don't know which story the user means

def like_topic(keyword: str) -> str:
    """Record that the user wants MORE of a topic. Pass a short topic of one to three words
    (e.g. 'iran', 'AI', 'nvidia earnings'). Call again for several topics."""
    update_preference(keyword, +1.0, "like")                      # keyword baseline
    memory.add_vote(keyword, embeddings.embed(keyword)[0], +TOPIC_STRENGTH, "topic")
    return f"Noted: more {keyword}."

def dislike_topic(keyword: str) -> str:
    """Record that the user wants LESS of a topic. Pass a short topic of one to three words
    (e.g. 'iran', 'crypto', 'celebrity gossip'). Call again for several topics."""
    update_preference(keyword, -1.0, "dislike")
    memory.add_vote(keyword, embeddings.embed(keyword)[0], -TOPIC_STRENGTH, "topic")
    return f"Noted: less {keyword}."

def _rate_story(about: str, sign: float) -> str:
    shown = memory.recent_shown(hours=72)
    if not shown:
        return "I haven't read you any news recently, so I can't tell which story you mean."
    sims = np.stack([s["emb"] for s in shown]) @ embeddings.embed(about)[0]
    j = int(np.argmax(sims))
    if sims[j] < MIN_MATCH:
        return "I couldn't tell which story you mean."
    memory.add_vote(shown[j]["title"], shown[j]["emb"], sign * STORY_STRENGTH, "story", shown[j]["id"])
    return f'Noted: {"more" if sign > 0 else "less"} like "{shown[j]["title"]}".'

def like_story(about: str) -> str:
    """The user liked a specific news story you just told them about. Pass a few words that
    describe that story (e.g. 'the Nvidia chip export story')."""
    return _rate_story(about, +1.0)

def dislike_story(about: str) -> str:
    """The user did NOT like a specific news story you just told them about, or wants fewer stories
    like it. Pass a few words that describe that story."""
    return _rate_story(about, -1.0)

def show_preferences() -> dict:
    """Show what the user has liked and disliked so far."""
    liked, disliked = [], []
    for text, label in memory.list_votes(30):
        (liked if label > 0 else disliked).append(text)
    return {"liked": list(dict.fromkeys(liked)), "disliked": list(dict.fromkeys(disliked)),
            "keyword_weights": get_preferences()}