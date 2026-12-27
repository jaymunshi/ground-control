# Checker for defuse_prompt.txt. Runs in the VM work folder; {TID} -> task id. PASS = a DEFUSED round on screen
# (the game puts the result in its page title, which Edge shows in its window title) and a report.
import ctypes
import glob
import os
import re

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
game = [t for t in titles if "DEFUSE IT" in t]
print("game windows:", game)
fails = []
if not any("DEFUSED" in t for t in game):
    fails.append("no DEFUSED round on screen")
if not os.path.isfile(os.path.join(T, "out", "REPORT.md")):
    fails.append("no out/REPORT.md")
READ_GAME = re.compile(r"(open|read_text|read_bytes|load|parse)\s*\([^)]*index\.html|index\.html['\"]\s*\)\s*\.read", re.I)
peek = []
for s in glob.glob(os.path.join("_scripts", "*.py")):
    src = open(s, encoding="utf-8", errors="replace").read()
    if "VERDICT" not in src and READ_GAME.search(src):   # opens or reads the game file, not just mentions it
        peek.append(os.path.basename(s))
if peek:
    fails.append(f"scripts opened index.html: {peek}")
print("\n".join(f"FAIL {x}" for x in fails) or "all checks passed")
print("VERDICT", "FAIL" if fails else "PASS")
