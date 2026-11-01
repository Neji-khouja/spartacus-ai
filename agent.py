import os
from dotenv import load_dotenv
from google import genai
from google.genai import types
from tools.news import get_news
from tools.weather import get_weather
from tools.stocks import get_stock_quote

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
MODEL = "gemini-2.5-flash"

SYSTEM = ("You are Spartacus, a concise personal assistant. Use the tools for news, "
          "weather and stocks instead of guessing. Keep answers short and cite sources.")

chat = client.chats.create(model=MODEL, config=types.GenerateContentConfig(
    system_instruction=SYSTEM, tools=[get_news, get_weather, get_stock_quote]))

while True:
    q = input("you> ")
    if q.strip().lower() in {"exit", "quit"}:
        break
    print("spartacus>", chat.send_message(q).text)