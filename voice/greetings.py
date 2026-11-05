"""A short spoken welcome after the wake word, different each time.

Built from parts (an opener that fits the time of day or day of the week, then a question), so there
are hundreds of combinations without an LLM call: the welcome has to play the moment you wake it.
The next welcome is synthesized in the background while waiting for the wake word."""
import random
import threading
from collections import deque
from datetime import datetime

import sounddevice as sd

from voice.speak import _synthesize

OPENERS = {
    "morning": ["Good morning, {name}!", "Morning, {name}.", "Rise and shine, {name}.",
                "Top of the morning, {name}.", "Good morning, {name}, coffee first or questions first?",
                "Morning, {name}, the day is still fresh."],
    "afternoon": ["Good afternoon, {name}.", "Hey {name}, how's the afternoon treating you?",
                  "Afternoon, {name}.", "There you are, {name}.",
                  "Afternoon, {name}, halfway through the day already."],
    "evening": ["Good evening, {name}.", "Evening, {name}, winding down or just getting started?",
                "Hey {name}, I hope the day was kind to you.", "Evening, {name}."],
    "night": ["Still up, {name}? Me too.", "Burning the midnight oil, {name}?",
              "Late night, {name}? I'm wide awake.", "Hello, night owl."],
    "any": ["Hey {name}!", "At your service, {name}.", "Spartacus here, {name}.",
            "Ready when you are, {name}.", "Yes, {name}?", "Reporting for duty, {name}.",
            "{name}! Good to hear you.", "Hello, {name}.", "Here I am, {name}."],
    "monday": ["Happy Monday, {name}, let's make it a good week."],
    "friday": ["It's Friday, {name}, almost there."],
    "weekend": ["Enjoying the weekend, {name}?", "Weekend mode, {name}?"],
}
# openers that already ask something don't get one of these after them
CLOSERS = ["What can I do for you?", "What's on your mind?", "How can I help?", "What do you need?",
           "I'm listening.", "Go ahead.", "What are we doing today?", "Ask me anything."]
# when you come back soon after the last conversation, a full welcome again would be too much
ACKS = ["Yes, {name}?", "I'm here.", "Go ahead, {name}.", "What else, {name}?", "Listening.",
        "Back already? What's up?", "Yes?"]
# when you end a conversation with "thanks" or "that's all"
BYES = ["Anytime, {name}.", "Happy to help.", "You got it.", "Talk soon, {name}.", "Sure thing.",
        "Any time.", "Glad I could help, {name}."]

def _part_of_day(hour: int) -> str:
    return ("night" if hour < 5 or hour >= 23 else "morning" if hour < 12
            else "afternoon" if hour < 18 else "evening")

class Greeter:
    """greeter.prepare() while waiting for the wake word, greeter.greet() once it's heard.
    greeter.goodbye() when you end the conversation."""

    def __init__(self, name: str, voice: str = "af_heart", on_start=None):
        self.name, self.voice, self.on_start = name, voice, on_start
        self._recent = deque(maxlen=6)          # parts used lately, so they don't come back soon
        self._next = None                        # (part of day, text, audio) ready to play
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
        text = self._choose(openers).format(name=self.name)
        if not text.endswith("?"):
            text += " " + self._choose(CLOSERS)
        return text

    def _make(self, short: bool):
        now = datetime.now()
        part = _part_of_day(now.hour)
        text = self._choose(ACKS).format(name=self.name) if short else self._pick(part, now)
        self._next = (part, text, _synthesize(text, self.voice))

    def prepare(self, short: bool = False):
        """Start synthesizing the next welcome in the background. short: a quick "Yes?" instead."""
        self._short = short
        self._thread = threading.Thread(target=self._make, args=(short,), daemon=True)
        self._thread.start()

    def greet(self):
        """Speak the prepared welcome (blocks until it has finished playing)."""
        if self._thread:
            self._thread.join()
        if not self._next or self._next[0] != _part_of_day(datetime.now().hour):
            self._make(self._short)              # nothing ready, or it was made for another time of day
        _, text, audio = self._next
        self._next = None
        self._play(text, audio)

    def goodbye(self):
        text = self._choose(BYES).format(name=self.name)
        self._play(text, _synthesize(text, self.voice))

    def _play(self, text, audio):
        if self.on_start:
            self.on_start(text)
        if audio is not None:
            sd.play(audio, 24000)
            sd.wait()
