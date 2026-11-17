"""Label real headlines y/n in the terminal. These labels are only used by eval/pref_eval.py.
Run from the project root:  python scripts/label_headlines.py 40"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import memory
from tools.news import FEEDS, fetch_candidates


def main(n_target: int = 40):
    done = memory.labeled_ids()
    pool = []
    for topic in FEEDS:
        pool += fetch_candidates(topic, hours_back=48, limit=40)
    pool = [i for i in pool if memory.item_id(i["link"], i["title"]) not in done]
    random.shuffle(pool)
    pool = pool[:n_target]
    if not pool:
        print("nothing new to label right now")
        return
    print("loading the embedding model...", flush=True)
    embs = memory.get_embeddings(pool)
    count = 0
    for item, emb in zip(pool, embs):
        print(f"\n[{item['topic']}] {item['title']}")
        while True:
            ans = input("  y = I'd want this in my briefing | n = I wouldn't | s = skip | q = quit > ").strip().lower()
            if ans in ("y", "n", "s", "q"):
                break
        if ans == "q":
            break
        if ans in ("y", "n"):
            memory.add_label(item, emb, ans == "y")
            count += 1
    print(f"\nsaved {count} labels, {len(memory.get_labels())} in total")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 40)