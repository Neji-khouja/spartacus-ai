"""Text -> vector, locally (no API, no quota). Multilingual, so it keeps working in French/Arabic later."""
import re
import threading

import numpy as np

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"   # 384 dims, ~0.5 GB on disk

_model = None
_lock = threading.Lock()


def _load():
    global _model
    with _lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(MODEL_NAME, device="cpu")   # the GPU is kept for the voice
    return _model


def warm_up():
    """Start loading the model in the background (about 750 MB), as soon as a request looks like it will
    need it. Not at startup: importing it while the main thread imports openwakeword (both pull in
    sklearn) breaks with a circular-import error, and most conversations never use it."""
    if _model is None:
        threading.Thread(target=_load, daemon=True).start()


def embed(texts) -> np.ndarray:
    """str or list[str] -> float32 array (n, 384), L2-normalised, so a dot product is the cosine similarity."""
    if isinstance(texts, str):
        texts = [texts]
    vecs = _load().encode(list(texts), normalize_embeddings=True, convert_to_numpy=True,
                          show_progress_bar=False)
    return vecs.astype(np.float32)


def item_text(item: dict) -> str:
    """What we embed for a news item: title + summary without HTML tags."""
    summary = re.sub(r"<[^>]+>", " ", item.get("summary", "") or "")
    return f'{item["title"]}. {summary}'.strip()[:500]