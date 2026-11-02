import numpy as np
import sounddevice as sd
import openwakeword
from openwakeword.model import Model

_model = None

def _get_model():
    global _model
    if _model is None:
        openwakeword.utils.download_models()      # first run only
        _model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    return _model

def wait_for_wakeword(threshold: float = 0.5):
    model = _get_model()
    with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280) as stream:
        while True:
            data, _ = stream.read(1280)
            scores = model.predict(data.flatten())
            if max(scores.values()) > threshold:
                if hasattr(model, "reset"):
                    model.reset()
                return