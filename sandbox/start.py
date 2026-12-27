"""Runs INSIDE Windows Sandbox at logon: Ground Control over HTTP for the host's Claude Code.
Uses the host's Python and the venv's packages through read-only mapped folders: nothing is installed."""
import os
import runpy
import site
import socket
import sys

BOX = r"C:\gc"
# The clean box has no Visual C++ runtime; pywin32's win32ui needs mfc140u.dll and msvcp140.dll.
# make_box.ps1 copies the host's copies into sandbox/runtime (not in git).
os.add_dll_directory(os.path.join(BOX, "plugin", "sandbox", "runtime"))
site.addsitedir(os.path.join(BOX, "venv", "Lib", "site-packages"))   # also runs pywin32's .pth bootstrap
share = os.path.join(BOX, "share")
token = open(os.path.join(share, "token.txt"), encoding="utf-8").read().strip()
ip = socket.gethostbyname(socket.gethostname())
with open(os.path.join(share, "box.txt"), "w", encoding="utf-8") as f:
    f.write(f"http://{ip}:8765/mcp/{token}\n")
os.environ.update(LOCAL_SCREEN_TRANSPORT="http", LOCAL_SCREEN_TOKEN=token, LOCAL_SCREEN_MONITOR="1",
                  LOCAL_SCREEN_HUD="1", LOCAL_SCREEN_GHOST="1")
sys.argv = [os.path.join(BOX, "plugin", "server", "screen_server.py")]
sys.path.insert(0, os.path.join(BOX, "plugin", "server"))
runpy.run_path(sys.argv[0], run_name="__main__")
