import os
import re
import time
import random
import threading

import sounddevice as sd

from voice.speak import Speaker, clean, warm_up, open_output, _get_pipeline, DEVICE
from core.agent import make_chat, set_status_handler
from core import embeddings
from core.briefing import stream_briefing, briefing_path
from voice.listen import record, transcribe, speech_threshold, talking, last as last_recording
from voice import wakeword
from voice.wakeword import wait_for_wakeword, heard_while_speaking, WAKE_PHRASE
from voice.greetings import Greeter
from core.config import CONFIG
from tools import reminders
from core import google, confirm, proactive, telegram_bot
from voice import devices, meter
from ui import orb_signal
BRIEFING_REQUEST = re.compile(
    r"^\W*((hey|hi|hello|ok(ay)?|good (morning|afternoon|evening)|please|so|now|yes|alright|spartacus)\W+)*"
    r"((can|could|would|will) (you|i) (please )?|i('d| would)? (want|like|need)( you)?( to)? |let me |let['’]s |"
    r"what(['’]s| is) (in )?|(it['’]s )?time for )?"
    r"((give|read|tell|get|play|start|do|hear|have|show|run|begin)( me| us| out)* )?"
    r"((my|the|a|your|today['’]s|this morning['’]s|daily|morning|evening|news|full|new|quick|latest)\W+)*"
    r"(briefing|brief me)"
    r"(\W+(please|now|today|for today|of today|this morning|again|for me|of the day|for the day|thanks|thank you|"
    r"spartacus))*\W*$", re.I)
# "thanks", "no thanks", "that's all", "never mind", "bye": end the conversation with a short goodbye
# ("I'm good" counts with a thanks or a no, not alone: it can be the answer to "how are you?")
END_CONVERSATION = re.compile(r"^\W*(?!i['’]m (good|fine|ok(ay)?|all set)\W*$)(no(pe)?,?\s+)?((thanks|thank you|"
                              r"that['’]s all|that is all|that(['’]ll| will) be all|that['’]s it|that is it|"
                              r"i['’]m (done|good|fine|ok(ay)?|all set)|nah|you can stop|i changed my mind|"
                              r"i (don['’]t|do not) (want|need) (you to do )?(anything|nothing)( else| anymore)?|"
                              r"nothing( else)?|never ?mind|bye|goodbye)\W*)+$", re.I)
# "stop", "no, I want you to stop", "that's enough", "be quiet": end it silently. The whole sentence
# has to be the request, so "stop the music and tell me the news" is still a question.
_STOP = (r"(stop( talking| it| there| now)?|be (quiet|silent)|quiet|shut (up|down)|go (away|to sleep)|"
         r"leave me alone|(that['’]s |that is )?enough|silence)")
STOP_REQUEST = re.compile(r"^\W*((no|ok(ay)?|alright|please|spartacus)\W+)*((i want you to|can you|could you|please|just)\s+)*"
                          + _STOP + r"(\W+(and\W+)?((please|just)\s+)?" + _STOP + r")*"     # "stop and be quiet"
                          r"(\W+(please|now|thanks|thank you))*\W*$", re.I)
# Kokoro makes a whole piece before playing it. On the GPU that takes about 0.5s even for a long one, so
# sentences stay whole; on the CPU the pieces (and the first one above all) are kept short.
FIRST_PIECE_CHARS, PIECE_CHARS = (200, 250) if DEVICE == "cuda" else (60, 120)
SILENCE_SECONDS = CONFIG.get("silence_seconds", 0.8)   # a pause this long means you've finished talking
# you paused in the middle: "open a video called...", "can you put a". Wait for the rest of the sentence
UNFINISHED = re.compile(r"(\.\.\.|…|,|\b(a|an|the|to|and|or|but|of|for|with|my|your|called|named|because|if))\s*$", re.I)
CLEAR_SPEECH = 1.0             # seconds of voice: below this, a recording with no words was just noise
MAX_NOISES = 3                 # noises in a row before going back to waiting for the wake word
REST_SECONDS = 4               # how long to wait for it
FOLLOW_UP_SECONDS = 8          # after an answer, keep listening this long without needing the wake word
FULL_WELCOME_AFTER = 30 * 60   # a full welcome only if the last conversation ended this long ago

# said while a slow tool runs, so you're not left in silence. Fast tools (weather, stocks,
# preferences) get none: their answer arrives about as soon as the filler would finish.
FILLERS = {"web_search": ["Let me look that up.", "Searching now.", "One moment, I'll check."],
           "get_news": ["Getting the latest news.", "Let me pull up the news."],
                         "get_agenda": ["Checking your calendar."],
            "unread_summary": ["Checking your inbox."],
            "search_mail": ["Searching your mail."],
            "convert_currency": ["Checking the rate."],
            "play_youtube": ["Finding it on YouTube."],
            "get_briefing": ["Let me put today's news together. It takes a moment."],
            "fetch__fetch": ["Let me read that page."],
            "windows__Snapshot": ["Looking at the screen."],
            "windows__App": ["Opening it."],}
# where speaking stops: "Sources" on its own line (the briefing) or "Sources: ..." in an answer
SOURCES = re.compile(r"^\W*Sources?\s*(:|$)", re.M | re.I)
STILL_WORKING = ["Still looking.", "Still on it.", "Almost there."]
STATUS_GAP = 12                # seconds between two status lines, so it doesn't chatter
MIN_WAIT_TO_SAY = 5            # a rate-limit wait shorter than this isn't worth announcing

def split_long(sentence, max_len=PIECE_CHARS):
    """Split a long sentence at commas/semicolons, so a piece is never too long to make in time."""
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
_announcing = None                   # the Speaker of the reminder being said, so the wake word can stop it

speak_lock = threading.Lock()        

def say_now(text):
    global _announcing
    with speak_lock:
        speaker = _announcing = Speaker(on_start=show_sentence)
        speaker.say(text)
        speaker.finish()
        _announcing = None
        if not busy.is_set():
            orb_signal.send("idle")

def stop_on_wakeword(speaker, done):
    """Runs while an answer is being prepared and spoken: saying the wake word silences it."""
    try:
        if heard_while_speaking(done, ignore=lambda: "spartacus" in speaker.saying.lower()):
            speaker.stop()
    except Exception as e:               # no microphone: just can't be interrupted
        print(f"  (can't listen while speaking: {type(e).__name__}: {e})", flush=True)

# reminders and timers: spoken when nothing else is going on, otherwise right after the conversation ends
busy = threading.Event()             # set while a conversation is going on
held_alerts = []                     # items that came due during a conversation
alert_lock = threading.Lock()

def alert(items):
    """Called from the reminder thread whenever a timer or reminder comes due."""
    print("[reminder]", reminders.announcement(items), flush=True)
    telegram_bot.notify(reminders.announcement(items))          # also to the phone
    with alert_lock:
        if busy.is_set():
            held_alerts.extend(items)
            return
    say_now(reminders.announcement(items))

held_meetings = []                   

def alert_meeting(item):
    """Called from the calendar thread when an event is about to start."""
    line = proactive.meeting_line(item)
    print("[meeting]", line, flush=True)
    telegram_bot.notify(line)                                    # also to the phone
    with alert_lock:
        if busy.is_set():
            held_meetings.append(item)
            return
    if line:
        say_now(line)

def stream_and_speak(pieces):
    """Speak each sentence as soon as it's generated, printing it as it starts playing, and stop
    speaking at a "Sources" heading (URLs aren't worth reading aloud).
    Saying the wake word meanwhile stops it.
    Returns (full text, time the model's first text arrived, time the first sentence started playing,
    whether the wake word cut it off)."""
    speaker = Speaker(on_start=show_sentence)
    done = threading.Event()
    listener = threading.Thread(target=stop_on_wakeword, args=(speaker, done), daemon=True)
    listener.start()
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
            if value not in FILLERS or (value == "get_briefing" and os.path.exists(briefing_path())):
                return                   # (a saved briefing is instant: nothing to wait for)
            if not last_status:
                line = random.choice(FILLERS[value])
            elif now - last_status >= STATUS_GAP:
                line = random.choice(STILL_WORKING)
            else:
                return
        elif kind == "step":
            line = value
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
        m = SOURCES.search(sentence)
        if m:
            sentence, speaking = sentence[:m.start()], False
        sentence = clean(sentence)       # before splitting: "(source 1, 2)" can't be recognised in halves
        for part in (split_long(sentence) if said_any else split_first(sentence)):
            speaker.say(part)            # returns at once: synthesis and playback run in the background
            said_any = True

    set_status_handler(on_status)
    try:
        for piece in pieces:
            first_text_at = first_text_at or time.time()
            buf += re.sub(r"(?<=[a-z][.!?])(?=[A-Z])", " ", piece)     # "guidelines.Is there" is two sentences
            full += piece
            if speaker.stopped.is_set():
                break
            # a sentence ends at . ! or ? followed by a space; the end of the buffer doesn't count,
            # since a piece can end mid-number ("20." of "20.6") -- the last sentence is said below
            while (m := re.search(r"(.+?[.!?])\s", buf, re.S)):
                say(m.group(1)); buf = buf[m.end():]
        say(buf)
    finally:
        set_status_handler(None)
        pieces.close()                   # interrupted: end what was still being prepared
        speaker.finish()                 # wait until everything queued has been spoken
        done.set()
        listener.join()                  # the microphone is free again before the next recording
    return full, first_text_at, speaker.first_audio_at, speaker.stopped.is_set()

def answer(chat, text, t1, t2):
    """Speak the answer to one request (the briefing, or the chat's reply). True if you cut it off."""
    confirm.new_turn(text)          # lets tools check that the user really said yes
    try:
        if BRIEFING_REQUEST.match(text):
            embeddings.warm_up()        # the news ranking needs it; it loads while the weather is read
            # always made fresh: it starts speaking within a second, and a saved one can be hours old
            # (or written in an older format)
            reply, text_at, first_at, cut = stream_and_speak(stream_briefing(force=True))
            chat.add_turn(text, reply)      # so follow-ups like "tell me more about the second story" work
            model = "briefing"
        else:
            reply, text_at, first_at, cut = stream_and_speak(chat.send_message_stream(text))
            model = chat.last_model
        if first_at:
            # model = transcript to the model's first text (includes tool calls); voice = making that
            # first piece of speech
            print(f"[timing] {model} | transcribe {t2-t1:.1f}s | model {text_at-t2:.1f}s | "
                  f"voice {first_at-text_at:.1f}s | end of speech to first word {first_at-t1:.1f}s | "
                  f"total {time.time()-t1:.1f}s")
        return cut
    except sd.PortAudioError:
        raise                           # the speaker is gone: handled by the main loop
    except Exception as e:
        print("spartacus: (error)", e)
        say_now("Sorry, something went wrong on my side. Could you ask me again?")   # not silence

def rest_of_sentence(text, threshold, t1):
    """If the sentence stops in the middle, listen for the rest. Returns the text and when you stopped talking."""
    for _ in range(3):
        if not UNFINISHED.search(text):
            break
        print(f"you: {text}  (unfinished: waiting for the rest)")
        orb_signal.send("listening")
        more = record(threshold=threshold, silence_seconds=SILENCE_SECONDS, start_timeout=REST_SECONDS)
        if more is None:
            break
        t1 = time.time()
        try:
            text = re.sub(r"[.…,\s]+$", "", text) + " " + transcribe(more)
        except Exception as e:
            print(f"  (couldn't transcribe the rest: {type(e).__name__})")
            break
    orb_signal.send("thinking")
    return text, t1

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
            meetings, held_meetings[:] = list(held_meetings), []
        if items:
            say_now(reminders.announcement(items))
        for m in meetings:
            line = proactive.meeting_line(m)         # worked out now: "in 9 minutes", or nothing if it's long past
            if line:
                say_now(line)

def _conversation(chat, greeter, since_last: float):
    """Wait for the wake word, then answer requests until you stop talking for FOLLOW_UP_SECONDS
    or say "thanks". since_last: seconds since the previous conversation ended."""
    print(f"waiting for '{WAKE_PHRASE}'...")
    # synthesize the welcome while waiting, so it plays the moment the wake word is heard
    greeter.prepare(short=since_last < FULL_WELCOME_AFTER)
    noise, voice = wait_for_wakeword()
    if speaker := _announcing:
        speaker.stop()
    print(flush=True)
    busy.set()
    orb_signal.send("listening")
    threshold = speech_threshold(noise, voice)
    # "hey spartacus, what's the weather" in one go: no greeting over your words, and they're kept
    lead_in = wakeword.after_wake[2560:]           # without the first 0.16s: the end of the wake word
    if talking(lead_in, threshold):
        print("(you went straight on after the wake word: no greeting)")
    else:
        lead_in = None
        greeter.greet()
    print(f"listening... (pause or press Enter to send)  [background noise {noise:.3f}, "
          f"your voice {voice:.3f}, speech threshold {threshold:.3f}]")
    follow_up = False
    first_words = True
    offered = proactive.should_offer_briefing()      # True once a day, on the first wake-up of the morning
    if offered:
        say_now("Want your briefing?")
        follow_up = True                             # no answer: back to waiting after a few seconds, quietly
    failures = 0                            # transcriptions in a row that failed or came back empty
    noises = 0                              # recordings in a row that were only noise
    while True:
        orb_signal.send("listening")
        warm_up()                           # the voice is ready by the time you've finished talking
        audio = record(threshold=threshold, silence_seconds=SILENCE_SECONDS,
                       start_timeout=FOLLOW_UP_SECONDS if follow_up else None, lead_in=lead_in)
        lead_in = None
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
        if not text and text is not None and (last_recording["noise"]
                                              or last_recording["speech_seconds"] < CLEAR_SPEECH):
            # a door, a cough, the TV: not worth an answer. Keep listening quietly
            noises += 1
            print("(only noise: still listening)")
            if noises >= MAX_NOISES:
                return
            follow_up = True
            continue
        noises = 0
        if not text:
            # you said something it couldn't make out: ask again, instead of going back to the wake word;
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
        text, t1 = rest_of_sentence(text, threshold, t1)
        t2 = max(t2, t1)
        print("you:", text)
        if offered:                         # the answer to "Want your briefing?"
            offered = False
            reply = proactive.offer_reply(text)
            if reply == "yes":
                text = "Give me my briefing."
            elif reply == "no":
                say_now("Okay.")
                follow_up = True
                continue
        if first_words and END_CONVERSATION.match(text) and last_recording["speech_seconds"] < 1.5:
            # right after the wake word, a lone "Thanks." or "Bye." is what Whisper makes of a question
            # it only heard the end of: ask again instead of ending the conversation
            first_words = False
            say_now("Sorry, I didn't catch that. Could you say it again?")
            follow_up = True
            continue
        first_words = False
        if STOP_REQUEST.match(text):
            return                          # stop means stop: no goodbye
        if END_CONVERSATION.match(text):
            greeter.goodbye()
            return
        if answer(chat, text, t1, t2):
            greeter.listening()
        follow_up = True
        print(f"(still listening for {FOLLOW_UP_SECONDS}s: just keep talking, no wake word needed)")

if __name__ == "__main__":
    chat = make_chat(voice=True)
    greeter = Greeter(CONFIG.get("name", "there"), on_start=show_sentence)
    _get_pipeline()                         # load the voice before listening, so the first answer isn't slow
    try:
        open_output()
    except Exception as e:                  # no speaker yet: tried again when there is something to say
        print(f"  (no audio output yet: {e})")
    print(f"Always listening: say '{WAKE_PHRASE}' to start. After each answer, keep talking for a "
          f"follow-up, or say 'thanks' to finish. Say 'briefing' to hear today's briefing. Ctrl+C to quit.")
    print("Google:", "connected" if google.connected() else "not connected (say 'connect my Google account')")
    missed = reminders.pop_due()            # came due while the app was off
    if missed:
        say_now(reminders.announcement(missed, missed=True))
    reminders.start_watcher(alert)
    proactive.start_meeting_watcher(alert_meeting)
    telegram_bot.start(lambda: make_chat(voice=False), busy.is_set)
    last_end = 0.0                          # when the last conversation ended (0: none yet)
    try:
        while True:
            try:
                conversation(chat, greeter, time.time() - last_end)
            except sd.PortAudioError as e:      # the speaker went away in the middle: don't crash
                print(f"  [audio] lost, looking for the devices again ({str(e)[:90]})", flush=True)
                time.sleep(3)
                devices.reset()
            last_end = time.time()
    except KeyboardInterrupt:
        print(chr(10) + "bye")