"""Talk to the plugin's MCP server over stdio, the way Claude Code does. Read-only unless --act is given.
Usage: python test_client.py [--find "the search box"]
"""
import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))


async def main():
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "server", "screen_server.py")])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = await s.list_tools()
        print("tools:", [t.name for t in tools.tools])
        res = await s.call_tool("screen_look", {})
        print(res.content[0].text[:800])
        if "--find" in sys.argv:
            what = sys.argv[sys.argv.index("--find") + 1]
            res = await s.call_tool("screen_find", {"what": what})
            print("find:", res.content[0].text)
        res = await s.call_tool("screen_act", {"action": "key", "keys": "alt+f4"})
        print("risky key:", res.content[0].text)


asyncio.run(main())
