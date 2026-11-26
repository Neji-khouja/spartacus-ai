"""A short spoken welcome after the wake word, different each time.

You can't talk until it has been said, so it's a few words at most: warm and fitting the time of day
on the first conversation, a quick "Yes?" kind of answer when you're back soon after the last one.
No LLM call: the next welcome is synthesized in the background while waiting for the wake word."""
import random
import threading
from collections import deque
from datetime import datetime

from voice.speak import _synthesize, play

OPENERS = {
    "morning": ["Morning, {name}.", "Good morning, {name}.", "Hey, good morning.", "Morning! What's up?"],
    "afternoon": ["Hey {name}.", "Afternoon, {name}.", "Hi {name}, what's up?", "Hey, good afternoon."],
    "evening": ["Evening, {name}.", "Hey {name}, good evening.", "Hi {name}, how was your day?"],
    "night": ["Still up, {name}?", "Hey, night owl.", "Can't sleep, {name}?", "Late one, {name}?"],
    "any": ["Yes, {name}?", "Hey {name}!", "There you are, {name}.", "What's up, {name}?",
            "Good to hear you, {name}.", "Yes? I'm all ears.", "Hi {name}, I'm listening."],
    "monday": ["Happy Monday, {name}."],
    "friday": ["Happy Friday, {name}!"],
    "weekend": ["Happy weekend, {name}."],
}
# when you come back soon after the last conversation
ACKS = ["Yes?", "Yes, {name}?", "Yeah?", "I'm here.", "Go ahead.", "What's up?", "Yes, I'm listening.",
        "Back already?", "What else, {name}?", "Tell me.", "Sure, go ahead.", "Yes, what is it?"]
# when you cut an answer off with the wake word
LISTENING = ["Yes?", "Yeah?", "Go ahead.", "I'm listening.", "Sorry, go ahead.", "Yes, {name}?"]
# when you end a conversation with "thanks" or "that's all"
BYES = ["Anytime, {name}.", "Happy to help.", "You got it.", "Talk soon, {name}.", "Sure thing.",
        "Any time.", "Glad I could help, {name}."]

def _part_of_day(hour: int) -> str:
    return ("night" if hour < 5 or hour >= 23 else "morning" if hour < 12
            else "afternoon" if hour < 18 else "evening")

class Greeter:
    """greeter.prepare() while waiting for the wake word, greeter.greet() once it's heard.
    greeter.goodbye() when you end the conversation, greeter.listening() when you interrupt an answer."""

    def __init__(self, name: str, voice: str = "af_heart", on_start=None):
        self.name, self.voice, self.on_start = name, voice, on_start
        self._recent = deque(maxlen=6)          # parts used lately, so they don't come back soon
        self._next = None                        # (part of day, text, audio) ready to play
        self._neutral = None                     # (text, audio) that fits any time of day
        self._thread = None
        self._short = False

    def _choose(self, options: list[str]) -> str:
        choice = random.choice([o for o in options if o not in self._recent] or options)
        self._recent.append(choice)
        return choice

    def _pick(self, part: str, now: datetime) -> str:
        openers = OPENERS[part] + OPENERS["any"]
        day = now.strftime("%A").lower()
        if part != "night":
            openers += OPENERS.get(day, []) + (OPENERS["weekend"] if now.weekday() >= 5 else [])
        return self._choose(openers).format(name=self.name)

    def _make(self, short: bool):
        now = datetime.now()
        part = _part_of_day(now.hour)
        text = self._choose(ACKS).format(name=self.name) if short else self._pick(part, now)
        self._next = (part, text, _synthesize(text, self.voice))
        if self._neutral is None:
            text = f"Yes, {self.name}?"
            self._neutral = (text, _synthesize(text, self.voice))

    def prepare(self, short: bool = False):
        """Start synthesizing the next welcome in the background. short: a quick "Yes?" kind instead."""
        self._short = short
        self._thread = threading.Thread(target=self._make, args=(short,), daemon=True)
        self._thread.start()

    def greet(self):
        """Speak the prepared welcome (blocks until it has finished playing)."""
        if self._thread:
            self._thread.join()
        if not self._next:
            self._make(self._short)
        part, text, audio = self._next
        if part != _part_of_day(datetime.now().hour):
            text, audio = self._neutral          # "Good morning" made hours ago: don't wait for a new one
        self._next = None
        self._play(text, audio)

    def goodbye(self):
        text = self._choose(BYES).format(name=self.name)
        self._play(text, _synthesize(text, self.voice))

    def listening(self):
        """After you cut an answer off with the wake word: a word so you know it's listening again."""
        text = self._choose(LISTENING).format(name=self.name)
        self._play(text, _synthesize(text, self.voice))

    def _play(self, text, audio):
        if self.on_start:
            self.on_start(text)
        if audio is not None:
            play(audio)
