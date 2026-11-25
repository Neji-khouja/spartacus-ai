"""Record real audio to train and test the wake word.
    python scripts/wake_collect.py archive       FIRST, once: move old clips (only if you change the wake phrase) to data/wake_old_<time>
    python scripts/wake_collect.py pos 40        say "hey spartacus" 40 times (vary distance, volume, speed, tone)
    python scripts/wake_collect.py pos 15 pos_en  same, but saved in data/wake/pos_en (for comparing two ways of saying it)
    python scripts/wake_collect.py confusable    say lookalike phrases that must NOT wake it
    python scripts/wake_collect.py speech 5      talk about anything for 5 minutes
    python scripts/wake_collect.py ambient 10    10 minutes of your room's normal sound (TV, music, calls...)
    python scripts/wake_collect.py split         move every 3rd clip into a test set (do this before training!)
Clips are 16 kHz mono WAV files in data/wake/. Needs: pip install sounddevice"""
import random
import shutil
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "wake"
RATE = 16000
WAKE = "hey spartacus"
# Things that sound close but must NOT wake it.
CONFUSABLE = ["hey Sparta", "hey Spartan", "hey spark", "spartacus", "hey Patrick", "hey Starbucks", "hey Sparkle",
              "hey Spatula", "a Spartacus movie", "hey Mr Spartacus", "hey Casper", "hey Jonas",
              "hey Siri", "okay Google", "hey Alexa"]
STYLES = ["normal voice", "quietly", "fast", "slowly", "from far away", "tired voice", "with the TV or music on",
          "excited", "while walking", "from the next room"]

def record(seconds: float):
    import numpy as np
    import sounddevice as sd
    audio = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="int16")
    sd.wait()
    return np.asarray(audio).reshape(-1)

def save(folder: Path, audio, stem: str):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stem}_{int(time.time() * 1000) % 10**9}.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(audio.tobytes())

def prompted(folder: Path, prompts: list, seconds: float, stem: str):
    for i, text in enumerate(prompts, 1):
        input(f"[{i}/{len(prompts)}] {text}   (press Enter, then speak)")
        print("  recording...", flush=True)
        save(folder, record(seconds), stem)

def timed(folder: Path, minutes: float, stem: str, chunk=30):
    n = int(minutes * 60 / chunk)
    print(f"Recording {minutes} minutes in {n} pieces. Carry on normally (talk, play something...). Ctrl+C to stop.")
    for i in range(n):
        print(f"  piece {i + 1}/{n}", flush=True)
        save(folder, record(chunk), stem)

def split():
    for kind in ("pos", "neg"):
        files = sorted((OUT / kind).glob("*.wav"))
        test = OUT / f"{kind}_test"
        test.mkdir(exist_ok=True)
        moved = 0
        for i, f in enumerate(files):
            if i % 3 == 2:
                shutil.move(str(f), str(test / f.name))
                moved += 1
        print(f"{kind}: {moved} clips moved to {test.name}, {len(files) - moved} stay for training")

def archive():
    """Move the old clips aside (not deleted), so a new wake phrase starts from a clean data/wake."""
    if not OUT.exists():
        print("nothing to archive")
        return
    dst = OUT.parent / f"wake_old_{time.strftime('%Y%m%d_%H%M%S')}"
    shutil.move(str(OUT), str(dst))
    print(f"old clips moved to {dst}\nNow record: pos 40, confusable, speech 5, ambient 10, then split")

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    n = float(sys.argv[2]) if len(sys.argv) > 2 else None
    if cmd == "pos":
        count = int(n or 40)
        prompts = [f'Say "{WAKE}" {random.choice(STYLES)}' for _ in range(count)]
        folder = sys.argv[3] if len(sys.argv) > 3 else "pos"
        prompted(OUT / folder, prompts, 2.5, "pos")
    elif cmd == "confusable":
        prompted(OUT / "neg", [f'Say: "{p}"' for p in CONFUSABLE * 2], 2.5, "confusable")
    elif cmd == "speech":
        timed(OUT / "neg", n or 5, "speech")
    elif cmd == "ambient":
        timed(OUT / "neg", n or 10, "ambient")
    elif cmd == "split":
        split()
    elif cmd == "archive":
        archive()
    else:
        print(__doc__)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nstopped")