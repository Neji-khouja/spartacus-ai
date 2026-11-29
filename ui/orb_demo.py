"""Tune the orb without starting the assistant:
    python ui/orb_demo.py
It plays the orb through thinking, speaking and listening in a loop, with a sample of each card
(weather, email, calendar, stocks, timer, legal), and restarts it every time you save
ui/orb_overlay.py, so a change to SIZE, RADIUS, WOBBLE, SATURATION, the CARD_ settings or the
drawing code shows up within a second. Ctrl+C to quit."""
import subprocess
import sys
import time
from pathlib import Path

ORB = Path(__file__).resolve().parent / "orb_overlay.py"

def start():
    return subprocess.Popen([sys.executable, str(ORB), "--demo"])

def main():
    print("Orb demo: edit and save ui/orb_overlay.py to see the change. Ctrl+C to quit.")
    print("(If nothing shows, another orb is running: use 'spartacus stop' first.)")
    seen, proc = ORB.stat().st_mtime, start()
    try:
        while True:
            time.sleep(0.5)
            mtime = ORB.stat().st_mtime
            if mtime != seen:
                seen = mtime
                proc.terminate()
                proc.wait()
                print("changed, restarting")
                proc = start()
    except KeyboardInterrupt:
        proc.terminate()

if __name__ == "__main__":
    main()
