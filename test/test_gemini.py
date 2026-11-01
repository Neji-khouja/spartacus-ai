import os
import sys
from dotenv import load_dotenv
from google import genai
from google.genai import types

# allow `python test/test_gemini.py` to import from the project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.news import get_news
from core.config import MODEL

load_dotenv()
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    # fail fast instead of silently retrying for minutes on quota/overload errors
    http_options=types.HttpOptions(timeout=60_000, retry_options=types.HttpRetryOptions(attempts=2)),
)

# plain answer
r = client.models.generate_content(model=MODEL, contents="Say hello in one sentence.")
print(r.text)

# with our own news tool (Google Search grounding has no free quota on Gemini 3+)
r = client.models.generate_content(
    model=MODEL,
    contents="What were the top tech news stories yesterday? Give 3 bullets.",
    config=types.GenerateContentConfig(tools=[get_news]),
)
print(r.text)
