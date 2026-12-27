"""Live check of saved jobs on Calculator: record 7 x 6 once, then replay with other numbers. Direct actions only
(real mouse and keyboard are blocked). Uses a temporary settings folder. Run: python tests/live_jobs.py"""
import os
import sys
import tempfile
import time

TMP = tempfile.TemporaryDirectory()
MONITOR = os.environ.get("LOCAL_SCREEN_MONITOR")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import gcconfig  # noqa: E402

os.environ["LOCAL_SCREEN_MONITOR"] = MONITOR or gcconfig.get("monitor")
os.environ["LOCAL_SCREEN_CONFIRM"] = "off"
os.environ["APPDATA"] = TMP.name
import desk  # noqa: E402
import guard  # noqa: E402
import jobs  # noqa: E402
import screen_server as ss  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402

WORDS = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
results = []


def check(name, ok, reply=""):
    results.append(bool(ok))
    print("PASS" if ok else "FAIL", name, "|", str(reply).split("\n")[0][:170], flush=True)
    if not ok:   # what was really on the screen
        els, title = ss._elements(None, ss.MAX_FILTERED)
        print("     window:", ss._window_id(), "| state:", guard.CONTROL.state, "|", len(els), "controls:",
              [e["name"][:28] for e in els if e["type"] in ("Text", "Document", "Hyperlink")][:12], flush=True)


def no_real_input(_h):
    raise desk.Busy("WAITING: real input is blocked in this test")


def calculators():
    out = set()

    def each(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) == "Calculator" \
                and win32gui.GetClassName(h) == "ApplicationFrameWindow":
            out.add(h)
        return True
    win32gui.EnumWindows(each, None)
    return out


def main():
    desk.real_input = no_real_input
    assert jobs.folder().startswith(TMP.name)
    ss.job_record("times")
    ss.screen_act("open_app", app="calculator")
    t0 = time.time()
    for name in ("Clear", "Seven", "Multiply by", "Six", "Equals"):
        els, _ = ss._elements(None, 300)
        i = next((i for i, e in enumerate(els) if e["name"] == name or (name == "Clear" and e["name"] == "Clear entry")), None)
        r = ss.screen_act("click", n=i, expect_name=els[i]["name"]) if i is not None else f"no {name}"
        if not r.startswith("DONE"):
            check(f"record {name}", False, r)
    print("  recording took", round(time.time() - t0, 1), "s without any model time")
    r = ss.job_save({"a": "Seven", "b": "Six", "result": "42"}, "Display is 42")
    check("saved", r.startswith("DONE"), r)
    print(r)
    for a, b in ((7, 6), (8, 9), (3, 5), (9, 9), (2, 4)):
        r = ss.job_run("times", {"a": WORDS[a], "b": WORDS[b], "result": str(a * b)})
        check(f"replay {a} x {b} = {a * b}", r.startswith("DONE"), r)
    r = ss.job_run("times", {"a": "Seven", "b": "Six", "result": "43"})
    check("a wrong result is reported", r.startswith("NOT DONE") and "check failed" in r, r)
    r = ss.job_run("times", {"a": "Sevenish", "b": "Six", "result": "42"})
    check("a missing button stops the job", r.startswith("NOT DONE: stopped at step 3"), r)
    guard.CONTROL.set("stopped", "STOPPED: test")
    r = ss.job_run("times", {"a": "Seven", "b": "Six", "result": "42"})
    check("the stop key stops a replay", r.startswith("STOPPED"), r)
    print("ALL PASS" if all(results) else "FAILED", len(results))
    return 0 if all(results) else 1


if __name__ == "__main__":
    code, already = 1, calculators()
    try:
        code = main()
    finally:
        for h in calculators() - already:      # only the ones this test opened
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        time.sleep(1)
        sys.stdout.flush()
        os._exit(code)
