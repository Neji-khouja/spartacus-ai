import requests

# Google Search grounding has no free quota on Gemini 3+, so search Wikipedia instead (free, no key).
HEADERS = {"User-Agent": "spartacus-assistant/0.1 (personal project)"}
SUMMARY_CHARS = 600            # per result: enough for the facts, and keeps the model's token use down

def _query(api: str, params: dict) -> dict:
    r = requests.get(api, headers=HEADERS, timeout=10, params={**params, "action": "query", "format": "json"})
    try:
        return r.json()["query"]
    except (ValueError, KeyError):
        # Wikipedia answers with an HTML error page instead of JSON, e.g. when it's rate-limiting us
        raise RuntimeError(f"Wikipedia didn't return results (HTTP {r.status_code}); try again shortly") from None

def web_search(query: str, lang: str = "en") -> list[dict]:
    """Search Wikipedia for facts, recent events, sports results and people. It has no restaurant or
    shop listings, reviews or opening hours.
    Use specific keywords with years, e.g. '2026 UEFA Champions League final', not 'latest winner'.
    lang is the Wikipedia language: 'en' (default) or 'fr' for French queries, e.g. about Tunisia."""
    api = f"https://{lang if lang in ('en', 'fr', 'ar') else 'en'}.wikipedia.org/w/api.php"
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
