"""Contacts from Google (the ones you saved + the people you've emailed), so you never type addresses."""
import re
import difflib
from email.utils import getaddresses, parseaddr
from core import confirm
from core.google import service, GoogleNotReady
from tools import gmail

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# automated senders: a LinkedIn invitation from a person comes from invitations@linkedin.com
NOREPLY = re.compile(r"no-?reply|do-?not-?reply|notifications?@|invitations?@|alerts?@|updates?@|"
                     r"news(letter)?s?@|mailer-daemon|drive-shares", re.I)
MIN_SCORE = 0.75    # how alike a spoken name and a contact's name must be (1 = same spelling)

def _words(s: str) -> list:
    s = re.sub(r"\(.*?\)", " ", s.lower())          # "(via Google Drive)"
    return re.findall(r"[^\W\d_]{2,}", s)

def name_score(spoken: str, name: str) -> float:
    """How well a spoken name matches a contact's name, forgiving speech-recognition spelling:
    each spoken word is compared with the closest word of the name ("muhammad" ~ "mohamed")."""
    said, have = _words(spoken), _words(name)
    if not said or not have:
        return 0.0
    return sum(max(difflib.SequenceMatcher(None, w, h).ratio() for h in have) for w in said) / len(said)

def _people_matches(name: str) -> list:
    svc = service("people", "v1")
    out = []
    mask = "names,emailAddresses"
    svc.people().searchContacts(query="", readMask=mask).execute()        # Google asks for an empty warm-up search
    # the whole name, then each word on its own: one misheard word shouldn't hide the person
    for q in dict.fromkeys([name] + _words(name)):
        for r in svc.people().searchContacts(query=q, readMask=mask, pageSize=5).execute().get("results", []):
            out.append(r["person"])
        for r in svc.otherContacts().search(query=q, readMask=mask, pageSize=5).execute().get("results", []):
            out.append(r["person"])
    found = []
    for p in out:
        nm = (p.get("names") or [{}])[0].get("displayName", "")
        for e in p.get("emailAddresses", [])[:1]:
            found.append((nm, e["value"]))
    return found

def _mail_matches(name: str) -> list:
    """Fallback: addresses seen in your mail headers next to this name."""
    svc = service("gmail", "v1")
    words = " OR ".join(_words(name)) or name
    ids = svc.users().messages().list(userId="me", q=f"from:({words}) OR to:({words})",
                                      maxResults=10).execute().get("messages", [])
    found = []
    for m in ids:
        msg = svc.users().messages().get(userId="me", id=m["id"], format="metadata",
                                         metadataHeaders=["From", "To", "Reply-To"]).execute()
        h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
        sender, reply_to = parseaddr(h.get("From", "")), parseaddr(h.get("Reply-To", ""))
        if NOREPLY.search(sender[1]) and reply_to[1]:
            # e.g. a Drive share: sent from Google's no-reply address, the person's own one is in Reply-To
            sender = (sender[0], reply_to[1])
        # the To line only of mail you sent: on mass emails it lists hundreds of strangers
        sent = "SENT" in msg.get("labelIds", [])
        for nm, addr in [sender] + (getaddresses([h.get("To", "")]) if sent else []):
            if addr and not NOREPLY.search(addr):
                found.append((nm, addr))
    return found

def resolve(who: str):
    """(address, None) for a spoken name or an address; (None, error dict) if not exactly one match."""
    who = who.strip()
    if EMAIL.match(who):
        return who, None
    try:
        scored = [(name_score(who, n), n, a.lower()) for n, a in _people_matches(who)]
        if not any(s >= MIN_SCORE for s, _, _ in scored):
            scored = [(name_score(who, n), n, a.lower()) for n, a in _mail_matches(who)]
    except GoogleNotReady as e:
        return None, {"error": str(e)}
    except Exception as e:
        return None, {"error": f"Couldn't look up contacts: {type(e).__name__}"}
    scored = [x for x in scored if x[0] >= MIN_SCORE]
    best = max((s for s, _, _ in scored), default=0)
    # names about as close as the best one; a clearly better match wins on its own
    uniq = sorted({(n, a) for s, n, a in scored if s >= best - 0.1})
    if not uniq:
        return None, {"error": f"I don't know anyone called '{who}'. Ask the user for another name, or to add them as a contact."}
    if len({a for _, a in uniq}) > 1:
        return None, {"error": "More than one match: ask the user which one.",
                      "candidates": [f"{n} <{a}>" for n, a in uniq[:4]]}
    return uniq[0][1], None

def find_contact(name: str) -> dict:
    """Look up a person's email address in the user's Google contacts and in people they've emailed."""
    addr, err = resolve(name)
    return err or {"name": name, "email": addr}

def _rows(people: list) -> list:
    out = []
    for p in people:
        for e in p.get("emailAddresses", [])[:1]:
            nm = (p.get("names") or [{}])[0].get("displayName") or e["value"].split("@")[0]
            out.append(f"{nm} <{e['value']}>")
    return out

def list_contacts(count: int = 10) -> dict:
    """List the people the user can email: their saved Google contacts, then people they've emailed
    before. Read out the names only, unless the user asks for the addresses."""
    count = max(1, min(int(count), 25))
    try:
        svc = service("people", "v1")
        saved = svc.people().connections().list(resourceName="people/me", personFields="names,emailAddresses",
                                                pageSize=200, sortOrder="FIRST_NAME_ASCENDING").execute()
        other = svc.otherContacts().list(readMask="names,emailAddresses", pageSize=200).execute()
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't read the contacts: {type(e).__name__}"}
    saved, other = _rows(saved.get("connections", [])), _rows(other.get("otherContacts", []))
    return {"saved_contacts": saved[:count], "emailed_before": [r for r in other if r not in saved][:count],
            "total_saved": len(saved)}

def add_contact(name: str, email: str) -> dict:
    """Save a person to the user's Google contacts. Needs the user's spoken confirmation first."""
    if not EMAIL.match(email.strip()):
        return {"error": "That isn't a valid email address."}
    held = confirm.gate(f"contact:{email.lower()}", f"Save {name} <{email}> to your contacts")
    if held:
        return held
    try:
        service("people", "v1").people().createContact(body={
            "names": [{"givenName": name}], "emailAddresses": [{"value": email.strip()}]}).execute()
    except GoogleNotReady as e:
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"Couldn't save the contact: {type(e).__name__}"}
    return {"saved": f"{name} <{email}>"}

def add_sender_to_contacts(which: int = 1, name: str = "") -> dict:
    """Save the sender of an email from the list you just read out (1 = the first, 2 = the second...) to the
    user's contacts. 'name' is optional; the sender's display name is used by default."""
    if not gmail.LAST:
        return {"error": "No emails were listed yet. Read the inbox first."}
    if not 1 <= which <= len(gmail.LAST):
        return {"error": f"Pick a number from 1 to {len(gmail.LAST)}."}
    nm, addr = gmail.LAST[which - 1]
    return add_contact(name or nm or addr.split("@")[0], addr)