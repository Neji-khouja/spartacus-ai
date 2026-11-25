"""The daily briefing: weather, the top news per topic, and the watchlist's quotes.

Built in code, not written by the model: every source is fetched at once in the background, and
each section is handed over (and spoken) as soon as its data is in, in a fixed order. So the
weather is being read while the news is still loading, the stories come out exactly in the order
the preference ranker put them, and no model quota is used. Links go in a Sources section at the
end, which is saved but not read aloud."""
import os
import re
import html
import time
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from core import memory
from core.config import CONFIG
from tools.news import fetch_candidates, pick_news, enrich_stories

BRIEFINGS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "briefings")

# the "Sources" heading the briefing ends with, e.g. "**Sources**", "## Sources" or "Sources:"
SOURCES_HEADING = re.compile(r"^\W*Sources\W*$", re.M | re.I)

STORIES_PER_TOPIC = 3
CANDIDATES = 14           # ranked stories to choose from: when one affair fills the news, most of them repeat it
RESEARCH_STORIES = 1      # the single most significant item, when one qualifies
HOURS_BACK = 24

# Open-Meteo weather codes (WMO)
SKY = {0: "clear skies", 1: "mostly clear skies", 2: "partly cloudy skies", 3: "overcast skies",
       45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
       56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
       77: "snow", 80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers",
       86: "snow showers", 95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail"}
# said instead of the ticker, which the voice would spell out
COMPANIES = {"NVDA": "Nvidia", "AAPL": "Apple", "MSFT": "Microsoft", "GOOGL": "Alphabet", "GOOG": "Alphabet",
             "AMZN": "Amazon", "META": "Meta", "TSLA": "Tesla", "NFLX": "Netflix", "AMD": "AMD", "INTC": "Intel"}
TOPIC_INTRO = {
    "politics": "In politics",
    "tech": "In tech",
    "business": "In business",
    "tunisia": "In Tunisia",
    "ai_research": "In AI research",
}

def briefing_path(day: date | None = None) -> str:
    return os.path.join(BRIEFINGS_DIR, f"{(day or date.today()).isoformat()}.md")


def _log_read(topic, stories):
    """Remember what was read out: "I like the second story" refers to it."""
    try:
        memory.log_shown(topic, stories, (CONFIG.get("preferences") or {}).get("mode", "embeddings"))
    except Exception as e:
        print(f"  [briefing] could not log the stories: {e}", flush=True)


def _get(future):
    """A tool's result, or {"error": ...} if it raised."""
    try:
        return future.result()
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def _rain(p) -> str:
    if p is None:
        return ""
    p = round(p)
    article = "an" if str(p).startswith("8") or p in (11, 18) else "a"
    return ", and dry" if p < 20 else f", with {article} {p} percent chance of rain"


def _weather_text(w: dict, city: str) -> str:
    if not isinstance(w, dict) or "error" in w:
        return f"I couldn't get the weather for {city}.\n\n"
    c, today, tomorrow = w["current"], w["today"], w["tomorrow"]
    sky = SKY.get(c.get("weather_code"))
    wind = c.get("wind_speed_10m") or 0
    wind_text = "a light wind" if wind < 12 else "a breeze" if wind < 30 else "strong wind"
    now = f"It's {round(c['temperature_2m'])} degrees in {w['city']}" + (f" with {sky}" if sky else "")
    return (f"{now}, and {wind_text}. "
            f"Today, a high of {round(today['temperature_2m_max'])} and a low of "
            f"{round(today['temperature_2m_min'])}{_rain(today.get('precipitation_probability_max'))}. "
            f"Tomorrow, up to {round(tomorrow['temperature_2m_max'])}"
            f"{_rain(tomorrow.get('precipitation_probability_max'))}.\n\n")


def _sentence(title: str) -> str:
    title = re.sub(r"\s+\|\s+[^|]+$", "", " ".join(title.split()))   # Guardian: "Headline | Author Name"
    return title if title[-1:] in ".!?" else title + "."

MAX_SUMMARY_WORDS = 35


def _first_sentence(text: str) -> str:
    """The first sentence of a description, without HTML; "" if it's links and counters
    (Hacker News: "Article URL: ... Points: 1030") or too long to be worth hearing."""
    text = re.sub(r"</p>|<br\s*/?>", ". ", html.unescape(text or ""))   # a paragraph end is a sentence end
    text = " ".join(re.sub(r"<[^>]*>?", " ", text).split()).replace(". .", ".").replace("..", ".")
    if not text or "http" in text:
        return ""
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return first if len(first.split()) <= MAX_SUMMARY_WORDS else ""


def _story_text(story: dict) -> str:
    """The headline, plus one short sentence of summary when there's a good one."""
    title = _sentence(story.get("title", "").strip())
    summary = _first_sentence(story.get("summary_for_briefing") or story.get("summary") or "")
    # Avoid repeating the headline as if it were a summary.
    if summary and summary.rstrip(".! ?").casefold() == title.rstrip(".! ?").casefold():
        summary = ""

    if summary:
        return f"{title} {summary}"

    return title


def _stocks_text(symbols: list[str], quotes: list[dict]) -> str:
    parts = []
    for symbol, q in zip(symbols, quotes):
        name = COMPANIES.get(symbol.upper(), " ".join(symbol.upper()))
        if not isinstance(q, dict) or "error" in q:
            parts.append(f"I couldn't get {name}.")
            continue
        pct = q["change_pct"]
        move = "unchanged" if abs(pct) < 0.05 else f"{'up' if pct > 0 else 'down'} {abs(pct):.1f} percent"
        parts.append(f"{name} closed at {q['close']}, {move}.")
    return "On the markets: " + " ".join(parts) + "\n\n" if parts else ""


def _sections():
    """Yield the briefing piece by piece, as soon as its data has arrived."""
    from tools.news import fetch_candidates, pick_news
    from tools.weather import get_weather
    from tools.stocks import get_stock_quote
    from core.news_summarizer import (
        ai_research_briefing,
        drop_repeats,
        summarize_articles,
    )

    city = CONFIG["city"]
    topics = CONFIG["topics"]
    symbols = CONFIG["watchlist"]

    sources = []

    with ThreadPoolExecutor(
        max_workers=4 + len(topics) + len(symbols)
    ) as pool:

        weather = pool.submit(get_weather, city)

        # Start loading every feed and stock quote in parallel.
        feeds = [
            pool.submit(fetch_candidates, topic, HOURS_BACK)
            for topic in topics
        ]

        quotes = [
            pool.submit(get_stock_quote, symbol)
            for symbol in symbols
        ]

        today = date.today()

        yield f"Here's your briefing for {today:%A, %B} {today.day}.\n\n"

        # ---------------------------------------------------------
        # WEATHER
        # ---------------------------------------------------------
        w = _get(weather)

        yield _weather_text(w, city)

        if isinstance(w, dict) and w.get("link"):
            sources.append(
                f"- Weather: {w['source']}, {w['link']}"
            )

        # ---------------------------------------------------------
        # NEWS
        # ---------------------------------------------------------
        explore = []
        said = set()
        said_texts = []                 # what was read out, for the repeat check

        # Process topics in configured order.
        for topic, feed in zip(topics, feeds):

            candidates = _get(feed)

            if not isinstance(candidates, list):
                candidates = []

            # -----------------------------------------------------
            # AI RESEARCH: independent classification and filtering
            # -----------------------------------------------------
            if topic == "ai_research":

                if not candidates:
                    continue                    # nothing new: no need to mention it

                # Research candidates are not filtered by the normal
                # preference ranker or its exploration mechanism.
                research_candidates = enrich_stories(candidates[:8])

                result = ai_research_briefing(research_candidates)

                if result["status"] != "ok":
                    # only worth hearing when something qualified: otherwise just log why
                    print(f"  [briefing] AI research: {result['message']}", flush=True)
                    continue

                research_stories = [
                    story
                    for story in result["stories"]
                    if story.get("title") not in said
                ][:RESEARCH_STORIES]

                if not research_stories:
                    continue

                said.update(
                    story["title"] for story in research_stories
                )

                sources.extend(
                    f"- {story['title']} ({story['source']}): "
                    f"{story['link']}"
                    for story in research_stories
                )

                yield (
                    f"{TOPIC_INTRO.get(topic, 'In ' + topic)}. "
                    + "\n".join(
                        _story_text(story)
                        for story in research_stories
                    )
                    + "\n\n"
                )

                continue

            # -----------------------------------------------------
            # ORDINARY NEWS: preserve existing preference ranking
            # -----------------------------------------------------
            try:
                picked = pick_news(topic, HOURS_BACK, n=CANDIDATES, log=False)

            except Exception as e:
                print(
                    f"  [briefing] {topic} news failed: {e}",
                    flush=True,
                )
                continue

            fresh = [
                story for story in picked
                if story["title"] not in said
            ]

            candidates = [
                story for story in fresh
                if not story["explore"]
            ]

            main = drop_repeats(said_texts, candidates)[:STORIES_PER_TOPIC]

            explore.extend(
                story for story in fresh
                if story["explore"]
            )

            if not main:
                continue

            # Extract only when RSS descriptions are insufficient.
            main = enrich_stories(main)

            # Summarize extracted articles together in one Gemini call.
            # Stories with good RSS descriptions remain unchanged.
            main = summarize_articles(main)

            said.update(
                story["title"] for story in main
            )
            said_texts.extend(_story_text(story) for story in main)
            _log_read(topic.lower(), main)

            sources.extend(
                f"- {story['title']} ({story['source']}): "
                f"{story['link']}"
                for story in main
            )

            yield (
                f"{TOPIC_INTRO.get(topic, 'In ' + topic)}. "
                + "\n".join(
                    _story_text(story)
                    for story in main
                )
                + "\n\n"
            )

        # ---------------------------------------------------------
        # ONE EXPLORATION STORY FOR THE WHOLE BRIEFING
        # ---------------------------------------------------------
        explore = drop_repeats(said_texts, [
            story for story in explore
            if story["title"] not in said
        ])

        if explore:
            story = random.choice(explore)
            _log_read(story.get("topic") or "explore", [story])

            sources.append(
                f"- {story['title']} ({story['source']}): "
                f"{story['link']}"
            )

            yield (
                f"And something outside your usual picks: "
                f"{_sentence(story['title'])} "
                f"Tell me if you'd like more stories like that.\n\n"
            )

        # ---------------------------------------------------------
        # STOCKS
        # ---------------------------------------------------------
        yield _stocks_text(
            symbols,
            [_get(quote) for quote in quotes],
        )

        sources.append(
            "- Stock quotes: Yahoo Finance, https://finance.yahoo.com"
        )

    # -------------------------------------------------------------
    # SOURCES
    # -------------------------------------------------------------
    yield (
        "That's your briefing.\n\n"
        "Sources\n"
        + "\n".join(sources)
        + "\n"
    )

def stream_briefing(force: bool = False, max_age: float | None = None):
    """Yield the briefing in pieces as it's put together, and save it. If today's briefing was
    already saved (less than max_age seconds ago, when given), yield the saved file instead."""
    path = briefing_path()
    if (not force and os.path.exists(path)
            and (max_age is None or time.time() - os.path.getmtime(path) < max_age)):
        with open(path, encoding="utf-8") as f:
            yield f.read()
        return
    full = ""
    for piece in _sections():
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
