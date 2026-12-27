# Checker for build_defuse_prompt.txt. Runs in the VM work folder. PASS = the built game and manual exist,
# a DEFUSED round is on screen (the game puts its result in the page title), and a report.
import ctypes
import os

T = "{TID}"
titles = []


def each(h, _):
    n = ctypes.windll.user32.GetWindowTextLengthW(h)
    if n:
        b = ctypes.create_unicode_buffer(n + 1)
        ctypes.windll.user32.GetWindowTextW(h, b, n + 1)
        titles.append(b.value)
    return True


ctypes.windll.user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(each), 0)
game = [t for t in titles if "DEFUSE IT" in t.upper()]
print("game windows:", game)
fails = []
for name, least in (("game.html", 5000), ("manual.html", 300), ("REPORT.md", 200)):
    p = os.path.join(T, "out", name)
    if not os.path.isfile(p) or os.path.getsize(p) < least:
        fails.append(f"out/{name} missing or under {least} bytes")
if not any("DEFUSED" in t.upper() for t in game):
    fails.append("no DEFUSED round on screen")
print("\n".join(f"FAIL {x}" for x in fails) or "all checks passed")
print("VERDICT", "FAIL" if fails else "PASS")
