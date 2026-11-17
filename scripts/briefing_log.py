"""Print what get_news put on top, day by day, to compare day 1 with day 7.
Run from the project root:  python scripts/briefing_log.py tech"""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import memory


def main(topic: str = "tech", top: int = 5):
    c = memory._conn()                   # creates the tables if get_news hasn't logged anything yet
    last_call = {}                       # (day) -> latest timestamp of a get_news call that day
    for (ts,) in c.execute("SELECT DISTINCT ts FROM shown WHERE topic = ? ORDER BY ts", (topic,)):
        last_call[datetime.fromtimestamp(ts).date()] = ts
    if not last_call:
        print(f"No get_news calls logged for '{topic}' yet: generate a briefing (python briefing.py) first.")
    for day, ts in sorted(last_call.items()):
        print(f"\n== {day} ({topic})")
        rows = c.execute("SELECT i.title, s.explore, s.why FROM shown s JOIN items i ON i.id = s.item_id "
                         "WHERE s.ts = ? AND s.topic = ? ORDER BY s.rank LIMIT ?", (ts, topic, top)).fetchall()
        for title, explore, why in rows:
            tag = "  [exploration]" if explore else (f"  (close to: {why})" if why else "")
            print(f"  - {title}{tag}")
    c.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tech")
