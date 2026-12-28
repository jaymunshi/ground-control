"""Live check of saved jobs on a web form: text, check box, radio button, drop-down, a second page, and Submit.
Serves its own page on this PC. Direct actions only. Run: python tests/live_jobs_web.py"""
import http.server
import os
import sys
import tempfile
import threading
import time

TMP = tempfile.TemporaryDirectory()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import gcconfig  # noqa: E402

os.environ["LOCAL_SCREEN_MONITOR"] = os.environ.get("LOCAL_SCREEN_MONITOR") or gcconfig.get("monitor")
os.environ["LOCAL_SCREEN_CONFIRM"] = "off"
os.environ["APPDATA"] = TMP.name
import desk  # noqa: E402
import guard  # noqa: E402
import screen_server as ss  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402

FORM = b"""<!doctype html><meta charset=utf-8><title>New contact</title><body style="font:20px sans-serif"><h1>New contact</h1>
<form action=/review method=get><p><label>Full name <input name=name></label><p><label>Company <input name=company></label>
<p><label>Password <input type=password name=pw></label>
<p><label><input type=checkbox name=news value=yes>Newsletter</label>
<p><label><input type=radio name=kind value=Lead>Lead</label> <label><input type=radio name=kind value=Customer>Customer</label>
<p><label>Region <select name=region><option>North<option>South<option>West</select></label>
<p><button>Review</button></form>"""
results, saved, asked = [], [], []


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        from urllib.parse import parse_qsl, urlsplit
        u, page = urlsplit(self.path), FORM
        q = dict(parse_qsl(u.query))
        if u.path == "/review":
            line = " / ".join(q.get(k, "-") for k in ("name", "company", "news", "kind", "region"))
            page = (f"<!doctype html><title>Review contact</title><h1>Review</h1><p>{line}</p>"
                    f"<form action=/saved><input type=hidden name=line value='{line}'><button>Submit</button></form>").encode()
        elif u.path == "/saved":
            saved.append(q["line"])
            page = f"<!doctype html><title>Contact saved</title><h1>Saved {q['line']}</h1>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)


def check(name, ok, reply=""):
    results.append(bool(ok))
    print("PASS" if ok else "FAIL", name, "|", str(reply).split("\n")[0][:230], flush=True)
    if not ok:
        els, _ = ss._elements(None, ss.MAX_FILTERED)
        print("     window:", ss._window_id(), "|", [f"{e['type']}:{e['name'][:24]}{e['state']}" for e in els][-22:], flush=True)


def no_real_input(_h):
    raise desk.Busy("WAITING: real input is blocked in this test")


def act(action, name=None, kind=None, **k):
    i = None
    for _ in range(20):
        els, _t = ss._elements(None, ss.MAX_FILTERED)
        i = next((i for i, e in enumerate(els) if e["name"] == name and kind in (None, e["type"])), None)
        if name is None or i is not None:
            break
        time.sleep(0.4)
    r = ss.screen_act(action, n=i, expect_name=name, **k) if name is None or i is not None else f"MISSING {name}"
    if not r.startswith("DONE"):
        check(f"record {action} {name}", False, r)


def pages():
    """Browser windows that show a page of this test."""
    out = set()

    def each(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Chrome_WidgetWin_1" \
                and win32gui.GetWindowText(h).startswith(("New contact - ", "Review contact - ", "Contact saved - ")):
            out.add(h)
        return True
    win32gui.EnumWindows(each, None)
    return out


def main():
    desk.real_input = no_real_input
    already = pages()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/"
    answer = [True]
    guard.confirm = lambda q, result=None: asked.append(q) or answer[0]   # stands in for the person's click
    try:
        ss.job_record("add contact")
        act("open_app", app=url)
        act("type", "Full name", "Edit", text="Ann Example")
        act("type", "Company", "Edit", text="Acme Test")
        act("click", "Newsletter", "CheckBox")
        act("click", "Customer", "RadioButton")
        act("click", "Region", "ComboBox")
        act("click", "West", "ListItem")
        act("click", "Review", "Button")
        act("click", "Submit", "Button")
        check("recorded run saved the contact", saved == ["Ann Example / Acme Test / yes / Customer / West"], saved)
        r = ss.job_save({"name": "Ann Example", "company": "Acme Test", "kind": "Customer", "region": "West"},
                        "Saved Ann Example / Acme Test")
        check("saved", r.startswith("DONE"), r)
        print(r)
        for who in (("Bo Sample", "Globex Test", "Lead", "South"), ("Cy Demo", "Initech Test", "Customer", "North"),
                    ("D'Arcy {x} & Co", "50% Test", "Lead", "West")):
            asked.clear()
            r = ss.job_run("add contact", dict(zip(("name", "company", "kind", "region"), who)))
            want = " / ".join((who[0], who[1], "yes", who[2], who[3]))
            if "'" in who[0]:
                want = None   # the test page itself cannot hold a quote; the typed text is checked below
            check(f"replay {who[0]}", (r.startswith("DONE") and saved[-1] == want) if want else "Submit" in " ".join(asked), r)
            check("Submit asked for Allow once", len(asked) == 1 and "Submit" in asked[0], asked)
        rows = [dict(zip(("name", "company", "kind", "region"), (f"Row {n}", "Batch Test", "Lead", "West"))) for n in (1, 2, 3)]
        asked.clear()
        first = pages()
        r = ss.job_run("add contact", rows=rows)
        time.sleep(1)
        now = pages()
        check("three rows leave one window, and older windows stay", first <= now and len(now - first) == 1,
              f"{len(first)} before, {len(now)} after")
        check("three rows into the form", r.startswith("DONE") and [x.split(" /")[0] for x in saved[-3:]] ==
              ["Row 1", "Row 2", "Row 3"] and len(asked) == 3, r)
        count = len(saved)
        r = ss.job_run("add contact", rows=[rows[0], {"name": "x"}])
        check("a bad row stops everything before the first click", r.startswith("NOT DONE: row 2") and len(saved) == count, r)
        asked.clear()
        os.environ["LOCAL_SCREEN_WORKBENCH"] = "1"   # the agent's own PC: a replay submits without asking
        r = ss.job_run("add contact", rows=rows[:2])
        check("office VM: two rows submitted, nobody asked", r.startswith("DONE") and not asked
              and len(saved) == count + 2, f"{r} {asked}")
        os.environ["LOCAL_SCREEN_ASK_SUBMIT"] = "1"
        r = ss.job_run("add contact", rows=rows[:1])
        check("office VM with ask_submit=1: asked", r.startswith("DONE") and len(asked) == 1, asked)
        os.environ["LOCAL_SCREEN_ASK_SUBMIT"] = ""
        os.environ["LOCAL_SCREEN_WORKBENCH"] = ""
        answer[0], count = False, len(saved)
        r = ss.job_run("add contact", {"name": "No One", "company": "None Test", "kind": "Lead", "region": "South"})
        check("Deny: nothing is submitted", r.startswith("DENIED") and len(saved) == count, r)
        act("open_app", app=url)
        ss.job_record("tick")
        act("click", "Newsletter", "CheckBox")
        r = ss.job_save()
        check("a job without blanks is not saved by accident", r.startswith("NOT DONE: no blanks"), r)
        ss.job_save(fixed=True)
        for want in ("already ticked: left alone", "ticked again: left alone"):
            r = ss.job_run("tick")
            els, _t = ss._elements(None, ss.MAX_FILTERED)
            box = next((e["state"] for e in els if e["name"] == "Newsletter" and e["type"] == "CheckBox"), "?")
            check(f"check box {want}", r.startswith("DONE") and box.strip() == "[x]", f"{r} {box}")
        ss.job_record("login")
        act("open_app", app=url)
        # typing a password needs the real keyboard, blocked here: record what the server saw of the field instead
        els, _t = ss._elements(None, ss.MAX_FILTERED)
        field = ss._control(next(e["ref"] for e in els if e["name"] == "Password" and e["type"] == "Edit"))
        ss.jobs.add("type", {"text": "hunter2"}, field, ss._window_id(), ss._window_id())
        r = ss.job_save(fixed=True)
        text = open(ss.jobs.file_of("login"), encoding="utf-8").read()
        check("the password is not in the file", r.startswith("DONE") and "hunter2" not in text and '"secret": true' in text, r)
        r = ss.job_run("login")
        check("replay stops for the person to type it", r.startswith("NOT DONE: stopped at step 2") and "password" in r, r)
    finally:
        for h in pages() - already:            # every row of a job opens its own window
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        time.sleep(1)
    print("ALL PASS" if all(results) else "FAILED", len(results))
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        sys.stdout.flush()
        os._exit(code)
