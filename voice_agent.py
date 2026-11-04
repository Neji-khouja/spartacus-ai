import re
import time

from core.agent import make_chat
from core.briefing import stream_briefing, SOURCES_HEADING
from voice.listen import record, transcribe, speech_threshold
from voice.speak import Speaker, clean, _get_pipeline
from voice.wakeword import wait_for_wakeword

# "briefing" / "brief me", but not "brief me about the stock market": that's a question for the chat
BRIEFING_REQUEST = re.compile(r"\b(briefing|brief me)\b(?!\s+(about|on)\b)", re.I)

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

if __name__ == "__main__":
    chat = make_chat(voice=True)
    print("Press Enter, then say 'hey jarvis'. I stop listening when you pause "
          "(or press Enter to stop early). Say 'briefing' to hear today's briefing. Type q to quit.")

    _get_pipeline()
    while True:
        if input("> ").strip().lower() == "q":
            break
        print("say 'hey jarvis'...")
        noise, voice = wait_for_wakeword()
        threshold = speech_threshold(noise, voice)
        print(f"listening... (pause or press Enter to send)  [background noise {noise:.3f}, "
              f"your voice {voice:.3f}, speech threshold {threshold:.3f}]")
        audio = record(threshold=threshold)
        t1 = time.time()                    # record time isn't counted: that's you talking
        if audio is None:
            print("didn't hear anything")
            continue
        text = transcribe(audio)
        t2 = time.time()
        print("you:", text)
        if not text:
            continue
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
