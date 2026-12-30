"""Live checks on a throwaway X11 desktop, never on yours. Run one group:
    tests/linux/desktop.sh .venv/bin/python tests/linux/live.py . text  (text, gtk4, calc, sheet, web, safety, beside)
"""
import faulthandler
import http.server
import os
import subprocess
import sys
import threading
import time
import zipfile
from urllib.parse import parse_qs, urlsplit

faulthandler.dump_traceback_later(50, exit=True)
sys.stdout.reconfigure(line_buffering=True)
if "GC_OUTER_DISPLAY" not in os.environ:
    raise SystemExit("run this through tests/linux/desktop.sh: it types and clicks")
sys.path.insert(0, os.path.join(os.path.abspath(sys.argv[1]), "server"))
import desk_x11 as desk  # noqa: E402
import guard  # noqa: E402
import screen_server as ss  # noqa: E402
import x11  # noqa: E402

HOME, OUTER = os.environ["HOME"], os.environ["GC_OUTER_DISPLAY"]
ss.BATCH_GAP_S = 0.0     # the server skips steps sent together with a refused one; here each is a test of its own
act, look, FAILS = ss.screen_act, ss.screen_look, []


def check(what, ok, seen=""):
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else f"\n       saw: {str(seen)[:600]}"))
    if not ok:
        FAILS.append(what)


def do(*args, **kw):
    r = act(*args, **kw)
    check(f"{args} {kw}"[:90], r.startswith("DONE"), r)
    return r


def press(name, kind=None, double=False):
    els, _ = ss._elements(None, 300)
    n = next((i for i, e in enumerate(els) if e["name"] == name and kind in (None, e["type"])), None)
    if n is None:
        check(f"find {name}", False, [ss._row(e) for e in els])
        return ""
    return do("double_click" if double else "click", n=n, expect_name=name)


def hand(*args):
    """A person at the machine: xdotool on the outer display arrives here as a real device."""
    subprocess.run(["xdotool", *map(str, args)], env={**os.environ, "DISPLAY": OUTER}, check=True)


def settle(fn, secs=4.0):
    end = time.time() + secs
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def text():
    f = os.path.join(HOME, "note.txt")
    open(f, "w").write("first line\n")
    subprocess.Popen(["mousepad", f], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    settle(lambda: ss.host._top_windows())
    time.sleep(1)
    check("reads the file", "first line" in ss.screen_text(), ss.screen_text())
    do("key", keys="ctrl+end")
    words = "Tea & milk: ünï, 5 €, <b>\nlast line"
    do("type", text=words)
    check("typed text is there", words in ss.screen_text().replace("\n\n", "\n"), ss.screen_text())
    do("key", keys="ctrl+s")
    check("saved to disk", settle(lambda: words in open(f, encoding="utf-8").read()), open(f, encoding="utf-8").read())
    press("File", "MenuItem")
    r = look()
    check("menu opens and lists its items", "Save As..." in r, r)
    press("Save As...", "MenuItem")
    r = look()
    check("Save As dialog becomes the agent window", "Save As" in r.split("\n")[0], r)
    n = next((i for i, e in enumerate(ss._elements()[0]) if e["type"] == "Edit"), None)
    do("type", n=n, text="second.txt")
    press("Save", "Button")
    check("Save As wrote the new file", settle(lambda: os.path.exists(os.path.join(HOME, "second.txt"))), os.listdir(HOME))
    r = look()
    check("back in the editor", "second.txt" in r.split("\n")[0], r)
    r = act("open_app", app="notepad", text=f)
    check("open_app with a file", r.startswith("DONE") and "note.txt" in r, r)
    script = os.path.join(HOME, "run_me")
    open(script, "w").write("#!/bin/sh\necho hi\n")
    r = act("open_app", app="notepad", text=script)
    check("a script without a file ending is refused", r.startswith("REFUSED"), r)


def gtk4():
    do("open_app", app="text editor")
    do("type", text="GTK 4 also works: äöü")
    check("typed text is there", "GTK 4 also works: äöü" in ss.screen_text(), ss.screen_text())
    press("Main menu", "Button")
    r = look()
    check("a click by position lands (menu open)", "100%" in r, r)
    press("Zoom in", "Button")
    r = look()
    check("a click inside the pop-up lands", "100%" not in r and "Text: 1" in r, r)


def calc():
    do("open_app", app="calculator")
    before = guard.cursor()
    for b in "7*6=":
        r = ss.screen_do(f"click {b}")
        check(f"press {b} directly", "direct" in r, r)
    check("the pointer never moved", guard.cursor() == before, guard.cursor())
    do("key", keys="ctrl+c")
    got = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, text=True, timeout=5).stdout
    check("7 * 6 = 42", got.strip() == "42", got)


def sheet():
    do("open_app", app="calc")
    if "Tip of the Day" in look():
        press("OK", "Button")
        settle(lambda: "Calc" in ss._window_title())
    check("the sheet is the agent window", "Calc" in ss._window_title(), ss._window_title())
    do("type", text="Item\tPrice\nTea\t3\nMilk\t4\nTotal\t=SUM(B2:B3)")
    f = os.path.join(HOME, "prices.ods")
    do("key", keys="ctrl+s")
    r = look()
    check("Save dialog is the agent window", "Save" in r.split("\n")[0], r)
    n = next((i for i, e in enumerate(ss._elements()[0]) if e["type"] == "Edit"), None)
    do("type", n=n, text=f)
    press("Save", "Button")
    ok = settle(lambda: os.path.exists(f), 6)
    time.sleep(0.5)
    xml = zipfile.ZipFile(f).read("content.xml").decode() if ok else ""
    check("saved sheet has the formula and its sum", "SUM([.B2:.B3])" in xml and 'office:value="7"' in xml, xml[-900:] or look())
    r = look(contains="Milk")
    check("cells are listed", "Milk" in r and "(0 of" not in r, r)


PAGE = """<html><head><title>Order form</title></head><body><h1>Order form</h1><p>Price is <b>$16.94</b> today.</p>
<form action="/done"><label>Name <input name="who" id="who"></label>
<label><input type="checkbox" name="news" value="yes"> Newsletter</label>
<label>Kind <select name="kind"><option>Lead</option><option>Customer</option></select></label>
<button>Continue</button></form><a href="/setup.exe">Get the tool</a> <a href="/next">Next page</a></body></html>"""
HITS = []


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        HITS.append(self.path)
        body = (PAGE if self.path == "/" else f"<title>Other</title><p>You are on {self.path.split('?')[0]}</p>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def web():
    os.environ["WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS"] = "1"   # no bubblewrap inside WSL; test page only
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/"
    do("browse", text=url)
    check("page text reads", settle(lambda: "$16.94" in ss.screen_text(), 8), ss.screen_text())
    check("known as a browser", ss._where() == "browser", ss._where())
    r = look()
    els = ss._elements()[0]
    box = next((i for i, e in enumerate(els) if e["type"] == "Edit" and "Name" in e["name"]), None)
    check("form fields are listed", box is not None and "Newsletter" in r, r)
    do("type", n=box, text="Ann Example")
    press("Newsletter", "CheckBox")
    check("tick shows", "Newsletter [x]" in look(), look())
    r = act("click", n=next((i for i, e in enumerate(ss._elements()[0]) if e["name"] == "Get the tool"), 0),
            expect_name="Get the tool")
    check("download link refused", r.startswith("REFUSED"), r)
    check("download address refused", act("browse", text=url + "x.deb").startswith("REFUSED"))
    check("ctrl+s refused", act("key", keys="ctrl+s").startswith("REFUSED"))
    press("Continue", "Button")
    ok = settle(lambda: any(h.startswith("/done") for h in HITS))
    got = parse_qs(urlsplit(next((h for h in HITS if h.startswith("/done")), "")).query)
    check("the site received the form", ok and got.get("who") == ["Ann Example"] and got.get("news") == ["yes"], HITS)
    do("browse", text=url + "next")
    check("browse in the same window", settle(lambda: "You are on /next" in ss.screen_text(), 6), ss.screen_text())
    check("the program link was never opened", not any("setup.exe" in h for h in HITS), HITS)


def safety():
    guard.start()
    check("safety layer works here", guard.native.problem() is None, guard.native.problem())
    subprocess.Popen(["mousepad"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    settle(lambda: ss.host._top_windows())
    time.sleep(1)

    def ask(clicker):
        res, out = {}, {}
        t = threading.Thread(target=lambda: out.update(v=guard.confirm("Test question", res)))
        t.start()
        settle(lambda: "allow_xy" in res)
        time.sleep(0.6)
        clicker(*res["allow_xy"])
        t.join(1.5)
        return t, out, res

    def fake(x, y):
        subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], check=True)
    had = guard._blocked["mouse"]
    t, out, res = ask(fake)
    check("a synthetic click on Allow does nothing", t.is_alive() and guard._blocked["mouse"] > had, out)
    ss.pyautogui.click(*res["allow_xy"])
    t.join(1.0)
    check("the server's own click on Allow does nothing", t.is_alive(), out)
    time.sleep(guard.native.PROOF_S + 0.2)
    hand("mousemove", *res["allow_xy"], "click", 1)
    t.join(3)
    check("a real click on Allow is accepted", out.get("v") is True, out)

    r = act("type", text="before stop")
    check("typing works before stop", r.startswith("DONE"), r)
    hand("keydown", "ctrl", "keydown", "alt", "keydown", "q")
    time.sleep(0.2)
    hand("keyup", "q", "keyup", "alt", "keyup", "ctrl")
    check("Ctrl+Alt+Q stops", settle(guard.CONTROL.stopped), guard.CONTROL.state)
    r = act("type", text="after stop")
    check("nothing is done after stop", r.startswith("STOPPED") and "after stop" not in ss.screen_text(), r)
    guard.CONTROL.set("ready")
    for k in ("alt+f4", "del", "shift+ctrl+delete", "ctrl+w", "super+l", "alt+f2", "ctrl+alt+t", "ctrl+alt+q"):
        check(f"key {k} refused", act("key", keys=k).startswith("REFUSED"))
    os.environ["LOCAL_SCREEN_CONFIRM"] = "all"
    guard.CONFIRM_TIMEOUT_S = 1
    r = act("type", text="without yes")
    check("confirm=all: no click, no action", r.startswith("DENIED") and "without yes" not in ss.screen_text(), r)
    del os.environ["LOCAL_SCREEN_CONFIRM"]
    for name, env in (("Wayland", {"WAYLAND_DISPLAY": "wayland-0"}), ("no display", {"DISPLAY": ""})):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import guard\ntry: guard.work_monitor(); print('ACTS')\nexcept guard.PinError as e: print(e)"
        p = subprocess.run([sys.executable, "-c", code, os.path.dirname(guard.__file__)], capture_output=True, text=True,
                           env={**os.environ, **env}, timeout=20)
        check(f"{name}: every tool refuses", p.stdout and "ACTS" not in p.stdout, p.stdout + p.stderr)


def beside():
    """Side by side: the user's window, keyboard focus, pointer and clipboard stay theirs."""
    mine = os.path.join(HOME, "mine.txt")
    open(mine, "w").write("my own text\n")
    subprocess.Popen(["gnome-text-editor", "--standalone", mine], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    settle(lambda: ss.host._top_windows(), 8)
    time.sleep(0.8)
    user = x11.active()
    subprocess.run(["xclip", "-selection", "clipboard", "-i"], input="my clipboard", text=True, stdout=subprocess.DEVNULL)
    act("open_app", app="calculator")
    agent = desk.agent_hwnd()
    check("the launch gave the focus back", x11.active() == user != agent, x11.title(x11.active()))
    x11.activate(user)
    x11.warp(1500, 900)
    for b in "2+3=":
        r = ss.screen_do(f"click {b}")
        check(f"press {b} without focus", "direct" in r and x11.active() == user, r)
    check("pointer untouched", guard.cursor() == (1500, 900), guard.cursor())
    do("key", keys="ctrl+a")
    check("after real keys: focus and pointer are back", x11.active() == user and guard.cursor() == (1500, 900),
          (x11.title(x11.active()), guard.cursor()))
    img = ss._window_image(agent)
    check("a covered window can still be captured", img is not None and len(set(img.resize((60, 60)).tobytes())) > 5)
    r = act("switch", text="mine.txt")
    r = act("type", text="agent text")
    got = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, text=True, timeout=5).stdout
    check("clipboard is put back after typing", got == "my clipboard" and r.startswith("DONE"), (got, r))
    subprocess.Popen(["zenity", "--password", "--title", "Unlock", "--class", "gcr-prompter", "--name", "gcr-prompter"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    settle(lambda: any("Unlock" in x11.title(h) for h in x11.stack()))
    r = act("switch", text="Unlock")
    check("a system password prompt is out of reach", r.startswith("NOT DONE"), r)


if __name__ == "__main__":
    t0 = time.time()
    globals()[sys.argv[2]]()
    print(f"{sys.argv[2]}: {'PASS' if not FAILS else f'{len(FAILS)} FAILED'} in {time.time() - t0:.0f} s")
    os._exit(1 if FAILS else 0)
