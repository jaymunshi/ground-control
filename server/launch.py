"""Start the Ground Control MCP server with the right Python.

Claude Code may run this with any Python on PATH, for example when the
terminal was opened before setup.ps1 set LOCAL_SCREEN_PYTHON. Standard
library only: it finds the venv Python and hands stdio over to it.
"""
from __future__ import annotations

import importlib.util
import os
import runpy
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "screen_server.py")
WINDOWS = sys.platform == "win32"
NEEDED = ("mss", "mcp", "PIL", "requests") + (("pyautogui", "pywinauto") if WINDOWS else ("Xlib", "gi"))


def has_packages() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in NEEDED)


def registry_python() -> str:
    if not WINDOWS:
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, "LOCAL_SCREEN_PYTHON")[0])
    except OSError:
        return ""


def candidates() -> list[str]:
    root = os.path.dirname(HERE)
    found = [os.environ.get("LOCAL_SCREEN_PYTHON", ""), registry_python(),
             os.path.join(root, ".venv", *(("Scripts", "python.exe") if WINDOWS else ("bin", "python")))]
    return [p for p in found if p and os.path.isfile(p)]


def same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def main() -> int:
    if has_packages():
        sys.path.insert(0, HERE)
        runpy.run_path(SERVER, run_name="__main__")
        return 0
    for py in candidates():
        if not same(py, sys.executable):
            return subprocess.run([py, SERVER], check=False).returncode
    sys.stderr.write("Ground Control: no Python with its packages was found. "
                     f"Run {'setup.ps1' if WINDOWS else 'setup.sh'} in the plugin folder, then restart Claude Code.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
