"""Overnight, all-local run: Qwen (llama.cpp on this laptop) is the brain for both steps, recorded.

  python night_local.py [--research-minutes 240] [--report-minutes 120]

1. start Qwen (start_qwen.ps1)            4. Qwen writes the analyst report + comps workbook from its own research
2. resume the VM                          5. stop Qwen (always), pause the VM (always)
3. Qwen researches from scratch (Edge)    6. score Qwen's research against the Claude answer key
Results: %USERPROFILE%\\colleague\\night-<date>.json; videos in %USERPROFILE%\\colleague\\recordings.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import colleague  # noqa: E402
import score_research  # noqa: E402

HOME = os.path.join(os.path.expanduser("~"), "colleague")
REC = os.path.join(HOME, "recordings")
KEY = os.path.join(HOME, "reference_research_claude.json")
RESEARCH = open(os.path.join(HOME, "research_task.txt"), encoding="utf-8").read()
REPORT = """You are the analyst. in/research.json is your own research pack on US-listed specialty chemical companies
(figures from 10-Ks, USD millions, with source URLs); in/method_notes.md has your notes on how sell-side reports are built.
Produce a sector report of the quality a top research desk would publish. Findings only: no Buy/Sell/Hold ratings,
no price targets, no investment advice.

1. out/comps.xlsx, built by script with formulas (recalculate with gcwork.recalc and read back with gcwork.values):
   sheet 'Data' (one row per company, every raw figure), sheet 'Comps' (revenue, growth %, operating margin %,
   net margin %, net debt, net debt / revenue, each as a formula on 'Data'), sector medians with and without
   the commodity-leaning names you flagged, and ranks.
2. out/report.docx (python-docx): title page; executive summary (5 bullets with numbers); sector overview
   (what specialty chemicals are, end markets, cycle); methodology and data (sources, fiscal-year differences,
   GAAP not adjusted, what is missing); comparative analysis (growth, profitability, balance sheet) with the comps
   table; one paragraph per company (business, segments, the year's numbers, what stands out); risks and caveats;
   appendix of sources. Every number in the text must come from comps.xlsx values; write them by script, not by hand.
3. out/report.pdf via gcwork.to_pdf.
Checks: every figure quoted in report.docx is found in comps.xlsx values (script), comps has no formula errors,
all companies appear in both files, the PDF exists. Write the checks with gcwork.check / write_checks.
"""


def _ps_file(script: str, *args: str) -> str:
    # stdout to a FILE, not a pipe: llama-server inherits the handle and a pipe would never close (hung 12-23)
    path = os.path.join(HOME, "start_qwen.out")
    with open(path, "w", encoding="utf-8") as f:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, *args],  # noqa: S603,S607
                       stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=600, check=True)
    return open(path, encoding="utf-8", errors="replace").read().strip()


HIDE_CONSOLES = """import ctypes
u = ctypes.windll.user32
hidden = []
def cb(h, _):
    n = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(h, n, 512)
    if u.IsWindowVisible(h) and n.value.lower().endswith(("powershell.exe", "cmd.exe")):
        u.ShowWindow(h, 0)
        hidden.append(n.value)
    return True
u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
print("hidden", hidden)
"""


def _reconnect_viewer() -> str:
    """vmconnect drops its session when the VM is saved and resumed: press Reconnect and put it back on the right screen."""
    from pywinauto import Desktop
    import win32gui
    wins = [w for w in Desktop(backend="uia").windows() if "gc-office on localhost" in w.window_text()]
    if not wins:
        subprocess.Popen(["vmconnect.exe", "localhost", colleague.VM])  # noqa: S603,S607
        time.sleep(10)
        wins = [w for w in Desktop(backend="uia").windows() if "gc-office on localhost" in w.window_text()]
    if not wins:
        return "viewer not found"
    w = wins[0]
    for b in w.descendants(control_type="Button"):
        if b.window_text() == "Reconnect":
            b.invoke()
            time.sleep(10)
    win32gui.MoveWindow(w.handle, 2066, 20, 1628, 1010, True)
    return "viewer ok"


def prepare_stage() -> dict:
    url = colleague.ensure_vm()
    time.sleep(10)
    return {"consoles": colleague.call(url, "run_script", code=HIDE_CONSOLES, seconds=30)[:200],
            "viewer": _viewer_safe()}


def _viewer_safe() -> str:
    try:  # cosmetic only (the recording is from Hyper-V); a locked host has no UI to drive
        return _reconnect_viewer()
    except Exception as e:  # noqa: BLE001  viewer is optional
        return f"viewer skipped: {type(e).__name__}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--research-minutes", type=int, default=240)
    ap.add_argument("--report-minutes", type=int, default=120)
    a = ap.parse_args()
    day = dt.date.today().isoformat()
    out = os.path.join(HOME, f"night-{day}.json")
    res: dict = {"started": dt.datetime.now().isoformat(timespec="seconds")}
    started = _ps_file(os.path.join(HERE, "start_qwen.ps1"))
    pid = int(re.search(r"pid=(\d+)", started).group(1))
    res["qwen_pid"] = pid
    gov = subprocess.Popen([sys.executable, os.path.join(HERE, "heat_governor.py")],  # noqa: S603
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    colleague.QWEN_URL = "http://127.0.0.1:8092"  # every Qwen request passes the heat governor
    time.sleep(3)
    try:
        res["stage"] = prepare_stage()
        r1 = colleague.run(RESEARCH, [], minutes=a.research_minutes, rollback=False, brain="qwen",
                           record=os.path.join(REC, f"qwen-research-{day}.mp4"))
        res["research"] = {k: r1.get(k) for k in ("id", "status", "reason", "minutes")}
        rj = os.path.join(colleague.TASKS, r1["id"], "out", "research.json")
        if os.path.exists(rj) and os.path.exists(KEY):
            sc = score_research.score(json.load(open(rj, encoding="utf-8")), json.load(open(KEY, encoding="utf-8")), 0.005)
            res["score_vs_claude"] = {k: sc[k] for k in ("covered", "reference_companies", "accuracy", "per_field")}
            notes = os.path.join(colleague.TASKS, r1["id"], "out", "method_notes.md")
            files = [rj] + ([notes] if os.path.exists(notes) else [])
            r2 = colleague.run(REPORT, files, minutes=a.report_minutes, rollback=False, brain="qwen",
                               record=os.path.join(REC, f"qwen-report-{day}.mp4"))
            res["report"] = {k: r2.get(k) for k in ("id", "status", "reason", "minutes", "outputs")}
        else:
            res["report"] = "skipped: no research.json from the research step"
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)  # noqa: S603,S607
        gov.kill()
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Save-VM {colleague.VM}"],  # noqa: S603,S607
                       capture_output=True, check=False)
        res["finished"] = dt.datetime.now().isoformat(timespec="seconds")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        colleague.notify("Night run finished", json.dumps(res.get("score_vs_claude", res.get("research", {})))[:180])
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
