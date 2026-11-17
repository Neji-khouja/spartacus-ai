"""One-time Google login (opens your browser). Run from the project root: python scripts/google_auth.py"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from google_auth_oauthlib.flow import InstalledAppFlow
from core.google import CLIENT, TOKEN, SCOPES

if not os.path.exists(CLIENT):
    sys.exit(f"credentials.json not found at {CLIENT}")
creds = InstalledAppFlow.from_client_secrets_file(CLIENT, SCOPES).run_local_server(port=0)
with open(TOKEN, "w") as f:
    f.write(creds.to_json())
print("Connected. token.json saved. Calendar, Gmail and Contacts connected.")