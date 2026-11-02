import time

from core.agent import make_chat
from voice.listen import record, transcribe
from voice.speak import speak
from voice.speak import _get_pipeline
from voice.wakeword import wait_for_wakeword

chat = make_chat(voice=True)
print("Press Enter, then say 'hey jarvis'. I stop listening when you pause "
      "(or press Enter to stop early). Type q to quit.")

_get_pipeline() 
while True:
    if input("> ").strip().lower() == "q":
        break
    print("say 'hey jarvis'...")
    wait_for_wakeword()
    print("listening... (pause or press Enter to send)")
    audio = record()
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
        reply = chat.send_message(text)
        t3 = time.time()
        print(f"spartacus [{reply.model}]:", reply.text)
        print(f"[timing] transcribe {t2-t1:.1f}s | LLM+tools {t3-t2:.1f}s")
        speak(reply.text)
        print(f"[timing] speak {time.time()-t3:.1f}s")
    except Exception as e:
        print("spartacus: (error)", e)
