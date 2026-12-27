"""LIVE check of the captive box (Windows Sandbox) over HTTP MCP. Usage: python tests/box_check.py
Reads the box address from sandbox/share/box.txt. Opens an app INSIDE the box and works it."""
import asyncio
import os
import re

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

HERE = os.path.dirname(os.path.abspath(__file__))
URL = os.environ.get("GC_URL") or open(os.path.join(HERE, "..", "sandbox", "share", "box.txt"), encoding="utf-8").read().strip()


def number_of(listing: str, row: str):
    m = re.search(r"\[(\d+)\] " + re.escape(row) + r"\n", listing + "\n")
    return int(m.group(1)) if m else None


async def main():
    async with streamable_http_client(URL) as st, ClientSession(st[0], st[1]) as s:
        await s.initialize()

        async def call(tool, args):
            return (await s.call_tool(tool, args)).content[0].text

        out = await call("screen_act", {"action": "open_app", "app": "calculator"})
        print(out.splitlines()[0])
        look = await call("screen_look", {})
        print(look.splitlines()[0])
        if number_of(look, "Button: Seven") is not None:
            for name in ("Seven", "Multiply by", "Six", "Equals"):
                n = number_of(look, f"Button: {name}")
                print(" ", (await call("screen_act", {"action": "click", "n": n, "expect_name": name})).splitlines()[0])
                look = await call("screen_look", {})
            disp = await call("screen_look", {"contains": "Display"})
            print("RESULT calculator 7x6:", "PASS" if "42" in disp else "FAIL", [ln for ln in disp.splitlines() if "Display" in ln][-1:])
            return
        print("no Calculator in the box (Store apps are not included); trying File Explorer and Edge")
        print((await call("screen_act", {"action": "open_app", "app": "explorer"})).splitlines()[0])
        look = await call("screen_look", {})
        print(look.splitlines()[0])
        for row in ("TreeItem: This PC", "ListItem: This PC", "TreeItem: Home", "TreeItem: Documents"):
            n = number_of(look, row)
            if n is not None:
                print(" ", (await call("screen_act", {"action": "click", "n": n, "expect_name": row.split(": ", 1)[1]})).splitlines()[0])
                break
        out = await call("screen_act", {"action": "browse", "text": "https://example.com"})
        print(out.splitlines()[0])
        await call("screen_act", {"action": "wait", "seconds": 4})
        txt = await call("screen_text", {"contains": "Example"})
        print("RESULT edge page read:", "PASS" if "documentation examples" in txt else "FAIL", txt[:100].replace("\n", " | "))


asyncio.run(main())
