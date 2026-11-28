"""Everything the cloud copy has to remember between messages, kept in Firestore:
reminders, the last few exchanges of the chat, and the last Telegram update it handled.
(Cloud Run forgets its memory and files whenever it scales to zero.)"""
import time

_db = None


def db():
    global _db
    if _db is None:
        from google.cloud import firestore
        _db = firestore.Client()
    return _db


# ------------------------------------------------------------------ reminders
def add_reminder(data: dict) -> str:
    _, ref = db().collection("reminders").add(data)
    return ref.id


def pending_reminders() -> list:
    """[(id, {due, text, kind, status, created})] for every pending timer/reminder.
    Filtering by status only, and sorting in Python, avoids needing a Firestore index."""
    from google.cloud.firestore_v1.base_query import FieldFilter
    query = db().collection("reminders").where(filter=FieldFilter("status", "==", "pending"))
    return [(doc.id, doc.to_dict()) for doc in query.stream()]


def update_reminder(rid: str, fields: dict) -> None:
    db().collection("reminders").document(rid).update(fields)


# ------------------------------------------------------------------ chat history
def load_history(chat_id) -> list:
    snap = db().collection("chat").document(str(chat_id)).get()
    turns = (snap.to_dict() or {}).get("turns", []) if snap.exists else []
    return [(t["u"], t["r"]) for t in turns]


def save_history(chat_id, turns: list, keep: int = 6) -> None:
    db().collection("chat").document(str(chat_id)).set(
        {"turns": [{"u": u, "r": r} for u, r in turns[-keep:]], "updated": time.time()})


# ------------------------------------------------------------------ telegram dedupe
def seen_update(update_id: int) -> bool:
    """True if this Telegram update was already handled (Telegram resends when a reply is slow).
    Otherwise records it and returns False."""
    ref = db().collection("state").document("telegram")
    snap = ref.get()
    last = (snap.to_dict() or {}).get("last_update_id", 0) if snap.exists else 0
    if update_id <= last:
        return True
    ref.set({"last_update_id": update_id})
    return False
