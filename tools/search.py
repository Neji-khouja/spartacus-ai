import os
import re
import time

import requests

from core.config import CONFIG

HEADERS = {"User-Agent": "spartacus-assistant/0.1 (personal project)"}
SUMMARY_CHARS = 600            # per result: enough for the facts, and keeps the model's token use down
MAX_RESULTS = 4
CACHE_SECONDS = 600            # the same question within 10 minutes costs no credit
_cache = {}                    # (provider, query, lang) -> (timestamp, results)
_announced = set()


# web search providers
def _clean(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()[:SUMMARY_CHARS]

def _tavily(query: str, lang: str, key: str) -> list[dict]:
    r = requests.post("https://api.tavily.com/search", timeout=15,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"query": query, "max_results": MAX_RESULTS, "search_depth": "basic"})
    r.raise_for_status()
    return [{"title": x.get("title", ""), "summary": _clean(x.get("content")), "link": x.get("url", "")}
            for x in r.json().get("results", [])]

def _brave(query: str, lang: str, key: str) -> list[dict]:
    r = requests.get("https://api.search.brave.com/res/v1/web/search", timeout=15,
                     headers={"Accept": "application/json", "X-Subscription-Token": key},
                     params={"q": query, "count": MAX_RESULTS, "search_lang": lang})
    r.raise_for_status()
    return [{"title": _clean(x.get("title")), "summary": _clean(x.get("description")), "link": x.get("url", "")}
            for x in (r.json().get("web") or {}).get("results", [])[:MAX_RESULTS]]

def _serper(query: str, lang: str, key: str) -> list[dict]:
    r = requests.post("https://google.serper.dev/search", timeout=15,
                      headers={"X-API-KEY": key, "Content-Type": "application/json"},
                      json={"q": query, "num": MAX_RESULTS, "hl": lang})
    r.raise_for_status()
    data = r.json()
    out = []
    box = data.get("answerBox") or {}
    if box.get("answer") or box.get("snippet"):             # Google's direct answer, when it has one
        out.append({"title": box.get("title", ""), "summary": _clean(box.get("answer") or box.get("snippet")),
                    "link": box.get("link", "")})
    out += [{"title": x.get("title", ""), "summary": _clean(x.get("snippet")), "link": x.get("link", "")}
            for x in data.get("organic", [])[:MAX_RESULTS]]
    return out

_gemini_clients = {}

def _gemini(query: str, lang: str, key: str) -> list[dict]:
    """Gemini with Google Search grounding, on its OWN key (WEB_SEARCH_API), so the main key's quota is untouched.
    Returns one summary of what Google found, then the sources it used."""
    from google import genai
    from google.genai import types
    client = _gemini_clients.get(key)
    if client is None:
        client = _gemini_clients[key] = genai.Client(
            api_key=key, http_options=types.HttpOptions(timeout=25_000, retry_options=types.HttpRetryOptions(attempts=1)))
    language = {"en": "English", "fr": "French", "ar": "Arabic"}[lang]
    resp = client.models.generate_content(
        model=CONFIG.get("search_model", "gemini-2.5-flash"),
        contents=f"{query}\n\nGive the key facts, with dates and numbers, in at most 5 sentences. Answer in {language}.",
        config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0))
    text = (resp.text or "").strip()
    if not text:
        return []
    meta = resp.candidates[0].grounding_metadata if resp.candidates else None
    sources = [{"title": c.web.title or "", "summary": "", "link": c.web.uri or ""}
               for c in ((meta.grounding_chunks or []) if meta else []) if c.web]
    return [{"title": "Google Search summary", "summary": text[:1500], "link": ""}] + sources[:3]

_PROVIDERS = {"tavily": _tavily, "brave": _brave, "serper": _serper, "gemini": _gemini}

def _provider(key: str) -> str:
    """config.yaml 'search_provider' wins; otherwise guess from the key's look ('' = can't tell)."""
    name = str(CONFIG.get("search_provider", "")).strip().lower()
    if name in _PROVIDERS:
        return name
    if key.startswith("tvly-"):
        return "tavily"
    if key.startswith("BSA"):
        return "brave"
    if key.startswith(("AIza", "AQ.")):
        return "gemini"
    if re.fullmatch(r"[0-9a-f]{40}", key):
        return "serper"
    return ""


# Wikipedia (fallback)
def _query(api: str, params: dict) -> dict:
    r = requests.get(api, headers=HEADERS, timeout=10, params={**params, "action": "query", "format": "json"})
    try:
        return r.json()["query"]
    except (ValueError, KeyError):
        # Wikipedia answers with an HTML error page instead of JSON, e.g. when it's rate-limiting us
        raise RuntimeError(f"Wikipedia didn't return results (HTTP {r.status_code}); try again shortly") from None

def _wikipedia(query: str, lang: str) -> list[dict]:
    api = f"https://{lang}.wikipedia.org/w/api.php"
    hits = _query(api, {"list": "search", "srsearch": query, "srlimit": 3})["search"]
    titles = [h["title"] for h in hits]
    if not titles:
        return []
    pages = _query(api, {"prop": "extracts|info", "exintro": 1, "explaintext": 1,
                         "inprop": "url", "titles": "|".join(titles)})["pages"]
    by_title = {p["title"]: p for p in pages.values()}
    return [{"title": t, "summary": by_title[t].get("extract", "")[:SUMMARY_CHARS],
             "link": by_title[t].get("fullurl", "")}
            for t in titles if t in by_title]


# the tool
_resting = {}                  # provider -> time it ran out of quota: skipped for CACHE_SECONDS, so a dead
                               # provider doesn't cost a failed request on every search

def _chain() -> list[tuple[str, str]]:
    """(provider, key) pairs to try in order: WEB_SEARCH_API first, then TAVILY_API_KEY as the backup.
    Keys are read now, not at import: .env is loaded later."""
    chain = []
    key = os.environ.get("WEB_SEARCH_API", "").strip()
    if key:
        provider = _provider(key)
        if provider:
            chain.append((provider, key))
        elif "?" not in _announced:
            _announced.add("?")
            print("  [search] can't tell which service WEB_SEARCH_API belongs to: add "
                  "'search_provider: gemini' (or tavily / brave / serper) to config.yaml.", flush=True)
    tavily = os.environ.get("TAVILY_API_KEY", "").strip()
    if tavily and ("tavily", tavily) not in chain:
        chain.append(("tavily", tavily))
    return chain

def web_search(query: str, lang: str = "en") -> list[dict]:
    """Search the web for current events, news, prices, sports results, facts, people and opening hours.
    Use specific keywords with years, e.g. '2026 UEFA Champions League final', not 'latest winner'.
    lang is the search language: 'en' (default), 'fr' for French queries, e.g. about Tunisia, or 'ar'."""
    lang = lang if lang in ("en", "fr", "ar") else "en"
    chain = _chain()
    for i, (provider, key) in enumerate(chain):
        hit = _cache.get((provider, query, lang))
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        if time.time() - _resting.get(provider, 0) < CACHE_SECONDS:
            continue
        if provider not in _announced:
            _announced.add(provider)
            print(f"  [search] using {provider}", flush=True)
        try:
            results = _PROVIDERS[provider](query, lang, key)
            if results:
                _cache[(provider, query, lang)] = (time.time(), results)
                return results
        except Exception as e:                    # any provider: HTTP errors, Gemini SDK errors, timeouts, bad JSON
            code = getattr(e, "code", None) or getattr(getattr(e, "response", None), "status_code", None)
            if code in (402, 429):
                _resting[provider] = time.time()
            why = ("the key was rejected" if code in (401, 403)
                   else "out of credits or rate limited" if code in (402, 429)
                   else f"{type(e).__name__} {code or ''}: {str(e)[:100]}")
            nxt = chain[i + 1][0] if i + 1 < len(chain) else "Wikipedia"
            print(f"  [search] {provider}: {why}; trying {nxt}", flush=True)
    return _wikipedia(query, lang)
