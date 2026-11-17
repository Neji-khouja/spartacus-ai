"""A live one-line mic level meter, plus a log() that prints normal lines without garbling it."""
import sys
import threading

OUTPUT_LOCK = threading.RLock()

WIDTH = 30
FULL_SCALE = 0.1        # mean level that fills the bar
_active = False         # whether the meter line is currently on screen

def show(level, threshold, label="mic", extra=""):
    """Redraw the meter in place, e.g.  [mic] ######|------  0.034 (speech > 0.020)"""
    global _active

    filled = min(WIDTH, int(level / FULL_SCALE * WIDTH))
    bar = "#" * filled + "-" * (WIDTH - filled)

    with OUTPUT_LOCK:
        sys.stdout.write(
            f"\r[{label}] {bar} {level:.3f} "
            f"(speech > {threshold:.3f}){extra}   "
        )
        sys.stdout.flush()
        _active = True

def log(message: str):
    """Print a line, clearing the meter first so the two don't overlap."""
    done()
    print(message, flush=True)

def done():
    """Clear the meter line (call when you stop showing it)."""
    global _active

    with OUTPUT_LOCK:
        if _active:
            sys.stdout.write("\r" + " " * (WIDTH + 60) + "\r")
            sys.stdout.flush()
            _active = False