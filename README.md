# Spartacus

A hands-free voice assistant for a Windows PC. Say "Hey Spartacus", ask something, and it answers out loud,
using the web, your email, your calendar and your PC. When the PC is off, a copy in the cloud answers on Telegram.

## What it does

**Voice**
- Wakes on "Hey Spartacus": a custom openWakeWord model, plus a second check trained on your own voice.
  Nothing leaves the PC before it hears the wake word.
- Keeps listening for 8 seconds after each answer, so follow-ups need no wake word. "Thanks" ends the
  conversation, "stop" silences it, and saying the wake word while it talks cuts it off ("Yes?").
- Starts speaking while the answer is still being written: about 2 seconds from the end of your question to
  its first word (see `SPEED.txt`). Background noise is ignored, and a pause mid-sentence doesn't cut you off.

**What you can ask**
- Weather, stock prices, web search, currency and unit conversion, calculations, the time in other cities.
- News, and a daily briefing (weather, news picked from what you like, your stocks) that never repeats a story.
- Gmail: a summary of new mail (people first), search, writing and sending emails. Google Calendar: your
  agenda, and adding, moving or deleting events. Contacts, notes, to-do lists, timers and reminders.
- Tunisian law, from a legal RAG on Hugging Face. Agent mode checks every point against its article; say
  "fast" for a quicker answer. It tells you each step while it works.
- Your PC: open apps and sites, play on YouTube, media and volume keys, type into an app, and see or click
  the screen (Windows MCP server).

Anything that acts (sending an email, creating or deleting an event, cancelling a reminder) waits for your
spoken "yes".

**By itself**
- A heads-up before calendar events, the briefing offered on the first wake-up of the morning, and
  reminders when they're due, spoken and also sent to your phone on Telegram.

**The orb**
- A small orb in the corner of the screen shows when it listens, thinks or speaks. When it talks about the
  weather, your emails, the calendar, stocks, a timer or a legal answer, a card with it grows out of the orb.

**Away from the PC**
- Talk to it on Telegram, by text or voice note. A copy on Google Cloud Run answers while the PC is off:
  weather, search, legal questions, the calendar, reading Gmail, timers and reminders.

Under the hood: Groq Whisper for speech to text, `openai/gpt-oss-120b` on Groq as the model with Gemini as
the backup, and Kokoro (on the GPU) for the voice.

## Setup

1. A Python 3.11 environment (conda env `spartacus`), then:
   ```
   pip install groq google-genai kokoro openwakeword sounddevice soundfile numpy torch sentence-transformers feedparser trafilatura yfinance requests httpx dateparser pyyaml python-dotenv google-api-python-client google-auth-oauthlib gradio_client mcp psutil yt-dlp PySide6-Essentials
   ```
2. A `.env` file in the project folder (never committed):
   ```
   GROQ_API_KEY=...            # required
   GROQ_API_KEY_2=...          # optional: a second key, used when the first hits its limit
   GEMINI_API_KEY=...          # the backup model and the briefing
   WEB_SEARCH_API=...          # web search (Gemini); TAVILY_API_KEY=... as the backup
   LEGAL_API_KEY=...           # optional: the Tunisian law Space
   TELEGRAM_BOT_TOKEN=...      # optional: Telegram, with TELEGRAM_CHAT_ID=...
   TELEGRAM_POLLING=0          # when the cloud copy answers Telegram
   ```
3. `config.yaml`: your name, city, news topics, stock watchlist and the wake word settings.
4. Google (Gmail, Calendar, Contacts): create a Desktop OAuth client in Google Cloud, save it as
   `credentials.json`, then run `python scripts/google_auth.py` once.
5. To start with Windows: `python scripts/setup_autostart.py` (it also creates `spartacus.bat`).

## Running

| Command | What it does |
|---|---|
| `spartacus start` / `stop` / `restart` / `status` / `logs` | The assistant in the background, with the orb |
| `python voice_agent.py` | The assistant in this window |
| `python agent.py` | Text chat with the same assistant, replies spoken |
| `python briefing.py` | Print today's briefing |
| `python ui/orb_demo.py` | Play the orb and its cards, to tune their look |

## The cloud copy

`cloud/` is the Telegram side, deployed to Cloud Run with the `Dockerfile`:
`python scripts/upload_secrets.py` stores the keys in Secret Manager,
`gcloud run deploy spartacus --source . --region europe-west1` deploys it, and
`python scripts/cloud_setup.py webhook <url>` and `scheduler <url>` connect Telegram and the reminder check.

## Project layout

| Path | Contents |
|---|---|
| `voice_agent.py` | The voice loop: wake word, listening, speaking |
| `core/` | The agent, the briefing, confirmations, memory, Telegram, meeting heads-ups |
| `tools/` | Everything it can do: weather, mail, calendar, legal, PC, reminders, search... |
| `voice/` | Wake word, recording and transcription, speech, greetings |
| `ui/` | The orb and its cards |
| `cloud/` | The cloud copy that answers Telegram |
| `scripts/` | Start and stop, autostart, Google login, cloud setup, wake word training |
| `eval/` | Tests of which tool the model picks |
| `models/` | The "Hey Spartacus" wake word model |
