"""Does the embedding ranking predict what you like better than keywords or chance?
Walk-forward: train on the labels up to a point in time, test on the next chunk, repeat.
Run from the project root:  python eval/pref_eval.py"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from core import memory, ranker

MIN_TRAIN = 40     # labels needed before the first test chunk
CHUNK = 15         # size of each test chunk
TOP = 5            # the briefing shows about this many per topic


def tokens(title: str) -> set:
    return set(re.findall(r"[a-zà-ÿ]{4,}", title.lower()))


def auc(s, y):
    pos, neg = s[y == 1], s[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    return float((pos[:, None] > neg[None, :]).mean() + 0.5 * (pos[:, None] == neg[None, :]).mean())


def keyword_scores(train, test):
    w = {}
    for r in train:
        for t in tokens(r["title"]):
            w[t] = w.get(t, 0.0) + (1.0 if r["label"] else -1.0)
    return np.array([sum(w.get(t, 0.0) for t in tokens(r["title"])) for r in test])


def embedding_scores(train, test):
    votes = (np.stack([r["emb"] for r in train]),
             np.array([1.0 if r["label"] else -1.0 for r in train], dtype=np.float32),
             np.array([r["ts"] for r in train]), [r["title"] for r in train])
    return ranker.raw_scores(np.stack([r["emb"] for r in test]), votes, now=max(r["ts"] for r in train))[0]


def main():
    rows = memory.get_labels()
    n = len(rows)
    if n < MIN_TRAIN + 8:
        print(f"only {n} labels, need at least {MIN_TRAIN + 8}. Run scripts/label_headlines.py first.")
        return
    rng = np.random.default_rng(0)
    res = {m: {"auc": [], "p": [], "d": []} for m in ("random", "keywords", "embeddings")}
    folds = 0
    for start in range(MIN_TRAIN, n - 7, CHUNK):
        train, test = rows[:start], rows[start:start + CHUNK]
        y = np.array([r["label"] for r in test])
        if y.min() == y.max():
            continue
        folds += 1
        scores = {"random": rng.random(len(test)),
                  "keywords": keyword_scores(train, test),
                  "embeddings": embedding_scores(train, test)}
        for m, s in scores.items():
            s = s + 1e-9 * rng.random(len(s))                       # break ties randomly, not by date
            top = np.argsort(-s)[:TOP]
            res[m]["auc"].append(auc(s, y))
            res[m]["p"].append(y[top].mean())
            res[m]["d"].append(1 - y[top].mean())
    print(f"{n} labels, {int(np.mean([r['label'] for r in rows]) * 100)}% liked, {folds} walk-forward folds "
          f"(train on everything before, test on the next {CHUNK})\n")
    print(f"{'method':<12} {'AUC':>6} {'liked in top ' + str(TOP):>14} {'disliked in top ' + str(TOP):>18}")
    for m, r in res.items():
        print(f"{m:<12} {np.mean(r['auc']):>6.2f} {np.mean(r['p']):>13.0%} {np.mean(r['d']):>17.0%}")
    print("\nAUC 0.50 = no better than chance, 1.00 = perfect. With few labels the numbers are noisy: label more and rerun.")


if __name__ == "__main__":
    main()