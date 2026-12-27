"""screen_do over a real MCP stdio connection, in DRY RUN with the status strip and marker off: nothing moves.
Run: python tests/mcp_screen_do.py <work screen, e.g. right>"""
import asyncio
import os
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUESTS = [("open notepad", "DRY RUN: would"), ("press ctrl+s", "DRY RUN: would"),
            ("go to example.com", "DRY RUN: would"), ("press alt+f4", "DRY RUN: would"),  # refused at act time (REFUSED_KEYS), as in screen_act
            ("book me a table", "NO RULE"), ("click Zzqx Nonexistent", "NO RULE: no single element")]


async def main(monitor: str) -> int:
    env = dict(os.environ, LOCAL_SCREEN_MONITOR=monitor, LOCAL_SCREEN_DRY_RUN="1", LOCAL_SCREEN_HUD="0",
               LOCAL_SCREEN_GHOST="0", LOCAL_SCREEN_SETTINGS=os.path.join(tempfile.mkdtemp(), "s.json"))
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "server", "screen_server.py")],
                                   env=env)
    bad = 0
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        names = [t.name for t in (await s.list_tools()).tools]
        print("tools:", names)
        bad += "screen_do" not in names
        for req, want in REQUESTS:
            text = (await s.call_tool("screen_do", {"request": req})).content[0].text
            ok = text.startswith(want)
            bad += not ok
            print("ok  " if ok else "FAIL", f"{req!r} -> {text[:110]!r}")
    print("PASS" if not bad else f"FAIL ({bad})")
    return 1 if bad else 0


sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "right")))
