import os
import functools
import warnings
from datetime import date

from dotenv import load_dotenv
from google import genai
from google.genai import types

from core.config import MODEL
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
    # fail fast instead of silently retrying for minutes on quota/overload errors
    http_options=types.HttpOptions(timeout=60_000, retry_options=types.HttpRetryOptions(attempts=2)),
)

def make_chat():
    return client.chats.create(model=MODEL, config=types.GenerateContentConfig(
        system_instruction=SYSTEM_TEMPLATE.format(date=date.today().isoformat()),
        tools=TOOLS))