"""Safe local actions for Windows. Only things named in the allowlists below (plus the 'apps' and 'sites'
sections of config.yaml) can be opened: there is deliberately no way to run an arbitrary command."""
import ctypes
import difflib
import hashlib
import os
import re
import sys
import time
import urllib.parse
import webbrowser
from datetime import datetime

from core import confirm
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


# typing without the screen tools: those read every open window, which is slow and made VS Code freeze
MAX_TYPED = 2000

def _windows() -> list:
    """(handle, title) of the visible windows, the front one first."""
    from ctypes import wintypes
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if n and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            found.append((hwnd, buf.value))
        return True
    user32.EnumWindows(each, 0)
    return found

def _to_front(hwnd) -> bool:
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                 # restore it if it's minimized
    _press(0x10)      # Windows lets only the program that sent the last key bring a window forward: a Shift tap
    user32.SetForegroundWindow(hwnd)
    for _ in range(30):
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.05)
    return False

def _send_text(text: str):
    """Type text as keyboard input (any language, accents and emoji included)."""
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    for ch in text:
        if ch == "\n":
            _press(0x0D)
            continue
        units = ch.encode("utf-16-le")
        for k in range(0, len(units), 2):
            code = int.from_bytes(units[k:k + 2], "little")
            for flags in (0x0004, 0x0004 | 0x0002):        # KEYEVENTF_UNICODE, then key up
                inp = INPUT(type=1)
                inp.ki = KEYBDINPUT(0, code, flags, 0, 0)
                ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        time.sleep(0.004)

def type_text(text: str, window: str) -> dict:
    """Type text into an app's window, as if on the keyboard. window is a word of the window's title,
    usually the app's name ('Notepad'). Open the app first with open_app. Needs no screenshot.
    Needs the user's spoken yes: the first call only asks."""
    text, window = (text or "")[:MAX_TYPED], (window or "").strip()
    if not text or not window:
        return {"error": "Give the text to type and the window's name."}
    if sys.platform != "win32":
        return {"error": "typing is only supported on Windows"}
    short = text if len(text) <= 80 else text[:77] + "..."
    held = confirm.gate(f"type:{window.lower()}:{hashlib.sha1(text.encode()).hexdigest()[:10]}",
                        f'Type "{short}" into {window}')
    if held:
        return held
    match = None
    for _ in range(25):                            # an app that was just opened can take a few seconds
        match = next(((h, t) for h, t in _windows() if window.lower() in t.lower()), None)
        if match:
            break
        time.sleep(0.2)
    if not match:
        return {"error": f"There is no open window called '{window}'. Open the app first."}
    hwnd, title = match
    if not _to_front(hwnd):
        return {"error": f"Windows didn't let me bring '{title}' to the front. Click on it, then ask again."}
    for start in range(0, len(text), 20):
        if ctypes.windll.user32.GetForegroundWindow() != hwnd:
            return {"typed": text[:start], "stopped": "another window came to the front"}
        _send_text(text[start:start + 20])
    return {"typed": text, "into": title}
