# Manual test: adaptive wake word and speech threshold

Checks that the wake word and end-of-speech detection keep working across different background
noise and voice volumes (`voice/wakeword.py`, `voice/listen.py`).

## Setup

| Field | Value |
|---|---|
| Date | |
| Tester | |
| Commit / tag | |
| Microphone (built-in / headset / USB) | |
| Mic distance (normal position) | |
| Room | |

Run `python voice_agent.py`. For each scenario, press Enter, say "hey jarvis", then say the test
sentence: **"What's the weather in Sousse today?"**

Copy these from the terminal into the table:

- **Wake tries**: how many times you said "hey jarvis" before `[wake]` triggered.
- **Wake score**: the number in `[wake] 0.62 (mic boost x1.0)`.
- **Boost**: the `x…` value from the same line.
- **Noise, Voice, Threshold**: from the `listening... [background noise …, your voice …, speech threshold …]` line.
- **Stop**: when recording ended. `OK` = about 1s after you finished. `CUT` = cut you off mid-sentence. `LATE` = kept recording well after you finished. `NONE` = "didn't hear anything".
- **Transcript OK**: whether the `you:` line matches what you said (Y / N, and note any wrong words).

## A. Voice volume and distance (quiet room)

| # | Scenario | Wake tries | Wake score | Boost | Noise | Voice | Threshold | Stop | Transcript OK | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | Normal voice, normal distance | | | | | | | | | |
| A2 | Quiet voice (almost a whisper) | | | | | | | | | |
| A3 | Loud voice, close to the mic | | | | | | | | | |
| A4 | Normal voice, 2–3 m from the mic | | | | | | | | | |
| A5 | Normal voice, mid-sentence pause of ~0.5s | | | | | | | | | |

## B. Background noise

| # | Scenario | Wake tries | Wake score | Boost | Noise | Voice | Threshold | Stop | Transcript OK | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| B1 | Fan or AC on | | | | | | | | | |
| B2 | Music playing (no vocals) | | | | | | | | | |
| B3 | TV / video with people talking | | | | | | | | | |
| B4 | Street or window noise | | | | | | | | | |
| B5 | Typing on the keyboard while speaking | | | | | | | | | |

## C. Things that should NOT happen

Leave each one running for the stated time and count the events.

| # | Scenario | Duration | False wakes (`[wake]` with nobody saying it) | Near-misses printed | Notes |
|---|---|---|---|---|---|
| C1 | Silent room, waiting for the wake word | 5 min | | | |
| C2 | Music playing, waiting for the wake word | 5 min | | | |
| C3 | TV / conversation nearby, waiting for the wake word | 5 min | | | |

| # | Scenario | Result (expected: "didn't hear anything", no `you:` line) | Notes |
|---|---|---|---|
| C4 | After the wake word, say nothing; just cough once | | |
| C5 | After the wake word, say nothing; tap the desk / close a door | | |
| C6 | After the wake word, press Enter right away | | |

## D. Results

| Check | Target | Result |
|---|---|---|
| Wake word triggers within 2 tries (A1–A4, B1–B5) | 9 / 9 | |
| Recording stops `OK` (A1–A5, B1–B5) | 10 / 10 | |
| No false wakes in C1–C3 | 0 | |
| Coughs / clicks ignored (C4–C5) | 2 / 2 | |

Overall: PASS / FAIL

## If something fails

| Symptom | Setting to change |
|---|---|
| Wake word needs many tries (scores 0.3–0.4) | lower `threshold` in `wait_for_wakeword` (`voice/wakeword.py`), e.g. 0.35 |
| False wakes in C1–C3 | raise `threshold` to 0.5, or raise `VAD_THRESHOLD` in `voice/wakeword.py` |
| Stop = `CUT` | lower `VAD_SPEECH` in `voice/listen.py` (0.5 → 0.3), or raise `silence_seconds` in `record()` |
| Stop = `LATE` | raise `VAD_SPEECH` (0.5 → 0.7) |
| Stop = `NONE` while you were talking | lower `MIN_THRESHOLD` in `voice/listen.py`, or check that Voice > Noise in the table |
| Boost stays x4.0 and wake scores are still low | the mic is too quiet: raise its input level in Windows sound settings |

## Notes

