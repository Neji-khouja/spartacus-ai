"""Ranks news items by how close they are to what the user liked, and away from what they disliked."""
import random
import time

import numpy as np

from core import memory
from core.config import CONFIG

_P = CONFIG.get("preferences") or {}
HALF_LIFE_DAYS = float(_P.get("half_life_days", 30))   # a vote loses half its weight after this long
EXPLORE_RATIO = float(_P.get("explore_ratio", 0.2))    # share of slots given to stories outside your profile
K_NEAREST = 5          # each story is scored by its K most similar votes
DISLIKE_WEIGHT = 1.5   # a dislike counts more than a like
DUP_SIM = 0.9          # above this cosine similarity two stories are the same story
MMR_LAMBDA = 0.7       # 1 = pure relevance, 0 = pure diversity
Z_CAP = 3.0
SIM_FLOOR = 0.3        # a vote only counts for the part of its similarity above this. Any two news
                       # headlines are 0.1-0.4 alike, so without it a dislike like "iran conflict"
                       # (0.35 to "Democrats' congressional win") pulls down all hard news, and a
                       # story unlike every vote (Rent-a-grandchild) ends up on top


def raw_scores(embs: np.ndarray, votes=None, now: float | None = None):
    """-> (scores (n,), why (n,)). why = the liked item/topic the story is closest to ('' if none close).
    votes: (vectors, labels, timestamps, texts) as returned by memory.get_votes(); None = read from the DB."""
    n = len(embs)
    votes = votes if votes is not None else memory.get_votes()
    if votes is None or n == 0:
        return np.zeros(n), [""] * n
    V, labels, ts, texts = votes
    now = time.time() if now is None else now
    w = labels * 0.5 ** (np.maximum(now - ts, 0) / 86400 / HALF_LIFE_DAYS)
    w = np.where(w < 0, w * DISLIKE_WEIGHT, w)
    sims = embs @ V.T                                    # (n, n_votes)
    k = min(K_NEAREST, V.shape[0])
    idx = np.argpartition(-sims, k - 1, axis=1)[:, :k]   # the k most similar votes of each story
    near = np.maximum(np.take_along_axis(sims, idx, axis=1) - SIM_FLOOR, 0)
    scores = (w[idx] * near).sum(axis=1) / k
    why = [""] * n
    pos = np.where(labels > 0)[0]
    if len(pos):
        best = pos[np.argmax(sims[:, pos], axis=1)]
        for i in range(n):
            if sims[i, best[i]] > SIM_FLOOR:
                why[i] = texts[best[i]]
    return scores, why


def _zscore(x: np.ndarray) -> np.ndarray:
    """Headlines are all news, so raw similarities are bunched together: compare within the batch."""
    sd = x.std()
    if sd < 1e-9:
        return np.zeros_like(x)
    return np.clip((x - x.mean()) / sd, -Z_CAP, Z_CAP)


def rank_items(items: list[dict], embs: np.ndarray, n: int = 8, votes=None, rng=random) -> list[dict]:
    """Pick n stories: personalised, de-duplicated, diverse, with a few exploration slots.
    items must already be in recency order. Returns copies with added keys score, explore, why."""
    if not items:
        return []
    keep = []                                            # 1. drop repeats of the same story
    for i in range(len(items)):
        if all(float(embs[i] @ embs[j]) < DUP_SIM for j in keep):
            keep.append(i)
    E = embs[keep]
    raw, why = raw_scores(E, votes)
    z = _zscore(raw)
    rel = z / Z_CAP - 0.01 * np.arange(len(keep)) / max(len(keep), 1)   # tiny bonus for earlier = fresher
    n = min(n, len(keep))
    n_explore = int(round(n * EXPLORE_RATIO)) if np.any(raw != 0) else 0
    n_main = n - n_explore

    chosen, cand = [], list(range(len(keep)))            # 2. MMR: relevance minus similarity to picks
    while cand and len(chosen) < n_main:
        def mmr(c):
            red = max((float(E[c] @ E[j]) for j in chosen), default=0.0)
            return MMR_LAMBDA * rel[c] - (1 - MMR_LAMBDA) * red
        best = max(cand, key=mmr)
        chosen.append(best)
        cand.remove(best)

    pool = [c for c in cand if z[c] > -1.0]              # 3. exploration: not strongly disliked
    explore = rng.sample(pool, min(n_explore, len(pool)))
    rest = [c for c in cand if c not in explore]
    while len(chosen) + len(explore) < n and rest:       # not enough explorable stories: fill by relevance
        best = max(rest, key=lambda c: rel[c])
        chosen.append(best)
        rest.remove(best)

    def make(c, is_explore):
        return {**items[keep[c]], "score": float(z[c]), "explore": is_explore, "why": why[c]}
    out = [make(c, False) for c in chosen]
    for c in explore:                                    # spread exploration slots after the first two
        out.insert(rng.randint(min(2, len(out)), len(out)), make(c, True))
    return out