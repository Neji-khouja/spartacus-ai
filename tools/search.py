import requests

# Google Search grounding has no free quota on Gemini 3+, so search Wikipedia instead (free, no key).
API = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "spartacus-assistant/0.1 (personal project)"}

def web_search(query: str) -> list[dict]:
    """Search Wikipedia for facts, recent events, sports results and people.
    Use specific keywords with years, e.g. '2026 UEFA Champions League final', not 'latest winner'."""
    hits = requests.get(API, headers=HEADERS, timeout=10, params={
        "action": "query", "list": "search", "srsearch": query,
        "srlimit": 3, "format": "json"}).json()["query"]["search"]
    titles = [h["title"] for h in hits]
    if not titles:
        return []
    pages = requests.get(API, headers=HEADERS, timeout=10, params={
        "action": "query", "prop": "extracts|info", "exintro": 1, "explaintext": 1,
        "inprop": "url", "titles": "|".join(titles), "format": "json"}).json()["query"]["pages"]
    by_title = {p["title"]: p for p in pages.values()}
    return [{"title": t, "summary": by_title[t].get("extract", "")[:1500], "link": by_title[t].get("fullurl", "")}
            for t in titles if t in by_title]
