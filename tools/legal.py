import httpx
from core.config import CONFIG

LEGAL_API = CONFIG.get("legal_api", "http://127.0.0.1:8000")
TIMEOUT = 150     

def ask_legal(question: str) -> dict:
    """Answer a question about Tunisian law (codes, articles, rights, contracts, procedures) from the
    legal document database. Pass the user's question in full. Returns the answer and its legal sources."""
    try:
        r = httpx.post(f"{LEGAL_API}/ask", json={"question": question}, timeout=TIMEOUT)
        r.raise_for_status()
    except httpx.ConnectError:
        return {"error": f"The legal assistant isn't running at {LEGAL_API}. From the RAG_PDF folder, start it with: uvicorn api.api:app --port 8000"}
    except httpx.TimeoutException:
        return {"error": "The legal assistant took too long to answer."}
    except httpx.HTTPError as e:
        return {"error": f"The legal assistant failed: {e}"}
    data = r.json()
    return {"answer": data.get("answer") or "", "sources": data.get("sources", [])[:3]}