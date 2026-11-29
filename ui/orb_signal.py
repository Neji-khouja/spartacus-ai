"""Tell the orb overlay (ui/orb_overlay.py) what Spartacus is doing: idle, listening, thinking or speaking,
and send it a card to show (ui/cards.py). A UDP message to localhost; nothing happens if the orb isn't running."""
import json
import socket

PORT = 47831                                   # the same port the orb listens on
_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

def _send(data: bytes):
    try:
        _sock.sendto(data, ("127.0.0.1", PORT))
    except OSError:
        pass

def send(state: str):
    _send(state.encode())

def card(kind: str, data: dict):
    message = json.dumps({"card": kind, "data": data}, ensure_ascii=False, default=str).encode("utf-8")
    if len(message) < 60000:                   # one UDP message
        _send(message)
