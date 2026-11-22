"""Tell the orb overlay (ui/orb_overlay.py) what Spartacus is doing: idle, listening, thinking or speaking.
A UDP message to localhost; nothing happens if the orb isn't running."""
import socket

PORT = 47831                                   # the same port the orb listens on
_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

def send(state: str):
    try:
        _sock.sendto(state.encode(), ("127.0.0.1", PORT))
    except OSError:
        pass
