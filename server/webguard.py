"""Hard stop: no downloads from web pages, and no opening of programs, scripts, macro files or archives.

Not a setting, and Allow does not override it. Checked in the server before each action:
- browsers: links to files, 'Download' controls, Save dialogs, save keys, typed file addresses;
- File Explorer: the real file behind an item (Explorer hides extensions, so 'setup' can be setup.exe).
If a file still lands in Downloads during a browser step, screen_server stops the agent (new_downloads).
The functions down to `typed_in_explorer` are pure, so tests/test_webguard.py checks them offline.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import time
from urllib.parse import parse_qsl, unquote, urlsplit

PROGRAMS = (".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse", ".ws", ".wsf",
            ".wsh", ".msi", ".msp", ".mst", ".msix", ".msixbundle", ".appx", ".appxbundle", ".appinstaller",
            ".application", ".appref-ms", ".lnk", ".url", ".scr", ".pif", ".hta", ".reg", ".cpl", ".msc", ".inf",
            ".chm", ".dll", ".jar", ".jnlp", ".gadget", ".settingcontent-ms", ".library-ms", ".search-ms", ".py",
            ".pyw", ".pyz", ".sh", ".rdp", ".vhd", ".vhdx", ".img", ".iso", ".diagcab", ".xll", ".wll", ".ppa")
if sys.platform != "win32":
    PROGRAMS += (".desktop", ".appimage", ".run", ".deb", ".rpm", ".snap", ".flatpakref", ".flatpakrepo", ".bash",
                 ".zsh", ".fish", ".csh", ".pl", ".rb", ".so", ".bin", ".elf")
MACROS = (".xlsm", ".xlsb", ".xltm", ".xlam", ".xla", ".docm", ".dotm", ".pptm", ".potm", ".ppam", ".ppsm", ".sldm",
          ".slk", ".iqy", ".one")
ARCHIVES = (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".cab", ".zst")
NEVER_OPEN = PROGRAMS + MACROS + ARCHIVES
# Links a browser saves instead of showing. PDFs, pictures and text open in the browser, so they stay allowed.
# .com, .py, .sh, .js ... can also end an ordinary page address, but only the path is checked, never the host.
SAVED_BY_BROWSER = NEVER_OPEN + (".dmg", ".pkg", ".apk", ".deb", ".rpm", ".doc", ".docx", ".xls", ".xlsx", ".ppt",
                                 ".pptx", ".odt", ".ods", ".odp", ".rtf", ".csv", ".tsv", ".epub", ".bin")
BROWSERS = {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
LINUX_BROWSERS = ("firefox", "chrome", "chromium", "msedge", "microsoft-edge", "brave", "opera", "vivaldi", "epiphany",
                  "librewolf", "waterfox", "zen-browser", "falkon", "konqueror", "midori", "tor browser", "navigator")
SAVE_KEYS = {"ctrl+s", "ctrl+shift+s", "ctrl+j", "ctrl+p", "ctrl+o"}
DOWNLOAD_NAME = re.compile(r"^(free |direct |start |click (here )?to )?downloads?\b"
                           r"|^save (link|image|picture|target|page|video|audio|as)\b|^keep( anyway)?$|^open file\b"
                           r"|^run( anyway)?$", re.I)
LOCAL_SCHEMES = ("file:", "javascript:", "data:", "blob:", "edge:", "chrome:", "about:", "view-source:", "ms-", "search-ms:")
WHY = "Ground Control never downloads files from web pages or runs them; the user does that themselves"


def is_browser(exe: str, window_class: str = "") -> bool:
    """Linux: package names vary, so look for the browser's name in the program file and in the window class."""
    return exe in BROWSERS or any(b in exe or b in window_class for b in LINUX_BROWSERS)


def _runs_as_program(path: str) -> bool:
    """Linux programs need no file ending: look at how the file starts."""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError:                                # not a real file here: only the name counts
        return False
    return head == b"\x7fELF" or head[:2] == b"#!"


def refused_file(path: str) -> str | None:
    """A path or file name that must never be opened. Windows drops trailing dots and spaces, so do the same."""
    name = path.strip().strip('"').rstrip(". ").lower()
    if sys.platform == "win32" and ":" in os.path.basename(name):          # an alternate data stream (setup.txt:evil.exe)
        return f"REFUSED: '{path}' is not a plain file name"
    if name.endswith(NEVER_OPEN):
        return (f"REFUSED: '{os.path.basename(name)}' is a program, script, macro file or archive. Ground Control "
                "never opens those; the user does that themselves")
    if sys.platform != "win32" and _runs_as_program(path.strip().strip('"')):
        return f"REFUSED: '{os.path.basename(path)}' is a program or script. The user opens those themselves"
    return None


SEARCH_KEYS = {"q", "query", "search", "s", "term", "text", "wd", "p"}   # words a person looks up, not a file
SAVE_VALUES = {("export", "download"), ("dl", "1"), ("download", "1"), ("download", "true"), ("raw", "1")}
ARCHIVE_PATHS = ("/archive/refs/", "/zipball/", "/tarball/")   # GitHub: source as an archive, no file name
IN_A_VALUE = tuple(e for e in SAVED_BY_BROWSER if e != ".com")   # ?email=a@b.com is not a program


def _asks_for_file(parts) -> str | None:
    """The part of an address after the page name that asks for a file: ?file=setup.exe, ?export=download."""
    for key, val in parse_qsl(parts.query, keep_blank_values=True):
        k, v = key.lower(), val.strip().lower()
        if (k, v) in SAVE_VALUES:
            return f"{key}={val}"
        if k in SEARCH_KEYS:
            continue
        for part in (v, unquote(v)):
            if part.split("?")[0].split("#")[0].rstrip("/. ").endswith(IN_A_VALUE):
                return f"{key}={val}"
    path = unquote(parts.path).lower() + "/"
    if (parts.hostname or "") == "codeload.github.com" or any(a in path for a in ARCHIVE_PATHS):
        return parts.path
    return None


def refused_url(url: str) -> str | None:
    """An address the browser would save to disk, or one that is not a web page."""
    u = url.strip().strip("'\"")
    low = u.lower()
    if low.startswith(LOCAL_SCHEMES) and low != "about:blank":
        return f"REFUSED: only http(s) pages are opened, not '{u[:60]}'"
    try:
        parts = urlsplit(u if "://" in u else "https://" + u)
        path = unquote(parts.path)
        hidden = _asks_for_file(parts)
    except ValueError:
        return f"REFUSED: '{u[:60]}' is not a readable address"
    if parts.scheme.lower() not in ("http", "https", "about"):
        return f"REFUSED: only http(s) pages are opened, not '{u[:60]}'"
    if hidden:
        return f"REFUSED: this address asks for a file download ({hidden[:60]}). {WHY}"
    if path.rstrip("/. ").lower().endswith(SAVED_BY_BROWSER):
        return f"REFUSED: '{path.rstrip('/').rsplit('/', 1)[-1][:60]}' is a file download. {WHY}"
    return None


def refused_control(name: str, url: str = "") -> str | None:
    """A link or button inside a browser window."""
    if DOWNLOAD_NAME.search(name.strip()):
        return f"REFUSED: '{name[:60]}' looks like a download. {WHY}"
    if url.lower().startswith(("http://", "https://", "file:", "data:", "blob:")):
        return refused_url(url)
    return None                                # javascript: links are ordinary buttons on many sites


def typed_in_browser(text: str) -> str | None:
    """Text for a browser field: refuse a file address (address bar), leave ordinary words alone."""
    t = text.strip()
    if " " in t or "\n" in t:
        return None
    if t.lower().startswith(LOCAL_SCHEMES) or "://" in t or re.match(r"^[\w-]+(\.[\w-]+)+/", t):
        return refused_url(t)
    return None


def typed_in_explorer(text: str) -> str | None:
    """Explorer's address bar runs what is typed there ('powershell -c ...'), and F2 can rename a file to .exe."""
    t = text.strip()
    bad = refused_file(t)
    if bad:
        return bad
    first = (t.split('"')[1] if t.startswith('"') and t.count('"') > 1 else t.split(" ")[0]) if t else ""
    if first and not os.path.isdir(t) and (first.lower().endswith(PROGRAMS) or shutil.which(first)):
        return f"REFUSED: '{first[:60]}' would run a program from File Explorer"
    return None


# ---------------------------------------------------------------- live checks (Explorer, Downloads folder)
def explorer_items(h: int, name: str | None = None) -> list[str] | None:
    """Real paths behind an Explorer window's selected items, or its items shown as `name`. None = cannot tell."""
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        views = [w.Document for w in win32com.client.Dispatch("Shell.Application").Windows()
                 if w is not None and int(w.HWND) == int(h)]     # Windows 11: one view per tab
        out = []
        for doc in views:
            if name is None:
                out += [(i.Path, i.IsFolder) for i in doc.SelectedItems()]
            else:
                out += [(i.Path, i.IsFolder) for i in doc.Folder.Items()
                        if name in (i.Name, os.path.basename(i.Path))]
    except Exception:  # Explorer busy, or not a folder view
        return None
    # a .zip counts as a folder to the shell, so ask the disk
    return [p for p, is_folder in out if not (is_folder and (os.path.isdir(p) or p.startswith("::")))]


def refused_open(h: int, name: str | None = None) -> str | None:
    """Opening an item (by its shown name) or the selection (name=None) in an Explorer window."""
    if name is not None and refused_file(name):
        return refused_file(name)
    files = explorer_items(h, name)
    if files is None:
        return ("REFUSED: could not check what kind of file that is, so it was not opened. Use open_app with the "
                "file's full path")
    return next((bad for bad in map(refused_file, files) if bad), None)


def downloads_dir() -> str:
    if sys.platform != "win32":
        return _xdg_downloads()
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0])
    except OSError:
        return os.path.join(os.path.expanduser("~"), "Downloads")


def _xdg_downloads() -> str:
    """The Downloads folder has another name in other languages: user-dirs.dirs knows it."""
    home = os.path.expanduser("~")
    try:
        with open(os.path.join(home, ".config", "user-dirs.dirs"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("XDG_DOWNLOAD_DIR="):
                    return line.split("=", 1)[1].strip().strip('"').replace("$HOME", home)
    except OSError:
        pass
    return os.path.join(home, "Downloads")


def download_names(folder: str | None = None) -> set[str]:
    try:
        return set(os.listdir(folder or downloads_dir()))
    except OSError:
        return set()


def _created(folder: str, name: str) -> float:
    try:
        full = os.path.join(folder, name)
        if sys.platform == "win32":
            return os.path.getctime(full)
        return min(os.path.getctime(full), os.path.getmtime(full))   # Linux: ctime also moves on a rename
    except OSError:   # renamed or removed meanwhile
        return float("inf")


def new_downloads(before: set[str], folder: str | None = None, wait_s: float = 0.0,
                  since: float = 0.0, until: float | None = None) -> list[str]:
    """Files that appeared since `before` (a running download shows as .crdownload, .part or .tmp), created
    from `since` to `until`: not one the user downloads afterwards, nor an earlier download that only now got its
    final name (a rename keeps the creation time)."""
    where = folder or downloads_dir()
    end = time.time() + wait_s
    while True:
        new = sorted(n for n in download_names(where) - before if until is None or since <= _created(where, n) <= until)
        if new or time.time() >= end:
            return new
        time.sleep(0.2)
