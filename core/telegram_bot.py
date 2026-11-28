import os
import threading
import time

import httpx
from dotenv import load_dotenv

load_dotenv()
API = "https://api.telegram.org"
POLL_SECONDS = 30
MAX_LEN = 4000              # Telegram refuses messages over 4096 characters

_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
_http = None                # tests replace this with a client that talks to a fake server


def enabled() -> bool:
    return bool(_token)


def _client() -> httpx.Client:
    global _http
    if _http is None:
        _http = httpx.Client(timeout=POLL_SECONDS + 10)
    return _http


def _call(method: str, **params) -> dict:
    r = _client().post(f"{API}/bot{_token}/{method}", json=params)
    r.raise_for_status()
    return r.json().get("result")


def send(chat_id, text: str):
    """Send text, in pieces if it is long."""
    text = (text or "").strip() or "(empty)"
    for i in range(0, len(text), MAX_LEN):
        _call("sendMessage", chat_id=chat_id, text=text[i:i + MAX_LEN])


def notify(text: str):
    """Push a message to your phone (reminders, heads-ups). Does nothing until the chat id is set up."""
    if not (_token and _chat_id and text):
        return
    try:
        send(_chat_id, text)
    except Exception as e:
        print(f"[telegram] couldn't send: {type(e).__name__}", flush=True)


def _transcribe_voice_note(file_id: str) -> str:
    """Download a Telegram voice note (.ogg) and turn it into text with Groq's Whisper."""
    from groq import Groq
    path = _call("getFile", file_id=file_id)["file_path"]
    audio = _client().get(f"{API}/file/bot{_token}/{path}").content
    result = Groq(api_key=os.environ["GROQ_API_KEY"], timeout=30, max_retries=1).audio.transcriptions.create(
        file=("voice.ogg", audio), model="whisper-large-v3-turbo", language="en", temperature=0)
    return (result if isinstance(result, str) else result.text).strip()


def _handle(message: dict, chat, is_busy):
    chat_id = message["chat"]["id"]
    if not _chat_id:
        send(chat_id, f"Your chat id is {chat_id}.\nPut TELEGRAM_CHAT_ID={chat_id} in .env and restart Spartacus.")
        return
    if str(chat_id) != _chat_id:
        print(f"[telegram] ignored a message from another chat ({chat_id})", flush=True)
        return
    text = (message.get("text") or "").strip()
    if text.startswith("/start"):
        send(chat_id, "Spartacus is here. Send me text or a voice note.")
        return
    if not text and (message.get("voice") or message.get("audio")):
        try:
            text = _transcribe_voice_note((message.get("voice") or message["audio"])["file_id"])
        except Exception as e:
            send(chat_id, f"I couldn't read that voice note ({type(e).__name__}).")
            return
        send(chat_id, f"You said: {text}")
    if not text:
        send(chat_id, "I can read text and voice notes.")
        return
    while is_busy():                     # a spoken conversation is going on: wait for it to finish
        time.sleep(1)
    try:
        _call("sendChatAction", chat_id=chat_id, action="typing")
        from core import confirm
        confirm.new_turn(text)           # same spoken-yes safety as the voice agent: a "yes" has to be said next
        print(f"[telegram] you: {text}", flush=True)
        reply = chat.send_message(text).text
    except Exception as e:
        # an HTTP error's text holds the request URL, and the URL holds the bot token: keep it out of the log
        print(f"[telegram] error: {type(e).__name__}: {str(e).replace(_token, '<token>') if _token else e}", flush=True)
        reply = "Sorry, something went wrong with that."
    print(f"[telegram] spartacus: {reply}", flush=True)
    send(chat_id, reply)


def _loop(make_chat, is_busy):
    chat, offset = make_chat(), None
    print("[telegram] bot is listening" + ("" if _chat_id else " (setup mode: send it a message to get your chat id)"),
          flush=True)
    while True:
        try:
            params = {"timeout": POLL_SECONDS, "allowed_updates": ["message"]}
            if offset is not None:
                params["offset"] = offset
            for update in _call("getUpdates", **params) or []:
                offset = update["update_id"] + 1
                if "message" in update:
                    _handle(update["message"], chat, is_busy)
        except Exception as e:           # no internet, or Telegram hiccup: wait and carry on
            print(f"[telegram] connection problem: {type(e).__name__}", flush=True)
            time.sleep(5)


def start(make_chat, is_busy=lambda: False):
    """Run the bot in a background thread. make_chat() builds its own conversation (separate from the voice one)."""
    if os.environ.get("TELEGRAM_POLLING", "1") == "0":
        print("  [telegram] polling off: the cloud copy answers messages", flush=True)
        return
    if not enabled():
        return None
    t = threading.Thread(target=_loop, args=(make_chat, is_busy), daemon=True, name="telegram")
    t.start()
    return t