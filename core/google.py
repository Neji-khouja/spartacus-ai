"""Shared Google login. token.json is created once by scripts/google_auth.py."""
import os
import sys
import subprocess

SCOPES = ["https://www.googleapis.com/auth/calendar.events",     # read + create events
          "https://www.googleapis.com/auth/gmail.readonly",
          "https://www.googleapis.com/auth/gmail.compose",       # drafts + send
          "https://www.googleapis.com/auth/contacts",            # read + add contacts
          "https://www.googleapis.com/auth/gmail.modify",
          "https://www.googleapis.com/auth/contacts.other.readonly"]  # people you've emailed before
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = os.path.join(ROOT, "token.json")
CLIENT = os.path.join(ROOT, "credentials.json")

class GoogleNotReady(Exception):
    pass

def service(name: str, version: str):
    """A Google API client (e.g. 'calendar', 'v3'). Raises GoogleNotReady with a speakable message."""
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
    except ImportError:
        raise GoogleNotReady("Run: pip install google-api-python-client google-auth-oauthlib")
    if not os.path.exists(TOKEN):
        raise GoogleNotReady("Google isn't connected yet. Offer to connect it; if the user agrees, call connect_google.")
    creds = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    if not set(SCOPES) <= set(creds.scopes or []):
        raise GoogleNotReady("Spartacus needs new Google permissions. Offer to log in again; if the user agrees, call connect_google.")
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                raise GoogleNotReady("The Google login expired. Offer to log in again; if the user agrees, call connect_google.")
            with open(TOKEN, "w") as f:
                f.write(creds.to_json())
        else:
            raise GoogleNotReady("The Google login is invalid. Offer to log in again; if the user agrees, call connect_google.")
    return build(name, version, credentials=creds, cache_discovery=False)

def connected() -> bool:
    return os.path.exists(TOKEN)

_login = None   # the login script while it's running

def connect_google() -> str:
    """Open the Google login in the browser so the user can connect Calendar, Gmail and Contacts.
    Call it only after the user has agreed to connect."""
    global _login
    if not os.path.exists(CLIENT):
        return ("credentials.json is missing, so the login can't start. It has to be downloaded once "
                "from Google Cloud Console (an OAuth client of type Desktop app) into the project folder.")
    if _login and _login.poll() is None:
        return "The Google login is already open in the browser."
    # its own process: the login waits until the user finishes in the browser, and the assistant
    # has to keep listening meanwhile
    _login = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", "google_auth.py")])
    return "The Google login is open in the browser. Once the user has signed in, it works."
