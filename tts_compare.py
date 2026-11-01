import os, subprocess, sys, time
import numpy as np
import sounddevice as sd
import soundfile as sf

SENTENCES = [
    "Good morning Neji. It is twenty three degrees and sunny in Sousse.",
    "NVDA closed at 204 dollars and 64 cents, down 4.2 percent. Apple is down 1.2 percent.",
    "The Chancellor is facing scrutiny over minimum wage promises, while experts warn about "
    "a possible AI bubble as data center debt rises into the billions.",
]

_kokoro = None

def piper_wav(text, path):
    subprocess.run([sys.executable, "-m", "piper", "-m", "en_US-lessac-medium",
                    "--data-dir", "voices", "-f", path, "--", text], check=True)

def kokoro_wav(text, path, voice="af_heart"):
    global _kokoro
    if _kokoro is None:
        from kokoro import KPipeline
        _kokoro = KPipeline(lang_code="a")
    chunks = []
    for _, _, audio in _kokoro(text, voice=voice):
        chunks.append(audio.cpu().numpy() if hasattr(audio, "cpu") else np.asarray(audio))
    sf.write(path, np.concatenate(chunks), 24000)

def play(path):
    data, rate = sf.read(path)
    sd.play(data, rate)
    sd.wait()

os.makedirs("tts_test", exist_ok=True)

for i, sentence in enumerate(SENTENCES):
    print(f"\n--- Sentence {i}: {sentence[:60]}...")
    for name, fn in [("piper", piper_wav), ("kokoro", kokoro_wav)]:
        path = f"tts_test/{i}_{name}.wav"
        try:
            start = time.time()
            fn(sentence, path)
            print(f"[{name}] generated in {time.time() - start:.1f}s")
            input(f"Press Enter to play {name}...")
            play(path)
        except Exception as e:
            print(f"[{name}] skipped: {e}")