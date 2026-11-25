"""Train a small 'custom verifier' on your own recordings. It sits on top of your existing wake-word model and
rejects activations that don't sound like you saying the phrase. The base model is not changed.
    python scripts/wake_verifier.py                       uses models/hey_spartacus.onnx and data/wake/pos + neg
    python scripts/wake_verifier.py --model models/hey_spartacus.onnx --out models/hey_spartacus_verifier.pkl
Then measure it:  python scripts/wake_eval.py --model models/hey_spartacus.onnx --verifier models/hey_spartacus_verifier.pkl"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(ROOT / "models" / "hey_spartacus.onnx"))
    ap.add_argument("--out", default=str(ROOT / "models" / "hey_spartacus_verifier.pkl"))
    ap.add_argument("--pos", default=str(ROOT / "data" / "wake" / "pos"))
    ap.add_argument("--neg", default=str(ROOT / "data" / "wake" / "neg"))
    a = ap.parse_args()
    for p in (a.model, a.pos, a.neg):
        if not Path(p).exists():
            sys.exit(f"Not found: {p}")
    import openwakeword
    # the library wants lists of wav files, not folders (despite its docstring)
    pos, neg = (sorted(str(f) for f in Path(d).glob("*.wav")) for d in (a.pos, a.neg))
    if not pos or not neg:
        sys.exit(f"Need .wav files in both folders (found {len(pos)} positive, {len(neg)} negative)")
    print(f"{len(pos)} positive and {len(neg)} negative clips")
    openwakeword.train_custom_verifier(
        positive_reference_clips=pos,
        negative_reference_clips=neg,
        output_path=a.out,
        model_name=str(Path(a.model).resolve()), # backslashes: the library takes the model's name from the path
        inference_framework="onnx",
    )
    print("Saved", a.out)

if __name__ == "__main__":
    main()