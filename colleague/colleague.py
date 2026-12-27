"""colleague: hand a task to Ground Control's office VM and get back finished files, checks and a report.

  python colleague.py run "Build a budget sheet from in/expenses.csv ..." [--file path ...] [--minutes 45]
  python colleague.py status            list tasks and their state
  python colleague.py stop <task-id>    stop a running worker

Each run: VM checkpoint -> inputs copied to the VM work folder -> a background Claude Code worker (claude -p, the
user's subscription, no API key) that may ONLY use the office VM's Ground Control tools -> outputs copied back
-> PASS only if the scripted checks pass -> on FAIL the VM is restored to the checkpoint -> Windows notification.
Task folders: %USERPROFILE%\\colleague\\tasks\\<id> (in/, out/, worker.json, state.json, mcp.json with the secret).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import datetime as dt
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import gcconfig  # noqa: E402  the control panel's settings: default planner, Glimmer URL

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
VMDIR = os.path.join(PLUGIN, "vm")
TASKS = os.path.join(os.path.expanduser("~"), "colleague", "tasks")
VM = "gc-office"
KEEP_CHECKPOINTS = 3
SERVER = "office"
BUILTINS_OFF = ["Bash", "Edit", "Write", "Read", "Glob", "Grep", "WebFetch", "WebSearch", "NotebookEdit",
                "Agent", "Task", "PowerShell", "Skill"]

BRIEF = """You are a colleague working in your own Windows 11 office VM (LibreOffice Calc and Writer, Edge, no
accounts). You can ONLY use the `office` tools: run_script, file_put, file_get, file_list (the VM work folder) and
screen_look, screen_text, screen_find, screen_shot, screen_act (the VM screen). Nothing on the user's own PC is reachable.

Task id: {tid}. Your folder in the VM work folder is `{tid}/`: inputs are in `{tid}/in/`, put every result in
`{tid}/out/`. Use relative paths that start with `{tid}/`.

How to work:
1. Look at the inputs first (file_list, run_script). Plan briefly.
2. Build files with scripts (openpyxl, python-docx, pandas) through run_script. After writing formulas call
   gcwork.recalc(path), then read numbers back with gcwork.values(path). Save .xlsx/.docx unless told otherwise.
3. Use the screen (open_app "libreoffice calc"/"libreoffice writer", clicks) only when the task needs the app
   itself. Dismiss pop-ups such as welcome, tips or "Text Import" (OK) and keep going.
4. Verify with a script: import gcwork; gcwork.check("name", condition, detail) for every requirement of the
   task (values, totals, row counts, no formula errors like #REF!/#DIV/0!/#NAME?, file opens), then
   gcwork.write_checks("{tid}/out/CHECKS.json"). Fix and re-check until all pass, or explain why not.
5. Write `{tid}/out/REPORT.md`: what you made, the key numbers, the checks, anything uncertain.
Never sign in to anything, never use the web unless the task says so, never delete files outside `{tid}/`.
Finish with a 3-line summary.

TASK:
{task}
"""


def _ps(cmd: str, timeout: int = 300) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,  # noqa: S603,S607
                       timeout=timeout, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"powershell failed: {cmd[:80]}... {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def _token() -> str:
    return open(os.path.join(VMDIR, "share", "token.txt"), encoding="utf-8").read().strip()


def ensure_vm() -> str:
    """Start the VM if needed and return the URL of its Ground Control once the port answers."""
    if _ps(f"(Get-VM {VM}).State") != "Running":
        _ps(f"Start-VM {VM}")
    deadline = time.time() + 300   # a closed port makes each test take ~20 s: count time, not tries (12-26)
    while time.time() < deadline:
        ip = _ps(f"(Get-VMNetworkAdapter {VM}).IPAddresses | Where-Object {{ $_ -match '^\\d+\\.\\d+\\.\\d+\\.\\d+$' }} "
                 "| Select-Object -First 1")
        if ip and _ps(f"(Test-NetConnection {ip} -Port 8765 -WarningAction SilentlyContinue).TcpTestSucceeded") == "True":
            return f"http://{ip}:8765/mcp/{_token()}"
        time.sleep(5)
    raise RuntimeError("the office VM's Ground Control did not answer within 5 minutes")


async def _call(url: str, tool: str, args: dict) -> str:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with streamable_http_client(url) as st, ClientSession(st[0], st[1]) as s:
        await s.initialize()
        r = await s.call_tool(tool, args)
        return r.content[0].text


def call(url: str, tool: str, **args) -> str:
    return asyncio.run(_call(url, tool, args))


def checkpoint(tid: str) -> str:
    name = f"colleague-{tid}"
    _ps(f"Checkpoint-VM -Name {VM} -SnapshotName '{name}'", timeout=600)
    old = _ps(f"Get-VMSnapshot -VMName {VM} | Where-Object Name -like 'colleague-*' | Sort-Object CreationTime "
              f"| Select-Object -SkipLast {KEEP_CHECKPOINTS} -ExpandProperty Name")
    for n in [x for x in old.splitlines() if x.strip()]:
        _ps(f"Remove-VMSnapshot -VMName {VM} -Name '{n.strip()}'", timeout=600)
    return name


def restore(name: str) -> None:
    _ps(f"Restore-VMSnapshot -VMName {VM} -Name '{name}' -Confirm:$false; Start-VM {VM}", timeout=900)


def notify(title: str, text: str) -> None:
    """Windows toast on the laptop; never fails the run."""
    t = title.replace("'", "''")
    b = text.replace("'", "''")[:200]
    cmd = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
           "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
           f"$n = $x.GetElementsByTagName('text'); $n.Item(0).AppendChild($x.CreateTextNode('{t}')) > $null;"
           f"$n.Item(1).AppendChild($x.CreateTextNode('{b}')) > $null;"
           "$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
           "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        _ps(cmd, timeout=30)
    except Exception as exc:  # a toast is a courtesy: report and carry on
        print(f"(notification not shown: {exc})")


def _ffmpeg() -> str:
    """GC_FFMPEG, else the imageio-ffmpeg binary if installed, else ffmpeg on PATH."""
    if os.environ.get("GC_FFMPEG"):
        return os.environ["GC_FFMPEG"]
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return "ffmpeg"


FFMPEG = _ffmpeg()
REC = (1920, 0, 1920, 1080)  # the right screen only; nothing on the left screen is recorded


class _Recorder:
    """ffmpeg on the right screen; if capture dies (gdigrab error 5 when the desktop switches, 12-23),
    a watcher starts a new part file: path, path.part2.mp4, ... (bounded: 50 parts)."""

    def __init__(self, path: str):
        import threading
        self.path, self.part, self.stopping = path, 1, False
        self.p = _ffmpeg(path)
        self.t = threading.Thread(target=self._watch, daemon=True)
        self.t.start()

    def _watch(self) -> None:
        while not self.stopping and self.part < 50:
            if self.p.poll() is not None and not self.stopping:
                time.sleep(5)
                self.part += 1
                stem, ext = os.path.splitext(self.path)
                self.p = _ffmpeg(f"{stem}.part{self.part}{ext}")
            time.sleep(5)

    def stop(self) -> None:
        self.stopping = True
        _stop_ffmpeg(self.p)


class _VmRecorder:
    """The VM's own screen from Hyper-V thumbnails (vm/vm_record.ps1): keeps recording while the host is locked."""

    def __init__(self, path: str):
        self.stopfile = path + ".stop"
        if os.path.exists(self.stopfile):
            os.remove(self.stopfile)
        script = os.path.join(os.path.dirname(HERE), "vm", "vm_record.ps1")
        self.p = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,  # noqa: S603,S607
                                   "-Out", path, "-Stop", self.stopfile, "-Name", VM],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        open(self.stopfile, "w").close()
        try:
            self.p.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.p.kill()
        os.remove(self.stopfile)


def _start_recording(path: str):
    """GC_REC=screen: the host's right screen (needs an unlocked desktop); default: the VM's own screen."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return _Recorder(path) if os.environ.get("GC_REC") == "screen" else _VmRecorder(path)


def _ffmpeg(path: str):
    return subprocess.Popen([FFMPEG, "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", "10",  # noqa: S603
                             "-offset_x", str(REC[0]), "-offset_y", str(REC[1]), "-video_size", f"{REC[2]}x{REC[3]}",
                             "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                             "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov", "-threads", "1", path],
                            stdin=subprocess.PIPE)


def _stop_recording(rec) -> None:
    rec.stop()


def _stop_ffmpeg(rec) -> None:
    if rec.poll() is not None:
        return
    try:
        rec.stdin.write(b"q")
        rec.stdin.flush()
        rec.wait(timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        rec.kill()


def _save_state(tdir: str, **kw) -> dict:
    p = os.path.join(tdir, "state.json")
    st = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    st.update(kw)
    with open(p + ".part", "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(p + ".part", p)
    return st


def _upload(url: str, tid: str, files: list[str]) -> None:
    call(url, "file_put", path=f"{tid}/out/.keep", text="")
    for f in files:
        data = base64.b64encode(open(f, "rb").read()).decode("ascii")
        res = call(url, "file_put", path=f"{tid}/in/{os.path.basename(f)}", base64_data=data)
        if not res.startswith("DONE"):
            raise RuntimeError(f"upload of {f} failed: {res}")


CHUNK = 256 * 1024  # matches workbench.CHUNK (1 MB SSE event cap; result sent twice)


def _fetch(url: str, rel: str, size: int) -> bytes:
    """One VM file, in pieces when it is large (a whole file over ~350 KB overflows one 1 MB event)."""
    if size <= CHUNK:
        return base64.b64decode(call(url, "file_get", path=rel, as_base64=True))
    parts = []
    for off in range(0, size, CHUNK):
        part = call(url, "file_get", path=rel, as_base64=True, offset=off, length=CHUNK)
        if part.startswith("NOT DONE"):
            raise RuntimeError(part)
        parts.append(base64.b64decode(part))
    data = b"".join(parts)
    if len(data) != size:
        raise RuntimeError(f"got {len(data)} of {size} bytes (VM server too old for pieces? rerun vm setup)")
    return data


def _download(url: str, tid: str, tdir: str) -> list[str]:
    """Copy the task's out folder to the host. A file that fails is logged and skipped; the run goes on."""
    listing = call(url, "file_list", path=f"{tid}/out")
    got, failed = [], []
    for line in listing.splitlines():
        rel, _, size = line.rpartition("  ")
        rel = rel.strip()
        if not rel or rel.startswith(("NOT DONE", "(empty)")) or rel.endswith(".keep"):
            continue
        try:
            data = _fetch(url, rel, int(size))
        except (RuntimeError, ValueError) as e:  # binascii.Error is a ValueError
            failed.append(f"{rel}: {e}")
            continue
        dest = os.path.join(tdir, "out", os.path.relpath(rel, f"{tid}/out"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest + ".part", "wb") as f:
            f.write(data)
        os.replace(dest + ".part", dest)
        got.append(dest)
    if failed:
        with open(os.path.join(tdir, "download_errors.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(failed) + "\n")
    return got


QWEN_URL = os.environ.get("GC_QWEN_URL", "http://127.0.0.1:8091")


GLIMMER_URL = os.environ.get("GC_GLIMMER_URL") or gcconfig.get("glimmer_url")
GLIMMER_MODEL = os.environ.get("GC_GLIMMER_MODEL", "Muse Glimmer 1.5 30B NVFP4")
BRAIN_MODEL = {"qwen": "qwen", "glimmer": GLIMMER_MODEL}


def _glimmer_key() -> str:
    """The Glimmer key from ~/.secrets/glimmer.env (or .env.txt): a GLIMMER_API_KEY=... line, or the bare key
    alone in the file. Never printed or logged."""
    home = os.path.expanduser("~")
    for name in ("glimmer.env", "glimmer.env.txt"):
        path = os.path.join(home, ".secrets", name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8-sig") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
        for line in lines:
            key, sep, value = line.partition("=")
            if sep and key.strip() == "GLIMMER_API_KEY":
                return value.strip().strip('"')
        if len(lines) == 1 and "=" not in lines[0] and " " not in lines[0]:
            return lines[0].strip('"')
    raise SystemExit("GLIMMER_API_KEY not found in ~/.secrets/glimmer.env(.txt)")


def _local_brain_env(url: str, key: str, model: str) -> dict:
    return dict(ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY=key, ANTHROPIC_AUTH_TOKEN="",
                ANTHROPIC_MODEL=model, ANTHROPIC_DEFAULT_HAIKU_MODEL=model, ANTHROPIC_DEFAULT_SONNET_MODEL=model,
                ANTHROPIC_DEFAULT_OPUS_MODEL=model, ANTHROPIC_SMALL_FAST_MODEL=model,
                CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", ENABLE_TOOL_SEARCH="false",
                CLAUDE_CODE_MAX_OUTPUT_TOKENS="16000", API_TIMEOUT_MS="600000")


def _brain_env(brain: str) -> dict:
    """Environment for the worker. brain='qwen': Claude Code's harness talks to local Qwen on llama.cpp's
    Anthropic-style endpoint, so no request leaves the laptop for the model."""
    env = dict(os.environ)
    if brain == "qwen":  # a 16k output cap: a runaway answer (128k, 12-23) killed a 3 h run
        env.update(_local_brain_env(QWEN_URL, "local", "qwen"))
    elif brain == "glimmer":  # Glimmer on a GPU box on your network; nothing goes to Anthropic
        env.update(_local_brain_env(GLIMMER_URL, _glimmer_key(), GLIMMER_MODEL))
    return env


def _worker(tid: str, tdir: str, url: str, task: str, minutes: int, model: str | None = None,
            brain: str = "claude") -> dict:
    mcp_json = os.path.join(tdir, "mcp.json")
    with open(mcp_json, "w", encoding="utf-8") as f:
        json.dump({"mcpServers": {SERVER: {"type": "http", "url": url}}}, f)
    cmd = ["claude", "-p", BRIEF.format(tid=tid, task=task), "--output-format", "json", "--strict-mcp-config",
           "--mcp-config", mcp_json, "--permission-mode", "dontAsk", "--allowedTools", f"mcp__{SERVER}",
           *(["--model", BRAIN_MODEL[brain]] if brain in BRAIN_MODEL else (["--model", model] if model else [])),
           "--disallowedTools", *BUILTINS_OFF]
    log = open(os.path.join(tdir, "worker.json"), "w", encoding="utf-8")
    p = subprocess.Popen(cmd, cwd=tdir, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,  # noqa: S603
                         env=_brain_env(brain))
    _save_state(tdir, status="running", worker_pid=p.pid)
    try:
        p.wait(timeout=minutes * 60)
        return {"exit": p.returncode, "timed_out": False}
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, check=False)  # noqa: S603,S607
        return {"exit": None, "timed_out": True}
    finally:
        log.close()


def _verdict(url: str, tid: str, tdir: str, checker: str | None) -> tuple[bool, str]:
    """PASS comes from scripts: the suite's own checker if given, else the worker's CHECKS.json."""
    if checker:
        code = open(checker, encoding="utf-8").read().replace("{TID}", tid)
        out = call(url, "run_script", code=code, seconds=300)
        with open(os.path.join(tdir, "checker.txt"), "w", encoding="utf-8") as f:
            f.write(out)
        return ("VERDICT PASS" in out, out[-400:])
    p = os.path.join(tdir, "out", "CHECKS.json")
    if not os.path.exists(p):
        return False, "no CHECKS.json: the worker did not verify its result"
    c = json.load(open(p, encoding="utf-8"))
    n = len(c.get("checks", []))
    failed = [x["name"] for x in c.get("checks", []) if not x.get("pass")]
    return (bool(c.get("pass")) and n > 0, f"{n - len(failed)}/{n} checks pass" + (f"; failed: {failed}" if failed else ""))


# Leftovers that ended up in the 12-25 videos: Edge's "Restore pages" bar and old tabs, a stuck Windows
# "Select an app" dialog, LibreOffice's document recovery window. Cleared before the checkpoint, so a
# rollback also returns to a clean desk.
_CLEAN_DESK = r"""
import glob, os, shutil, subprocess, winreg
for im in ("OpenWith.exe", "msedge.exe", "soffice.exe", "soffice.bin", "notepad.exe", "mspaint.exe", "Photos.exe",
           "AcroRd32.exe", "Acrobat.exe"):
    subprocess.run(["taskkill", "/F", "/IM", im], capture_output=True, check=False)
k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Policies\Microsoft\Edge")
for name, val in (("RestoreOnStartup", 5), ("StartupBoostEnabled", 0), ("HideFirstRunExperience", 1),
                  ("HideRestoreDialogEnabled", 1), ("BackgroundModeEnabled", 0)):
    winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)
edge = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data\Default")
for d in ("Sessions", "Session Storage"):
    shutil.rmtree(os.path.join(edge, d), ignore_errors=True)
left = 0
for f in glob.glob(os.path.expandvars(r"%APPDATA%\LibreOffice\4\user\backup\*")):
    try:
        os.remove(f)
    except OSError:
        left += 1
reg = os.path.expandvars(r"%APPDATA%\LibreOffice\4\user\registrymodifications.xcu")
NO_CAPS = ('<item oor:path="/org.openoffice.Office.Common/AutoCorrect"><prop oor:name="CapitalAtStartSentence" '
           'oor:op="fuse"><value>false</value></prop></item>')
if os.path.isfile(reg):   # forget the recovery list (else a recovery window at start); no auto-capitals (12-26)
    s = open(reg, encoding="utf-8").read()
    lines = [x for x in s.splitlines() if "RecoveryList" not in x and "CapitalAtStartSentence" not in x]
    end = next((i for i in range(len(lines) - 1, -1, -1) if "</oor:items>" in lines[i]), None)
    if end is not None:
        lines.insert(end, NO_CAPS)
    open(reg + ".tmp", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    os.replace(reg + ".tmp", reg)
np = os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.WindowsNotepad_8wekyb3d8bbwe\LocalState")
for d in ("TabState", "WindowState"):   # Notepad reopened an old task's memo.txt (12-26)
    shutil.rmtree(os.path.join(np, d), ignore_errors=True)
for key in (r"Software\Microsoft\Windows\CurrentVersion\Explorer\ComDlg32\OpenSavePidlMRU",
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\ComDlg32\LastVisitedPidlMRU"):
    subprocess.run(["reg", "delete", "HKCU\\" + key, "/f"], capture_output=True, check=False)   # Save As opened an old task's folder
import ctypes
def _close_folder(h, _):   # File Explorer folder windows left from earlier work (12-26: one showed up in a recording)
    b = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetClassNameW(h, b, 64)
    if b.value in ("CabinetWClass", "CASCADIA_HOSTING_WINDOW_CLASS"):   # + visible Terminal windows; the hidden watchdog has none
        ctypes.windll.user32.PostMessageW(h, 0x10, 0, 0)   # WM_CLOSE: the folder window only, not the shell
    return True
ctypes.windll.user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(_close_folder), 0)
print("CLEAN", left)
"""


def _clean_desk(url: str) -> str:
    """Close what earlier runs left open in the VM. Never fails the run; the result goes in the state file."""
    try:
        return call(url, "run_script", code=_CLEAN_DESK, seconds=60).strip()[-80:]
    except Exception as e:  # noqa: BLE001  a dirty desk is cosmetic; the run goes on
        return f"clean failed: {e}"[:200]


def run(task: str, files: list[str], minutes: int = 45, checker: str | None = None, rollback: bool = True,
        model: str | None = None, record: str | None = None, brain: str = "claude") -> dict:
    tid = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    tdir = os.path.join(TASKS, tid)
    os.makedirs(os.path.join(tdir, "out"), exist_ok=True)
    _save_state(tdir, id=tid, task=task, brain=brain, status="starting", started=dt.datetime.now().isoformat(timespec="seconds"))
    url = ensure_vm()
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",  # noqa: S603,S607
                    os.path.join(VMDIR, "register_office.ps1")], capture_output=True, check=False)
    _save_state(tdir, clean=_clean_desk(url))
    cp = checkpoint(tid)
    _save_state(tdir, checkpoint=cp)
    _upload(url, tid, files)
    t0 = time.time()
    rec = _start_recording(record) if record else None
    try:
        w = _worker(tid, tdir, url, task, minutes, model, brain)
    finally:
        if rec:
            _stop_recording(rec)
    url = ensure_vm()
    got = _download(url, tid, tdir)
    subprocess.run(["powershell", "-NoProfile", "-File", os.path.join(VMDIR, "vmctl.ps1"), "shot",  # noqa: S603,S607
                    os.path.join(tdir, "out", "final-screen.png")], capture_output=True, check=False)
    ok, why = _verdict(url, tid, tdir, checker)
    if w["timed_out"]:
        ok, why = False, f"stopped after {minutes} min; " + why
    restored = False
    if not ok and rollback:
        restore(cp)
        restored = True
    st = _save_state(tdir, status="PASS" if ok else "FAIL", reason=why, minutes=round((time.time() - t0) / 60, 1),
                     outputs=[os.path.relpath(g, tdir) for g in got], vm_restored=restored,
                     finished=dt.datetime.now().isoformat(timespec="seconds"))
    notify(f"Colleague {st['status']}: {tid}", why)
    return st


def status() -> None:
    if not os.path.isdir(TASKS):
        print("no tasks yet")
        return
    for tid in sorted(os.listdir(TASKS))[-20:]:
        p = os.path.join(TASKS, tid, "state.json")
        if os.path.exists(p):
            s = json.load(open(p, encoding="utf-8"))
            print(f"{tid}  {s.get('status', '?'):8} {s.get('minutes', '')!s:>5}  {s.get('task', '')[:70]}")


def stop(tid: str) -> None:
    tdir = os.path.join(TASKS, tid)
    s = json.load(open(os.path.join(tdir, "state.json"), encoding="utf-8"))
    pid = s.get("worker_pid")
    if s.get("status") != "running" or not pid:
        print(f"{tid} is not running ({s.get('status')})")
        return
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)  # noqa: S603,S607
    _save_state(tdir, status="STOPPED")
    print(f"stopped worker {pid} of {tid}")


_SERVER_PID = r"""print(open(r"C:\gc\share\server.log", encoding="utf-8", errors="replace").read(400).split("]")[0].split("[")[-1])"""
# Kill only the server process (not its tree): the VM's watchdog loop starts it again in about 5 s.
# taskkill /T or schtasks /end from inside the task left nothing running (12-25).
_RESTART = r"""
import os, subprocess
subprocess.Popen(f"cmd /c ping -n 3 127.0.0.1 >nul & taskkill /F /PID {os.getppid()}", creationflags=0x08 | 0x200,
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("restarting")
"""


def update_vm() -> str:
    """Copy this checkout's server/*.py and *.ps1 into the office VM and restart its Ground Control; checks the new PID."""
    url = ensure_vm()
    try:
        old = call(url, "run_script", code=_SERVER_PID, seconds=30).split()[-1]
    except Exception as exc:  # noqa: BLE001  12-26: a server already down hung this step; say how to start it
        raise RuntimeError("the VM's Ground Control is not answering, so nothing was copied. Start it in the VM: "
                           'schtasks /end /tn "Ground Control" & schtasks /run /tn "Ground Control"') from exc
    files = sorted(f for f in os.listdir(os.path.join(PLUGIN, "server")) if f.endswith((".py", ".ps1")))
    for f in files:
        src = os.path.join(PLUGIN, "server", f).replace("'", "''")
        _ps(f"Copy-VMFile -Name {VM} -SourcePath '{src}' -DestinationPath 'C:\\gc\\plugin\\server\\{f}' "
            "-FileSource Host -Force", timeout=120)
    call(url, "run_script", code=_RESTART, seconds=30)
    for _ in range(12):
        time.sleep(5)
        try:
            new = call(ensure_vm(), "run_script", code=_SERVER_PID, seconds=30).split()[-1]
        except Exception:  # noqa: BLE001  server still coming up
            continue
        if new != old:
            return f"updated {len(files)} files; server restarted (pid {old} -> {new})"
    raise RuntimeError(f"copied {len(files)} files but the server did not restart (pid still {old})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("task")
    r.add_argument("--file", action="append", default=[])
    r.add_argument("--minutes", type=int, default=45)
    r.add_argument("--checker")
    r.add_argument("--no-rollback", action="store_true")
    r.add_argument("--model")
    r.add_argument("--brain", choices=["claude", "qwen", "glimmer"], default=None,
                   help="qwen: local Qwen on llama.cpp (start_qwen.ps1 first); glimmer: Glimmer on your GPU box "
                        "(GC_GLIMMER_URL); with either, nothing goes to Anthropic. Default: the control panel's planner")
    r.add_argument("--record", help="mp4 path: record the VM screen while the worker runs (GC_REC=screen records the right host screen instead)")
    sub.add_parser("status")
    sub.add_parser("update-vm", help="copy server/*.py into the office VM and restart its Ground Control")
    s = sub.add_parser("stop")
    s.add_argument("id")
    a = ap.parse_args()
    if a.cmd == "run":
        print(json.dumps(run(a.task, a.file, a.minutes, a.checker, not a.no_rollback, a.model, a.record,
                             a.brain or gcconfig.get("brain")), indent=1))
    elif a.cmd == "status":
        status()
    elif a.cmd == "update-vm":
        print(update_vm())
    else:
        stop(a.id)


if __name__ == "__main__":
    sys.exit(main())
