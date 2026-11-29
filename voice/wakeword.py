import os
import time
from collections import deque

import numpy as np
import sounddevice as sd
import openwakeword
from openwakeword.model import Model

from voice import devices, meter
from voice.listen import speech_threshold

from core.config import CONFIG, ROOT

# a built-in openwakeword name like "hey_jarvis", or a path (relative to the project) to a trained .onnx
WAKE_MODEL = CONFIG.get("wake_model", "hey_jarvis")
WAKE_PHRASE = CONFIG.get("wake_phrase", "hey jarvis")
WAKE_THRESHOLD = CONFIG.get("wake_threshold", 0.5)
WAKE_VERIFIER = CONFIG.get("wake_verifier")                  # optional: path to a trained verifier (.pkl)
VERIFIER_THRESHOLD = CONFIG.get("wake_verifier_threshold", 0.3)
# while it talks its own voice covers yours, so a lower score is enough (its voice alone scores 0.00)
INTERRUPT_THRESHOLD = CONFIG.get("interrupt_threshold", 0.15)
VAD_THRESHOLD = 0.5      # Silero voice detector: wake scores only count while someone is talking
TARGET_VOICE = 0.05      # level the auto gain boosts a quiet voice towards
MAX_GAIN = 4.0           # more than this mostly amplifies the mic's own hiss
_model = None
_gain = 1.0              # the boost your voice needed the last time you said the wake word
AFTER_WAKE_BLOCKS = 6    # 80ms blocks kept after the wake word (~0.5s), to hear if you went straight on
after_wake = np.zeros(0, dtype=np.float32)

def _get_model():
    global _model
    if _model is None:
        openwakeword.utils.download_models()      # first run only: the shared feature models
        path = os.path.join(ROOT, WAKE_MODEL)
        model_path = path if os.path.exists(path) else WAKE_MODEL
        kw = {}
        vpath = os.path.join(ROOT, WAKE_VERIFIER) if WAKE_VERIFIER else ""
        if vpath and os.path.exists(vpath):
            name = os.path.splitext(os.path.basename(WAKE_MODEL))[0]
            kw = {"custom_verifier_models": {name: vpath},
                  "custom_verifier_threshold": VERIFIER_THRESHOLD}
        _model = Model(wakeword_models=[model_path], inference_framework="onnx",
                       vad_threshold=VAD_THRESHOLD, **kw)
    return _model

def wait_for_wakeword(threshold: float = WAKE_THRESHOLD, show_scores: bool = True) -> tuple[float, float]:
    """See _listen. If the microphone goes away (headphones unplugged, driver restarted), keep looking for it."""
    lost = False
    while True:
        try:
            return _listen(threshold, show_scores)
        except sd.PortAudioError as e:
            if not lost:
                meter.log(f"  [mic] lost, looking for it again ({str(e)[:90]})")
            lost = True
            time.sleep(3)
            devices.reset()

def _listen(threshold: float, show_scores: bool) -> tuple[float, float]:
    """Block until the wake word is heard, showing a live mic meter meanwhile.
    The mic is boosted automatically (up to MAX_GAIN) when recent speech has been quiet, and the
    voice detector stops noise like a fan or music from triggering it.
    show_scores prints the best score of each near-miss, to help tune threshold.
    Returns (noise, voice): the room's background level and how loud you said the wake word, in
    record()'s units, so speech_threshold(noise, voice) can sit between them. after_wake then holds the
    half second that followed the wake word."""
    global _gain, after_wake
    model = _get_model()
    peak = 0.0                          # best score of the current near-miss
    levels = deque(maxlen=50)           # last ~4s of mic levels (80ms blocks), for the noise floor
    loud = deque(maxlen=125)            # levels of the last ~10s of blocks that stood out from the noise
    gain = 1.0
    with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280) as stream:
        while True:
            data, _ = stream.read(1280)
            level = float(np.abs(data).mean()) / 32768   # 0..1, like record()'s float32 audio
            levels.append(level)
            # the quietest tenth of recent blocks is background noise, not someone talking
            noise = float(np.percentile(levels, 10))
            if level > max(3 * noise, 0.003):
                loud.append(level)
                if len(loud) >= 10:
                    gain = float(np.clip(TARGET_VOICE / np.median(loud), 1.0, MAX_GAIN))
            if gain != 1.0:
                data = np.clip(data.astype(np.int32) * gain, -32768, 32767).astype(np.int16)
            scores = model.predict(data.flatten())
            score = max(scores.values())
            meter.show(level, speech_threshold(noise), "mic",
                       f"  wake {score:.2f}/{threshold}  boost x{gain:.1f}")
            if score > threshold:
                if show_scores:
                    meter.log(f"[wake] {score:.2f} (mic boost x{gain:.1f})")
                meter.done()
                print(flush=True)
                if hasattr(model, "reset"):
                    model.reset()
                # the wake word is the last ~1s: its loud blocks tell us how loud your voice is
                voice = float(np.percentile(list(levels)[-12:], 75))
                _gain = gain
                # what comes right after it: "hey spartacus, what's the weather" said in one go
                after_wake =np.concatenate([stream.read(1280)[0] for _ in range(AFTER_WAKE_BLOCKS)])
                after_wake = after_wake.astype(np.float32).flatten() / 32768
                return noise, voice
            if score > 0.1:
                peak = max(peak, score)
            elif peak:
                if show_scores:
                    meter.log(f"[wake] heard something, best score {peak:.2f} (needs {threshold})")
                peak = 0.0


def heard_while_speaking(done, ignore=lambda: False, threshold: float = INTERRUPT_THRESHOLD) -> bool:
    """Listen for the wake word while Spartacus is talking. True as soon as it's heard, False once done
    (a threading.Event) is set. ignore() says when to disregard it: while it says its own name.
    Not to be run together with wait_for_wakeword: they share the model."""
    model = _get_model()
    model.reset()
    peak = 0.0
    with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280) as stream:
        while not done.is_set():
            data, _ = stream.read(1280)
            data = np.clip(data.astype(np.int32) * _gain, -32768, 32767).astype(np.int16)
            score = max(model.predict(data.flatten()).values())
            if ignore():
                continue
            peak = max(peak, score)
            if score > threshold:
                meter.log(f"[wake] {score:.2f} while speaking: stopping")
                model.reset()
                return True
    if peak > 0.03:
        meter.log(f"[wake] while speaking, best score {peak:.2f} (needs {threshold})")
    return False
