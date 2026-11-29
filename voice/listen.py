import io, os
from collections import deque

import numpy as np
import sounddevice as sd
import soundfile as sf
from dotenv import load_dotenv
from groq import Groq
import re
import threading

from core.net import groq_http
from voice import devices, meter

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

# what the last recording held, so the caller can tell noise from words it didn't catch
last = {"speech_seconds": 0.0, "noise": False}

MIN_THRESHOLD = 0.003      # below this it's the mic's own hiss

def speech_threshold(noise: float, voice: float | None = None) -> float:
    """Level that separates your speech from the room's background noise.
    Given your voice level (measured on the wake word) it's halfway between the two on a log scale,
    so it follows a noisy room as well as a quiet or distant voice. Without it: 3x the noise."""
    if voice and voice > noise:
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

def talking(audio, threshold: float) -> bool:
    """True if this audio (float32, 16 kHz) holds speech: two 0.1s blocks in a row that are loud enough
    and that the voice detector takes for a voice. Used on the moment right after the wake word."""
    block = int(RATE * BLOCK_S)
    vad, run = _get_vad(), 0
    vad.reset_states()
    for i in range(0, len(audio) - block + 1, block):
        data = audio[i:i + block]
        p = float(vad.predict(data * 32767, frame_size=400))
        run = run + 1 if float(np.abs(data).mean()) > threshold and p >= VAD_SPEECH else 0
        if run >= 2:
            return True
    return False

def record(*args, **kwargs):
    """See _record. If the microphone went away, look for it again once."""
    try:
        return _record(*args, **kwargs)
    except sd.PortAudioError as e:
        meter.log(f"  [mic] lost, trying again ({str(e)[:90]})")
        devices.reset()
    try:
        return _record(*args, **kwargs)
    except sd.PortAudioError:
        return None

def _record(max_seconds=20, silence_seconds=1.2, threshold=0.01, min_speech=0.3, start_timeout=None,
           show_level=True, lead_in=None):
    """Record from the mic: wait for speech, stop after a pause or when Enter is pressed.
    A block counts as speech only if it's louder than threshold AND the voice detector says it's a
    voice, so a fan, typing or a door can't start the recording or keep it from ending.
    threshold: pass speech_threshold(noise, voice). Recordings with under min_speech seconds of
    speech count as nothing said. start_timeout: give up if you haven't started talking within this
    many seconds. show_level draws a live mic meter. lead_in: audio heard just before (what you said
    right after the wake word), kept at the start of the recording. Returns audio or None."""
    block = int(RATE * BLOCK_S)
    vad = _get_vad()
    threading.Thread(target=_warm_connection, daemon=True).start()   # opens the connection while you speak
    vad.reset_states()
    _enter_pressed()                   # throw away key presses made before recording started
    preroll = deque(maxlen=3)          # keeps ~0.3s before speech starts
    frames, silent, started, run, spoken = [], 0.0, False, 0, 0.0
    if lead_in is not None:            # you're already talking: the recording starts with it
        frames = [lead_in[i:i + block].reshape(-1, 1) for i in range(0, len(lead_in) - block + 1, block)]
        started, spoken = bool(frames), BLOCK_S * len(frames)
    why = f"no speech in {max_seconds}s"
    with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=block) as stream:
        for i in range(int(max_seconds / BLOCK_S)):
            data, _ = stream.read(block)
            if _enter_pressed():
                why = "Enter pressed before you spoke"
                break
            if not started and start_timeout and i * BLOCK_S >= start_timeout:
                why = f"nobody spoke within {start_timeout}s"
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
    if frames and spoken < min_speech:
        why = f"only {spoken:.1f}s of speech (a cough or a tap?)"
    if not frames or spoken < min_speech:
        meter.log(f"  (nothing recorded: {why})")
        return None
    last["speech_seconds"] = spoken
    return np.concatenate(frames).flatten()

# words Whisper gets wrong without a hint ("Sousse" came out as "Suisse", "harissa" as "hergma")
VOCABULARY = "Spartacus, Sousse, Tunis, Tunisia, leblebi, lablabi, harissa, couscous, briefing."

MIN_LOGPROB = -1.0      # Whisper's own threshold for "not sure": below it the words are guesses

_groq = None
def _groq_client():
    """One Groq client for the whole run, with the connection kept open between turns."""
    global _groq
    if _groq is None:
        _groq = Groq(api_key=os.environ["GROQ_API_KEY"], timeout=8, max_retries=1, http_client=groq_http)
    return _groq

def _warm_connection():
    try:
        _groq_client().models.list()
    except Exception:
        pass

def transcribe(audio, language="en") -> str:
    last["noise"] = False
    buf = io.BytesIO()
    # Opus: about 10 times smaller than WAV with the same transcript. On a slow upload that's seconds
    sf.write(buf, audio, RATE, format="OGG", subtype="OPUS")
    client = _groq_client()
    result = client.audio.transcriptions.create(
        file=("speech.ogg", buf.getvalue()),
        model="whisper-large-v3-turbo",
        language=language,
        response_format="verbose_json",
        temperature=0,
        prompt=VOCABULARY,
    )
    segments = getattr(result, "segments", None) or []
    if segments:
        get = lambda seg, k, d: seg.get(k, d) if isinstance(seg, dict) else getattr(seg, k, d)
        kept = [get(seg, "text", "") for seg in segments if get(seg, "avg_logprob", 0) >= MIN_LOGPROB]
        if len(kept) < len(segments):
            print(f"  (dropped {len(segments) - len(kept)} unsure part(s) of the transcript)", flush=True)
        text = " ".join(t.strip() for t in kept)
    else:
        text = result if isinstance(result, str) else result.text
    return _drop_hallucinations(_dedupe(text))

# Whisper makes these up from noise or silence: they're subtitle credits from its training data.
# (Groq's no_speech_prob is always 0, so it can't be used to catch them.)
HALLUCINATIONS = re.compile(r"sous-titr|radio-canada|amara\.org|thanks? (you )?for watching|subtitles? by|"
                            r"please subscribe|like and subscribe|untertitel|transcribed by|"
                            r"see you in the next video", re.I)

def _drop_hallucinations(text: str) -> str:
    kept = [s for s in re.split(r"(?<=[.?!])\s+", text.strip())
            if re.search(r"\w", s) and not HALLUCINATIONS.search(s)]
    if len(" ".join(kept)) < len(text.strip()):
        print(f"  (ignored what Whisper made up from noise: {text.strip()!r})", flush=True)
        last["noise"] = not kept
    return " ".join(kept)