import re
import sounddevice as sd
from kokoro import KPipeline

_pipeline = None

def _get_pipeline():
    global _pipeline
    if _pipeline is None:
       _pipeline = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
    return _pipeline
def clean(text: str) -> str:
    text = re.sub(r"\((?:Sources?)[^)]*\)", "", text)
    return re.sub(r"[*_#`>]", "", text).strip()

def speak(text: str, voice: str = "af_heart"):
    for _, _, audio in _get_pipeline()(clean(text), voice=voice):
        if hasattr(audio, "cpu"):
            audio = audio.cpu().numpy()
        sd.play(audio, 24000)
        sd.wait()