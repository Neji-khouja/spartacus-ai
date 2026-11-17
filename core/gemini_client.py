import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

from core.config import MODEL

load_dotenv()

if not os.environ.get("GEMINI_API_KEY"):
    raise RuntimeError("GEMINI_API_KEY is missing from your .env file.")

# Shared client: do not create a second Gemini client in other modules.
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(
        timeout=10_000,
        retry_options=types.HttpRetryOptions(attempts=1),
    ),
)

__all__ = ["client", "MODEL", "types"]
