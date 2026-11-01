from core.agent import make_chat
from voice.speak import speak

chat = make_chat()
while True:
    q = input("you> ").strip()
    if not q:
        continue
    if q.lower() in {"exit", "quit"}:
        break
    try:
        reply = chat.send_message(q).text
        print("spartacus>", reply)
        speak(reply)
    except Exception as e:
        print("spartacus> (error)", e)