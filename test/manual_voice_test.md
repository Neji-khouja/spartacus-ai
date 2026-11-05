# Manual test: adaptive wake word and speech threshold

Checks that the wake word and end-of-speech detection keep working across different background
noise and voice volumes (`voice/wakeword.py`, `voice/listen.py`).

## Setup

| Field | Value |
|---|---|
| Date | 04/11/2026 (café), 05/11/2026 (home) |
| Tester | Neji Khouja |
| Commit / tag | uncommited, after tag1 |
| Microphone (built-in / headset / USB) | built-in |
| Mic distance (normal position) | 50cm laptop on the table |
| Room | 04/11: moderately loud coffee shop (TV, people talking). 05/11: home |

Run `python voice_agent.py` (it starts listening right away). For each scenario, wait for
`waiting for 'hey spartacus'...`, say the wake word, then say the test sentence: **"What's the weather in Sousse today?"**

Copy these from the terminal into the table:

- **Wake tries**: how many times you said the wake word before `[wake]` triggered.
- **Wake score**: the number in `[wake] 0.62 (mic boost x1.0)`.
- **Boost**: the `x…` value from the same line.
- **Noise, Voice, Threshold**: from the `listening... [background noise …, your voice …, speech threshold …]` line.
- **Stop**: when recording ended. `OK` = about 1s after you finished. `CUT` = cut you off mid-sentence. `LATE` = kept recording well after you finished. `NONE` = "didn't hear anything". `OTHER` = recorded someone else's voice instead of yours (or as well as yours).
- **Transcript OK**: whether the `you:` line matches what you said (Y / N, and note any wrong words).

## A. Voice volume and distance (quiet room)

| # | Scenario | Wake tries | Wake score | Boost | Noise | Voice | Threshold | Stop | Transcript OK | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | Normal voice, normal distance | 1 | 0.93 | x3.0 | 0.002 | 0.065 | 0.012 | OK | Y | Home. 6.3s to first word. In the follow-up a 0.2s sound was ignored ("only 0.2s of speech"), correct. |
| A2 | Quiet voice (almost a whisper) | 1 | 0.99 | x3.4 | 0.000 | 0.069 | 0.003 | OK | Y | Home. Auto boost went up to x3.4. 7.9s to first word. |
| A3 | Loud voice, close to the mic | 1 | 0.92 | x1.3 | 0.002 | 0.187 | 0.021 | OK | Y | Home. Boost dropped to x1.3 for the loud voice. Slow: transcription 12.1s, Gemini timed out, 65.5s to first word. Follow-up in Arabic came out as "Tom says." (transcription is set to English only). |
| A4 | Normal voice, 2–3 m from the mic | 1 | 0.50 | x4.0 | 0.003 | 0.032 | 0.010 | OK | N | Home, 3 m. Woke at exactly the threshold with maximum boost. "in Sousse" heard as "and see us"; the agent still used Sousse. After the answer, silence became "Sous-titrage…" and was dropped by the filter. |
| A5 | Normal voice, mid-sentence pause of ~0.5s | 1 | 0.76 | x1.0 | 0.040 | 0.063 | 0.038 | OK | Y | Home. Not cut off at the pause. Transcript "in the Sousse" (extra "the", harmless). Noise 0.040 is high for home: something was making noise. |

## B. Background noise

| # | Scenario | Wake tries | Wake score | Boost | Noise | Voice | Threshold | Stop | Transcript OK | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| B1 | Fan or AC on | – | – | – | – | – | – | – | – | Not run: no fan or AC. |
| B2 | Music playing (no vocals) | 2 | 0.95 | x1.0 | 0.042 | 0.155 | 0.081 | OK | Y | Home. Try 1 woke (0.69) but the transcript was "Thank you.", which ended the conversation: if I didn't say it, Whisper made it up from the music. Try 2 worked. Gemini timed out, 32.9s to first word. |
| B3 | TV / video with people talking | 3 | 0.99 | x1.0 | 0.050 | 0.121 | 0.072 | OTHER | N | Café. Had to raise my voice to wake it (near-misses 0.31, 0.47). Picked up "I can't believe it." from someone nearby before I spoke. |
| B4 | Street or window noise | | | | | | | | | |
| B5 | Typing on the keyboard while speaking | 2 | 0.61 | x1.0 | 0.039 | 0.151 | 0.077 | OK | Y | Café. One near-miss (0.23). 21.1s to first word (Gemini 503, Groq answered). |

## C. Things that should NOT happen

Leave each one running for the stated time and count the events.

| # | Scenario | Duration | False wakes (`[wake]` with nobody saying it) | Near-misses (count, highest score) | Notes |
|---|---|---|---|---|---|
| C1 | Silent room, waiting for the wake word | 5 min (19:25–19:30) | 0 | 0 | Home. Passed. The auto boost rose to x2.9 in the silence, still no triggers. |
| C2 | Music playing, waiting for the wake word | 5 min | 1 | 1, highest 0.20 | Home, instrumental music only (no singing). Failed: the music triggered a wake at 0.96 after about 4 min. Whisper then made up "Sous-titrage ST' 501", which the filter dropped. |
| C3 | TV / conversation nearby, waiting for the wake word | 5 min(22:26–22:31) | 0|0 | Passed. Noise around 0.054, wake score stayed at 0.00 the whole time.|
| C7 | You talking normally (to someone, or on the phone), never saying the wake word | 5 min(22:32–22:37) | 1| 0| Normal talking: no triggers for 4 min. Last minute: made-up rhymes ("slass, toss, kass") triggered it at 0.80. Whisper then turned the noise into "Sous-titrage Société Radio-Canada" and the agent searched for it.|

| # | Scenario | Result (expected: "didn't hear anything", no `you:` line) | Notes |
|---|---|---|---|
| C4 | After the wake word, say nothing; just cough once | 1 / 2 | Café. Try 1: Whisper turned the cough into "Sous-titrage Société Radio-Canada", the filter dropped it (pass). Try 2: the cough became "Svo er hann." (made-up Icelandic), not caught, and the agent answered it (fail). |
| C5 | After the wake word, say nothing; tap the desk / close a door | 2 / 2 | Café. Both taps were recorded; Whisper made up "Sous-titrage ST' 501" and "Sous-titrage Société Radio-Canada", both dropped by the filter. Passed only because of the filter. |
| C6 | After the wake word, press Enter right away | 3 / 3 | Café (04/11): try 1 passed; tries 2–3 unclear because the old message gave no reason. Café retest (05/11): 2 / 2, both "(nothing recorded: Enter pressed before you spoke)". Near-misses while waking: 0.36, 0.42, 0.49. |

## D. Conversation (follow-ups without the wake word)

| # | Scenario | Expected | Result | Notes |
|---|---|---|---|---|
| D1 | First wake of the session | full welcome ("Good evening, Neji. …") | Pass | Café. Every run's first wake got a full welcome, e.g. "Good evening, Neji. What are we doing today?" |
| D2 | After an answer, ask another question within 8s, no wake word | answered, no welcome | Partly, then Pass | Café. Run 1: answered, but the transcript included "Come sit down." from someone nearby; 24.4s to first word. Run 2: "What's the weather like in Sousse today?" answered as a follow-up, clean. |
| D3 | After an answer, stay quiet for 8s | `(going back to waiting for the wake word)` | Partly | Café. Went back to waiting, but because café noise was recorded and Whisper's made-up "Sous-titrage…" was dropped by the filter, not because 8 quiet seconds passed. |
| D4 | Wake again within 30 min of D3 | short acknowledgement ("Yes, Neji?") | Pass | Café. "Back already? What's up?", "Yes, Neji?", "Listening.", "Yes?" |
| D5 | Say "thanks" / "that's all" after an answer | short goodbye, back to waiting | Pass | Café. "Thank you." and "Thanks." both got "Talk soon, Neji." |
| D6 | Say "thanks, and what's the weather tomorrow?" | treated as a question, not a goodbye | Pass | Café. "Thanks. Thank you. What about tomorrow?" was answered as a question, but the weather tool had no forecast for tomorrow (fixed after this test: it now returns 3 days). |

## E. Results

| Check | Target | Result |
|---|---|---|
| Wake word triggers within 2 tries (A1–A4, B1–B5) | 9 / 9 | 6 / 7 run: A1–A4, B2, B5 yes; B3 (café) needed 3. B1, B4: not run |
| Recording stops `OK` (A1–A5, B1–B5) | 10 / 10 | 7 / 8 run: A1–A5, B2, B5 OK; B3 (café) OTHER. B1, B4: not run |
| No false wakes in C1–C3 | 0 | 1: C1 0, C2 1 (music, 0.96), C3 0. Also C7: 1 (rhyming words, 0.80) |
| Coughs / clicks ignored (C4–C5) | 2 / 2 | Café: 3 / 4 tries, all thanks to the Whisper filter |

Overall: PASS / FAIL

## If something fails

| Symptom | Setting to change |
|---|---|
| Wake word needs many tries (scores 0.3–0.4) | lower `wake_threshold` in `config.yaml`, e.g. 0.4 |
| False wakes in C1–C3 | raise `wake_threshold` in `config.yaml` (0.5 → 0.6), or raise `VAD_THRESHOLD` in `voice/wakeword.py` |
| Follow-up picks up other people talking | lower `FOLLOW_UP_SECONDS` in `voice_agent.py`, or end with "thanks" |
| Stop = `CUT` | lower `VAD_SPEECH` in `voice/listen.py` (0.5 → 0.3), or raise `silence_seconds` in `record()` |
| Stop = `LATE` | raise `VAD_SPEECH` (0.5 → 0.7) |
| Stop = `NONE` while you were talking | lower `MIN_THRESHOLD` in `voice/listen.py`, or check that Voice > Noise in the table |
| Boost stays x4.0 and wake scores are still low | the mic is too quiet: raise its input level in Windows sound settings |

## Notes

Café session (04/11):
- Whisper makes up text ("Sous-titrage Société Radio-Canada", "Svo er hann.") from coughs, taps and café noise. A filter now drops the known phrases; unknown ones still get through.
- Real wake scores were often just above 0.5 (0.51, 0.52, 0.58, 0.61) with misses at 0.40 and 0.47: try `wake_threshold: 0.45`, then recheck C1–C3.
- "Sousse" was heard as "suits"; the fallback model then gave Switzerland's weather. Fixed after the test: the agent now knows I live in Sousse.
- "(source: Open-Meteo)" was read aloud. Fixed after the test.
- Gemini: 4.5–9s to first word; with Gemini overloaded or timing out, 6–28s.

Home session (05/11):
- Wake word: 1 try every time, even whispering and at 3 m (at 3 m only just: 0.50 with x4.0 boost).
- The auto boost works as intended: x3–4 for quiet speech or distance, x1.3 for a loud voice close to the mic.
- At 3 m, "Sousse" became "see us": distance hurts transcription more than wake-up.
- Arabic speech is turned into English nonsense ("Tom says.") because transcription is set to English only.
- Groq transcription took 12.1s once (usually 1–2s), and Gemini timed out again (65.5s total).
- Music (B2, C2): music woke it once in 5 minutes, at 0.96, and Whisper made up "Thank you." from it once. Lowering `wake_threshold` would make false wakes more likely; a score of 0.96 can't be fixed with the threshold at all.
- C6 retested in the café on 05/11: the new message gives the reason, and it's always "Enter pressed before you spoke". Working as intended.
