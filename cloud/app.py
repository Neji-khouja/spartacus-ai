"""Spartacus on Google Cloud Run.

  POST /telegram   Telegram's webhook: your messages and voice notes come here.
  POST /tick       called every minute by Cloud Scheduler: sends the reminders that are due.
  GET  /health     for a quick check.

Both POST endpoints demand a secret header, and /telegram only answers your own chat."""
import hmac
import os
import traceback

import httpx
from fastapi import Body, FastAPI, Header, HTTPException

from cloud import agent, reminders_cloud, store
from core import confirm

app = FastAPI()


def _env(name: str) -> str:
    return os.environ.get(name, "")


def _check_secret(given: str | None):
    expected = _env("WEBHOOK_SECRET")
    if not expected or not hmac.compare_digest(given or "", expected):
        raise HTTPException(status_code=403, detail="forbidden")


def _api(method: str, **payload):
    url = f"https://api.telegram.org/bot{_env('TELEGRAM_BOT_TOKEN')}/{method}"
    return httpx.post(url, json=payload, timeout=20)


def send(chat_id, text: str):
    text = text.strip() or "(empty reply)"
    for i in range(0, len(text), 3800):                   # Telegram's limit is 4096 characters
        _api("sendMessage", chat_id=chat_id, text=text[i:i + 3800])


def transcribe_voice(file_id: str) -> str:
    info = _api("getFile", file_id=file_id).json()
    path = info["result"]["file_path"]
    audio = httpx.get(f"https://api.telegram.org/file/bot{_env('TELEGRAM_BOT_TOKEN')}/{path}", timeout=30).content
    result = agent.groq_client().audio.transcriptions.create(
        file=("voice.ogg", audio), model="whisper-large-v3-turbo", language="en")
    return (result.text or "").strip()


@app.get("/health")
def health():
    return {"ok": True, "tools": [t.__name__ for t in agent.get_tools()], "failed": agent.FAILED}


@app.post("/telegram")
def telegram(update: dict = Body(...), x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    _check_secret(x_telegram_bot_api_secret_token)
    message = update.get("message")
    if not message:
        return {"ok": True}
    chat_id = message["chat"]["id"]
    if str(chat_id) != _env("TELEGRAM_CHAT_ID"):
        print(f"[telegram] ignored a message from chat {chat_id}", flush=True)
        return {"ok": True}
    if store.seen_update(update.get("update_id", 0)):
        return {"ok": True}                                # Telegram resent it: already handled
    try:
        text = (message.get("text") or "").strip()
        voice = message.get("voice") or message.get("audio")
        if not text and voice:
            _api("sendChatAction", chat_id=chat_id, action="typing")
            text = transcribe_voice(voice["file_id"])
            if not text:
                send(chat_id, "I couldn't hear anything in that voice note.")
                return {"ok": True}
        if not text:
            return {"ok": True}
        if text == "/start":
            send(chat_id, "Spartacus is here, running in the cloud.")
            return {"ok": True}
        _api("sendChatAction", chat_id=chat_id, action="typing")
        confirm.new_turn(text)          # so a "yes" in the next message confirms what this one asked
        history = store.load_history(chat_id)
        reply = agent.answer(text, history)
        store.save_history(chat_id, history + [(text, reply)])
        send(chat_id, reply)
    except Exception:
        traceback.print_exc()
        try:
            send(chat_id, "Sorry, something went wrong on my side. Try again.")
        except Exception:
            pass
    return {"ok": True}                                    # always 200: an error status makes Telegram resend


@app.post("/tick")
def tick(x_tick_token: str | None = Header(default=None)):
    _check_secret(x_tick_token)
    due = reminders_cloud.pop_due()
    chat_id = _env("TELEGRAM_CHAT_ID")
    for item in due:
        send(chat_id, reminders_cloud.announcement(item))
    return {"fired": len(due)}
