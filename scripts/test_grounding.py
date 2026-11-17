import os
from dotenv import load_dotenv
load_dotenv()
from google import genai
from google.genai import types

client = genai.Client(api_key=os.environ["WEB_SEARCH_API"],
                      http_options=types.HttpOptions(timeout=30_000,
                                                     retry_options=types.HttpRetryOptions(attempts=1)))
MODELS = ["gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest",
          "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.5-flash"]
for m in MODELS:
    try:
        r = client.models.generate_content(
            model=m,
            contents="Who won the most recent UEFA Champions League final? Answer in one sentence.",
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]))
        meta = r.candidates[0].grounding_metadata if r.candidates else None
        n = len(meta.grounding_chunks or []) if meta else 0
        print(f"OK   {m}: {n} sources | {(r.text or '')[:100]!r}")
    except Exception as e:
        print(f"FAIL {m}: {type(e).__name__} {getattr(e, 'code', '')} {str(e)[:150]}")