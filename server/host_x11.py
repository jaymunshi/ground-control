"""What the server needs from Linux (X11 + AT-SPI). host_win.py is the same set of names for Windows."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time

import desk_x11 as desk
import guard
import webguard
import x11
from atspi_tree import El, R, S, ask
from shared import EXPECT, _plain_title, _work_monitor, _xy

SYSTEM = "Linux"
LOCK = threading.RLock()      # one tool call at a time: X11 and AT-SPI connections are not thread-safe
JOBS = False                  # saved jobs: not on Linux yet
PAGE_EXE = ""
pyautogui = x11.Pointer()
# programs and lock keys of common desktops, on top of the server's own list
REFUSED_KEYS = {"alt+f2", "ctrl+alt+t", "ctrl+alt+l", "ctrl+alt+backspace", "ctrl+shift+q", "ctrl+shift+w", "win",
                "win+space", "win+enter", "win+t", "win+e", "win+d", "win+q", "win+c",
                *(f"ctrl+alt+f{i}" for i in range(1, 13))}
TERMINALS = ("terminal", "konsole", "xterm", "uxterm", "kitty", "alacritty", "tilix", "terminator", "urxvt", "rxvt",
             "wezterm", "foot", "ptyxis", "kgx", "guake", "yakuake", "tilda", "ghostty")
FILE_MANAGERS = ("nautilus", "thunar", "nemo", "caja", "dolphin", "pcmanfm", "org.gnome.files")
NEW_WINDOW_WAIT_S = 20
MIN_APP_W, MIN_APP_H = 200, 150


class Win:
    """A top-level window with the few calls the server makes on pywinauto's wrapper."""

    def __init__(self, h: int) -> None:
        self.handle = h

    def window_text(self) -> str:
        return x11.title(self.handle)

    def is_minimized(self) -> bool:
        return x11.minimized(self.handle)


def _top_windows() -> dict:
    return {h: Win(h) for h in x11.stack() if desk.usable(h)}


def _work_windows() -> list:
    m = _work_monitor()
    return [w for h, w in _top_windows().items() if desk.on_work(h, m)]


def _window_exe(h: int) -> str:
    return x11.exe(h)


def _window_title() -> str:
    h = desk.agent_hwnd()
    return x11.title(h) if h else ""


def window_rect(h: int) -> tuple[int, int, int, int]:
    return x11.frame(h)


def restore(w: Win) -> None:
    x11.unminimize(w.handle)


def _visible_windows() -> set:
    return set(x11.stack())


def _close_pages(handles: set) -> None:
    """Only saved jobs use this, and they are off here."""


def _is_expected(h: int) -> bool:
    return bool(EXPECT) and (x11.exe(h), _plain_title(x11.title(h))) == (EXPECT["exe"], _plain_title(EXPECT["title"]))


# ---------------------------------------------------------------- launching

TEXT = ("gnome-text-editor", "gedit", "xed", "mousepad", "pluma", "kate", "kwrite", "featherpad", "l3afpad")
CALC = ("gnome-calculator", "mate-calc", "kcalc", "galculator", "qalculate-gtk")
FILES = ("nautilus", "nemo", "thunar", "caja", "dolphin", "pcmanfm")
PICTURES = ("loupe", "eog", "xviewer", "eom", "ristretto", "gwenview")
PDF = ("papers", "evince", "xreader", "atril", "okular")
SETTINGS = ("gnome-control-center", "cinnamon-settings", "xfce4-settings-manager", "mate-control-center", "systemsettings")
CHROMIUMS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser",
             "vivaldi")
WEB = ("firefox", *CHROMIUMS, "epiphany-browser", "epiphany")
OFFICE = ("libreoffice", "soffice")
APPS = {"text editor": TEXT, "notepad": TEXT, "calculator": CALC, "files": FILES, "file manager": FILES,
        "file explorer": FILES, "explorer": FILES, "photos": PICTURES, "image viewer": PICTURES, "pdf viewer": PDF,
        "document viewer": PDF, "settings": SETTINGS, "browser": WEB, "firefox": ("firefox",),
        "chrome": ("google-chrome", "google-chrome-stable"), "chromium": ("chromium", "chromium-browser"),
        "edge": ("microsoft-edge",), "microsoft edge": ("microsoft-edge",), "calc": OFFICE, "libreoffice calc": OFFICE,
        "excel": OFFICE, "writer": OFFICE, "libreoffice writer": OFFICE, "word": OFFICE, "impress": OFFICE,
        "libreoffice impress": OFFICE, "powerpoint": OFFICE}
OFFICE_FLAG = {"calc": "--calc", "libreoffice calc": "--calc", "excel": "--calc", "writer": "--writer", "word": "--writer",
               "libreoffice writer": "--writer", "impress": "--impress", "libreoffice impress": "--impress",
               "powerpoint": "--impress"}
NO_FILES = {"calculator", "settings"}
# Ask toolkits to report their controls: Qt, Firefox and Chromium only do so when told
A11Y_ENV = {"QT_ACCESSIBILITY": "1", "QT_LINUX_ACCESSIBILITY_ALWAYS_ON": "1", "GNOME_ACCESSIBILITY": "1",
            "ACCESSIBILITY_ENABLED": "1"}


def _command(key: str) -> list[str] | None:
    exe = next((p for p in map(shutil.which, APPS[key]) if p), None)
    if exe is None:
        return None
    args = [exe]
    name = os.path.basename(exe)
    if name in CHROMIUMS:
        args += ["--new-window", "--force-renderer-accessibility"]
    elif name in WEB:
        args.append("--new-window")
    elif name in OFFICE:
        args.append("--norestore")
    return args


def _launch_on_work_monitor(args: list[str]) -> str:
    """Start a program, wait for its new window, put it on the work screen. Windows that existed stay where they are."""
    before, prev = set(x11.stack()), x11.active()
    subprocess.Popen(args, env={**os.environ, **A11Y_ENV}, start_new_session=True, stdin=subprocess.DEVNULL,  # noqa: S603
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    m, t0, last, settle = _work_monitor(), time.time(), None, None
    first_pid = 0
    while time.time() - t0 < NEW_WINDOW_WAIT_S and (settle is None or time.time() < settle):
        time.sleep(0.2)
        for h in list(_top_windows()):
            if h in before or (first_pid and x11.pid(h) != first_pid):
                continue                      # after the first window: only more windows of the same program
            before.add(h)
            try:
                left, top, right, bottom = x11.rect(h)
                if right - left < MIN_APP_W or bottom - top < MIN_APP_H:
                    continue
                dialog = bool(x11.owner(h))
                if not dialog:
                    x11.place(h, m["left"] + 40, m["top"] + 60, m["width"] - 80, m["height"] - 140)
            except Exception:  # a splash can close at any moment
                continue
            last, first_pid = h, x11.pid(h)
            settle = settle or time.time() + 2.0
    if last is None:
        return "no new window appeared (an existing window may have been reused)"
    if not desk.usable(last):
        return "new window opened and closed (splash); check with screen_look"
    desk.adopt(last)
    if desk.usable(x11.owner(last)):
        desk.adopt_dialog(last, x11.owner(last))   # a welcome dialog: its program comes next
    if prev and prev != last and x11.exists(prev) and x11.active() != prev:
        desk._focus(prev)                     # the launch took the user's focus: give it back
    return f"new window '{x11.title(last)[:50]}' on the work screen"


def _open_file(app: str, path: str) -> str:
    key = app.strip().lower()
    if key not in APPS or key in NO_FILES:
        return f"NOT DONE: open a file with one of: {', '.join(sorted(set(APPS) - NO_FILES))}"
    full = os.path.abspath(os.path.expanduser(os.path.expandvars(path.strip().strip('"'))))
    if APPS[key] is FILES:
        if not os.path.isdir(full):
            return f"NOT DONE: no such folder {full}"
    elif not os.path.isfile(full):
        return f"NOT DONE: no such file {full}"
    else:
        bad = webguard.refused_file(full)
        if bad:
            return bad
    args = _command(key)
    if args is None:
        return f"NOT DONE: {app!r} is not installed on this machine"
    return f"open_app {app} with {os.path.basename(full) or full} ({_launch_on_work_monitor([*args, full])})"


def _open_app(app: str) -> str:
    key = app.strip().lower()
    if key.startswith(("http://", "https://", "about:blank")):
        args = _command("browser")
        if args is None:
            return "NOT DONE: no known web browser is installed"
        return f"open_app {app} ({_launch_on_work_monitor([*args, app.strip()])})"
    if key not in APPS:
        return (f"NOT DONE: {app!r} is not a known app ({', '.join(sorted(APPS))}). Ask the user to open it on the "
                "work screen.")
    args = _command(key)
    if args is None:
        return f"NOT DONE: {app!r} is not installed on this machine"
    if key in OFFICE_FLAG:
        args.append(OFFICE_FLAG[key])
    return f"open_app {app} ({_launch_on_work_monitor(args)})"


# ---------------------------------------------------------------- reading controls

def _tick(el: El, ctype: str) -> str:
    if ctype == "CheckBox":
        return " [-]" if el.has(S.INDETERMINATE) else " [x]" if el.has(S.CHECKED) else " [ ]"
    if ctype == "RadioButton":
        return " [x]" if el.has(S.CHECKED) else " [ ]"
    return ""


OBJ = "\ufffc"                    # stands for a link, picture or box inside a text
BLOCKS = {"Document", "ListItem", "DataItem", "TabItem", "Button", "Edit", "ComboBox"}


def _flat_text(doc: El, cap: int = 200_000) -> str:
    """A web page's text in reading order, with the text of its links and boxes in place."""
    out: list[str] = []
    todo: list = [doc]
    end, size = time.time() + 8.0, 0
    while todo and size < cap and time.time() < end:
        item = todo.pop()
        if isinstance(item, str):
            out.append(item)
            size += len(item)
            continue
        own, kids = item.text(), item.children(shown_only=False)
        block = item.control_type in BLOCKS or item.role in (R.PARAGRAPH, R.HEADING, R.SECTION, R.LIST, R.TABLE_ROW)
        parts: list = ["\n"] if block else []
        if OBJ in own:
            pieces = own.split(OBJ)
            for i, piece in enumerate(pieces):
                parts.append(piece)
                if i < len(pieces) - 1 and i < len(kids):
                    parts.append(kids[i])
            parts += kids[len(pieces) - 1:]
        else:
            parts += [own or (item.name if not kids and item is not doc else "")] + ([] if own else kids)
        parts.append("\n" if block else "")
        todo.extend(reversed(parts))
    return re.sub(r"[ \t]*\n\s*", "\n", "".join(out)).strip()


def _document_text() -> str | None:
    root = desk.agent_root()
    if root is None:
        return None
    docs = [el for el in root.walk() if el.control_type == "Document" and el.role != R.DOCUMENT_SPREADSHEET]
    for el in sorted(docs, key=lambda el: el.role in (R.TEXT, R.TERMINAL)):      # a page before a text box around it
        text = _flat_text(el)
        if text:
            return text
    return None


def _focused() -> El | None:
    root = desk.agent_root()
    best = None
    for el in root.walk() if root is not None else []:
        if el.has(S.FOCUSED):
            best = el                 # the innermost one comes last
    return best


def _focused_type() -> str:
    el = _focused()
    return "" if el is None else el.control_type or "control"


def _has_focus(field: El) -> bool:
    return field.has(S.FOCUSED) or any(c.has(S.FOCUSED) for c in field.children())


def _value_of(field: El) -> str | None:
    return None if field.role == R.PASSWORD_TEXT else field.text()


def check_there(ref: El) -> None:
    """Just before a real click: taking the focus can close a menu, and the click would land on what was under it."""
    if not ref.has(S.SHOWING):
        raise desk.NotFocused("NOT DONE: that control is no longer on screen (an open menu closes when another window "
                              "gets the focus), so nothing was clicked. Call screen_look again")


def is_password(ref: El) -> bool:
    return ref.role == R.PASSWORD_TEXT


def _at(x: float, y: float) -> El | None:
    """The smallest control at a point given as fractions of the work screen."""
    px, py = _xy(_work_monitor(), x, y)
    root, best, area = desk.agent_root(), None, None
    for el in root.walk() if root is not None else []:
        r = el.rectangle()
        if r.left <= px < r.right and r.top <= py < r.bottom and (area is None or r.width() * r.height() <= area):
            best, area = el, r.width() * r.height()
    return best


def _link(ref: El) -> tuple[str, str]:
    name, el = "", ref
    for _ in range(4):
        name = name or el.name
        if el.control_type == "Hyperlink":
            link = ask(el.acc.get_hyperlink)
            return el.name or name, (ask(lambda: link.get_uri(0)) or "") if link is not None else ""
        if el.control_type == "Document":
            break
        try:
            el = el.parent()
        except Exception:  # top of the window
            break
    return name, ""


def _page_id():
    return None


def _where() -> str:
    """'browser', 'browser save' (a Save dialog), 'explorer' (a file manager) or '': which hard-stop checks apply."""
    h = desk.agent_hwnd()
    if not h:
        return ""
    exe, cls, title = x11.exe(h), x11.wm_class(h), x11.title(h).lower()
    if "portal" in exe or "portal" in cls:            # the shared file dialog that sandboxed programs use
        return "browser save"
    if webguard.is_browser(exe, cls):
        return "browser save" if x11.owner(h) and title.startswith(("save", "export", "download")) else "browser"
    return "explorer" if any(f in exe or f in cls for f in FILE_MANAGERS) else ""


def agent_is_browser() -> bool:
    return _where() == "browser"


def refuse_input(action: str) -> str | None:
    """A terminal runs what is typed there."""
    h = desk.agent_hwnd()
    if action in ("type", "key") and h and any(t in x11.exe(h) or t in x11.wm_class(h) for t in TERMINALS):
        return "REFUSED: this is a terminal, and typing there runs commands. The user does that themselves"
    return None


# ---------------------------------------------------------------- input, pictures, OCR

def hotkey(*keys: str) -> None:
    x11.combo(list(keys))


def press(key: str) -> None:
    x11.combo([key])


def write(text: str, interval: float = 0.005) -> None:
    x11.write(text, interval)


def _paste(text: str) -> None:
    x11.paste(text)


def wheel(dy: int) -> None:
    x11.wheel(dy)


def _capture(h: int):
    with guard.ghost_hidden():
        return x11.image(h)


def ocr_file(path: str) -> tuple[str | None, str]:
    """Tesseract, on this PC. Lines as top, left, height, text."""
    if shutil.which("tesseract") is None:
        return None, "OCR needs Tesseract: sudo apt install tesseract-ocr"
    r = subprocess.run(["tesseract", path, "-", "--psm", "6", "tsv"], capture_output=True, text=True,  # noqa: S603,S607
                       errors="replace", timeout=60, check=False, env={**os.environ, "OMP_THREAD_LIMIT": "2"})
    if r.returncode != 0:
        return None, f"Tesseract failed: {r.stderr.strip()[:200]}"
    lines: dict = {}
    for row in r.stdout.splitlines()[1:]:
        c = row.split("\t")
        if len(c) == 12 and c[11].strip():
            lines.setdefault(tuple(c[1:5]), []).append((int(c[7]), int(c[6]), int(c[9]), c[11]))
    return "\n".join(f"{min(w[0] for w in ws)}\t{min(w[1] for w in ws)}\t{max(w[2] for w in ws)}\t"
                     f"{' '.join(w[3] for w in ws)}" for ws in lines.values()), ""
