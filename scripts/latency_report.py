"""Where does the time go? Reads the [timing] lines from logs/spartacus.log (and its older copies)
and prints the median and 90th percentile of each stage, per model.   python scripts/latency_report.py"""
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

LOGS = Path(__file__).resolve().parent.parent / "logs"
LINE = re.compile(r"\[timing\]\s+(?P<model>\S+)\s*\|\s*transcribe\s+(?P<transcribe>[\d.]+)s\s*\|\s*model\s+(?P<model_s>[\d.]+)s\s*\|"
                  r"\s*voice\s+(?P<voice>[\d.]+)s\s*\|\s*end of speech to first word\s+(?P<first>[\d.]+)s\s*\|\s*total\s+(?P<total>[\d.]+)s")
STAGES = [("transcribe", "transcribe"), ("model_s", "model"), ("voice", "voice"), ("first", "to first word"), ("total", "total")]

def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]

def main(paths):
    rows = defaultdict(list)
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            m = LINE.search(line)
            if m:
                rows[m["model"]].append({k: float(m[k]) for k, _ in STAGES})
    if not rows:
        print("No [timing] lines found yet. Use the assistant for a while first.")
        return
    allrows = [r for v in rows.values() for r in v]
    for name, rs in [("ALL MODELS", allrows)] + sorted(rows.items(), key=lambda kv: -len(kv[1])):
        print(f"\n{name}  ({len(rs)} turns)")
        print(f"  {'stage':14} {'median':>8} {'90th pct':>9}")
        for key, label in STAGES:
            xs = [r[key] for r in rs]
            print(f"  {label:14} {statistics.median(xs):7.1f}s {pct(xs, 0.9):8.1f}s")
    slow = sorted(allrows, key=lambda r: -r["total"])[:3]
    print("\nSlowest turns (total seconds):", ", ".join(f"{r['total']:.0f}" for r in slow))

if __name__ == "__main__":
    files = sys.argv[1:] or sorted(str(p) for p in LOGS.glob("spartacus.log*"))
    main(files)