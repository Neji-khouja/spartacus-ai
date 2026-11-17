import re
from email.utils import parseaddr
from core.google import service, GoogleNotReady

def _sender(raw: str) -> str:
    m = re.match(r'\s*"?([^"<]*?)"?\s*<', raw)
    return (m.group(1).strip() if m and m.group(1).strip() else raw).strip()

LAST: list = []      # (name, address) of the emails last listed, so 'add the first sender' works

MAX_LIST = 25

def _list(query: str, count: int) -> dict:
    count = max(1, min(int(count), MAX_LIST))
    try:
        svc = service("gmail", "v1")
        res = svc.users().messages().list(userId="me", q=query, maxResults=count).execute()
        ids = res.get("messages", [])
        out = []
        LAST.clear()
        for m in ids:
            msg = svc.users().messages().get(userId="me", id=m["id"], format="metadata",
                                             metadataHeaders=["From", "Subject"]).execute()
            h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
            LAST.append(parseaddr(h.get("From", "")))
            out.append({"from": _sender(h.get("From", "?")), "subject": h.get("Subject", "(no subject)"),
                        "snippet": msg.get("snippet", "")[:120]})
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't read the mail: {type(e).__name__}"}
    if not out:
        return {"emails": [], "note": "No matching emails."}
    found = {"count": len(out), "emails": out}
    if res.get("nextPageToken"):
        found["note"] = f"There are more than {len(out)} matching emails; these are the newest."
    return found

def unread_summary(count: int = 5) -> dict:
    """The newest unread emails in the inbox: sender, subject and a short snippet. Read only; use for
    'any new emails', 'what's in my inbox'."""
    return _list("is:unread in:inbox", count)

def search_mail(query: str, count: int = 5) -> dict:
    """Search the user's email with Gmail search words (e.g. 'from:amazon', 'subject:invoice', 'internship',
    'after:2026-11-08 before:2026-11-10'). Returns sender, subject and a short snippet. Read only.
    count: up to 25; use 25 when the user asks for all emails of a day."""
    found = _list(query, count)
    words = [w for w in re.findall(r"\w+", query) if len(w) >= 3]
    if not found.get("emails") and ":" not in query and len(words) > 1:
        # speech recognition misspells names ("Muhammad" for "Mohamed"): Gmail only
        # matches whole words, so try any one of the words, which finds the last name
        found = _list("(" + " OR ".join(words) + ")", count)
        if found.get("emails"):
            found["note"] = f"Nothing matched '{query}' exactly; these match some of its words."
    return found