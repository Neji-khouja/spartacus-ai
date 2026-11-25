"""One set of connections for everything sent to Groq, speech-to-text and the model alike. They stay open
between turns, so a request doesn't start with a new handshake (about a second on a slow network)."""
import httpx

groq_http = httpx.Client(limits=httpx.Limits(keepalive_expiry=120))
