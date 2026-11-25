"""How good is a wake-word model on YOUR recordings?
    python scripts/wake_eval.py --model models/hey_spartacus.onnx
    python scripts/wake_eval.py --model old.onnx --model new.onnx      compare two models
    python scripts/wake_eval.py --model m.onnx --verifier m_verifier.pkl   with a custom verifier on top
    python scripts/wake_eval.py --model m.onnx --pos-dir pos_en            score a different folder of wake-word clips (under data/wake/)
Uses data/wake/pos_test (should wake it) and data/wake/neg_test (must not). Run `wake_collect.py split` first."""
import argparse
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "wake"
THRESHOLDS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
FRAME = 1280                 # 80 ms at 16 kHz, what openWakeWord expects
REFRACTORY = 25              # frames (2 s) before the same sound can count as a second false wake

POS_DIR = "pos_test"          # folder (under data/wake/) with the clips that SHOULD wake it, set by --pos-dir
VERIFIER = None              # path of a custom verifier (.pkl), set by --verifier

def load_model(path: str):
    from openwakeword.model import Model
    kw = {}
    if VERIFIER:
        kw = {"custom_verifier_models": {Path(path).stem: VERIFIER}, "custom_verifier_threshold": 0.3}
    return Model(wakeword_models=[path], inference_framework="onnx", **kw)

def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != 16000 or w.getsampwidth() != 2:
            raise ValueError(f"{path.name}: needs 16 kHz, 16-bit")
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        return data[::w.getnchannels()]

def scores(model, audio: np.ndarray) -> list:
    """Wake score for every 80 ms frame of the clip (1 second of silence first, so the model is warmed up)."""
    if hasattr(model, "reset"):
        model.reset()
    audio = np.concatenate([np.zeros(16000, dtype=np.int16), audio, np.zeros(FRAME, dtype=np.int16)])
    out = []
    for i in range(0, len(audio) - FRAME + 1, FRAME):
        pred = model.predict(audio[i:i + FRAME])
        out.append(max(pred.values()) if pred else 0.0)
    return out

def count_triggers(s: list, thr: float) -> int:
    n, quiet_until = 0, -1
    for i, v in enumerate(s):
        if v >= thr and i >= quiet_until:
            n += 1
            quiet_until = i + REFRACTORY
    return n

def evaluate(model_path: str, loader=load_model):
    model = loader(model_path)
    pos = [scores(model, read_wav(f)) for f in sorted((DATA / POS_DIR).glob("*.wav"))]
    neg_files = sorted((DATA / "neg_test").glob("*.wav"))
    neg = [scores(model, read_wav(f)) for f in neg_files]
    hours = sum(len(s) for s in neg) * FRAME / 16000 / 3600
    rows = []
    for thr in THRESHOLDS:
        hit = sum(max(s) >= thr for s in pos) if pos else 0
        fa = sum(count_triggers(s, thr) for s in neg)
        rows.append((thr, hit, len(pos), fa, fa / hours if hours else float("nan")))
    return rows, hours

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True)
    ap.add_argument("--pos-dir", default="pos_test", help="folder under data/wake/ with wake-word clips (default pos_test)")
    ap.add_argument("--verifier", help="evaluate with this custom verifier (.pkl) on top of the model")
    a = ap.parse_args()
    global VERIFIER, POS_DIR
    VERIFIER = a.verifier
    POS_DIR = a.pos_dir
    if not (DATA / POS_DIR).exists() or not (DATA / "neg_test").exists():
        sys.exit("Missing data/wake/pos_test or neg_test. Record clips, then run: python scripts/wake_collect.py split")
    for m in a.model:
        rows, hours = evaluate(m)
        print(f"\n{m}   (negative audio: {hours * 60:.1f} minutes)")
        print(f"  {'threshold':>9} {'recall':>10} {'false wakes':>12} {'per hour':>9}")
        for thr, hit, total, fa, per_hour in rows:
            recall = f"{hit}/{total}" if total else "n/a"
            print(f"  {thr:9.1f} {recall:>10} {fa:12d} {per_hour:9.1f}")

if __name__ == "__main__":
    main()