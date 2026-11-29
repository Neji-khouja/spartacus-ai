import re
from email.utils import parseaddr
from core.google import service, GoogleNotReady

def _sender(raw: str) -> str:
    m = re.match(r'\s*"?([^"<]*?)"?\s*<', raw)
    return (m.group(1).strip() if m and m.group(1).strip() else raw).strip()

LAST: list = []      # (name, address) of the emails last listed, so 'add the first sender' works

MAX_LIST = 25
# Gmail's own sorting of each email (its inbox tabs): mail from people comes first, the rest is counted
KINDS = {"CATEGORY_PERSONAL": "person", "CATEGORY_SOCIAL": "social", "CATEGORY_PROMOTIONS": "promotion",
         "CATEGORY_UPDATES": "update", "CATEGORY_FORUMS": "forum"}

def _list(query: str, count: int) -> dict:
    count = max(1, min(int(count), MAX_LIST))
    try:
        svc = service("gmail", "v1")
        res = svc.users().messages().list(userId="me", q=query, maxResults=count).execute()
        rows = []
        for m in res.get("messages", []):
            msg = svc.users().messages().get(userId="me", id=m["id"], format="metadata",
                                             metadataHeaders=["From", "Subject"]).execute()
            h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
            labels = msg.get("labelIds", [])
            item = {"from": _sender(h.get("From", "?")),
                    "kind": next((KINDS[x] for x in labels if x in KINDS), "person"),
                    "subject": h.get("Subject", "(no subject)"), "snippet": msg.get("snippet", "")[:120]}
            if "IMPORTANT" in labels:
                item["important"] = True
            rows.append((item, parseaddr(h.get("From", ""))))
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't read the mail: {type(e).__name__}"}
    rows.sort(key=lambda r: r[0]["kind"] != "person")       # people first, newest first in each group
    out = [item for item, _ in rows]
    LAST[:] = [address for _, address in rows]
    if not out:
        return {"emails": [], "note": "No matching emails."}
    by_kind = {}
    for item in out:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    found = {"count": len(out), "by_kind": by_kind, "emails": out}
    if res.get("nextPageToken"):
        found["note"] = f"There are more than {len(out)} matching emails; these are the newest."
    return found

def unread_summary(count: int = 5) -> dict:
    """The newest unread emails in the inbox, from people first: sender, kind (Gmail's tabs: person,
    update, social, promotion, forum), subject and snippet; by_kind counts them. Read only; use for 'any
    new emails', 'anything important in my inbox'. To tell the user: how many there are; then the ones
    from people, each as the sender's first name and what it's about in a few words of your own; then the
    rest only as counts with a few sender names ('and 14 others: LinkedIn notifications, Classroom
    announcements, offers from Canva'). Never read subjects word for word, emoji or links. Then offer to
    go through them."""
    return _list("is:unread in:inbox", count)

def search_mail(query: str, count: int = 5) -> dict:
    """Search the user's email with Gmail syntax ('from:amazon', 'subject:invoice', 'after:2026-11-08
    before:2026-11-10'). Returns sender, subject, snippet. count up to 25 (use 25 for 'all emails of a day')."""
    found = _list(query, count)
    words = [w for w in re.findall(r"\w+", query) if len(w) >= 3]
    if not found.get("emails") and ":" not in query and len(words) > 1:
        # speech recognition misspells names ("Muhammad" for "Mohamed"): Gmail only
        # matches whole words, so try any one of the words, which finds the last name
        found = _list("(" + " OR ".join(words) + ")", count)
        if found.get("emails"):
            found["note"] = f"Nothing matched '{query}' exactly; these match some of its words."
    return found