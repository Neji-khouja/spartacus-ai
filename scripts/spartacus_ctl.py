"""Control the background assistant:
    python scripts/spartacus_ctl.py start | stop | restart | status | logs
(setup_autostart.py also creates spartacus.bat, so from the project folder:  spartacus stop)"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_agent import ROOT, LOGS, PIDFILE, NO_WINDOW, alive, python_exes

def pids():
    try:
        return json.loads(PIDFILE.read_text())
    except Exception:
        return {}

def running() -> bool:
    p = pids().get("wrapper")
    return bool(p) and alive(p)

def kill(pid):
    if not pid:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            import os, signal
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

def start():
    if running():
        print("Already running.")
        return
    _, pyw = python_exes()
    flags = NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([pyw, str(ROOT / "scripts" / "run_agent.py")], cwd=ROOT, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("Started in the background. Say the wake word. Log:", LOGS / "spartacus.log")

def stop():
    p = pids()
    if not p:
        print("Not running.")
        return
    for key in ("wrapper", "orb", "child"):       # the wrapper first, so it can't restart the program
        kill(p.get(key))
    time.sleep(0.5)
    PIDFILE.unlink(missing_ok=True)
    print("Stopped.")

def logs(n=30):
    f = LOGS / "spartacus.log"
    print("\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]) if f.exists() else "No log yet.")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        start()
    elif cmd == "stop":
        stop()
    elif cmd == "restart":
        stop()
        time.sleep(1)
        start()
    elif cmd == "logs":
        logs()
    else:
        print("Running." if running() else "Not running.")