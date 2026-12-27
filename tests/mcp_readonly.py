"""Start the server over stdio like Claude Code does; list tools and call screen_look only (read-only)."""
import asyncio, os, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
HERE = os.path.dirname(os.path.abspath(__file__))
async def main():
    env = dict(os.environ)
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "..", "server", "screen_server.py")], env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = await s.list_tools()
        for t in tools.tools:
            print(t.name, sorted(t.input_schema.get("properties", {})))
        res = await s.call_tool("screen_look", {})
        print("look:", res.content[0].text[:200].replace("\n", " | "))
asyncio.run(main())
