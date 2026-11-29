import re
import time
import logging
import queue
import threading

import numpy as np
import sounddevice as sd
import torch
from kokoro import KPipeline

from voice import devices

logging.getLogger("phonemizer").setLevel(logging.ERROR)

_pipeline = None
# on the GPU a sentence takes about 0.5s to make, on the CPU about as long as it takes to say
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
RATE = 24000
_lock = threading.Lock()                # one synthesis at a time: warm_up() and a Speaker can overlap

def _get_pipeline():
    global _pipeline
    if _pipeline is None:
       _pipeline = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", device=DEVICE)
    return _pipeline

def warm_up():
    """Make a throwaway word in the background. The GPU drops to low power (and Windows pages the
    model out) when idle, so the first sentence after a pause would otherwise be about 1s slower."""
    if DEVICE == "cuda":
        threading.Thread(target=lambda: _synthesize("Hello.", "af_heart"), daemon=True).start()

def clean(text: str) -> str:
    text = re.sub(r"\((?:Sources?)[^)]*\)", "", text, flags=re.I)
    text = re.sub(r"\s*【[^】]*】", "", text)                 # gpt-oss citation marks: 【0†summary】
    # the model writes non-breaking hyphens and spaces ("single‑step"): the voice mispronounces them
    text = re.sub(r"[\u2010\u2011\u2012]", "-", text)
    text = re.sub(r"[\u00a0\u2007\u2009\u202f]", " ", text)
    # "17 °C", "17C" or "17 degrees Celsius" is said (and shown) as "17 degrees"
    text = re.sub(r"\s*(?:°|º|\bdegrees?\b)\s*C(?:elsius)?\b|\s*℃|(?<=\d)C\b", " degrees", text)
    text = re.sub(r"\s*(?:°|º)\s*F\b", " degrees Fahrenheit", text)
    text = re.sub(r"(?<=\d)\s*°", " degrees", text)
    text = re.sub(r"(?:https?://|www\.)\S+?(?=[.,;:!?'\")\]”’]*(?:\s|$))", "a link", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️‍]", "", text)     # emoji: not spoken
    return re.sub(r"[*_#`>]", "", text).strip()

def _trim(audio):
    """Kokoro starts each piece with about 0.3s of silence: drop it, so speech starts sooner.
    The pause after the last word stays: it's the breath between sentences."""
    loud = np.flatnonzero(np.abs(audio) > 0.01)
    return audio[max(0, loud[0] - int(0.06 * RATE)):] if len(loud) else audio

def _make(text: str, voice: str):
    chunks = []
    for _, _, audio in _get_pipeline()(clean(text), voice=voice):
        chunks.append(audio.cpu().numpy() if hasattr(audio, "cpu") else np.asarray(audio))
    return _trim(np.concatenate(chunks)) if chunks else None

def _synthesize(text: str, voice: str):
    global DEVICE, _pipeline
    with _lock:
        try:
            return _make(text, voice)
        except RuntimeError as e:       # the GPU is full (a game?) or gone: carry on with the CPU
            if DEVICE == "cpu":
                raise
            print(f"  [voice] GPU failed ({type(e).__name__}), using the CPU from now on", flush=True)
            DEVICE, _pipeline = "cpu", None
            return _make(text, voice)

# The speaker is opened once and kept, stopped, between answers. Opening it takes about a second with
# some drivers (that was a second before every sentence), starting it takes no time.
_out = None
_out_lock = threading.RLock()           # one voice at a time
BLOCK = int(0.05 * RATE)                # how quickly an interruption is noticed

def open_output():
    global _out
    if _out is None:
        _out = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32")
    return _out

@devices.before_reset
def _close_output():
    global _out
    with _out_lock:
        if _out is not None:
            _out.close(ignore_errors=True)
            _out = None

def _write(audio, stopped):
    """Play one piece, or as much of it as was said before stopped was set."""
    data = np.asarray(audio, dtype=np.float32).reshape(-1, 1)
    i, retried = 0, False
    while i < len(data) and not stopped.is_set():
        try:
            out = open_output()
            if not out.active:
                out.start()
            out.write(data[i:i + BLOCK])
        except sd.PortAudioError:        # the device went away (headphones unplugged?): open it again once
            _close_output()
            if retried:
                raise
            retried = True
            continue
        i += BLOCK

def _end_output(stopped):
    """Let everything written be heard (or drop it, if stopped). Ending any sooner clips the last syllable."""
    if _out is not None and _out.active:
        _out.abort() if stopped.is_set() else _out.stop()

def play(audio, stopped=None):
    """Play one piece of speech and wait until it has been heard."""
    stopped = stopped or threading.Event()
    with _out_lock:
        _write(audio, stopped)
        _end_output(stopped)

def speak(text: str, voice: str = "af_heart"):
    play(_synthesize(text, voice))

class Speaker:
    """Speaks sentences in order without gaps: while one sentence plays, the next is already being
    synthesized. say() returns immediately, so the caller can keep reading the model's stream.

        speaker = Speaker(on_start=print)   # on_start is called with each sentence as it starts playing
        speaker.say("Hello."); speaker.say("How are you?")
        speaker.finish()                     # blocks until everything has been spoken
        speaker.stop()                       # from another thread: go silent now, drop the rest
    """

    def __init__(self, voice: str = "af_heart", on_start=None):
        self.voice = voice
        self.on_start = on_start
        self.first_audio_at = None      # when the first sentence started playing
        self._texts = queue.Queue()     # sentences waiting to be synthesized
        self._audio = queue.Queue()     # (sentence, audio) waiting to be played
        self._error = None
        self.stopped = threading.Event()
        self.saying = ""                # the sentence being spoken right now
        self._threads = [threading.Thread(target=self._synth_loop, daemon=True),
                         threading.Thread(target=self._play_loop, daemon=True)]
        for t in self._threads:
            t.start()

    def say(self, text: str, filler: bool = False):
        """filler=True for "let me look that up" lines: spoken, but first_audio_at stays the
        time the actual answer started."""
        if clean(text) and not self.stopped.is_set():
            self._texts.put((text, filler))

    def stop(self):
        self.stopped.set()

    def finish(self):
        self._texts.put(None)
        for t in self._threads:
            t.join()
        if self._error:
            raise self._error

    def _synth_loop(self):
        try:
            while (item := self._texts.get()) is not None:
                if self.stopped.is_set():
                    continue
                text, filler = item
                audio = _synthesize(text, self.voice)
                if audio is not None:
                    self._audio.put((text, audio, filler))
        except Exception as e:
            self._error = e
        finally:
            self._audio.put(None)       # always let the player finish

    def _play_loop(self):
        item = self._audio.get()
        if item is None:
            return                          # nothing to say: don't take the speaker
        try:
            with _out_lock:
                while item is not None:
                    text, audio, filler = item
                    if not self.stopped.is_set():
                        if not filler:
                            self.first_audio_at = self.first_audio_at or time.time()
                        if self.on_start:
                            self.on_start(text)
                        self.saying = text
                        _write(audio, self.stopped)
                    item = self._audio.get()
                _end_output(self.stopped)
        except Exception as e:
            self._error = e
            while item is not None:         # drain so the synth thread isn't left waiting
                item = self._audio.get()
