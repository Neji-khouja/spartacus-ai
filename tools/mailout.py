"""Write emails: draft with attachments from approved folders, send only after a spoken yes."""
import base64
import difflib
import mimetypes
import os
from email.message import EmailMessage
from datetime import datetime, timezone
from core import confirm
from core.config import CONFIG
from core.google import service, GoogleNotReady
from tools.contacts import resolve
import time
import sqlite3
import threading
import json
import time
MAX_BYTES = 24 * 1024 * 1024
_HOME = os.path.expanduser("~")
_SUMMARY: dict = {}         # draft_id -> what to read back
_LAST_SENT: dict = {}       # id of the last email sent, for 'did it send?'



_SEND_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "email_send_state.sqlite3",
)

_SEND_LOCK = threading.Lock()


def _send_db():
    os.makedirs(os.path.dirname(_SEND_DB), exist_ok=True)
    conn = sqlite3.connect(_SEND_DB, timeout=10)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS email_sends (
            draft_id TEXT PRIMARY KEY,
            summary TEXT,
            status TEXT NOT NULL,
            updated_at REAL NOT NULL,
            error TEXT,
            metadata TEXT
        )
    """)

    # Upgrade the earlier version of the table if it already exists.
    columns = {
        row[1] for row in conn.execute(
            "PRAGMA table_info(email_sends)"
        ).fetchall()
    }

    if "metadata" not in columns:
        conn.execute("ALTER TABLE email_sends ADD COLUMN metadata TEXT")

    return conn


def _set_send_state(draft_id, summary, status, error=None, metadata=None):
    with _SEND_LOCK:
        conn = _send_db()
        try:
            conn.execute("""
                INSERT INTO email_sends
                    (draft_id, summary, status, updated_at, error, metadata)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(draft_id) DO UPDATE SET
                    summary = excluded.summary,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    error = excluded.error,
                    metadata = COALESCE(excluded.metadata, email_sends.metadata)
            """, (
                draft_id,
                summary,
                status,
                time.time(),
                error,
                json.dumps(metadata) if metadata is not None else None,
            ))
            conn.commit()
        finally:
            conn.close()


def get_send_status(draft_id: str = ""):
    """Whether an email was really sent: checks the recorded status and, if it's uncertain, Gmail's
    Sent folder. Leave draft_id empty for the last email written."""
    draft_id = draft_id or _CURRENT.get("id", "") or _LAST_SENT.get("id", "")
    conn = _send_db()
    try:
        row = conn.execute("""
            SELECT summary, status, updated_at, error, metadata
            FROM email_sends
            WHERE draft_id = ?
        """, (draft_id,)).fetchone()
    finally:
        conn.close()

    if not row:
        return {
            "status": "not_found",
            "message": "No recorded send attempt exists for this draft."
        }

    summary, status, updated_at, error, raw_metadata = row
    metadata = json.loads(raw_metadata) if raw_metadata else None

    if status in ("sending", "unknown"):
        if not metadata:
            return {
                "status": "unknown",
                "summary": summary,
                "message": (
                    "This send attempt has no saved verification metadata. "
                    "Check Gmail manually. Do not send it again yet."
                ),
            }

        try:
            result = _find_sent_message(metadata, updated_at)

            if result.get("sent"):
                _set_send_state(draft_id, summary, "sent")
                return {
                    "status": "sent",
                    "summary": summary,
                    "message": "Verified in Gmail's Sent folder."
                }

        except Exception as exc:
            return {
                "status": "unknown",
                "summary": summary,
                "message": (
                    f"Gmail verification failed: {type(exc).__name__}. "
                    "Check the Sent folder manually."
                ),
            }

        return {
            "status": "unknown",
            "summary": summary,
            "message": (
                "No matching sent message was found. This does not prove "
                "the email was not sent. Do not retry automatically."
            ),
        }

    return {
        "draft_id": draft_id,
        "summary": summary,
        "status": status,
        "updated_at": updated_at,
        "error": error,
    }


def _dirs() -> list:
    wanted = CONFIG.get("attach_dirs") or [os.path.join(_HOME, p) for p in (
        "Documents", "Desktop", "Downloads", "OneDrive/Documents", "OneDrive/Desktop")]
    return [d for d in (os.path.expanduser(str(x)) for x in wanted) if os.path.isdir(d)]

def _search(name: str) -> list:
    n = name.lower().strip()
    exact, close = [], []
    for root in _dirs():
        base = root.rstrip(os.sep).count(os.sep)
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if not d.startswith((".", "$", "node_modules", "__pycache__", "venv"))]
            if dp.count(os.sep) - base >= 4:
                dn[:] = []
            for f in fn:
                stem = os.path.splitext(f)[0].lower()
                path = os.path.join(dp, f)
                if n in f.lower():
                    exact.append(path)
                elif difflib.SequenceMatcher(None, n, stem).ratio() >= 0.75:
                    close.append(path)
    pool = exact or close
    return sorted(set(pool), key=lambda p: -os.path.getmtime(p))[:5]

def find_file(name: str) -> dict:
    """Find a file on this computer by part of its name, in the user's approved folders (newest first)."""
    hits = _search(name)
    if not hits:
        return {"error": f"No file matching '{name}' in the approved folders."}
    return {"matches": [f"{os.path.basename(p)} (in {os.path.basename(os.path.dirname(p))})" for p in hits]}

# The email being written. Kept here, not in the model's memory: chat history keeps only the
# text of each turn, so the model used to lose the draft id and make a new draft for every change.
_CURRENT: dict = {}


def _attach(msg: EmailMessage, attachments: list) -> tuple:
    """Add files (names, found in the approved folders) to msg. -> (file names, error dict or None)"""
    names, total = [], 0
    for part in attachments:
        hits = _search(part)
        if not hits:
            return names, {"error": f"I couldn't find a file called '{part}'."}
        if len(hits) > 1 and not any(os.path.basename(h).lower() == part.lower() for h in hits):
            return names, {"error": f"More than one file matches '{part}': ask which one.",
                           "candidates": [f"{os.path.basename(p)} (in {os.path.basename(os.path.dirname(p))})"
                                          for p in hits]}
        path = next((h for h in hits if os.path.basename(h).lower() == part.lower()), hits[0])
        total += os.path.getsize(path)
        if total > MAX_BYTES:
            return names, {"error": "The attachments are over Gmail's 25 MB limit."}
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        main, sub = ctype.split("/", 1)
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype=main, subtype=sub, filename=os.path.basename(path))
        names.append(os.path.basename(path))
    return names, None


def _raw(d: dict) -> tuple:
    """The Gmail 'raw' message for a draft dict -> (raw, attachment names, error or None)."""
    msg = EmailMessage()
    msg["To"], msg["Subject"] = d["addr"], d["subject"]
    msg.set_content(d["body"])
    names, err = _attach(msg, d["attachments"])
    return base64.urlsafe_b64encode(msg.as_bytes()).decode(), names, err


def _summary(d: dict) -> str:
    # the address it found, not just the name you said: names are matched loosely, so you can
    # catch a wrong person before saying yes
    return (f"To {d['to']} at {d['addr']}, subject '{d['subject']}', {len(d['body'].split())} words"
            + (f", attaching {', '.join(d['files'])}" if d["files"] else ""))


def active_task() -> str:
    """One line about the email being written, added to the model's instructions: the turn that
    started it may be older than the history the model still sees."""
    if not _CURRENT:
        return ""
    return (f"An email is being written and hasn't been sent: {_summary(_CURRENT)}. "
            f"Use update_draft, show_draft or send_draft for it.")


def _ready(d: dict) -> dict:
    """Remember d as the current draft and ask to send it: the "send it?" question that follows
    is the confirmation, so a yes right after it sends (without this, send_draft asked again)."""
    global _CURRENT
    _CURRENT = d
    summary = _summary(d)
    _SUMMARY[d["id"]] = summary
    confirm.gate(f"send:{d['id']}", summary)
    return {"draft_id": d["id"], "summary": summary, "body": d["body"],
            "next": "Read the summary to the user word for word, including the address, and ask if you "
                    "should send it. For changes, call update_draft."}


def _names(attachments: str) -> list:
    return [a.strip() for a in (attachments or "").split(",") if a.strip()]


def draft_email(to: str, subject: str, body: str, attachments: str = "") -> dict:
    """Start an email draft; nothing is sent. 'to' is a name or address, 'attachments' comma-separated file
    names. To change it later use update_draft. Read the summary out; send_draft only after a yes."""
    addr, err = resolve(to)
    if err:
        return err
    d = {"to": to, "addr": addr, "subject": subject, "body": body, "attachments": _names(attachments)}
    raw, d["files"], err = _raw(d)
    if err:
        return err
    try:
        d["id"] = service("gmail", "v1").users().drafts().create(
            userId="me", body={"message": {"raw": raw}}).execute()["id"]
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't create the draft: {type(e).__name__}"}
    return _ready(d)


def update_draft(to: str = "", subject: str = "", body: str = "", attachments: str = "") -> dict:
    """Edit the email being written; pass only what changes. 'attachments' is the full new list of file
    names, or 'none' to remove all."""
    if not _CURRENT:
        return {"error": "There is no email being written. Use draft_email to start one."}
    d = dict(_CURRENT)
    if to.strip() and to.strip().lower() != d["to"].lower():
        addr, err = resolve(to)
        if err:
            return err
        d["to"], d["addr"] = to, addr
    d["subject"] = subject.strip() or d["subject"]
    d["body"] = body.strip() or d["body"]
    if attachments.strip():
        d["attachments"] = [] if attachments.strip().lower() == "none" else _names(attachments)
    raw, d["files"], err = _raw(d)
    if err:
        return err
    try:
        service("gmail", "v1").users().drafts().update(
            userId="me", id=d["id"], body={"id": d["id"], "message": {"raw": raw}}).execute()
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't update the draft: {type(e).__name__}"}
    return _ready(d)


def show_draft() -> dict:
    """What the email being written says right now: recipient, address, subject, body and attachments."""
    if not _CURRENT:
        return {"note": "There is no email being written."}
    return {k: _CURRENT[k] for k in ("to", "addr", "subject", "body", "files")}


def delete_draft() -> dict:
    """Throw away the email being written. Needs the user's spoken yes: the first call returns a summary."""
    global _CURRENT
    if not _CURRENT:
        return {"note": "There is no email being written."}
    held = confirm.gate(f"delete-draft:{_CURRENT['id']}", "Delete the draft " + _summary(_CURRENT))
    if held:
        return held
    try:
        service("gmail", "v1").users().drafts().delete(userId="me", id=_CURRENT["id"]).execute()
    except Exception as e:
        return {"error": f"Couldn't delete the draft: {type(e).__name__}"}
    _SUMMARY.pop(_CURRENT["id"], None)
    _CURRENT = {}
    return {"deleted": True}


def send_draft(draft_id: str = "") -> dict:
    """Send the email being written (or the draft with this id). The user must have said yes to its
    summary: otherwise this returns the summary to read out, and nothing is sent."""
    global _CURRENT
    draft_id = draft_id or _CURRENT.get("id", "")
    if not draft_id:
        return {"error": "There is no email being written."}
    summary = _SUMMARY.get(draft_id, "the email")

    previous = get_send_status(draft_id)
    previous_status = previous.get("status")

    if previous_status == "sent":
        return {
            "status": "sent",
            "message": "This email has already been sent and verified."
        }

    if previous_status in ("sending", "unknown"):
        return {
            "status": "unknown",
            "message": (
                "A previous send attempt has an uncertain result. "
                "Check its status before attempting another send."
            )
        }

    if previous_status == "failed":
        return {
            "status": "failed",
            "message": (
                "The previous attempt was marked failed. Review Gmail "
                "and the draft before requesting another attempt."
            )
        }

    held = confirm.gate(f"send:{draft_id}", summary)
    if held:
        return held

    try:
        metadata = _draft_metadata(draft_id)
    except Exception as exc:
        return {
            "error": (
                "I couldn't read the draft metadata, so I did not attempt "
                f"to send it: {type(exc).__name__}."
            )
        }

    started_at = time.time()

    _set_send_state(
        draft_id,
        summary,
        "sending",
        metadata=metadata,
    )

    try:
        service("gmail", "v1").users().drafts().send(
            userId="me",
            body={"id": draft_id},
        ).execute()

    except Exception as exc:
        # The send response is uncertain. Verify against Gmail.
        _set_send_state(
            draft_id,
            summary,
            "unknown",
            error=f"{type(exc).__name__}: {exc}",
            metadata=metadata,
        )

        try:
            time.sleep(2)
            result = _find_sent_message(metadata, started_at)

            if result.get("sent"):
                _set_send_state(draft_id, summary, "sent")
                _SUMMARY.pop(draft_id, None)

                return {
                    "status": "sent",
                    "message": "Gmail confirms the email was sent."
                }

        except Exception as verify_exc:
            return {
                "status": "unknown",
                "message": (
                    "The send request failed and Gmail verification also "
                    f"failed ({type(verify_exc).__name__}). Check Sent "
                    "before retrying."
                )
            }

        return {
            "status": "unknown",
            "message": (
                "I couldn't confirm whether Gmail sent the email. "
                "Check Sent before trying again."
            )
        }

    _set_send_state(draft_id, summary, "sent")
    _SUMMARY.pop(draft_id, None)
    _LAST_SENT["id"] = draft_id
    if _CURRENT.get("id") == draft_id:
        _CURRENT = {}

    return {
        "status": "sent",
        "message": "Gmail accepted the email and confirmed the send request."
    }

def _draft_metadata(draft_id: str) -> dict:
    """Read identifying headers from a Gmail draft before sending."""
    draft = service("gmail", "v1").users().drafts().get(
        userId="me",
        id=draft_id,
        format="full",
    ).execute()

    payload = draft.get("message", {}).get("payload", {})
    headers = {
        h["name"].lower(): h["value"]
        for h in payload.get("headers", [])
    }

    return {
        "message_id": headers.get("message-id", "").strip(),
        "to": headers.get("to", "").strip(),
        "subject": headers.get("subject", "").strip(),
    }


def _find_sent_message(metadata: dict, after_timestamp: float) -> dict:
    """
    Search Gmail Sent for the original message.
    Returns sent=True only when a matching message is found.
    """
    gmail = service("gmail", "v1")

    message_id = metadata.get("message_id", "").strip()

    if message_id:
        # Gmail search uses the RFC Message-ID without angle brackets.
        clean_id = message_id.strip("<>")
        query = f"in:sent rfc822msgid:{clean_id}"
    else:
        # We cannot prove identity using the subject alone.
        # This search is only a candidate lookup; headers must match.
        recipient = metadata.get("to", "").strip()
        subject = metadata.get("subject", "").strip()

        if not recipient or not subject:
            return {"sent": False, "verified": False}

        after = datetime.fromtimestamp(
            after_timestamp, timezone.utc
        ).strftime("%Y/%m/%d")

        query = (
            f"in:sent to:{recipient} "
            f'subject:"{subject}" after:{after}'
        )

    response = gmail.users().messages().list(
        userId="me",
        q=query,
        maxResults=10,
    ).execute()

    matches = response.get("messages", [])

    verified = []

    for item in matches:
        message = gmail.users().messages().get(
            userId="me",
            id=item["id"],
            format="metadata",
            metadataHeaders=["Message-ID", "To", "Subject"],
        ).execute()

        headers = {
            h["name"].lower(): h["value"]
            for h in message.get("payload", {}).get("headers", [])
        }

        found_id = headers.get("message-id", "").strip()
        found_to = headers.get("to", "").strip()
        found_subject = headers.get("subject", "").strip()

        if message_id:
            if found_id.strip("<>").casefold() == message_id.strip("<>").casefold():
                verified.append(item["id"])
        else:
            # Without the original Message-ID, require a unique
            # recipient + subject match. Otherwise remain uncertain.
            if (
                found_to.casefold() == metadata["to"].casefold()
                and found_subject.casefold() == metadata["subject"].casefold()
            ):
                verified.append(item["id"])

    if len(verified) == 1:
        return {
            "sent": True,
            "verified": True,
            "gmail_message_id": verified[0],
        }

    return {
        "sent": False,
        "verified": False,
        "matches": len(verified),
    }
