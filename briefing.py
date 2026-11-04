import sys
from core.briefing import stream_briefing, without_sources

# always generate a fresh briefing when run directly (e.g. each morning); the agent reuses the saved file
text = ""
for piece in stream_briefing(force=True):
    print(piece, end="", flush=True)
    text += piece
print()
if "--speak" in sys.argv:
    from voice.speak import speak
    speak(without_sources(text))
