"""Questions about Tunisian law, answered by the legal RAG on my Hugging Face Space
(https://huggingface.co/spaces/pompiluis/tunisian-legal-rag). Its key goes in .env as LEGAL_API_KEY.
Two modes, as on the Space's page: agent (checks every point against its article, slower) and fast."""
import os
import re
import threading
import time

from core import confirm
from core.config import CONFIG

SPACE = CONFIG.get("legal_space", "pompiluis/tunisian-legal-rag")
# the Space's own address: a name like "user/space" is looked up on the Hugging Face Hub first, which
# HF_HUB_OFFLINE (set in .env for the embedding model) blocks
SPACE_URL = f"https://{SPACE.replace('/', '-').replace('_', '-').replace('.', '-').lower()}.hf.space"
MODE = CONFIG.get("legal_mode", "agent")
TIMEOUT = 150                  # seconds: a Space that was asleep takes a minute or two to wake up
FOLLOW_UP_MINUTES = 10
STEP_GAP = 4                   # seconds between two spoken steps
# the mode comes from your own words, not the model's guess
FAST = re.compile(r"\b(fast|rapide|quick (answer|mode|search))\b", re.I)
CAREFUL = re.compile(r"\b(agent|careful(ly)?|double.check(ed)?)\b", re.I)

STARTS = {"agent": "I'll check the legal texts carefully. This can take a minute.",
          "fast": "Quick search in the legal texts."}
STEPS = {"condense": "Taking our conversation into account.",
         "analyze": "Analysing the question.",
         "retrieve": "Searching for the articles.",
         "grade": "Assessing the articles found.",
         "reformulate": "Rewording the search.",
         "retrieve_more": "Searching a bit further.",
         "answer": "Reading the articles and writing the answer.",
         "verify": "Checking each statement.",
         "repair": "Correcting the answer."}

_client = None
_lock = threading.Lock()
_last = {"conversation": "", "at": 0.0, "mode": MODE}


def _space():
    """The connection to the Space, made on the first question (not at startup: it takes a second or two)."""
    global _client
    with _lock:
        if _client is None:
            from gradio_client import Client
            _client = Client(SPACE_URL, headers={"X-API-Key": os.environ["LEGAL_API_KEY"].strip()}, verbose=False)
        return _client


def _tell(line: str):
    """Say what's happening now (the voice assistant speaks it while it isn't answering yet)."""
    print(f"  [legal] {line}", flush=True)
    from core.agent import _status          # here, not at the top: core.agent imports this file
    _status("step", line)


def ask_legal(question: str, follow_up: bool = False) -> dict:
    """Answer a question about Tunisian law (codes, articles, rights, contracts, procedures) from the
    legal document database, which checks every point against its article (or, when the user asks for
    fast mode, does one quick search it doesn't check). Pass the user's question in full: fast mode
    remembers no earlier question. follow_up: true when it continues the previous legal question ('and the
    attempt?'), so that question is remembered. Say its answer in two or three spoken sentences without
    changing or adding any number, article or condition, name the law and article it comes from, and say
    once that this is general information, not legal advice. After a fast answer, say it wasn't
    double-checked."""
    global _client
    if not os.environ.get("LEGAL_API_KEY", "").strip():
        return {"error": "The legal assistant has no key yet: add LEGAL_API_KEY to the .env file."}
    said = confirm.request()
    recent = time.time() - _last["at"] < FOLLOW_UP_MINUTES * 60
    mode = ("fast" if FAST.search(said) else "agent" if CAREFUL.search(said)
            else _last["mode"] if recent else "fast" if MODE == "fast" else "agent")
    conversation = _last["conversation"] if follow_up and recent else ""
    _tell(STARTS[mode])
    told, waiting, seen, said = time.time(), None, 0, ""
    started = told
    try:
        job = _space().submit(question, mode, conversation, "", api_name="/answer")
        while not job.done():
            if time.time() - started > TIMEOUT:
                job.cancel()
                return {"error": "The legal assistant took too long to answer (its Space may be waking up). "
                                 "Try again in a minute."}
            updates = job.outputs()
            for update in updates[seen:]:
                if isinstance(update, dict) and update.get("status") == "working":
                    waiting = STEPS.get(update.get("step"), waiting)
            seen = len(updates)
            if waiting and waiting != said and time.time() - told >= STEP_GAP:
                _tell(waiting)
                told, said = time.time(), waiting
            waiting = None if waiting == said else waiting
            time.sleep(0.3)
        reply = job.result()
    except Exception as e:
        _client = None                          # connect again next time (the Space may have restarted)
        return {"error": f"The legal assistant couldn't be reached ({type(e).__name__})."}
    if not isinstance(reply, dict):
        return {"error": "The legal assistant sent an answer I couldn't read."}
    if reply.get("status") == "error":
        if reply.get("error") == "unauthorized":
            return {"error": "The legal assistant refused the key: check LEGAL_API_KEY in the .env file."}
        return {"error": f"The legal assistant failed: {reply.get('error') or 'unknown error'}"}
    _last.update(conversation=reply.get("conversation_id") or conversation, at=time.time(), mode=mode)
    answer = {"status": reply.get("status"), "answer": reply.get("speech") or reply.get("answer") or ""}
    # what the Space said, to compare with what is said aloud
    print(f"  [legal] the Space's answer ({mode}, {answer['status']}): {answer['answer']} "
          f"| {', '.join(s.get('label', '') for s in reply.get('sources') or [])}", flush=True)
    if reply.get("sources"):
        answer["sources"] = reply["sources"][:3]
    if reply.get("warnings"):
        answer["warnings"] = reply["warnings"]
    if mode == "fast":
        answer["note"] = "fast mode: not checked against the articles"
    return answer
