"""Live check in the office VM: a chart title typed into LibreOffice's wizard is really in the saved file, and a
switch or a click never ends up in a window that covers the wanted one. Uses the real mouse and keyboard, so it runs
only where LOCAL_SCREEN_WORKBENCH=1 (the agent's own PC)."""
import os
import sys
import time
import zipfile

if os.environ.get("LOCAL_SCREEN_WORKBENCH") != "1":
    sys.exit("only for the office VM (it uses the real mouse and keyboard)")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))
import desk  # noqa: E402
import screen_server as ss  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402

TITLE = "Spending by category (USD)"
results = []


def check(name, ok, reply=""):
    results.append(ok)
    print("PASS" if ok else "FAIL", name, "|", str(reply).replace("\n", " | ")[:260], flush=True)


def find(name, kind, wait=8.0):
    end = time.time() + wait
    while time.time() < end:
        for i, e in enumerate(ss._elements()[0]):
            if e["name"] == name and e["type"] == kind:
                return i
        time.sleep(0.3)
    raise RuntimeError(f"no {kind} {name!r} in {ss._window_title()!r}")


def act(action, name=None, kind=None, **k):
    if name:
        k.update(n=find(name, kind), expect_name=name)
    r = ss._run_action(action, **k)
    time.sleep(0.4)
    return r


def cover(h, over):
    """Put window h exactly over the other one, on top, without telling the agent."""
    left, top, right, bottom = win32gui.GetWindowRect(over)
    win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
    for after in (win32con.HWND_TOPMOST, win32con.HWND_NOTOPMOST):
        win32gui.SetWindowPos(h, after, left, top, right - left, bottom - top, win32con.SWP_NOACTIVATE)
    time.sleep(0.5)


def main():
    out = os.path.join(r"C:\gc\work", f"office-{os.getpid()}.ods")
    act("open_app", app="notepad")
    note = desk.agent_hwnd()
    act("open_app", app="libreoffice calc")
    calc = desk.agent_hwnd()
    act("type", text="Category\tSpent\nTravel\t66.80\nMeals\t35.70\nSupplies\t48.48")
    act("key", keys="ctrl+home")
    act("key", keys="ctrl+a")
    act("click", "Chart", "Button")
    for _ in range(3):
        act("click", "Next >", "Button")
    r = act("type", "Title", "Edit", text=TITLE)
    check("title typed", r.startswith("DONE"), r)
    r = act("type", "Subtitle", "Edit", text="December")
    check("subtitle typed", r.startswith("DONE"), r)
    n = find("Title", "Edit")
    check("the title is still there", ss._value_of(ss._elements()[0][n]["ref"]) == TITLE)
    act("click", "Finish", "Button")
    time.sleep(1)
    act("key", keys="esc")
    act("key", keys="esc")
    act("key", keys="ctrl+shift+s")
    act("type", "File name:", "Edit", text=out)
    act("click", "Save", "Button")
    time.sleep(2)
    xml = ""
    if os.path.exists(out):
        with zipfile.ZipFile(out) as z:
            xml = "".join(z.read(f).decode("utf-8") for f in z.namelist() if f.endswith("content.xml") and "Object" in f)
    check("title and subtitle are in the saved chart", TITLE in xml and "December" in xml, len(xml))

    for k in range(3):
        cover(note, calc)
        r = act("switch", text=os.path.basename(out))
        left, top, right, bottom = win32gui.GetWindowRect(calc)
        spot = desk._in_the_way(calc, (left + right) // 2, (top + bottom) // 2)
        check(f"switch {k + 1}: the spreadsheet is in front", r.startswith("DONE") and spot is None
              and desk.is_foreground(calc), f"{r[:90]} covered by {spot}")
    cover(note, calc)
    m = ss._monitor()
    left, top, right, bottom = win32gui.GetWindowRect(calc)
    x, y = ((left + right) / 2 - m["left"]) / m["width"], ((top + bottom) * 0.55 - m["top"]) / m["height"]
    covered = desk._in_the_way(calc, *ss._xy(m, x, y))
    before = win32gui.GetForegroundWindow()
    r = act("click_xy", x=x, y=y)
    check("a click while covered reaches the spreadsheet", bool(covered) and r.startswith("DONE")
          and desk._in_the_way(calc, *ss._xy(m, x, y)) is None, f"was covered by {covered}; {r[:80]}; front {before}")
    for h in (note, calc):
        if win32gui.IsWindow(h):
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    time.sleep(1)
    print("ALL PASS" if all(results) else "FAILED", len(results))
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
