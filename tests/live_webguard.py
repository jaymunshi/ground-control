"""Live check of the download hard stop with harmless dummy files. Opens one Edge and one Explorer window on the
work screen, uses direct actions only (real mouse and keyboard are blocked), then closes what it opened.
Run: python tests/live_webguard.py   (LOCAL_SCREEN_MONITOR must be set on a PC with two screens)"""
import functools
import http.server
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import desk  # noqa: E402
import guard  # noqa: E402
import screen_server as ss  # noqa: E402
import webguard  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402

PAGE = """<title>GC hard stop test</title><h1>Hard stop test</h1>
<p><a href="tool.exe">Get the tool</a></p><p><a href="data.zip">Files</a></p><p><a href="get?file=tool.exe">Get it here</a></p><p><button>Download now</button></p>
<p><a href="page2.html">Next page</a></p>
<p><a href="report">Show report</a></p><p><a href="slow">Show slow report</a></p>"""
results = []


class Site(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path not in ("/report", "/slow"):
            return super().do_GET()
        time.sleep(2.5 if self.path == "/slow" else 0)   # nothing in the address says it is a file
        self.send_response(200)
        self.send_header("Content-Disposition", f"attachment; filename=gc-hardstop-test{self.path[1:]}.txt")
        self.send_header("Content-Length", "8")
        self.end_headers()
        self.wfile.write(b"harmless")


def check(name, ok, reply=""):
    results.append(ok)
    print("PASS" if ok else "FAIL", name, "|", str(reply).split("\n")[0][:150], flush=True)
    if not ok:   # what was really on the screen
        els, title = ss._elements(None, ss.MAX_FILTERED)
        print("     window:", ss._window_id(), "| state:", guard.CONTROL.state, "|", len(els), "controls:",
              [e["name"][:28] for e in els if e["type"] in ("Text", "Document", "Hyperlink")][:12], flush=True)


def no_real_input(_h):
    raise desk.Busy("WAITING: real input is blocked in this test")


def row(name):
    els, _ = ss._elements(None, ss.MAX_FILTERED)
    return next(((i, e) for i, e in enumerate(els) if e["name"].lower().startswith(name.lower())), (None, None))


def click(name, double=False):
    i, e = row(name)
    if e is None:
        return f"MISSING {name}"
    return ss._run_action("double_click" if double else "click", n=i, expect_name=e["name"])


def wait_for(name, seconds=15):
    end = time.time() + seconds
    while time.time() < end and row(name)[1] is None:
        time.sleep(0.5)


def main():
    desk.real_input = no_real_input
    before = set(webguard.download_names())
    tmp = os.path.join(tempfile.gettempdir(), f"gc-hardstop-{os.getpid()}")   # mkdtemp's folder is closed to a
    os.makedirs(tmp)                                                          # File Explorer with fewer rights
    web, box = os.path.join(tmp, "web"), os.path.join(tmp, "box")
    os.makedirs(web)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Site, directory=web))
    os.makedirs(os.path.join(box, "folder"))
    for path, text in ((web + "/index.html", PAGE), (web + "/page2.html", "<title>Page two</title>" + PAGE.split("</title>")[1]),
                       (web + "/tool.exe", "not a program"), (web + "/data.zip", "not a zip"),
                       (box + "/setup.exe", "not a program"), (box + "/book.xlsm", "x"), (box + "/notes.txt", "x")):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base, opened = f"http://127.0.0.1:{srv.server_port}/", []
    try:
        ss._run_action("open_app", app=base)
        opened.append(desk.agent_hwnd())
        wait_for("Get the tool")
        check("window is recognised as a browser", ss._where() == "browser", ss._where())
        for name in ("Get the tool", "Files", "Get it here", "Download now"):
            r = click(name)
            check(f"refused: {name}", r.startswith("REFUSED"), r)
            time.sleep(1.1)
        r = ss._run_action("browse", text=base + "tool.exe")
        check("refused: browse to a file", r.startswith("REFUSED"), r)
        time.sleep(1.1)
        r = ss._run_action("browse", text=base + "get?file=tool.exe")
        check("refused: browse to a file behind a plain address", r.startswith("REFUSED"), r)
        time.sleep(1.1)
        r = ss._run_action("key", keys="ctrl+s")
        check("refused: ctrl+s", r.startswith("REFUSED"), r)
        time.sleep(1.1)
        r = click("Show report")
        check("hidden download stops the agent", r.startswith("STOPPED") and guard.CONTROL.stopped(), r)
        guard.CONTROL.set("ready")

        ss._run_action("open_app", app=base)   # a new window: Edge blocks a second download from one tab
        opened.append(desk.agent_hwnd())
        wait_for("Show slow report")
        r = click("Next page")
        check("an ordinary link still works", r.startswith("DONE"), r)
        r = click("Show slow report")
        check("slow download: nothing yet", r.startswith("DONE"), r)
        time.sleep(3.5)
        landed = sorted(webguard.download_names() - before)
        check("slow download: the file has arrived", any("slow" in f for f in landed), landed)
        r = click("Next page")                 # the late file must stop the next step
        check("late download stops the next step", r.startswith("STOPPED") and guard.CONTROL.stopped(), r)
        guard.CONTROL.set("ready")

        ss._run_action("open_app", app="file explorer", text=box)
        opened.append(desk.agent_hwnd())
        wait_for("notes")
        check("window is recognised as Explorer", ss._where() == "explorer", ss._where())
        for name in ("setup", "book"):
            r = click(name, double=True)
            check(f"refused: open {name}", r.startswith("REFUSED"), r)
            time.sleep(1.1)
        for name in ("notes", "folder"):
            _i, e = row(name)
            r = "MISSING" if e is None else ss._click_stop(e, True)
            check(f"allowed: open {name}", r is None, r)
    finally:
        for h in {h for h in opened if h}:
            if any(t in win32gui.GetWindowText(h) for t in ("Hard stop", "hard stop", "Page two", "box")):
                win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        srv.shutdown()
        time.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)
        extra = set(webguard.download_names()) - before
        for f in extra:
            if f.startswith("gc-hardstop-test"):
                os.remove(os.path.join(webguard.downloads_dir(), f))
        print("other new files in Downloads:", sorted(f for f in extra if not f.startswith("gc-hardstop-test")))
    print("ALL PASS" if all(results) else "FAILED", len(results))
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
