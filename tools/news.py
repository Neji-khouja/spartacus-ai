import time
import feedparser
from core.memory import score


FEEDS = {
    "politics": ["https://feeds.bbci.co.uk/news/politics/rss.xml",
                 "https://www.aljazeera.com/xml/rss/all.xml"],
    "tech":     ["https://feeds.bbci.co.uk/news/technology/rss.xml",
                 "https://hnrss.org/frontpage"],
    "business": ["https://feeds.bbci.co.uk/news/business/rss.xml"],
}

def get_news(topic: str, hours_back: int = 36) -> list[dict]:
    """Get recent news headlines for a topic: politics, tech or business."""
    cutoff = time.time() - hours_back * 3600
    items = []
    for url in FEEDS.get(topic.lower(), []):
        for e in feedparser.parse(url).entries:
            ts = time.mktime(e.published_parsed) if e.get("published_parsed") else None
            if ts and ts >= cutoff:
                items.append({"title": e.title, "summary": e.get("summary", "")[:300],
    
                              "link": e.link, "source": url})
    items.sort(key=lambda i: score(i["title"] + " " + i["summary"]), reverse=True)
    items = [i for i in items if score(i["title"] + " " + i["summary"]) > -3]
    return items[:15]
    return items[:15]