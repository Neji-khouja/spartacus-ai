"""Microphones and speakers come and go: headphones unplugged, a driver restarting, the PC waking up."""
import sounddevice as sd

_before = []

def before_reset(fn):
    """Register a function that closes a stream kept open: it's called before the devices are looked up again."""
    _before.append(fn)
    return fn

def reset():
    """Look for the audio devices again (they're otherwise listed once, at the start).
    Call it only when no stream is in use."""
    for fn in _before:
        fn()
    try:
        sd._terminate()
    finally:
        sd._initialize()
