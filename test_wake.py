# test_wake.py  (run from the spartacus folder)
import numpy as np, sounddevice as sd, time
from openwakeword.model import Model

m = Model(wakeword_models=["models/hey_spartacus.onnx"], inference_framework="onnx")
THRESH = 0.5
peak, last = 0.0, time.time()
print("Say your phrases. Ctrl+C to stop.")
with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280) as s:
    while True:
        frame, _ = s.read(1280)
        scores = m.predict(frame[:, 0])
        sc = max(scores.values())
        peak = max(peak, sc)
        if sc >= THRESH:
            print(f"  >>> TRIGGER  score={sc:.2f}")
            m.reset()
        if time.time() - last > 1:
            print(f"peak last second: {peak:.2f}")
            peak, last = 0.0, time.time()