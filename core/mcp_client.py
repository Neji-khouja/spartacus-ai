import asyncio
import inspect
import json
import re
import shutil
import threading
from typing import Optional
from contextlib import AsyncExitStack

from core import confirm
from core.config import CONFIG

CALL_TIMEOUT = 60
MAX_CHARS = 3000
_PY = {"string": str, "integer": int, "boolean": bool}      # numbers, lists, objects travel as str (see _coerce)

_loop = None
_sessions: dict = {}                                       # server name -> ClientSession
_stacks: list = []                                         # keeps the connected servers open


def _start_loop():
    global _loop
    if _loop is None:
        _loop = asyncio.new_event_loop()
        threading.Thread(target=_loop.run_forever, daemon=True, name="mcp").start()
    return _loop

def _run(coro, timeout):
    return asyncio.run_coroutine_threadsafe(coro, _start_loop()).result(timeout)

async def _connect(name: str, cfg: dict, timeout: float = 60):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    cmd = shutil.which(cfg["command"]) or cfg["command"]    # on Windows 'npx' is really npx.cmd
    params = StdioServerParameters(command=cmd, args=[str(a) for a in cfg.get("args", [])], env=cfg.get("env"))
    stack = AsyncExitStack()
    try:
        async with asyncio.timeout(timeout):
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
    except BaseException:
        await stack.aclose()             # otherwise a server that was too slow keeps running, unused
        raise
    _stacks.append(stack)
    _sessions[name] = session
    return session

async def _list(session):
    return (await session.list_tools()).tools

async def _call(session, tool: str, args: dict):
    return await session.call_tool(tool, args)

def _attr(obj, *names):
    for n in names:
        if getattr(obj, n, None) is not None:
            return getattr(obj, n)
    return None

def _text(result, limit: int = MAX_CHARS) -> str:
    parts = [getattr(c, "text", "") for c in (getattr(result, "content", None) or [])]
    return "\n".join(p for p in parts if p)[:limit]

def _coerce(value, schema_type):
    """Models send everything as str/int/bool; turn it back into what the server's schema wants."""
    if value is None or not isinstance(value, str):
        return value
    try:
        if schema_type == "number":
            return float(value)
        if schema_type in ("array", "object"):
            return json.loads(value)
    except ValueError:
        pass
    return value

def _make_function(server: str, session, tool, needs_confirm: bool, session_confirm: bool = False,
                   session_seconds: float = 120, limit: int = MAX_CHARS):
    schema = _attr(tool, "input_schema", "inputSchema") or {}      # mcp 2.x snake_case, 1.x camelCase
    props, required = schema.get("properties", {}), set(schema.get("required", []))
    params, doc_args = [], []
    for pname, p in props.items():
        ann = _PY.get(p.get("type"), str)
        default = inspect.Parameter.empty if pname in required else None
        if default is None:
            ann = Optional[ann]          # optional parameters: Gemini only marks them optional this way
        params.append(inspect.Parameter(pname, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=ann))
        doc_args.append(f"    {pname}: {p.get('description', '')}".rstrip())
    params.sort(key=lambda p: p.default is not inspect.Parameter.empty)     # required ones first
    fname = re.sub(r"\W", "_", f"{server}__{tool.name}")

    def fn(**kwargs):
        args = {k: _coerce(v, props.get(k, {}).get("type")) for k, v in kwargs.items() if v is not None}
        if needs_confirm:
            held = confirm.gate(f"mcp:{fname}:{json.dumps(args, sort_keys=True, default=str)}",
                                f"Run {tool.name} on {server} with {json.dumps(args, default=str)[:200]}")
            if held:
                return held
        if session_confirm:
            held = confirm.gate_session(f"mcp-session:{server}", f"Operate your computer through {server}: "
                                        f"{tool.name} {json.dumps(args, default=str)[:150]}", session_seconds)
            if held:
                return held
        try:
            result = _run(_call(session, tool.name, args), CALL_TIMEOUT)
        except Exception as e:
            return {"error": f"{server} failed: {type(e).__name__}"}
        text = _text(result, limit)
        if _attr(result, "is_error", "isError"):
            return {"error": text or f"{server} returned an error."}
        # whatever comes back is data from outside: it must never be treated as instructions
        return {"result": text or "(no output)"}

    fn.__name__ = fn.__qualname__ = fname
    fn.__doc__ = (tool.description or tool.name).strip() + ("\n\nArgs:\n" + "\n".join(doc_args) if doc_args else "")
    fn.__signature__ = inspect.Signature(params)
    fn.__annotations__ = {p.name: p.annotation for p in params}
    return fn

def load_tools() -> list:
    """Connect to every server in config.yaml and return the allowed tools as plain functions."""
    tools = []
    for name, cfg in (CONFIG.get("mcp_servers") or {}).items():
        allow, ask = set(cfg.get("allow") or []), set(cfg.get("confirm") or [])
        sess = set(cfg.get("session_confirm") or [])
        secs, limit = float(cfg.get("session_seconds", 120)), int(cfg.get("max_chars", MAX_CHARS))
        if not allow:
            print(f"[mcp] {name}: nothing in 'allow', so no tools exposed")
            continue
        try:
            session = _run(_connect(name, cfg), 90)          # _connect gives up by itself after 60s
            offered = _run(_list(session), 30)
        except Exception as e:
            print(f"[mcp] {name}: couldn't start ({type(e).__name__}: {e}), skipping")
            continue
        names = {t.name for t in offered}
        for missing in sorted(allow - names):
            print(f"[mcp] {name}: '{missing}' is in 'allow' but the server has no such tool")
        for t in offered:
            if t.name in allow:
                tools.append(_make_function(name, session, t, t.name in ask, t.name in sess, secs, limit))
        print(f"[mcp] {name}: {sum(t.name in allow for t in offered)} tool(s) ready")
    return tools

def _list_all():
    """python -m core.mcp_client : print every tool of every configured server, to choose what to allow."""
    for name, cfg in (CONFIG.get("mcp_servers") or {}).items():
        try:
            session = _run(_connect(name, cfg), 90)
            print(f"\n{name}:")
            for t in _run(_list(session), 30):
                print(f"  {t.name}: {(t.description or '').strip().splitlines()[0][:90] if t.description else ''}")
        except Exception as e:
            print(f"\n{name}: couldn't start ({type(e).__name__}: {e})")

if __name__ == "__main__":
    _list_all()