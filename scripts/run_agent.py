"""Runs Spartacus in the background: no window, a clean rotating log, automatic restart after a crash.
Normally started by scripts/spartacus_ctl.py or at login (see scripts/setup_autostart.py)."""
import argparse
import json
import logging
import os
import re
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
PIDFILE = LOGS / "spartacus.pid"
ENDED_BY_WINDOWS = 0x40010004         # exit code when Windows shuts down or you sign out: not a crash
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# the live microphone meter redraws itself many times a second: it is useless in a file
METER = re.compile(r"\[mic\]\s*[-#|]+\s*[\d.]+\s*\(speech > [\d.]+\)\s*"
                   r"(?:voice\s+\d+%\s+(?:waiting for speech|speaking)|wake\s+[\d.]+/[\d.]+\s+boost\s+x[\d.]+)?\s*")

def clean_segment(seg: str) -> str:
    seg = METER.sub("", seg).strip()
    return "" if seg.startswith("[mic]") else seg        # a meter variant not recognised: drop it too

def make_logger() -> logging.Logger:
    LOGS.mkdir(exist_ok=True)
    log = logging.getLogger("spartacus")
    log.setLevel(logging.INFO)
    h = RotatingFileHandler(LOGS / "spartacus.log", maxBytes=400_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%m-%d %H:%M:%S"))
    log.addHandler(h)
    return log

def alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                             creationflags=NO_WINDOW).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

def python_exes():
    exe = Path(sys.executable)
    py = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
    pyw = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
    return str(py), str(pyw if pyw.exists() else py)

def pump(child, log):
    """Copy the program's output into the log, one clean line at a time."""
    buf = b""
    while True:
        chunk = child.stdout.read1(4096)
        if not chunk:
            break
        buf += chunk
        parts = re.split(rb"[\r\n]", buf)
        buf = parts.pop()
        for raw in parts:
            line = clean_segment(raw.decode("utf-8", errors="replace"))
            if line:
                log.info(line)
    tail = clean_segment(buf.decode("utf-8", errors="replace"))
    if tail:
        log.info(tail)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entry", default="voice_agent.py")
    ap.add_argument("--no-orb", action="store_true")
    a = ap.parse_args()
    log = make_logger()
    if PIDFILE.exists():
        try:
            if alive(json.loads(PIDFILE.read_text())["wrapper"]):
                return                                    # already running
        except Exception:
            pass
    py, pyw = python_exes()
    pids = {"wrapper": os.getpid(), "child": None, "orb": None}
    if not a.no_orb and (ROOT / "ui" / "orb_overlay.py").exists():
        try:
            pids["orb"] = subprocess.Popen([pyw, str(ROOT / "ui" / "orb_overlay.py")], cwd=ROOT,
                                           creationflags=NO_WINDOW).pid
        except OSError as e:
            log.info(f"orb not started: {e}")
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    crashes = []
    try:
        while True:
            log.info("--- starting")
            child = subprocess.Popen([py, str(ROOT / a.entry)], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            pids["child"] = child.pid
            PIDFILE.write_text(json.dumps(pids))
            pump(child, log)
            code = child.wait()
            if code == 0:
                log.info("--- stopped normally")
                return
            if code == ENDED_BY_WINDOWS:
                log.info("--- stopped by Windows (shutdown or sign-out)")
                return
            now = time.time()
            crashes = [c for c in crashes if now - c < 60] + [now]
            wait = 60 if len(crashes) >= 5 else 5          # crashing in a loop: slow down
            log.info(f"--- crashed (exit code {code}), restarting in {wait}s")
            time.sleep(wait)
    finally:
        if pids["orb"]:
            subprocess.run(["taskkill", "/PID", str(pids["orb"]), "/F"], capture_output=True,
                           creationflags=NO_WINDOW) if sys.platform == "win32" else None
        PIDFILE.unlink(missing_ok=True)

if __name__ == "__main__":
    main()