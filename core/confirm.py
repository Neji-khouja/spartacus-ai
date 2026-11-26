
import re
import time
import threading

_turn = 0
_text = ""

_pending: dict = {}
_lock = threading.Lock()

EXPIRES = 300

# A clear yes made only of confirming words: "yes", "yes, send it", "yes please, go ahead now".
# "yes, but change the subject" is not a yes (it has other words).
_YES_WORDS = (r"yes|yeah|yep|yup|sure|okay|ok|go ahead|do it|send it|delete it|cancel it|confirm|confirmed|"
              r"please( do)?|that's right|that is right|correct|now|i want you to send it|send|"
              r"i'm sure|absolutely|of course")
YES = re.compile(rf"^\W*(yes|yeah|yep|yup|sure|okay|ok|confirm(ed)?|go ahead|do it|send it|absolutely)"
                 rf"(\W+({_YES_WORDS}))*\W*$", re.I)

NO = re.compile(r"^\W*(no|nope|nah|don't|do not|cancel|stop|never ?mind|not now)"
                r"(\W+(don't|do not|send it|do it|thanks|thank you|please|not now|wait))*\W*$", re.I)


def request() -> str:
    """What the user said this turn."""
    return _text


def new_turn(text: str):
    global _turn, _text

    with _lock:
        _turn += 1
        _text = (text or "").strip()


def gate(key: str, summary: str):
    with _lock:
        now = time.time()
        pending = _pending.get(key)

        if pending:
            old_turn, created_at = pending

            # Expired confirmation: discard it.
            if now - created_at >= EXPIRES:
                del _pending[key]
                pending = None

        if pending and _turn != pending[0] + 1 and _turn != pending[0]:
            del _pending[key]           # not answered right away: it's stale
            pending = None

        if pending and _turn == pending[0] + 1:
            if NO.fullmatch(_text):
                del _pending[key]
                return {
                    "cancelled": True,
                    "message": "Cancelled. Nothing was done."
                }

            if YES.fullmatch(_text):
                del _pending[key]
                return None

        # A new confirmation is required.
        _pending[key] = (_turn, now)

        # the model reads whatever it's given aloud: the one thing to say comes first, on its own
        return {
            "needs_confirmation": True,
            "ask_the_user": f"{summary.rstrip('.')}. Shall I go ahead?",
            "nothing_done_yet": True,
        }

_grants: dict = {}               

def gate_session(key: str, summary: str, seconds: float = 120):
    """Like gate, but one spoken yes covers every call under this key for `seconds`
    (for multi-step jobs such as operating Windows). After that a new yes is needed."""
    if time.time() - _grants.get(key, 0) < seconds:
        return None
    held = gate(key, summary)
    if held is None:
        _grants[key] = time.time()
    return held