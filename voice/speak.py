import re
import sounddevice as sd
from kokoro import KPipeline

_pipeline = None

def _get_pipeline():
    global _pipeline
    if _pipeline is None:
        _pipeline = KPipeline(lang_code="a")   # 'a' = American English, 'b' = British, 'f' = French
    return _pipeline

def clean(text: str) -> str:
    return re.sub(r"[*_#`>]", "", text).strip()   # strip markdown, keep line breaks

def speak(text: str, voice: str = "af_heart"):
    for _, _, audio in _get_pipeline()(clean(text), voice=voice):
        if hasattr(audio, "cpu"):
            audio = audio.cpu().numpy()
        sd.play(audio, 24000)
        sd.wait()