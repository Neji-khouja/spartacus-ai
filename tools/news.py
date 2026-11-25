import re
import time
import feedparser
import requests
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from core import memory, ranker
from core.config import CONFIG
from core.memory import score
import trafilatura
import threading
import logging
_cache = {}   # url -> (timestamp, (feed name, entries))
ARTICLE_CACHE = {}  # url -> (timestamp, extracted text)
ARTICLE_CACHE_TTL = 6 * 60 * 60  # 6 hours
ARTICLE_TIMEOUT = 12
ARTICLE_LOCK = threading.Lock()


FEED_TIMEOUT = 10

FEEDS = {
    "politics": ["https://feeds.bbci.co.uk/news/politics/rss.xml",
                 "https://www.aljazeera.com/xml/rss/all.xml"],
    "tech":     ["https://feeds.bbci.co.uk/news/technology/rss.xml",
                 "https://hnrss.org/frontpage",
                 "https://www.theguardian.com/technology/rss"],
    "business": ["https://feeds.bbci.co.uk/news/business/rss.xml",
                 "https://www.theguardian.com/uk/business/rss",
                 "https://www.cnbc.com/id/10001147/device/rss/rss.html"],
    "tunisia":  ["https://www.webdo.tn/fr/feed/",              # French-language outlets
                 "https://kapitalis.com/tunisie/feed/",
                 "https://www.businessnews.com.tn/feed/"],
    "ai_research": [
                "https://rss.arxiv.org/rss/cs.AI",
                "https://rss.arxiv.org/rss/cs.LG",
                "https://rss.arxiv.org/rss/cs.CL",
                "https://rss.arxiv.org/rss/cs.CV",
                "https://openai.com/news/rss.xml",
                "https://deepmind.google/blog/rss.xml",
                "https://research.google/blog/rss/",
                "https://huggingface.co/blog/feed.xml",
                ],
    
}
# Al Jazeera's feed is all news, sport included, and both outlets post video clips that can't be
# read aloud: drop stories whose link is in one of these sections
SKIP_SECTIONS = ("/sport/", "/sports/", "/video/", "/videos/", "/av/")

def _fetch(url, ttl=900):
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    try:
        # fetched with a timeout: feedparser has none, so one hanging feed would hold up the briefing
        r = requests.get(url, timeout=FEED_TIMEOUT, headers={"User-Agent": "spartacus-assistant/0.1"})
        r.raise_for_status()
    except requests.RequestException as e:
        print(f"  [news] skipped {url}: {type(e).__name__}", flush=True)
        return url, []                # not cached: tried again next time
    feed = feedparser.parse(r.content)
    result = (feed.feed.get("title", url), feed.entries)   # name e.g. "BBC News - Politics"
    _cache[url] = (time.time(), result)
    return result

def fetch_candidates(topic: str, hours_back: int = 36, limit: int = 40) -> list[dict]:
    """Recent items of a topic, feeds interleaved (1st of each, 2nd of each, ...), not yet ranked.
    Also used by scripts/label_headlines.py."""
    cutoff = time.time() - hours_back * 3600
    per_feed = []
    with ThreadPoolExecutor() as pool:
        all_feeds = list(pool.map(_fetch, FEEDS.get(topic.lower(), [])))
    for name, entries in all_feeds:
        feed_items = []
        for e in entries:
            ts = time.mktime(e.published_parsed) if e.get("published_parsed") else None
            if ts and ts >= cutoff and not any(sec in e.get("link", "") for sec in SKIP_SECTIONS):
                feed_items.append({"title": e.title, "summary": e.get("summary", "")[:1200],
                                   "link": e.link, "source": name, "topic": topic.lower()})
        per_feed.append(feed_items)
    return [i for group in zip_longest(*per_feed) for i in group if i][:limit]

def get_news(topic: str, hours_back: int = 36) -> list[dict]:
    """Get recent news headlines for a topic: politics, tech, business or tunisia (in French)."""
    # short plain-text summaries: the raw feed text (HTML, up to 1,200 characters a story) would be
    # re-sent to the model in every later round of the request
    return [{"title": i["title"], "summary": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", i["summary"] or "")).strip()[:250],
             "link": i["link"], "source": i["source"]} for i in pick_news(topic, hours_back)]

def pick_news(topic: str, hours_back: int = 36, n: int = 8, log: bool = True) -> list[dict]:
    """get_news with the ranker's notes kept: each story also has score, explore (an exploration
    pick, outside your usual interests) and why (the like it's closest to). Used by the briefing,
    which asks for more stories than it reads (n) and logs the ones it did read itself (log=False)."""
    items = fetch_candidates(topic, hours_back)
    mode = (CONFIG.get("preferences") or {}).get("mode", "embeddings")   # embeddings | keyword | recency
    picked = None
    if mode == "embeddings" and items:
        try:
            embs = memory.get_embeddings(items)
            # skip stories already read out under another topic in the last 10 minutes (same briefing)
            recent = memory.recent_shown_embs(10, topic.lower())
            if recent is not None:
                fresh = [k for k in range(len(items)) if float((embs[k] @ recent.T).max()) < ranker.DUP_SIM]
                if fresh:
                    items, embs = [items[k] for k in fresh], embs[fresh]
            picked = ranker.rank_items(items, embs, n=n)
        except Exception as e:
            print(f"  [news] embedding ranking failed ({type(e).__name__}: {e}), using keyword scores", flush=True)
            mode = "keyword"
    if picked is None:
        if mode == "keyword":
            scored = [(score(i["title"] + " " + i["summary"]), i) for i in items]
            scored.sort(key=lambda p: p[0], reverse=True)           # stable: ties keep the feed mix
            items = [i for s, i in scored if s > -3]
        picked = [{**i, "score": 0.0, "explore": False, "why": ""} for i in items[:n]]
    try:
        memory.get_embeddings(picked)          # make sure shown stories are stored, so like_story can find them
        if log:
            memory.log_shown(topic.lower(), picked, mode)
    except Exception as e:
        print(f"  [news] could not log shown stories: {e}", flush=True)
    return picked


# articale extraction
def extract_article(url: str) -> dict:
    now = time.time()

    with ARTICLE_LOCK:
        cached = ARTICLE_CACHE.get(url)

        if cached and now - cached[0] < ARTICLE_CACHE_TTL:
            return {
                "text": cached[1],
                "extracted": bool(cached[1]),
                "cached": True,
            }

    try:
        response = requests.get(
            url,
            timeout=ARTICLE_TIMEOUT,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; Spartacus/1.0)"
            },
        )
        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "").lower()

        if "html" not in content_type:
            return {"text": "", "extracted": False, "cached": False}

        text = trafilatura.extract(
            response.text,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        ) or ""

        if len(text) < 500:
            text = ""

        with ARTICLE_LOCK:
            ARTICLE_CACHE[url] = (now, text)

        return {
            "text": text,
            "extracted": bool(text),
            "cached": False,
        }

    except Exception as exc:
        logging.warning(
            "Article extraction failed for %s: %s",
            url,
            type(exc).__name__,
        )
        return {"text": "", "extracted": False, "cached": False}


def enrich_stories(stories: list[dict], workers: int = 4) -> list[dict]:
    """
    Only retrieve full articles when RSS descriptions are insufficient.
    """
    from core.news_summarizer import needs_article_extraction

    results = [None] * len(stories)
    to_extract = []

    for index, story in enumerate(stories):
        if needs_article_extraction(story):
            to_extract.append((index, story))

    if to_extract:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                index: pool.submit(extract_article, story["link"])
                for index, story in to_extract
            }

            for index, story in to_extract:
                article = futures[index].result()

                results[index] = {
                    **story,
                    "article_text": article["text"],
                    "article_extracted": article["extracted"],
                }

    for index, story in enumerate(stories):
        if results[index] is None:
            results[index] = {
                **story,
                "article_text": "",
                "article_extracted": False,
            }

    return results
