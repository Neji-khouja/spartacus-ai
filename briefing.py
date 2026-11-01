import yaml, pathlib
from datetime import date, datetime
from core.agent import make_chat
import sys
from voice.speak import speak


cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
today = date.today().isoformat()
now = datetime.now()
part_of_day = "morning" if now.hour < 12 else "afternoon" if now.hour < 18 else "evening"

prompt = (f"Prepare my briefing for {today}. It is {now:%H:%M} local time, so greet me with "
          f"'Good {part_of_day}'. Use the tools. "
          f"1) Weather in {cfg['city']}. "
          f"2) The top 3 stories from yesterday for each of: {', '.join(cfg['topics'])}, "
          f"respecting my saved preferences. "
          f"3) Latest quotes for: {', '.join(cfg['watchlist'])}, with prices exactly as the tool formats them. "
          "Write short plain sections under 250 words, with no tables, so it can be read aloud. "
          "After the briefing, add a 'Sources' section listing the source name and link for each "
          "story you mentioned, plus the weather and stock data providers. Use only links returned by the tools.")


text = make_chat().send_message(prompt).text
out = pathlib.Path("briefings"); out.mkdir(exist_ok=True)
(out / f"{today}.md").write_text(text, encoding="utf-8")
print(text)
if "--speak" in sys.argv:
    speak(text)
