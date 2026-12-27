"""LIVE side-by-side check over MCP (the user may keep working): open Calculator on the work screen, press
7 x 6 = through UI Automation, read the display, then close the Calculator window this test opened."""
import asyncio
import ctypes
import os
import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def cursor():
    p = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def number_of(listing: str, name: str):
    m = re.search(r"\[(\d+)\] Button: " + re.escape(name) + r"\n", listing + "\n")
    return int(m.group(1)) if m else None


async def main():
    env = dict(os.environ, LOCAL_SCREEN_MONITOR=os.environ.get("LOCAL_SCREEN_MONITOR", "right"))
    params = StdioServerParameters(command=sys.executable,
                                   args=[os.path.join(HERE, "..", "server", "screen_server.py")], env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()

        async def call(tool, args):
            res = await s.call_tool(tool, args)
            return res.content[0].text

        print((await call("screen_act", {"action": "open_app", "app": "calculator"})).splitlines()[0])
        look = await call("screen_look", {})
        print(look.splitlines()[0])
        vias, moved = [], 0
        for name in ("Seven", "Multiply by", "Six", "Equals"):
            n = number_of(look, name)
            if n is None:
                print("FAIL: no button", name)
                return
            before = cursor()
            out = await call("screen_act", {"action": "click", "n": n, "expect_name": name})
            first = out.splitlines()[0]
            vias.append(first)
            moved += cursor() != before
            print(" ", first)
            look = await call("screen_look", {})
        disp = await call("screen_look", {"contains": "Display"})
        print(" ", [ln for ln in disp.splitlines() if "Display" in ln][-1:])
        ok_val = "42" in disp
        ok_direct = all("direct" in v for v in vias)
        print("RESULT display shows 42:", "PASS" if ok_val else "FAIL")
        print("RESULT all clicks direct (no real mouse):", "PASS" if ok_direct else "FAIL")
        print(f"cursor changed during {moved} of 4 clicks (your own mouse use also counts)")


asyncio.run(main())

# Close the Calculator this test opened (only a Calculator window on the work screen).
import win32con  # noqa: E402
import win32gui  # noqa: E402

def close_calc(h, _):
    if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) == "Calculator":
        left, top, right, bottom = win32gui.GetWindowRect(h)
        if (left + right) // 2 >= 1920:   # right screen only
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
            print("closed the test Calculator")
    return True

win32gui.EnumWindows(close_calc, None)
