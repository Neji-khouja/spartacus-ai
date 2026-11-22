"""Does the model pick the right tool? Nothing is executed: tools are only declared, never run.
Run from the project root:   python eval/run_tool_eval.py            (uses your real system prompt and tools)
                             python eval/run_tool_eval.py --model gemini-3.1-flash-lite --delay 2
Add --verbose to see the model's first reply for every miss."""
import argparse
import importlib
import inspect
import json
import os
import pkgutil
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

# public functions in tools/ that are plumbing, not tools the model should see
NOT_TOOLS = {"pop_due", "announcement", "start_watcher", "when_text", "resolve", "fetch_candidates"}

def discover():
    import tools
    found = {}
    for m in pkgutil.iter_modules(tools.__path__):
        try:
            mod = importlib.import_module(f"tools.{m.name}")
        except Exception as e:
            print(f"(skipped tools.{m.name}: {type(e).__name__}: {e})")
            continue
        for name, fn in inspect.getmembers(mod, inspect.isfunction):
            if fn.__module__ == mod.__name__ and not name.startswith("_") and name not in NOT_TOOLS:
                found[name] = fn
    return found

class _Blank(dict):
    def __missing__(self, key):
        return ""

def system_prompt():
    try:
        from core.agent import SYSTEM_TEMPLATE
        return SYSTEM_TEMPLATE.format_map(_Blank(name="Neji", date="today", time="now"))
    except Exception as e:
        print(f"(couldn't load SYSTEM_TEMPLATE: {type(e).__name__}; using a minimal prompt)")
        return "You are a voice assistant. Use the tools when they fit; otherwise answer directly."

def first_call(client, types, model, prompt, tools, text, retries=4):
    cfg = types.GenerateContentConfig(system_instruction=prompt, tools=tools, temperature=0,
                                      automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    for i in range(retries):
        try:
            r = client.models.generate_content(model=model, contents=text, config=cfg)
            calls = r.function_calls or []
            return (calls[0].name if calls else "none"), (r.text or "")
        except Exception as e:
            if i == retries - 1:
                return f"ERROR {type(e).__name__}", str(e)[:120]
            time.sleep(3 * (i + 1))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-3.1-flash-lite")
    ap.add_argument("--file", default=str(ROOT / "eval" / "tool_calls.jsonl"))
    ap.add_argument("--delay", type=float, default=1.5)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    from google import genai
    from google.genai import types
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        sys.exit("No GEMINI_API_KEY (or GOOGLE_API_KEY) in .env")
    client = genai.Client(api_key=key)
    funcs = discover()
    try:
        from core.mcp_client import load_tools
        funcs.update({f.__name__: f for f in load_tools()})
    except Exception as e:
        print(f"(MCP tools not loaded: {type(e).__name__})")
    print(f"{len(funcs)} tools declared: {', '.join(sorted(funcs))}\n")
    prompt = system_prompt()
    cases = [json.loads(l) for l in open(a.file, encoding="utf-8") if l.strip()]
    ok, confusions = 0, Counter()
    for c in cases:
        got, text = first_call(client, types, a.model, prompt, list(funcs.values()), c["say"])
        good = got in c["tool"].split("|")
        ok += good
        print(f"{'OK  ' if good else 'MISS'} {c['say'][:55]:55} want {c['tool']:22} got {got}")
        if not good:
            confusions[(c["tool"], got)] += 1
            if a.verbose:
                print(f"       reply: {text[:100]}")
        time.sleep(a.delay)
    print(f"\n{ok}/{len(cases)} correct ({100 * ok // len(cases)}%)")
    if confusions:
        print("most common mistakes (wanted -> got):")
        for (w, g), n in confusions.most_common(8):
            print(f"  {w} -> {g}  x{n}")

if __name__ == "__main__":
    main()