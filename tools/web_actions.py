import difflib
import urllib.parse
import webbrowser

from core.config import CONFIG

# {q} is replaced by the url-encoded search text. Add your own in config.yaml under "site_searches:".
DEFAULT_SEARCHES = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "google maps": "https://www.google.com/maps/search/?api=1&query={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "github": "https://github.com/search?q={q}",
    "linkedin jobs": "https://www.linkedin.com/jobs/search/?keywords={q}",
    "spotify": "https://open.spotify.com/search/{q}",
    "amazon": "https://www.amazon.com/s?k={q}",
}

def _table() -> dict:
    extra = CONFIG.get("site_searches") or {}
    return {**DEFAULT_SEARCHES, **{str(k).lower(): str(v) for k, v in extra.items()}}

def search_site(site: str, query: str) -> dict:
    """Open a search for the query on a specific site in the browser ('search YouTube for lo-fi music',
    'find a pharmacy on Google Maps', 'search LinkedIn jobs for data science internship'). Only sites set up
    by the user work; if the site isn't known, the result lists the available ones."""
    table = _table()
    key = site.lower().strip()
    if key not in table:
        close = difflib.get_close_matches(key, list(table), n=1, cutoff=0.7)
        if not close:
            return {"error": f"I can't search '{site}'.", "available": sorted(table)}
        key = close[0]
    webbrowser.open(table[key].format(q=urllib.parse.quote_plus(query.strip())))
    return {"searched": key, "for": query}

def play_youtube(query: str) -> dict:
    """Find the best matching YouTube video for the query (a song, an artist, a video title) and start playing
    it in the browser. Use for 'play X on YouTube' or 'play some X'."""
    try:
        from yt_dlp import YoutubeDL
    except ImportError:
        return {"error": "Run 'pip install yt-dlp' to enable this."}
    try:
        with YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(f"ytsearch1:{query.strip()}", download=False)
        entry = (info.get("entries") or [None])[0]
        if not entry:
            return {"error": f"I found nothing on YouTube for '{query}'."}
    except Exception as e:
        return {"error": f"YouTube search failed: {type(e).__name__}"}
    webbrowser.open(f"https://www.youtube.com/watch?v={entry['id']}")
    return {"playing": entry.get("title", query)}