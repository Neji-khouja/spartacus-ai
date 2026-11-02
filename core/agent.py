import os
import json
import time
import inspect
import functools
import warnings
from dataclasses import dataclass
from datetime import date

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from groq import Groq

from core.config import MODEL, FALLBACK_MODEL
from tools.news import get_news
from tools.weather import get_weather
from tools.stocks import get_stock_quote
from tools.search import web_search
from tools.preferences import like_topic, dislike_topic, show_preferences

warnings.filterwarnings("ignore")
load_dotenv()

SYSTEM_TEMPLATE = (
    "You are Spartacus, a concise personal assistant. Today's date is {date}. "
    "For anything about recent or current events, sports results, prices, or facts that "
    "may have changed, ALWAYS call web_search; never answer from memory. "
    "Use get_news, get_weather and get_stock_quote for those topics. "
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
                                like_topic, dislike_topic, show_preferences]]

# Module-level so it stays alive: a Client closes its HTTP connection when it's garbage
# collected, and a chat doesn't hold a reference to the Client that created it.
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    # one attempt and a short timeout: if Gemini is struggling we switch to the fallback
    # instead of making the user wait through retries
    http_options=types.HttpOptions(timeout=20_000, retry_options=types.HttpRetryOptions(attempts=1)),
)
groq_client = Groq(api_key=os.environ["GROQ_API_KEY"])

RETRY_GEMINI_AFTER = 5 * 60   # seconds to stay on the fallback before trying Gemini again
MAX_TOOL_ROUNDS = 6

TOOLS_BY_NAME = {t.__name__: t for t in TOOLS}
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

GROQ_TOOLS = [_groq_tool(t) for t in TOOLS]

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

    def __init__(self, system: str):
        self.system = system
        self.history = []             # (user, reply) text pairs, shared by both models
        self.on_fallback = False
        self.retry_gemini_at = 0.0
        self.gemini = self._new_gemini_chat()

    def _new_gemini_chat(self):
        history = []
        for user, reply in self.history:
            history += [types.Content(role="user", parts=[types.Part(text=user)]),
                        types.Content(role="model", parts=[types.Part(text=reply)])]
        return client.chats.create(model=MODEL, history=history, config=types.GenerateContentConfig(
            system_instruction=self.system, tools=TOOLS))

    def send_message(self, text: str) -> Reply:
        if not self.on_fallback or time.time() >= self.retry_gemini_at:
            try:
                if self.on_fallback:
                    # the Gemini chat missed the turns the fallback answered: rebuild it from history
                    self.gemini = self._new_gemini_chat()
                reply = Reply(self.gemini.send_message(text).text or "", MODEL)
                if self.on_fallback:
                    print(f"  [switch] Gemini is back, using {MODEL} again", flush=True)
                    self.on_fallback = False
                self.history.append((text, reply.text))
                return reply
            except Exception as e:
                if not _gemini_unavailable(e):
                    raise
                print(f"  [switch] {MODEL} unavailable ({_short(e)}), using {FALLBACK_MODEL} "
                      f"for the next {RETRY_GEMINI_AFTER // 60} min", flush=True)
                self.on_fallback = True
                self.retry_gemini_at = time.time() + RETRY_GEMINI_AFTER
        reply = Reply(self._ask_groq(text), FALLBACK_MODEL)
        self.history.append((text, reply.text))
        return reply

    def _ask_groq(self, text: str) -> str:
        messages = [{"role": "system", "content": self.system}]
        for user, reply in self.history:
            messages += [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        messages.append({"role": "user", "content": text})
        for _ in range(MAX_TOOL_ROUNDS):
            m = groq_client.chat.completions.create(
                model=FALLBACK_MODEL, messages=messages, tools=GROQ_TOOLS).choices[0].message
            if not m.tool_calls:
                return m.content or ""
            messages.append({"role": "assistant", "content": m.content or "", "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in m.tool_calls]})
            for c in m.tool_calls:
                try:
                    result = TOOLS_BY_NAME[c.function.name](**json.loads(c.function.arguments or "{}"))
                except Exception as e:
                    result = {"error": str(e)}
                messages.append({"role": "tool", "tool_call_id": c.id,
                                 "content": json.dumps(result, default=str)})
        return "Sorry, I couldn't finish that request."

def make_chat(voice: bool = False) -> Chat:
    system = SYSTEM_TEMPLATE.format(date=date.today().isoformat())
    if voice:
        system += VOICE_RULES
    return Chat(system)
