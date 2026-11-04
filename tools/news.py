import time
import feedparser
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from core.memory import score

_cache = {}   # url -> (timestamp, (feed name, entries))

FEEDS = {
    "politics": ["https://feeds.bbci.co.uk/news/politics/rss.xml",
                 "https://www.aljazeera.com/xml/rss/all.xml"],
    "tech":     ["https://feeds.bbci.co.uk/news/technology/rss.xml",
                 "https://hnrss.org/frontpage"],
    "business": ["https://feeds.bbci.co.uk/news/business/rss.xml"],
    "tunisia":  ["https://www.webdo.tn/fr/feed/",              # French-language outlets
                 "https://kapitalis.com/tunisie/feed/",
                 "https://www.businessnews.com.tn/feed/"],
}

def _fetch(url, ttl=900):
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    feed = feedparser.parse(url)      # add request_headers/timeouts later if a feed hangs
    result = (feed.feed.get("title", url), feed.entries)   # name e.g. "BBC News - Politics"
    _cache[url] = (time.time(), result)
    return result

def get_news(topic: str, hours_back: int = 36) -> list[dict]:
    """Get recent news headlines for a topic: politics, tech, business or tunisia (in French)."""
    cutoff = time.time() - hours_back * 3600
    per_feed = []
    with ThreadPoolExecutor() as pool:
        all_feeds = list(pool.map(_fetch, FEEDS.get(topic.lower(), [])))
    for name, entries in all_feeds:
        feed_items = []
        for e in entries:
            ts = time.mktime(e.published_parsed) if e.get("published_parsed") else None
            if ts and ts >= cutoff:
                feed_items.append({"title": e.title, "summary": e.get("summary", "")[:300],
                                   "link": e.link, "source": name})
        per_feed.append(feed_items)
    # interleave the feeds (1st of each, 2nd of each, ...) so that when preference scores tie,
    # the stable sort below keeps a mix of sources instead of filling the top 8 from the first feed
    items = [i for group in zip_longest(*per_feed) for i in group if i]
    items.sort(key=lambda i: score(i["title"] + " " + i["summary"]), reverse=True)
    items = [i for i in items if score(i["title"] + " " + i["summary"]) > -3]
    return items[:8]
