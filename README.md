# Spartacus

Spartacus is a hands-free voice assistant that runs on a Windows laptop. Say “Hey Spartacus” and it listens, answers questions with web search, and reads you a daily briefing of political, tech and market news plus the weather. It uses a custom-trained wake word, Groq Whisper for speech-to-text, Gemini with a Groq fallback as the agent, and Kokoro for natural-sounding speech. It remembers what you like and dislike and uses that to pick stories. Version 1 is English only. French and Tunisian Arabic are planned.

## What it does

- **Always listening, wakes on “Hey Spartacus”.** The wake word model (`models/hey_spartacus.onnx`) runs locally with openWakeWord. Nothing is sent anywhere until it hears the wake word.
- **Talks like a conversation.** After answering, it keeps listening for 8 seconds, so you can ask a follow-up without saying the wake word again. Say “thanks” or “that's all” to end it.
- **Greets you by name**, with a different welcome each time that fits the time of day.
- **Adapts to the room.** The speech threshold is set between the background noise and your voice, a voice detector ignores fans, taps and typing, and the mic is boosted automatically when you speak quietly or from a distance.
- **Answers questions** with tools: weather (Open-Meteo, 3-day forecast), stock quotes (Yahoo Finance), news (RSS feeds, including Tunisian sources) and facts from Wikipedia.
- **Daily briefing.** Say “briefing” to hear today's weather, news and your stock watchlist. It's generated once a day and saved in `briefings/`.
- **Speaks while it thinks.** Replies are spoken sentence by sentence as they're generated, so you hear the start of the answer sooner.
- **Keeps working when Gemini is down.** If Gemini is overloaded or out of quota, it switches to `openai/gpt-oss-120b` on Groq for 5 minutes and logs the switch.

## Planned

- French and Tunisian Arabic, for both listening and speaking.
- A wake word model retrained with music and sound-alike phrases, to cut false wake-ups.
- Remembering facts you tell it (not just topics), stored separately from the config.
- Interrupting it while it's speaking.
- Faster speech synthesis, so there's less wait before the first word.

## Setup

1. Create a Python environment (the project uses conda, env `spartacus`) and install the main packages:

   ```
   pip install google-genai groq openwakeword kokoro sounddevice soundfile numpy feedparser yfinance requests python-dotenv pyyaml
   ```

2. Create a `.env` file in the project folder (it's gitignored):

   ```
   GEMINI_API_KEY=...
   GROQ_API_KEY=...
   # optional: a backup Groq key from another account, used when the first hits its limit
   GROQ_API_KEY_2=...
   # optional: the key of the legal assistant's Hugging Face Space, for questions about Tunisian law
   # (agent mode by default, which checks every point: say "fast mode" for a quick answer; legal_mode in config.yaml)
   LEGAL_API_KEY=...
   ```

3. Edit `config.yaml`: your name, city, news topics, stock watchlist, and the wake word model and threshold.

## Running it

| Command | What it does |
|---|---|
| `python voice_agent.py` | The voice assistant: say “Hey Spartacus”, Ctrl+C to quit |
| `python agent.py` | Text chat with the same agent, replies spoken aloud |
| `python briefing.py` | Generate today's briefing and print it (`--speak` to hear it) |

## Project layout

| Path | Contents |
|---|---|
| `core/` | The agent (Gemini with Groq fallback), the briefing, config and memory |
| `tools/` | Weather, stocks, news, Wikipedia search, preferences, briefing |
| `voice/` | Wake word, recording and transcription, speech, greetings, mic meter |
| `models/` | The trained “Hey Spartacus” wake word model |
| `test/` | `manual_voice_test.md`: the manual test sheet with results from a café and at home |
