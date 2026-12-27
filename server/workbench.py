"""Workbench tools for the office VM only (LOCAL_SCREEN_WORKBENCH=1): run a Python script and move files,
both confined to one work folder. Never enabled on the user's own PC: there, scripts would touch real data.

run_script  - writes the script to WORK/_scripts and runs it with the VM's Python (openpyxl, python-docx,
              pandas and gcwork.py on the path), cwd = WORK, hard time limit, output trimmed.
file_put    - writes a file under WORK (text or base64).
file_get    - reads a file under WORK (text, or base64 for binary).
file_list   - lists files under WORK.
"""
from __future__ import annotations

import base64
import os
import subprocess
import time

from mcp.types import ToolAnnotations

WORK = os.environ.get("LOCAL_SCREEN_WORK", r"C:\gc\work")
PY = os.environ.get("LOCAL_SCREEN_WORK_PY", r"C:\gc\python\python.exe")
PYPATH = os.pathsep.join([r"C:\gc\pylib", r"C:\gc\plugin\server\worklib", r"C:\gc\venv\Lib\site-packages"])
MAX_FILE = 20 * 2**20
CHUNK = 256 * 1024  # one file_get piece: base64 (x1.33) is sent twice per event (text + structured), cap 1 MB
MAX_OUT = 8000
MAX_SECONDS = 600


def _inside(rel: str) -> str | None:
    """Absolute path for rel if it stays inside WORK, else None."""
    if not rel or os.path.isabs(rel) or ":" in rel:
        return None
    full = os.path.realpath(os.path.join(WORK, rel))
    root = os.path.realpath(WORK)
    return full if full == root or full.startswith(root + os.sep) else None


def _trim(s: str) -> str:
    return s if len(s) <= MAX_OUT else s[: MAX_OUT // 2] + f"\n... [{len(s) - MAX_OUT} chars cut] ...\n" + s[-MAX_OUT // 2:]


def register(mcp, gate) -> None:
    """Add the workbench tools to the server. gate() returns a refusal string when the user stopped the agent."""
    os.makedirs(os.path.join(WORK, "_scripts"), exist_ok=True)

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
    def run_script(code: str, seconds: int = 120) -> str:
        """Run a Python 3.12 script INSIDE the office VM, working directory = the work folder. Available: openpyxl,
        python-docx (import docx), pandas, numpy, and gcwork (gcwork.recalc(path) recalculates an .xlsx with
        LibreOffice and returns the path; gcwork.values(path) gives {sheet: [[cell values]]} after recalculation;
        gcwork.to_pdf(path)). Prints come back (trimmed to 8000 chars). seconds: time limit, max 600.
        Use relative paths only. Prefer scripts over clicking for building, reading and checking files."""
        blocked = gate()
        if blocked:
            return blocked
        if not code or len(code) > 100_000:
            return "NOT DONE: code must be 1-100000 chars"
        limit = max(5, min(int(seconds or 120), MAX_SECONDS))
        path = os.path.join(WORK, "_scripts", f"s{int(time.time() * 1000)}.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code)
        env = dict(os.environ, PYTHONPATH=PYPATH, PYTHONIOENCODING="utf-8")
        try:
            r = subprocess.run([PY, path], cwd=WORK, env=env, capture_output=True, text=True,  # noqa: S603  own VM python
                               encoding="utf-8", errors="replace", timeout=limit, check=False)
        except subprocess.TimeoutExpired:
            return f"NOT DONE: script ran past {limit} s and was stopped ({os.path.basename(path)})"
        out = (r.stdout or "") + (("\n[stderr]\n" + r.stderr) if r.stderr else "")
        return f"exit {r.returncode}\n{_trim(out.strip())}"

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
    def file_put(path: str, text: str | None = None, base64_data: str | None = None) -> str:
        """Write a file in the VM work folder (relative path; folders are created). Give text, or base64_data
        for binary files. Overwrites."""
        blocked = gate()
        if blocked:
            return blocked
        full = _inside(path)
        if not full:
            return "NOT DONE: path must be relative and stay inside the work folder"
        data = base64.b64decode(base64_data) if base64_data is not None else (text or "").encode("utf-8")
        if len(data) > MAX_FILE:
            return f"NOT DONE: file larger than {MAX_FILE // 2**20} MB"
        os.makedirs(os.path.dirname(full), exist_ok=True)
        tmp = full + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, full)
        return f"DONE: wrote {path} ({len(data)} bytes)"

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def file_get(path: str, as_base64: bool = False, offset: int = 0, length: int = 0) -> str:
        """Read a file from the VM work folder. Text by default; as_base64=True for binary (xlsx, docx, png).
        Large files: pass offset and length (bytes, at most 256 KB) and read them in pieces."""
        full = _inside(path)
        if not full or not os.path.isfile(full):
            return "NOT DONE: no such file in the work folder"
        if os.path.getsize(full) > MAX_FILE:
            return f"NOT DONE: file larger than {MAX_FILE // 2**20} MB"
        with open(full, "rb") as fh:
            if length > 0:
                fh.seek(max(0, int(offset)))
                data = fh.read(min(int(length), CHUNK))
            else:
                data = fh.read()
        if as_base64:
            return base64.b64encode(data).decode("ascii")
        return _trim(data.decode("utf-8", errors="replace"))

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def file_list(path: str = ".") -> str:
        """List files under a folder of the VM work folder (relative), with sizes. Skips _scripts."""
        full = _inside(path) if path not in ("", ".") else os.path.realpath(WORK)
        if not full or not os.path.isdir(full):
            return "NOT DONE: no such folder in the work folder"
        rows = []
        for d, dirs, files in os.walk(full):
            dirs[:] = [x for x in dirs if x != "_scripts"]
            for name in files:
                p = os.path.join(d, name)
                rows.append(f"{os.path.relpath(p, WORK)}  {os.path.getsize(p)}")
                if len(rows) >= 500:
                    return "\n".join(rows + ["... (500 shown)"])
        return "\n".join(rows) or "(empty)"
