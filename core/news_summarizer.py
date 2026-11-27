
import hashlib
import json
import logging
import re
import threading
import time

import os

import httpx
from google.genai import errors
from groq import Groq
from pydantic import BaseModel

from core.gemini_client import client, MODEL, types
from core.net import groq_http


MIN_DESCRIPTION_LENGTH = 350
MIN_ARTICLE_LENGTH = 500
MAX_STORIES_PER_REQUEST = 8
MAX_TEXT_PER_STORY = 3000      # enough for one sentence; 7000 made the request time out (504)

# Only these categories qualify for the AI research briefing.
RESEARCH_CATEGORIES = {
    "research_paper",
    "research_announcement",
}

VALID_CATEGORIES = {
    "research_paper",
    "research_announcement",
    "model_release",
    "company_news",
}

MIN_RELEVANCE_SCORE = 7
MIN_SIGNIFICANCE_SCORE = 8      # 6 let routine arXiv papers through

CACHE_TTL = 12 * 60 * 60

_cache = {}
_cache_lock = threading.Lock()



def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def rss_description_is_useful(description: str) -> bool:
    """
    Return True when the RSS description is sufficiently
    informative to use without downloading the article.
    """
    text = clean_text(description)

    if len(text) < MIN_DESCRIPTION_LENGTH:
        return False

    weak_phrases = (
        "read more",
        "click here",
        "continue reading",
        "read the full story",
        "find out more",
        "learn more",
    )

    lowered = text.lower()

    if any(phrase in lowered for phrase in weak_phrases):
        return False

    # A description consisting mostly of a link or boilerplate
    # should not be treated as a useful article summary.
    if len(re.findall(r"https?://", text)) > 1:
        return False

    return True


def needs_article_extraction(story: dict) -> bool:
    """
    Avoid downloading an article if its RSS description
    already provides enough information.
    """
    description = story.get("summary", "")
    return not rss_description_is_useful(description)


def story_source_text(story: dict) -> str:
    """
    Prefer extracted article text when available.
    Otherwise use the RSS description.
    """
    article = clean_text(story.get("article_text", ""))

    if len(article) >= MIN_ARTICLE_LENGTH:
        return article[:MAX_TEXT_PER_STORY]

    return clean_text(story.get("summary", ""))[:MAX_TEXT_PER_STORY]


# ---------------------------------------------------------
# Summarization cache
# ---------------------------------------------------------

def _cache_key(stories: list[dict]) -> str:
    content = []

    for story in stories:
        content.append({
            "title": story.get("title", ""),
            "link": story.get("link", ""),
            "text": story_source_text(story),
        })

    raw = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _get_cached(key: str):
    with _cache_lock:
        item = _cache.get(key)

        if not item:
            return None

        timestamp, value = item

        if time.time() - timestamp > CACHE_TTL:
            del _cache[key]
            return None

        return value


def _save_cached(key: str, value):
    with _cache_lock:
        _cache[key] = (time.time(), value)


# ---------------------------------------------------------
# Gemini response parsing
# ---------------------------------------------------------

def _parse_response(raw: str) -> list[dict]:
    raw = (raw or "").strip()

    # Defensive cleanup in case the model adds Markdown fences.
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    parsed = json.loads(raw)

    if not isinstance(parsed, list):
        raise ValueError("Gemini returned an invalid JSON structure.")

    return parsed


GEMINI_REST = 300           # after Gemini fails, the briefing leaves it alone this long
_gemini_down_until = 0.0
# when Gemini is down, the repeat check runs on Groq's small model: it has its own limits, so the
# chat's model isn't slowed down by it
REPEAT_BACKUP = "openai/gpt-oss-20b"


def _generate(prompt: str, **config):
    """One Gemini call for the briefing. When Gemini is overloaded, the next calls fail at once
    instead of each waiting for its own timeout: that made a briefing take two minutes."""
    global _gemini_down_until
    if time.time() < _gemini_down_until:
        raise RuntimeError("Gemini was unavailable a moment ago")
    try:
        return client.models.generate_content(model=MODEL, contents=prompt,
                                              config=types.GenerateContentConfig(**config))
    except Exception as e:
        if (isinstance(e, (errors.ServerError, httpx.TimeoutException, httpx.ConnectError))
                or (isinstance(e, errors.ClientError) and e.code == 429)):
            _gemini_down_until = time.time() + GEMINI_REST
        raise


def _json_from_groq(prompt: str) -> list:
    key = os.environ.get("GROQ_API_KEY_2") or os.environ["GROQ_API_KEY"]
    reply = Groq(api_key=key, max_retries=0, timeout=15, http_client=groq_http).chat.completions.create(
        model=REPEAT_BACKUP, messages=[{"role": "user", "content": prompt + " Reply with the JSON array only."}],
        temperature=0, reasoning_effort="low").choices[0].message.content or "[]"
    return json.loads(reply[reply.find("["):reply.rfind("]") + 1] or "[]")


class _Repeat(BaseModel):
    n: int
    event: str
    same_as: str


def drop_repeats(said: list[str], stories: list[dict]) -> list[dict]:
    """Remove stories about the same event as one already said in this briefing, or as an
    earlier story in the list. Two articles on one event are worded differently and score only 0.5-0.8 as
    vectors, so no similarity cutoff can tell them from two stories about the same company: a model
    has to judge it. One short request, with summaries (a headline like "Fears over the AI boom haven't
    gone away" doesn't say what it's about). The model names each story's event and the story it repeats:
    asked only for numbers, it dropped stories that merely shared a name (two Musk stories as repeats of
    "SpaceX debris"). Gemini first, Groq's small model if Gemini is down; if both fail, the stories are
    returned unchanged."""
    if len(stories) < 2 and not said:
        return stories
    prompt = (
        "A news briefing has already said these stories:\n"
        + "\n".join(f"S{i}: {clean_text(t)[:300]}" for i, t in enumerate(said))
        + "\n\nCandidate stories, numbered:\n"
        + "\n".join(f"{i}: {clean_text(s.get('title', ''))} -- {clean_text(s.get('summary', ''))[:200]}"
                    for i, s in enumerate(stories))
        + "\n\nFor every candidate, give n (its number), event (the one thing that happened, in a few words) "
          "and same_as: the S number of an already-said story, or the number of an EARLIER candidate, that "
          "reports that same event; \"\" if none does. The same event is the same announcement, decision, "
          "incident or result; a reaction to it, an investigation of it, its effect on a company's shares or "
          "anyone's holdings, or an opinion piece about it counts too. Sharing a company, person, country or topic is not enough: 'Apple launches a new iPhone' and "
          "'Apple is fined by the EU' are different events. When in doubt, \"\"."
    )
    try:
        items = _parse_response(_generate(prompt, temperature=0, response_mime_type="application/json",
                                          response_schema=list[_Repeat]).text)
    except Exception:
        try:
            items = _json_from_groq(prompt)
        except Exception as e:
            print(f"  [briefing] repeat check skipped ({type(e).__name__})", flush=True)
            return stories
    remove = {}                                 # candidate number -> the story it repeats
    for item in items:
        try:
            n, same = int(item["n"]), str(item.get("same_as") or "").strip().upper()
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not 0 <= n < len(stories):
            continue
        if same.startswith("S") and same[1:].isdigit() and int(same[1:]) < len(said):
            remove[n] = said[int(same[1:])]
        elif same.isdigit() and int(same) < n:
            remove[n] = stories[int(same)].get("title", "")
    for n in sorted(remove):
        print(f"  [briefing] skipped repeat: {stories[n].get('title', '')[:70]} "
              f"(same as: {clean_text(remove[n])[:60]})", flush=True)
    return [s for i, s in enumerate(stories) if i not in remove]


# ---------------------------------------------------------
# AI research classification and summarization
# ---------------------------------------------------------

def evaluate_ai_research(stories: list[dict]) -> list[dict]:
    """
    Classify and summarize candidate AI stories.

    Only research papers and research announcements are
    returned in the research briefing.

    Model releases and general company news are classified
    but excluded from this briefing.
    """
    candidates = []

    for index, story in enumerate(stories[:MAX_STORIES_PER_REQUEST]):
        source_text = story_source_text(story)

        if len(source_text) < 100:
            continue

        candidates.append({
            "id": f"story_{index}",
            "title": clean_text(story.get("title", "")),
            "source": story.get("source", ""),
            "link": story.get("link", ""),
            "published": story.get("published", ""),
            "content": source_text,
        })

    if not candidates:
        return []

    cache_key = _cache_key(stories[:MAX_STORIES_PER_REQUEST])
    cached = _get_cached(cache_key)

    if cached is not None:
        return cached

    prompt = f"""
You are the research editor for Spartacus, a personal AI assistant.

Your task is to evaluate the following candidate AI stories.

IMPORTANT:
Do not assume that every story about AI is research.

Classify each story into exactly one category:

1. research_paper
   A scientific paper, preprint, or substantive technical paper.

2. research_announcement
   A genuine research result or technical finding announced by
   a research organisation or laboratory.

3. model_release
   A new AI model, model version, or significant model update.

4. company_news
   Funding, partnerships, business news, product marketing,
   general company announcements, and other non-research news.

RESEARCH BRIEFING RULES:

- Only research_paper and research_announcement can qualify.
- A model release is not automatically research.
- An OpenAI, Google, or other company announcement is not
  automatically a research breakthrough.
- Do not call something a breakthrough unless the source
  supports that level of significance.
- Do not invent technical details, benchmarks, results,
  comparisons, or capabilities.
- Do not infer findings from a title alone.
- If the available content is insufficient, mark it irrelevant.
- Prefer substantive technical contributions over routine
  incremental updates.
- A paper being newly published does not automatically make
  it important.
- Evaluate relevance and significance separately.

SCORING:

relevance_score: integer from 0 to 10.
How relevant is this to meaningful AI research?

significance_score: integer from 0 to 10.
How important is the actual contribution?

qualifies_for_research:
true only when the category is research_paper or
research_announcement, the content is sufficient, and relevance_score is at least 7
and significance_score is at least 8.

For every story, return:
- id
- category
- relevance_score
- significance_score
- qualifies_for_research
- reason
- summary

The summary must be ONE factual sentence of at most 25 words.
If the story does not qualify, its summary can be an empty string.

Return ONLY valid JSON: an array of objects.
Do not include Markdown fences or commentary.

CANDIDATE STORIES:
{json.dumps(candidates, ensure_ascii=False)}
"""

    try:
        response = _generate(prompt, temperature=0.2, response_mime_type="application/json")

        results = _parse_response(response.text)

    except Exception as e:
        print(f"  [briefing] AI research check skipped ({type(e).__name__})", flush=True)
        raise

    by_id = {story["id"]: story for story in candidates}
    accepted = []

    for result in results:
        if not isinstance(result, dict):
            continue

        story_id = result.get("id")

        if story_id not in by_id:
            continue

        category = result.get("category")

        if category not in VALID_CATEGORIES:
            continue

        try:
            relevance = int(result.get("relevance_score", 0))
            significance = int(result.get("significance_score", 0))
        except (TypeError, ValueError):
            continue

        # Enforce the rules in Python too. Do not rely only
        # on the model to decide what qualifies.
        qualifies = (
            category in RESEARCH_CATEGORIES
            and result.get("qualifies_for_research") is True
            and relevance >= MIN_RELEVANCE_SCORE
            and significance >= MIN_SIGNIFICANCE_SCORE
        )

        if not qualifies:
            continue

        original = by_id[story_id]

        summary = clean_text(result.get("summary", ""))

        if not summary:
            continue

        accepted.append({
            **original,
            "category": category,
            "relevance_score": relevance,
            "significance_score": significance,
            "reason": clean_text(result.get("reason", "")),
            "summary": summary,
        })

    accepted.sort(
        key=lambda item: (
            item["significance_score"],
            item["relevance_score"],
        ),
        reverse=True,
    )

    _save_cached(cache_key, accepted)

    return accepted

def ai_research_briefing(stories: list[dict]) -> dict:
    """
    Distinguish between:
    - No candidates from the feeds.
    - Candidates evaluated, but none qualified.
    - Gemini evaluation failure.
    - Successful research results.
    """
    candidates = [
        story for story in stories
        if len(story_source_text(story)) >= 100
    ]

    if not candidates:
        return {
            "status": "no_candidates",
            "has_research": False,
            "message": "I couldn't find any AI research items in today's feeds.",
            "stories": [],
        }

    try:
        accepted = evaluate_ai_research(candidates)
    except Exception:
        return {
            "status": "error",
            "has_research": False,
            "message": "I couldn't evaluate today's AI research right now.",
            "stories": [],
        }

    if not accepted:
        return {
            "status": "no_research",
            "has_research": False,
            "message": "There isn't any particularly significant new AI research to report today.",
            "stories": [],
        }

    return {
        "status": "ok",
        "has_research": True,
        "message": "",
        "stories": accepted,
    }

def summarize_articles(stories: list[dict]) -> list[dict]:
    """
    Summarize extracted articles whose RSS descriptions are inadequate.

    All eligible articles are summarized in one Gemini request.
    Stories with useful RSS descriptions are left unchanged.
    """
    eligible = []

    for index, story in enumerate(stories):
        article = clean_text(story.get("article_text", ""))

        if (
            len(article) >= MIN_ARTICLE_LENGTH
            and needs_article_extraction(story)
        ):
            eligible.append({
                "id": f"article_{index}",
                "title": clean_text(story.get("title", "")),
                "content": article[:MAX_TEXT_PER_STORY],
            })

    if not eligible:
        return stories

    cache_key = "article_summaries:" + _cache_key([
        {
            "title": item["title"],
            "link": stories[int(item["id"].split("_")[1])].get("link", ""),
            "article_text": item["content"],
        }
        for item in eligible
    ])

    cached = _get_cached(cache_key)

    if cached is not None:
        summaries = cached
    else:
        prompt = f"""
You are a factual news editor for a personal voice assistant.

Summarize each article using only the supplied content.

Rules:
- Write ONE sentence of at most 25 words per article: the main development.
- Keep the key names and figures; leave out background.
- Do not invent facts or conclusions.
- Do not repeat the headline unnecessarily.
- Use clear language suitable for spoken delivery.

Return ONLY valid JSON as an array of objects:
[
  {{"id": "article_0", "summary": "..."}}
]

ARTICLES:
{json.dumps(eligible, ensure_ascii=False)}
"""

        try:
            response = _generate(prompt, temperature=0.2, response_mime_type="application/json")

            results = _parse_response(response.text)

            summaries = {}

            for item in results:
                if not isinstance(item, dict):
                    continue

                article_id = item.get("id")
                summary = clean_text(item.get("summary", ""))

                if article_id and summary:
                    summaries[article_id] = summary

            _save_cached(cache_key, summaries)

        except Exception as e:                  # the feeds' own descriptions are used instead
            print(f"  [briefing] summaries skipped ({type(e).__name__})", flush=True)
            return stories

    updated = []

    for index, story in enumerate(stories):
        story = dict(story)
        summary = summaries.get(f"article_{index}")

        if summary:
            story["summary_for_briefing"] = summary

        updated.append(story)

    return updated