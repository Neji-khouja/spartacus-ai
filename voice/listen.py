import io, os
from collections import deque

import numpy as np
import sounddevice as sd
import soundfile as sf
from dotenv import load_dotenv
from groq import Groq
import re

from voice import meter

def _dedupe(text: str) -> str:
    """Whisper sometimes repeats what you said, one sentence or the whole thing ("A. B. A. B.").
    Drop any sentence that already appeared."""
    out, seen = [], set()
    for s in re.split(r"(?<=[.?!])\s+", text.strip()):
        key = re.sub(r"\W+", " ", s).strip().lower()
        if key and key not in seen:
            seen.add(key)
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

MIN_THRESHOLD = 0.003      # below this it's the mic's own hiss

def speech_threshold(noise: float, voice: float | None = None) -> float:
    """Level that separates your speech from the room's background noise.
    Given your voice level (measured on the wake word) it's halfway between the two on a log scale,
    so it follows a noisy room as well as a quiet or distant voice. Without it: 3x the noise."""
    if voice and voice > 2 * noise:
        return max(MIN_THRESHOLD, min((noise * voice) ** 0.5, 0.6 * voice))
    return min(0.03, max(MIN_THRESHOLD, 3 * noise))

VAD_SPEECH = 0.5           # Silero's probability that a block is a voice, above which it counts as speech
_vad = None

def _get_vad():
    global _vad
    if _vad is None:
        from openwakeword.vad import VAD      # the Silero model that ships with openwakeword
        _vad = VAD()
    return _vad

def record(max_seconds=20, silence_seconds=1.2, threshold=0.01, min_speech=0.3, show_level=True):
    """Record from the mic: wait for speech, stop after a pause or when Enter is pressed.
    A block counts as speech only if it's louder than threshold AND the voice detector says it's a
    voice, so a fan, typing or a door can't start the recording or keep it from ending.
    threshold: pass speech_threshold(noise, voice). Recordings with under min_speech seconds of
    speech count as nothing said. show_level draws a live mic meter. Returns audio or None."""
    block = int(RATE * BLOCK_S)
    vad = _get_vad()
    vad.reset_states()
    _enter_pressed()                   # throw away key presses made before recording started
    preroll = deque(maxlen=3)          # keeps ~0.3s before speech starts
    frames, silent, started, run, spoken = [], 0.0, False, 0, 0.0
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=block) as stream:
        for _ in range(int(max_seconds / BLOCK_S)):
            data, _ = stream.read(block)
            if _enter_pressed():
                break
            level = float(np.abs(data).mean())
            p = float(vad.predict(data[:, 0] * 32767, frame_size=400))   # VAD expects int16 scale
            is_speech = level > threshold and p >= VAD_SPEECH
            if show_level:
                meter.show(level, threshold, "mic",
                           f"  voice {p:.0%}  " + ("speaking" if started else "waiting for speech"))
            run = run + 1 if is_speech else 0
            if is_speech:
                spoken += BLOCK_S
                silent = 0.0
            elif started:
                silent += BLOCK_S
            if not started and run >= 2:   # two speech blocks in a row: a click or cough is one
                started = True
                frames.extend(preroll)
            if started:
                frames.append(data)
                if silent >= silence_seconds:
                    break
            else:
                preroll.append(data)
    meter.done()
    if not frames or spoken < min_speech:
        return None
    return np.concatenate(frames).flatten()

# words Whisper gets wrong without a hint ("Sousse" came out as "Suisse", "harissa" as "hergma")
VOCABULARY = "Spartacus, Sousse, Tunis, Tunisia, leblebi, lablabi, harissa, couscous, briefing."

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
        prompt=VOCABULARY,
    )
    text = result if isinstance(result, str) else result.text
    return _dedupe(text)        