import re
import time
import random
import threading


from voice.speak import Speaker, clean, _get_pipeline
from core.agent import make_chat, set_status_handler
from core.briefing import stream_briefing, SOURCES_HEADING
from voice.listen import record, transcribe, speech_threshold
from voice.wakeword import wait_for_wakeword, WAKE_PHRASE
from voice.greetings import Greeter
from core.config import CONFIG
from tools import reminders
from core import google, confirm
from voice import meter
from ui import orb_signal

# "briefing" / "brief me", but not "brief me about the stock market": that's a question for the chat
BRIEFING_REQUEST = re.compile(r"\b(briefing|brief me)\b(?!\s+(about|on)\b)", re.I)
# "thanks", "no thanks", "that's all", "never mind", "bye": end the conversation with a short goodbye
END_CONVERSATION = re.compile(r"^\W*(no,?\s+)?((thanks|thank you|that's all|that is all|that's it|that is it|"
                              r"i'm done|nothing( else)?|never ?mind|bye|goodbye)\W*)+$", re.I)
# "stop", "no, I want you to stop", "that's enough", "be quiet": end it silently. The whole sentence
# has to be the request, so "stop the music and tell me the news" is still a question.
STOP_REQUEST = re.compile(r"^\W*((no|ok(ay)?|alright|please)\W+)*((i want you to|can you|could you|please|just)\s+)*"
                          r"(stop( talking| it| there| now)?|be quiet|quiet|shut up|(that's |that is )?enough|silence)"
                          r"(\W+(please|now|thanks|thank you))*\W*$", re.I)
FIRST_PIECE_CHARS = 60         # the first spoken piece is kept short: Kokoro makes a whole piece before
                               # playing it, so a long opening sentence delays the first word
FOLLOW_UP_SECONDS = 8          # after an answer, keep listening this long without needing the wake word
FULL_WELCOME_AFTER = 30 * 60   # a full welcome only if the last conversation ended this long ago

# said while a slow tool runs, so you're not left in silence. Fast tools (weather, stocks,
# preferences) get none: their answer arrives about as soon as the filler would finish.
FILLERS = {"web_search": ["Let me look that up.", "Searching now.", "One moment, I'll check."],
           "get_news": ["Getting the latest news.", "Let me pull up the news."],
           "ask_legal": ["Let me check the legal texts. This can take a minute.",
                         "I'll look that up in the legal documents. It takes a moment."],
                         "get_agenda": ["Checking your calendar."],
            "unread_summary": ["Checking your inbox."],
            "search_mail": ["Searching your mail."],
            "convert_currency": ["Checking the rate."],
            "fetch__fetch": ["Let me read that page."],
            "windows__Snapshot": ["Looking at the screen."],
            "windows__App": ["Opening it."],}
STILL_WORKING = ["Still looking.", "Still on it.", "Almost there."]
STATUS_GAP = 12                # seconds between two status lines, so it doesn't chatter
MIN_WAIT_TO_SAY = 5            # a rate-limit wait shorter than this isn't worth announcing

def split_long(sentence, max_len=120):
    """Split a long sentence at commas/semicolons. Kokoro takes about as long to synthesize speech
    as to play it, so shorter pieces mean less silence while the next piece is being made."""
    if len(sentence) <= max_len:
        return [sentence]
    parts, current = [], ""
    for chunk in re.split(r"(?<=[,;:])\s+", sentence):
        if current and len(current) + len(chunk) > max_len:
            parts.append(current); current = chunk
        else:
            current = f"{current} {chunk}" if current else chunk
    return parts + [current] if current else parts

def split_first(sentence, max_len=FIRST_PIECE_CHARS):
    """Like split_long, but the first piece is cut at a word if no comma comes early enough:
    the opening words start playing sooner, and the rest is made while they play."""
    parts = split_long(sentence, max_len)
    if len(parts[0]) > max_len and " " in parts[0][:max_len]:
        cut = parts[0].rindex(" ", 0, max_len)
        parts[0:1] = [parts[0][:cut], parts[0][cut + 1:]]
    return parts

def show_sentence(sentence):
    orb_signal.send("speaking")
    with meter.OUTPUT_LOCK:
        print(
            "spartacus:",
            " ".join(clean(sentence).split()),
            flush=True
        )
def say_now(text):
    speaker = Speaker(on_start=show_sentence)
    speaker.say(text)
    speaker.finish()

# reminders and timers: spoken when nothing else is going on, otherwise right after the conversation ends
busy = threading.Event()             # set while a conversation is going on
held_alerts = []                     # items that came due during a conversation
alert_lock = threading.Lock()

def alert(items):
    """Called from the reminder thread whenever a timer or reminder comes due."""
    print("[reminder]", reminders.announcement(items), flush=True)
    with alert_lock:
        if busy.is_set():
            held_alerts.extend(items)
            return
    say_now(reminders.announcement(items))

def stream_and_speak(pieces):
    """Speak each sentence as soon as it's generated, printing it as it starts playing, and stop
    speaking at a "Sources" heading (URLs aren't worth reading aloud).
    Returns (full text, time the model's first text arrived, time the first sentence started playing)."""
    speaker = Speaker(on_start=show_sentence)
    buf, full, speaking, carry = "", "", True, ""
    first_text_at, said_any = None, False
    last_status = 0.0                    # when the last status line was queued (0: none yet)

    def on_status(kind, value):
        """Say what's taking time ("let me look that up", "back in 26 seconds") until the answer starts."""
        nonlocal last_status
        now = time.time()
        if said_any:
            return                       # the answer is being spoken: don't talk over it
        if kind == "tool":
            if value not in FILLERS:
                return
            if not last_status:
                line = random.choice(FILLERS[value])
            elif now - last_status >= STATUS_GAP:
                line = random.choice(STILL_WORKING)
            else:
                return
        elif kind == "wait" and value >= MIN_WAIT_TO_SAY:
            line = f"I've hit a usage limit. Give me about {round(value)} seconds."
        else:
            return
        last_status = now
        speaker.say(line, filler=True)

    def say(sentence):
        nonlocal speaking, carry, said_any
        if not speaking:
            return
        sentence, carry = carry + sentence, ""
        if re.search(r"(^|\n)\s*\d+[.)]$", sentence.strip()):
            carry = sentence + " "       # a list number like "2." belongs with the sentence after it
            return
        m = SOURCES_HEADING.search(sentence)
        if m:
            sentence, speaking = sentence[:m.start()], False
        for part in (split_long(sentence) if said_any else split_first(sentence)):
            speaker.say(part)            # returns at once: synthesis and playback run in the background
            said_any = True

    set_status_handler(on_status)
    try:
        for piece in pieces:
            first_text_at = first_text_at or time.time()
            buf += piece; full += piece
            # a sentence ends at . ! or ? followed by a space; the end of the buffer doesn't count,
            # since a piece can end mid-number ("20." of "20.6") -- the last sentence is said below
            while (m := re.search(r"(.+?[.!?])\s", buf, re.S)):
                say(m.group(1)); buf = buf[m.end():]
        say(buf)
    finally:
        set_status_handler(None)
        speaker.finish()                 # wait until everything queued has been spoken
    return full, first_text_at, speaker.first_audio_at

def answer(chat, text, t1, t2):
    """Speak the answer to one request (the briefing, or the chat's reply)."""
    confirm.new_turn(text)          # lets tools check that the user really said yes
    try:
        if BRIEFING_REQUEST.search(text):
            # always made fresh: it starts speaking within a second, and a saved one can be hours old
            # (or written in an older format)
            reply, text_at, first_at = stream_and_speak(stream_briefing(force=True))
            chat.add_turn(text, reply)      # so follow-ups like "tell me more about the second story" work
            model = "briefing"
        else:
            reply, text_at, first_at = stream_and_speak(chat.send_message_stream(text))
            model = chat.last_model
        if first_at:
            # model = transcript to the model's first text (includes tool calls); voice = making that
            # first piece of speech
            print(f"[timing] {model} | transcribe {t2-t1:.1f}s | model {text_at-t2:.1f}s | "
                  f"voice {first_at-text_at:.1f}s | end of speech to first word {first_at-t1:.1f}s | "
                  f"total {time.time()-t1:.1f}s")
    except Exception as e:
        print("spartacus: (error)", e)

def conversation(chat, greeter, since_last: float):
    """One conversation; afterwards, say any reminder that came due while it lasted."""
    try:
        _conversation(chat, greeter, since_last)
    finally:
        orb_signal.send("idle")
        chat.reset()                        # the next wake word starts a fresh conversation
        with alert_lock:
            busy.clear()
            items, held_alerts[:] = list(held_alerts), []
        if items:
            say_now(reminders.announcement(items))

def _conversation(chat, greeter, since_last: float):
    """Wait for the wake word, then answer requests until you stop talking for FOLLOW_UP_SECONDS
    or say "thanks". since_last: seconds since the previous conversation ended."""
    print(f"waiting for '{WAKE_PHRASE}'...")
    # synthesize the welcome while waiting, so it plays the moment the wake word is heard
    greeter.prepare(short=since_last < FULL_WELCOME_AFTER)
    noise, voice = wait_for_wakeword()
    print(flush=True)
    busy.set()
    orb_signal.send("listening")
    greeter.greet()
    threshold = speech_threshold(noise, voice)
    print(f"listening... (pause or press Enter to send)  [background noise {noise:.3f}, "
          f"your voice {voice:.3f}, speech threshold {threshold:.3f}]")
    follow_up = False
    failures = 0                            # transcriptions in a row that failed or came back empty
    while True:
        orb_signal.send("listening")
        audio = record(threshold=threshold, start_timeout=FOLLOW_UP_SECONDS if follow_up else None)
        t1 = time.time()                    # record time isn't counted: that's you talking
        if audio is not None:
            orb_signal.send("thinking")     # until the first sentence of the answer starts playing
        if audio is None:
            print("(going back to waiting for the wake word)" if follow_up else "didn't hear anything")
            return
        try:
            text = transcribe(audio)
        except Exception as e:              # e.g. the connection to Groq dropped: don't crash, say so
            print(f"spartacus: (couldn't transcribe: {type(e).__name__}: {e})")
            text = None
        t2 = time.time()
        if not text:
            # stay in the conversation and ask again, instead of going back to the wake word;
            # after two misses in a row, give up (the connection is down, or nobody is talking to us)
            failures += 1
            if failures >= 2:
                say_now("Sorry, I'm having trouble hearing you. Call me again in a moment.")
                return
            say_now("Sorry, I didn't catch that. Could you say it again?" if text is not None
                    else "Sorry, the speech service didn't answer. Could you say that again?")
            follow_up = True
            continue
        failures = 0
        print("you:", text)
        if STOP_REQUEST.match(text):
            return                          # stop means stop: no goodbye
        if END_CONVERSATION.match(text):
            greeter.goodbye()
            return
        answer(chat, text, t1, t2)
        follow_up = True
        print(f"(still listening for {FOLLOW_UP_SECONDS}s: just keep talking, no wake word needed)")

if __name__ == "__main__":
    chat = make_chat(voice=True)
    greeter = Greeter(CONFIG.get("name", "there"), on_start=show_sentence)
    _get_pipeline()                         # load the voice before listening, so the first answer isn't slow
    print(f"Always listening: say '{WAKE_PHRASE}' to start. After each answer, keep talking for a "
          f"follow-up, or say 'thanks' to finish. Say 'briefing' to hear today's briefing. Ctrl+C to quit.")
    print("Google:", "connected" if google.connected() else "not connected (say 'connect my Google account')")
    missed = reminders.pop_due()            # came due while the app was off
    if missed:
        say_now(reminders.announcement(missed, missed=True))
    reminders.start_watcher(alert)
    last_end = 0.0                          # when the last conversation ended (0: none yet)
    try:
        while True:
            conversation(chat, greeter, time.time() - last_end)
            last_end = time.time()
    except KeyboardInterrupt:
        print(chr(10) + "bye")