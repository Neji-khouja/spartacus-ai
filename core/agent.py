import os
import re
import json
import time
import inspect
import logging
import functools
import warnings
from dataclasses import dataclass
from datetime import date

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from groq import Groq, RateLimitError

from core.config import CONFIG, MODEL, FALLBACK_MODEL
from tools.news import get_news
from tools.weather import get_weather
from tools.stocks import get_stock_quote
from tools.search import web_search
from tools.preferences import like_topic, dislike_topic, show_preferences
from tools.briefing import get_briefing

warnings.filterwarnings("ignore")
# streamed chunks that are tool calls make the SDK log "non-text parts in the response": harmless
logging.getLogger("google_genai.types").setLevel(logging.ERROR)
load_dotenv()

SYSTEM_TEMPLATE = (
    "You are Spartacus, a concise personal assistant to {name}. Today's date is {date}. "
    "{name} lives in {city}: use it when no place is given, or when a place name sounds like it "
    "(speech recognition can turn 'Sousse' into 'suits' or 'Suisse'). "
    "For the user's briefing, or questions about today's or yesterday's news, call get_briefing "
    "first (it's instant); use get_news only if the briefing doesn't cover it. For weather or a "
    "stock price, call get_weather or get_stock_quote directly, not get_briefing. "
    "For anything about recent or current events, sports results, prices, or facts that "
    "may have changed, ALWAYS call web_search; never answer from memory. "
    "Use get_news, get_weather and get_stock_quote for those topics; for news about Tunisia, "
    "call get_news with topic 'tunisia'. "
    "If web_search finds nothing, retry once with a broader query in French (lang='fr', e.g. "
    "'actualités Tunisie') before saying nothing was found. Never call web_search more than "
    "3 times for one question. web_search only covers Wikipedia: it has no restaurant or shop "
    "listings, reviews, opening hours or prices, so for those say what you know in general and "
    "suggest checking Google Maps. "
    "When the user says they like or dislike a topic, call like_topic or dislike_topic. "
    "Keep answers short and cite only sources returned by a tool. If a tool fails or "
    "returns nothing useful, say so instead of guessing."
)

VOICE_RULES = (" You are speaking aloud: answer in at most three short sentences of plain "
               "spoken language, with no markdown, no lists and no URLs. Offer to say more.")


def show_tool(fn):
    """Print a status line whenever the model calls a tool."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        shown = ", ".join([repr(a) for a in args] + [f"{k}={v!r}" for k, v in kwargs.items()])
        print(f"  ... {fn.__name__}({shown})", flush=True)
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            print(f"  !!! {fn.__name__} failed: {e}", flush=True)
            raise
    return wrapper

TOOLS = [show_tool(t) for t in [get_news, get_weather, get_stock_quote, web_search,
                                like_topic, dislike_topic, show_preferences, get_briefing]]

# Module-level so it stays alive: a Client closes its HTTP connection when it's garbage
# collected, and a chat doesn't hold a reference to the Client that created it.
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    # one attempt and a short timeout: if Gemini is struggling we switch to the fallback
    # instead of making the user wait through retries
    http_options=types.HttpOptions(timeout=20_000, retry_options=types.HttpRetryOptions(attempts=1)),
)
# GROQ_API_KEY, then backups GROQ_API_KEY_2, _3, ... (only useful if they're from different Groq
# accounts: limits are per account, not per key). No automatic retries: on a limit we switch keys.
GROQ_KEY_NAMES = [n for n in ["GROQ_API_KEY"] + [f"GROQ_API_KEY_{i}" for i in range(2, 10)]
                  if os.environ.get(n)]
groq_clients = [Groq(api_key=os.environ[n], max_retries=0) for n in GROQ_KEY_NAMES]
_groq_key = 0                 # index of the key currently in use

def _which_limit(e: RateLimitError) -> str:
    """e.g. "tokens per minute (TPM): Limit 8000, Used 7900, Requested 1200" from Groq's error."""
    m = re.search(r"\bon ((?:tokens|requests) per \w+ \(\w+\)): (Limit \d+, Used \d+, Requested \d+)", str(e))
    return f"{m.group(1)}: {m.group(2)}" if m else "rate limit"

MAX_GROQ_WAIT = 30            # seconds worth waiting for a per-minute limit to clear

def _groq_create(**kwargs):
    """chat.completions.create on the current Groq key, moving to the next key when one hits its limit.
    If every key is limited but one clears within MAX_GROQ_WAIT (a per-minute limit), wait for it."""
    global _groq_key
    for round_ in range(2):
        waits = {}                # key index -> seconds until Groq accepts it again
        for attempt in range(len(groq_clients)):
            try:
                return groq_clients[_groq_key].chat.completions.create(**kwargs)
            except RateLimitError as e:
                last_error = e
                waits[_groq_key] = float(e.response.headers.get("retry-after") or "inf")
                if attempt < len(groq_clients) - 1:
                    nxt = (_groq_key + 1) % len(groq_clients)
                    print(f"  [switch] Groq {GROQ_KEY_NAMES[_groq_key]} hit its {_which_limit(e)}, "
                          f"using {GROQ_KEY_NAMES[nxt]}", flush=True)
                    _groq_key = nxt
        _groq_key = min(waits, key=waits.get)
        if round_ == 0 and waits[_groq_key] <= MAX_GROQ_WAIT:
            print(f"  [wait] every Groq key is at a limit, {GROQ_KEY_NAMES[_groq_key]} "
                  f"frees up in {waits[_groq_key]:.0f}s", flush=True)
            time.sleep(waits[_groq_key])
            continue
        raise last_error              # every key is out for longer than it's worth waiting

RETRY_GEMINI_AFTER = 5 * 60   # seconds to stay on the fallback before trying Gemini again
MAX_TOOL_ROUNDS = 6

_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}

def _groq_tool(fn):
    """Describe a Python tool in the OpenAI-style JSON schema Groq expects."""
    props, required = {}, []
    for name, p in inspect.signature(fn).parameters.items():
        props[name] = {"type": _JSON_TYPES.get(p.annotation, "string")}
        if p.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "function", "function": {
        "name": fn.__name__, "description": inspect.getdoc(fn) or "",
        "parameters": {"type": "object", "properties": props, "required": required}}}

def _gemini_unavailable(e: Exception) -> bool:
    """True for errors that mean "Gemini can't answer right now" rather than a bug in our request."""
    if isinstance(e, errors.ServerError) or isinstance(e, httpx.TimeoutException):
        return True                                   # 5xx: overloaded / deadline exceeded
    return isinstance(e, errors.ClientError) and e.code == 429   # out of quota

def _short(e: Exception) -> str:
    if isinstance(e, errors.APIError):
        return f"{e.code} {e.status}"
    return type(e).__name__

@dataclass
class Reply:
    text: str
    model: str

class Chat:
    """A conversation that uses Gemini, and switches to the Groq fallback when Gemini is unavailable."""

    def __init__(self, system: str, tools: list):
        self.system = system
        self.tools = tools
        self.tools_by_name = {t.__name__: t for t in tools}
        self.groq_tools = [_groq_tool(t) for t in tools]
        self.history = []             # (user, reply) text pairs, shared by both models
        self.on_fallback = False
        self.retry_gemini_at = 0.0
        self.last_model = MODEL
        self.gemini = self._new_gemini_chat()

    def _new_gemini_chat(self):
        history = []
        for user, reply in self.history:
            history += [types.Content(role="user", parts=[types.Part(text=user)]),
                        types.Content(role="model", parts=[types.Part(text=reply)])]
        return client.chats.create(model=MODEL, history=history, config=types.GenerateContentConfig(
            system_instruction=self.system, tools=self.tools))

    def add_turn(self, user: str, reply: str):
        """Record an exchange that happened outside the model (e.g. reading out the saved briefing),
        so follow-up questions can refer to it."""
        self.history.append((user, reply))
        self.gemini = self._new_gemini_chat()

    def _try_gemini(self) -> bool:
        """Whether to try Gemini for this turn (False while waiting out a recent failure)."""
        if not self.on_fallback:
            return True
        if time.time() < self.retry_gemini_at:
            return False
        # the Gemini chat missed the turns the fallback answered: rebuild it from history
        self.gemini = self._new_gemini_chat()
        return True

    def _gemini_worked(self):
        if self.on_fallback:
            print(f"  [switch] Gemini is back, using {MODEL} again", flush=True)
            self.on_fallback = False
        self.last_model = MODEL

    def _gemini_failed(self, e: Exception):
        print(f"  [switch] {MODEL} unavailable ({_short(e)}), using {FALLBACK_MODEL} "
              f"for the next {RETRY_GEMINI_AFTER // 60} min", flush=True)
        self.on_fallback = True
        self.retry_gemini_at = time.time() + RETRY_GEMINI_AFTER

    def send_message(self, text: str) -> Reply:
        if self._try_gemini():
            try:
                reply = self.gemini.send_message(text).text or ""
                self._gemini_worked()
                self.history.append((text, reply))
                return Reply(reply, MODEL)
            except Exception as e:
                if not _gemini_unavailable(e):
                    raise
                self._gemini_failed(e)
        reply = self._ask_groq(text)
        self.last_model = FALLBACK_MODEL
        self.history.append((text, reply))
        return Reply(reply, FALLBACK_MODEL)

    def send_message_stream(self, text: str):
        """Like send_message, but yields the reply in pieces as soon as they're generated.
        The model that answered is in self.last_model afterwards."""
        if self._try_gemini():
            full = ""
            try:
                for chunk in self.gemini.send_message_stream(text):
                    if chunk.text:
                        if not full:
                            self._gemini_worked()
                        full += chunk.text
                        yield chunk.text
                if not full:
                    self._gemini_worked()           # Gemini answered, just with no text
                self.history.append((text, full))
                return
            except Exception as e:
                # once part of the answer has been spoken we can't switch models mid-sentence
                if full or not _gemini_unavailable(e):
                    raise
                self._gemini_failed(e)
        # the fallback isn't streamed: Groq is fast enough that the whole reply arrives quickly
        reply = self._ask_groq(text)
        self.last_model = FALLBACK_MODEL
        self.history.append((text, reply))
        yield reply

    def _ask_groq(self, text: str) -> str:
        messages = [{"role": "system", "content": self.system}]
        for user, reply in self.history:
            messages += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        messages.append({"role": "user", "content": text})
        for round_ in range(MAX_TOOL_ROUNDS):
            if round_ == MAX_TOOL_ROUNDS - 1:
                # last round: no tools offered, so it has to answer with what it has. (tool_choice="none"
                # isn't enough: if the model tries a tool anyway, Groq rejects the whole request)
                messages.append({"role": "user", "content":
                                 "Stop using tools and answer now with what the results above contain."})
                return _groq_create(model=FALLBACK_MODEL, messages=messages).choices[0].message.content or ""
            m = _groq_create(model=FALLBACK_MODEL, messages=messages, tools=self.groq_tools).choices[0].message
            if not m.tool_calls:
                return m.content or ""
            messages.append({"role": "assistant", "content": m.content or "", "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in m.tool_calls]})
            for c in m.tool_calls:
                try:
                    fn = self.tools_by_name[c.function.name]
                    # the model sometimes invents arguments (get_briefing(hours_back=None)): drop them
                    params = inspect.signature(fn).parameters
                    args = {k: v for k, v in json.loads(c.function.arguments or "{}").items() if k in params}
                    result = fn(**args)
                except Exception as e:
                    result = {"error": str(e)}
                messages.append({"role": "tool", "tool_call_id": c.id,
                                 "content": json.dumps(result, default=str)})

def make_chat(voice: bool = False, briefing_tool: bool = True) -> Chat:
    """briefing_tool=False is for the chat that writes the briefing, so it can't call itself."""
    system = SYSTEM_TEMPLATE.format(date=date.today().isoformat(), name=CONFIG.get("name", "the user"),
                                    city=CONFIG.get("city", "their city"))
    if voice:
        system += VOICE_RULES
    tools = TOOLS if briefing_tool else [t for t in TOOLS if t.__name__ != "get_briefing"]
    return Chat(system, tools)
