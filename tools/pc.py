"""Safe local actions for Windows. Only things named in the allowlists below (plus the 'apps' and 'sites'
sections of config.yaml) can be opened: there is deliberately no way to run an arbitrary command."""
import difflib
import os
import re
import sys
import time
import urllib.parse
import webbrowser
from datetime import datetime

from core.config import CONFIG

# built into Windows; add your own in config.yaml under "apps:" (name: command, full path, or protocol like spotify:)
DEFAULT_APPS = {"notepad": "notepad", "calculator": "calc", "paint": "mspaint",
                "file explorer": "explorer", "settings": "ms-settings:", "task manager": "taskmgr"}
DEFAULT_SITES = {"youtube": "https://www.youtube.com", "github": "https://github.com",
                 "gmail": "https://mail.google.com", "google maps": "https://www.google.com/maps"}

def _table(defaults: dict, key: str) -> dict:
    extra = CONFIG.get(key) or {}
    return {**defaults, **{str(k).lower(): str(v) for k, v in extra.items()}}

def _pick(name: str, table: dict):
    """Exact name, else the closest one (speech recognition says 'note pad'), else None."""
    n = name.lower().strip()
    if n in table:
        return n
    close = difflib.get_close_matches(n, list(table), n=1, cutoff=0.7)
    return close[0] if close else None

def _launch(target: str):
    if hasattr(os, "startfile"):          # Windows
        os.startfile(target)
    else:
        raise OSError("opening apps is only supported on Windows")

def open_app(name: str) -> dict:
    """Open an app by name ('notepad', 'spotify'), only when the user asks. Only apps set up by the user
    work; if the name isn't known, read the listed names out and ask which one."""
    apps = _table(DEFAULT_APPS, "apps")
    key = _pick(name, apps)
    if not key:
        return {"error": f"'{name}' isn't set up.", "available": sorted(apps)}
    try:
        _launch(apps[key])
    except OSError as e:
        return {"error": f"Couldn't open {key}: {e}. Check its entry in config.yaml."}
    return {"opened": key}

_ADDRESS = re.compile(r"^(https?://)?([a-z0-9-]+\.)+[a-z]{2,}(/\S*)?$", re.I)


def open_site(name: str) -> dict:
    """Open a website, only when the user asks: a saved name ('youtube') or a web address ('wikipedia.org').
    Only http and https addresses are opened; if the name isn't known, read the listed names out and ask."""
    sites = _table(DEFAULT_SITES, "sites")
    key = _pick(name, sites)
    address = name.strip().replace(" dot ", ".").replace(" ", "")
    if not key and _ADDRESS.match(address) and not re.search(r"\.(exe|bat|cmd|msi|ps1|lnk|vbs)", address, re.I):
        # a web address, never a file or program: only http(s) is opened
        url = address if address.lower().startswith(("http://", "https://")) else "https://" + address
        webbrowser.open(url)
        return {"opened": url}
    if not key:
        return {"error": f"'{name}' isn't set up.", "available": sorted(sites)}
    webbrowser.open(sites[key])
    return {"opened": key}

def search_browser(query: str) -> dict:
    """Show a Google search for the query in the browser, on screen (for 'show me', 'look up X on Google')."""
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(query.strip()))
    return {"searched": query}

# Windows media keys: no extra library needed
_KEYS = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD, "next": 0xB0, "previous": 0xB1, "play_pause": 0xB3}
_SYNONYMS = {"pause": "play_pause", "play": "play_pause", "resume": "play_pause", "skip": "next",
             "louder": "volume_up", "quieter": "volume_down", "unmute": "mute", "back": "previous"}

def _press(vk: int):
    import ctypes
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)      # key up

def media(action: str, steps: int = 5) -> dict:
    """Control volume and playback: action is volume_up, volume_down, mute, play_pause, next or previous.
    For volume, steps is how many notches (each about 2 percent; default 5 = about 10 percent)."""
    a = action.lower().strip().replace(" ", "_")
    a = _SYNONYMS.get(a, a)
    if a not in _KEYS:
        return {"error": f"Unknown action '{action}'.", "available": sorted(_KEYS)}
    if sys.platform != "win32":
        return {"error": "media control is only supported on Windows"}
    n = max(1, min(int(steps), 25)) if a.startswith("volume") else 1
    for _ in range(n):
        _press(_KEYS[a])
        time.sleep(0.02)
    return {"done": a, "times": n}

def current_time() -> dict:
    """The current local date, time and weekday. Use it for 'what time is it' and 'what's today's date'."""
    now = datetime.now()
    return {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M"), "weekday": now.strftime("%A")}

def system_status() -> dict:
    """Battery level and charging state, and how much memory is in use."""
    try:
        import psutil
    except ImportError:
        return {"error": "Run 'pip install psutil' to enable this."}
    out = {"memory_used_percent": round(psutil.virtual_memory().percent)}
    bat = psutil.sensors_battery()
    if bat is not None:
        out.update(battery_percent=round(bat.percent), charging=bool(bat.power_plugged))
    return out