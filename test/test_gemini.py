import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODEL = "gemini-3.1-flash-lite"

# plain answer
r = client.models.generate_content(model=MODEL, contents="Say hello in one sentence.")
print(r.text)

# with Google Search grounding
r = client.models.generate_content(
    model=MODEL,
    contents="What were the top tech news stories yesterday? Give 3 bullets.",
    config=types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())]
    ),
)
print(r.text)