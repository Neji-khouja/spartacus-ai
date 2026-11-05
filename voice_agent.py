import re
import time

from core.agent import make_chat
from core.briefing import stream_briefing, SOURCES_HEADING
from voice.listen import record, transcribe, speech_threshold
from voice.speak import Speaker, clean, _get_pipeline
from voice.wakeword import wait_for_wakeword, WAKE_PHRASE
from voice.greetings import Greeter
from core.config import CONFIG

# "briefing" / "brief me", but not "brief me about the stock market": that's a question for the chat
BRIEFING_REQUEST = re.compile(r"\b(briefing|brief me)\b(?!\s+(about|on)\b)", re.I)
# "thanks", "no thanks", "that's all", "never mind", "bye": end the conversation
END_CONVERSATION = re.compile(r"^\W*(no,?\s+)?(thanks|thank you|that's all|that is all|nothing( else)?|"
                              r"never ?mind|stop|bye|goodbye)\W*$", re.I)
FOLLOW_UP_SECONDS = 8          # after an answer, keep listening this long without needing the wake word
FULL_WELCOME_AFTER = 30 * 60   # a full welcome only if the last conversation ended this long ago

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

def show_sentence(sentence):
    print("spartacus:", " ".join(clean(sentence).split()), flush=True)

def stream_and_speak(pieces):
    """Speak each sentence as soon as it's generated, printing it as it starts playing, and stop
    speaking at a "Sources" heading (URLs aren't worth reading aloud).
    Returns (full text, time the first sentence started playing)."""
    speaker = Speaker(on_start=show_sentence)
    buf, full, speaking, carry = "", "", True, ""

    def say(sentence):
        nonlocal speaking, carry
        if not speaking:
            return
        sentence, carry = carry + sentence, ""
        if re.search(r"(^|\n)\s*\d+[.)]$", sentence.strip()):
            carry = sentence + " "       # a list number like "2." belongs with the sentence after it
            return
        m = SOURCES_HEADING.search(sentence)
        if m:
            sentence, speaking = sentence[:m.start()], False
        for part in split_long(sentence):
            speaker.say(part)            # returns at once: synthesis and playback run in the background

    try:
        for piece in pieces:
            buf += piece; full += piece
            # a sentence ends at . ! or ? followed by a space; the end of the buffer doesn't count,
            # since a piece can end mid-number ("20." of "20.6") -- the last sentence is said below
            while (m := re.search(r"(.+?[.!?])\s", buf, re.S)):
                say(m.group(1)); buf = buf[m.end():]
        say(buf)
    finally:
        speaker.finish()                 # wait until everything queued has been spoken
    return full, speaker.first_audio_at

def answer(chat, text, t1, t2):
    """Speak the answer to one request (the briefing, or the chat's reply)."""
    try:
        if BRIEFING_REQUEST.search(text):
            # read the full briefing aloud: today's saved file, or generate it now
            reply, first_at = stream_and_speak(stream_briefing())
            chat.add_turn(text, reply)      # so follow-ups like "tell me more about the second story" work
            model = "briefing"
        else:
            reply, first_at = stream_and_speak(chat.send_message_stream(text))
            model = chat.last_model
        if first_at:
            print(f"[timing] {model} | transcribe {t2-t1:.1f}s | end of speech to first word "
                  f"{first_at-t1:.1f}s | total {time.time()-t1:.1f}s")
    except Exception as e:
        print("spartacus: (error)", e)

def conversation(chat, greeter, since_last: float):
    """Wait for the wake word, then answer requests until you stop talking for FOLLOW_UP_SECONDS
    or say "thanks". since_last: seconds since the previous conversation ended."""
    print(f"waiting for '{WAKE_PHRASE}'...")
    # synthesize the welcome while waiting, so it plays the moment the wake word is heard
    greeter.prepare(short=since_last < FULL_WELCOME_AFTER)
    noise, voice = wait_for_wakeword()
    greeter.greet()
    threshold = speech_threshold(noise, voice)
    print(f"listening... (pause or press Enter to send)  [background noise {noise:.3f}, "
          f"your voice {voice:.3f}, speech threshold {threshold:.3f}]")
    follow_up = False
    while True:
        audio = record(threshold=threshold, start_timeout=FOLLOW_UP_SECONDS if follow_up else None)
        t1 = time.time()                    # record time isn't counted: that's you talking
        if audio is None:
            print("(going back to waiting for the wake word)" if follow_up else "didn't hear anything")
            return
        text = transcribe(audio)
        t2 = time.time()
        print("you:", text)
        if not text:
            return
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
    last_end = 0.0                          # when the last conversation ended (0: none yet)
    try:
        while True:
            conversation(chat, greeter, time.time() - last_end)
            last_end = time.time()
    except KeyboardInterrupt:
        print(chr(10) + "bye")
