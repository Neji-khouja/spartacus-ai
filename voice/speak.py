import re
import time
import logging
import queue
import threading

import numpy as np
import sounddevice as sd
from kokoro import KPipeline

logging.getLogger("phonemizer").setLevel(logging.ERROR)

_pipeline = None

def _get_pipeline():
    global _pipeline
    if _pipeline is None:
       _pipeline = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
    return _pipeline
def clean(text: str) -> str:
    text = re.sub(r"\((?:Sources?)[^)]*\)", "", text, flags=re.I)
    text = re.sub(r"\s*【[^】]*】", "", text)                 # gpt-oss citation marks: 【0†summary】
    return re.sub(r"[*_#`>]", "", text).strip()

def _synthesize(text: str, voice: str):
    chunks = []
    for _, _, audio in _get_pipeline()(clean(text), voice=voice):
        chunks.append(audio.cpu().numpy() if hasattr(audio, "cpu") else np.asarray(audio))
    return np.concatenate(chunks) if chunks else None

def speak(text: str, voice: str = "af_heart"):
    for _, _, audio in _get_pipeline()(clean(text), voice=voice):
        if hasattr(audio, "cpu"):
            audio = audio.cpu().numpy()
        sd.play(audio, 24000)
        sd.wait()

class Speaker:
    """Speaks sentences in order without gaps: while one sentence plays, the next is already being
    synthesized. say() returns immediately, so the caller can keep reading the model's stream.

        speaker = Speaker(on_start=print)   # on_start is called with each sentence as it starts playing
        speaker.say("Hello."); speaker.say("How are you?")
        speaker.finish()                     # blocks until everything has been spoken
    """

    def __init__(self, voice: str = "af_heart", on_start=None):
        self.voice = voice
        self.on_start = on_start
        self.first_audio_at = None      # when the first sentence started playing
        self._texts = queue.Queue()     # sentences waiting to be synthesized
        self._audio = queue.Queue()     # (sentence, audio) waiting to be played
        self._error = None
        self._threads = [threading.Thread(target=self._synth_loop, daemon=True),
                         threading.Thread(target=self._play_loop, daemon=True)]
        for t in self._threads:
            t.start()

    def say(self, text: str, filler: bool = False):
        """filler=True for "let me look that up" lines: spoken, but first_audio_at stays the
        time the actual answer started."""
        if clean(text):
            self._texts.put((text, filler))

    def finish(self):
        self._texts.put(None)
        for t in self._threads:
            t.join()
        if self._error:
            raise self._error

    def _synth_loop(self):
        try:
            while (item := self._texts.get()) is not None:
                text, filler = item
                audio = _synthesize(text, self.voice)
                if audio is not None:
                    self._audio.put((text, audio, filler))
        except Exception as e:
            self._error = e
        finally:
            self._audio.put(None)       # always let the player finish

    def _play_loop(self):
        try:
            while (item := self._audio.get()) is not None:
                text, audio, filler = item
                if not filler:
                    self.first_audio_at = self.first_audio_at or time.time()
                if self.on_start:
                    self.on_start(text)
                sd.play(audio, 24000)
                sd.wait()
        except Exception as e:
            self._error = e
            while self._audio.get() is not None:    # drain so the synth thread isn't left waiting
                pass
