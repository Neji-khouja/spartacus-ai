import io, os
from collections import deque

import numpy as np
import sounddevice as sd
import soundfile as sf
from dotenv import load_dotenv
from groq import Groq
import re

def _dedupe(text: str) -> str:
    sentences = re.split(r"(?<=[.?!])\s+", text.strip())
    out = []
    for s in sentences:
        if not out or s.strip().lower() != out[-1].strip().lower():
            out.append(s)
    return " ".join(out)


load_dotenv()
RATE = 16000
BLOCK_S = 0.1

try:
    import msvcrt                       # Windows: check the keyboard without blocking

    def _enter_pressed() -> bool:
        while msvcrt.kbhit():
            if msvcrt.getwch() in "\r\n":
                return True
        return False
except ImportError:                     # macOS / Linux
    import select, sys

    def _enter_pressed() -> bool:
        if select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.readline()
            return True
        return False

def record(max_seconds=20, silence_seconds=1.2, threshold=0.01, show_level=False):
    """Record from the mic: wait for speech, stop after a pause or when Enter is pressed.
    Returns audio, or None if nothing was said."""
    block = int(RATE * BLOCK_S)
    _enter_pressed()                   # throw away key presses made before recording started
    preroll = deque(maxlen=3)          # keeps ~0.3s before speech starts
    frames, silent, started = [], 0.0, False
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=block) as stream:
        for _ in range(int(max_seconds / BLOCK_S)):
            data, _ = stream.read(block)
            if _enter_pressed():
                break
            level = float(np.abs(data).mean())
            if show_level:
                print(f"level={level:.4f}")
            if level > threshold:
                if not started:
                    frames.extend(preroll)
                started, silent = True, 0.0
            elif started:
                silent += BLOCK_S
            if started:
                frames.append(data)
                if silent >= silence_seconds:
                    break
            else:
                preroll.append(data)
    return np.concatenate(frames).flatten() if frames else None

def transcribe(audio, language="en") -> str:
    buf = io.BytesIO()
    sf.write(buf, audio, RATE, format="WAV")
    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    result = client.audio.transcriptions.create(
        file=("speech.wav", buf.getvalue()),
        model="whisper-large-v3-turbo",
        language=language,
        response_format="text",
        temperature=0,                     
    )
    text = result if isinstance(result, str) else result.text
    return _dedupe(text)        