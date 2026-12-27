"""LIVE check of the office VM: LibreOffice Calc via Ground Control over HTTP MCP.
Usage: GC_URL=http://<vm-ip>:8765/mcp/<secret> python tests/office_check.py"""
import asyncio
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

URL = os.environ["GC_URL"]
TABLE = "Item\tQty\tPrice\tTotal\nApples\t3\t1.5\t=B2*C2\nPears\t2\t2.25\t=B3*C3\nSum\t\t\t=SUM(D2:D3)\n"


async def main():
    async with streamable_http_client(URL) as st, ClientSession(st[0], st[1]) as s:
        await s.initialize()

        async def call(tool, args):
            return (await s.call_tool(tool, args)).content[0].text

        print((await call("screen_act", {"action": "open_app", "app": "libreoffice calc"})).splitlines()[0])
        await call("screen_act", {"action": "wait", "seconds": 8})
        print((await call("screen_look", {})).splitlines()[0])
        print((await call("screen_act", {"action": "type", "text": TABLE})).splitlines()[0])
        await call("screen_act", {"action": "wait", "seconds": 2})
        print((await call("screen_act", {"action": "key", "keys": "ctrl+home"})).splitlines()[0])
        txt = await call("screen_text", {})
        print("screen_text:", txt[:300])  # Calc cells may not be exposed as text; check the VM screenshot (expected D4 = 9)


asyncio.run(main())
