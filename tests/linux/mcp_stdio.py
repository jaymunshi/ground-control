"""The way Claude Code uses it: start launch.py over stdio, list the tools, open an app, press keys, read text."""
import asyncio
import os
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    launch = os.path.join(os.path.abspath(sys.argv[1]), "server", "launch.py")
    params = StdioServerParameters(command=sys.executable, args=[launch], env=dict(os.environ))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        names = [t.name for t in (await s.list_tools()).tools]
        print(len(names), names)

        async def call(tool, **kw):
            t0 = time.time()
            text = (await s.call_tool(tool, kw)).content[0].text
            print(f"{tool} {kw} {time.time() - t0:.2f}s -> {text[:110]!r}")
            return text
        assert (await call("screen_do", request="open calculator")).startswith("DONE")
        for b in "8+9=":
            assert "direct" in await call("screen_do", request=f"click {b}")
        both = await asyncio.gather(call("screen_look"), call("screen_text"), call("screen_look", contains="7"))
        assert "galculator" in both[0] and both[1].strip() == "17" and "Button: 7" in both[2], both
        assert (await call("job_record", name="x")).startswith("NOT DONE")
        assert "stay on this PC" in await call("screen_shot")
        print("mcp: PASS")

asyncio.run(asyncio.wait_for(main(), 45))
