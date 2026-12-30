"""What the server needs from Windows: windows, launching, clipboard, capture, OCR and UI Automation reads.

host_x11.py is the same set of names for Linux. The functions here came from screen_server.py unchanged.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import time
from contextlib import nullcontext

import pyautogui
from PIL import Image
from pywinauto import Desktop

import desk
import guard
import webguard
from shared import EXPECT, _plain_title, _setting_float, _work_monitor, _xy

SYSTEM = "Windows"
LOCK = nullcontext()          # UI Automation calls may run side by side
JOBS = True                   # saved jobs work here
PAGE_EXE = "msedge.exe"       # the browser that open_app and browse start
REFUSED_KEYS: set = set()     # on top of the server's own list
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
EDGE_A11Y = "--force-renderer-accessibility"   # else the first page after a cold start lists no page controls (12-27)
NEW_WINDOW_WAIT_S = 20  # Excel cold start can take >10 s
MIN_APP_W, MIN_APP_H = 400, 300  # smaller new windows are pop-ups: not moved, not adopted


def _top_windows() -> dict:
    """Visible top-level windows with a title: handle -> wrapper."""
    out = {}
    from pywinauto.controls.hwndwrapper import HwndWrapper
    import win32gui
    handles = []
    win32gui.EnumWindows(lambda h, _: handles.append(h) or True, None)
    for h in handles:   # one by one: Desktop().windows() fails as a whole when any window closes meanwhile (12-27)
        try:
            w = HwndWrapper(h)
            if w.is_visible() and w.window_text() and not desk.own_window(w.handle) and not desk.cloaked(w.handle):
                out[w.handle] = w
        except Exception:  # window vanished while listing
            continue
    return out


def _work_windows() -> list:
    """Top-level windows whose normal (restored) position is on the work monitor, minimized ones included.
    Windows on other screens are never listed, so switch can never pull them over."""
    import win32gui
    m = _work_monitor()
    out = []
    for h, w in _top_windows().items():
        try:
            l, t, r, b = win32gui.GetWindowPlacement(h)[4]
        except Exception:  # window vanished
            continue
        if guard.inside(m, (l + r) // 2, (t + b) // 2):
            out.append(w)
    return out


def _window_exe(h: int) -> str:
    """Lower-case file name of the process that owns window h ('' if unknown)."""
    import ctypes
    from ctypes import wintypes
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    hp = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not hp:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(hp, 0, buf, ctypes.byref(n))
        return os.path.basename(buf.value).lower() if ok else ""
    finally:
        ctypes.windll.kernel32.CloseHandle(hp)


def _launch_on_work_monitor(launch, exe: str | None = None) -> str:
    """Run launch(), wait for NEW top-level windows, move them to the work monitor and focus the last one.
    Never moves a window that existed before the launch. With exe set, only windows of that program are moved
    (12-21: an unrelated overlay that appeared during a launch was moved and focused); without it, only the
    first new window."""
    import ctypes

    import win32con
    import win32gui
    before = set(_top_windows())
    prev_fg = win32gui.GetForegroundWindow()
    launch()
    m = _work_monitor()
    t0, settle_until, moved, last = time.time(), None, set(), None
    # Keep watching after the first window: apps like Excel show a splash, then open their real window
    # (often maximized on the screen they last used). Move every new window, un-maximizing it first.
    while time.time() - t0 < NEW_WINDOW_WAIT_S and (settle_until is None or time.time() < settle_until):
        if last is not None and EXPECT and _is_expected(last.handle):
            break
        time.sleep(0.2 if EXPECT else 0.5)
        for h, w in _top_windows().items():
            if h in before or h in moved:
                continue
            if exe and _window_exe(h) != exe:
                continue
            if not exe and moved:
                continue
            try:
                left, top, right, bottom = win32gui.GetWindowRect(h)
                small = right - left < MIN_APP_W or bottom - top < MIN_APP_H
                # a small window with a minimize button is an app (Calculator at 100% scale is 336 wide, 12-27)
                if small and not win32gui.GetWindowLong(h, win32con.GWL_STYLE) & win32con.WS_MINIMIZEBOX:
                    continue  # a pop-up or bubble (e.g. Edge's "Translate page?"), not the app's window
            except Exception:  # window vanished
                continue
            try:
                if ctypes.windll.user32.IsZoomed(h):
                    win32gui.ShowWindow(h, win32con.SW_RESTORE)
                    time.sleep(0.3)
                w.move_window(m["left"] + 40, m["top"] + 40, m["width"] - 80, m["height"] - 120)
                moved.add(h)
                last = w
            except Exception:  # a splash can close between listing and moving; skip it
                continue
            if settle_until is None:
                settle_until = time.time() + 6
    if last is None:
        return "no new window appeared (an existing window may have been reused)"
    try:
        desk.adopt(last.handle)
        title = last.window_text()[:50]
    except Exception:
        return "new window opened and closed (splash); check with screen_look"
    if prev_fg and prev_fg != last.handle and win32gui.IsWindow(prev_fg) and win32gui.GetForegroundWindow() != prev_fg:
        try:  # the launch took the user's focus: give it back
            desk._focus(prev_fg)
        except Exception:  # Windows can refuse; the user clicks their window
            pass
    return f"new window '{title}' on the work screen"


def _is_expected(h: int) -> bool:
    import win32gui
    try:
        return (_window_exe(h), _plain_title(win32gui.GetWindowText(h))) == (EXPECT["exe"], _plain_title(EXPECT["title"]))
    except Exception:  # window closed
        return False


def _tick(el, ctype: str) -> str:
    """' [x]' / ' [ ]' for check boxes and radio buttons, so the caller sees what a click did (12-25)."""
    try:
        if ctype == "CheckBox":
            return {0: " [ ]", 1: " [x]", 2: " [-]"}.get(el.iface_toggle.CurrentToggleState, "")
        if ctype == "RadioButton":
            return " [x]" if el.iface_selection_item.CurrentIsSelected else " [ ]"
    except Exception:  # no Toggle or SelectionItem pattern
        return ""
    return ""


def _paste(text: str) -> None:
    """Type by pasting: per-key typing dropped characters ('enu', 'tukey'). The user's clipboard text is restored."""
    import win32clipboard as cb
    old = None
    cb.OpenClipboard()
    try:
        if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT):
            old = cb.GetClipboardData(cb.CF_UNICODETEXT)
        cb.EmptyClipboard()
        cb.SetClipboardData(cb.CF_UNICODETEXT, text.replace("\r\n", "\n").replace("\n", "\r\n"))
    finally:
        cb.CloseClipboard()
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.3)  # let the target read the clipboard before it is restored
    cb.OpenClipboard()
    try:
        cb.EmptyClipboard()
        if old is not None:
            cb.SetClipboardData(cb.CF_UNICODETEXT, old)
    finally:
        cb.CloseClipboard()


def _document_text() -> str | None:
    """Whole visible text of the focused window's document (web page, editor) via UIA TextPattern, else None."""
    root = desk.agent_root()
    if root is None:
        return None
    docs = [root] if root.element_info.control_type == "Document" else root.descendants(control_type="Document")
    for doc in docs[:3]:
        try:
            text = doc.iface_text.DocumentRange.GetText(-1)
        except Exception:  # no TextPattern on this element
            continue
        if text and text.strip():
            return text
    return None
OCR_PS1 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr.ps1")


def _capture(h: int):
    """The window's own pixels via PrintWindow (PW_RENDERFULLCONTENT), also when other windows cover it:
    the agent window is often not in front. None if it cannot be captured."""
    import win32gui
    import win32ui
    left, top, right, bottom = win32gui.GetWindowRect(h)
    w, ht = right - left, bottom - top
    if w < 20 or ht < 20 or win32gui.IsIconic(h):
        return None
    hwnd_dc = win32gui.GetWindowDC(h)
    src = win32ui.CreateDCFromHandle(hwnd_dc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(src, w, ht)
        mem.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(h, mem.GetSafeHdc(), 2)
        info, bits = bmp.GetInfo(), bmp.GetBitmapBits(True)
        img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bits, "raw", "BGRX", 0, 1)
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(h, hwnd_dc)
    return img if ok else None
LO = "C:\\Program Files\\LibreOffice\\program\\"
APPS = {"notepad": "notepad.exe", "paint": "mspaint.exe", "mspaint": "mspaint.exe", "settings": "ms-settings:",
        "windows settings": "ms-settings:", "snipping tool": "snippingtool.exe", "calculator": "calc.exe",
        "file explorer": "explorer.exe", "explorer": "explorer.exe", "outlook": "outlook:", "mail": "outlook:",
        "excel": "excel.exe", "word": "winword.exe", "powerpoint": "powerpnt.exe",
        "libreoffice calc": LO + "scalc.exe", "calc": LO + "scalc.exe",
        "libreoffice writer": LO + "swriter.exe", "writer": LO + "swriter.exe",
        "edge": EDGE, "microsoft edge": EDGE, "photos": "ms-photos:"}
OPEN_WITH = {"edge": EDGE, "microsoft edge": EDGE, "paint": "mspaint.exe", "mspaint": "mspaint.exe",
             "notepad": "notepad.exe", "calc": LO + "scalc.exe", "libreoffice calc": LO + "scalc.exe",
             "writer": LO + "swriter.exe", "libreoffice writer": LO + "swriter.exe", "photos": "photos",
             "file explorer": "explorer.exe", "explorer": "explorer.exe"}


def _open_file(app: str, path: str) -> str:
    """Open one document in a named app, so no Windows 'Pick an app' dialog appears (12-25: it blocked a run)."""
    key = app.strip().lower()
    exe = OPEN_WITH.get(key)
    if not exe:
        return f"NOT DONE: open a file with one of: {', '.join(sorted(OPEN_WITH))}"
    full = os.path.abspath(os.path.expandvars(path.strip().strip('"')))
    if exe == "explorer.exe":   # File Explorer opens folders (12-25: a folder path was refused)
        if not os.path.isdir(full):
            return f"NOT DONE: no such folder {full}"
        res = _launch_on_work_monitor(lambda: subprocess.Popen(["explorer.exe", full]), "explorer.exe")  # noqa: S603,S607  a folder
        return f"open_app {app} at {full} ({res})"
    if not os.path.isfile(full):
        return f"NOT DONE: no such file {full}"
    bad = webguard.refused_file(full)
    if bad:
        return bad
    if exe == "photos":
        launch = lambda: os.startfile("ms-photos:viewer?fileName=" + full)  # noqa: E731,S606  a document, not a program
        proc = None
    else:
        args = [exe, "--new-window", EDGE_A11Y, full] if exe == EDGE else [exe, full]
        launch = lambda: subprocess.Popen(args)  # noqa: E731,S603  allowlisted app, checked document
        proc = "msedge.exe" if exe == EDGE else LAUNCH_EXE.get(exe)
    res = _launch_on_work_monitor(launch, proc)
    return f"open_app {app} with {os.path.basename(full)} ({res})"
LAUNCH_EXE = {"notepad.exe": "notepad.exe", "mspaint.exe": "mspaint.exe", "excel.exe": "excel.exe",
              "explorer.exe": "explorer.exe", "winword.exe": "winword.exe", "powerpnt.exe": "powerpnt.exe",
              LO + "scalc.exe": "soffice.bin", LO + "swriter.exe": "soffice.bin"}  # target -> the process whose windows a launch may move


def _open_app(app: str) -> str:
    """Launch a known app or an http(s) URL in a new window on the work screen. Unknown apps are not searched
    for: the Start menu would open where the user is working."""
    key = app.strip().lower()
    target = APPS.get(key) or (app.strip() if key.startswith(("http://", "https://", "ms-settings:", "about:blank")) else None)
    if key.startswith(("http://", "https://", "about:blank")) and os.path.exists(EDGE):
        m = _work_monitor()
        args = [EDGE, "--new-window", EDGE_A11Y]
        if m is not None:
            args += [f"--window-position={m['left'] + 40},{m['top'] + 40}",
                     f"--window-size={m['width'] - 80},{m['height'] - 120}"]
        res = _launch_on_work_monitor(lambda: subprocess.Popen(args + [app.strip()]), "msedge.exe")  # noqa: S603  own window
        return f"open_app {app} (Edge: {res})"
    if target:
        try:
            res = _launch_on_work_monitor(lambda: os.startfile(target), LAUNCH_EXE.get(target))  # noqa: S606  fixed allowlist or a URL
        except FileNotFoundError:
            return f"NOT DONE: {app!r} is not installed on this machine ({target} not found)"
        return f"open_app {app} ({target}: {res})"
    known = ", ".join(sorted(APPS))
    return f"NOT DONE: {app!r} is not a known app ({known}). Ask the user to open it on the work screen."


def _focused_type() -> str:
    """Control type of the element with keyboard focus ('' if unknown)."""
    try:
        from pywinauto.uia_defines import IUIA
        el = IUIA().iuia.GetFocusedElement()
        return {50004: "Edit", 50030: "Document", 50003: "ComboBox"}.get(el.CurrentControlType, str(el.CurrentControlType))
    except Exception:  # UIA unavailable: treat as unknown
        return ""


def _window_title() -> str:
    import win32gui
    h = desk.agent_hwnd()
    return win32gui.GetWindowText(h) if h else ""


def _page_id():
    """Identity of the web page shown in the agent window: a new page, or the same one reloaded, gets a new one."""
    try:
        for el in desk.agent_root().descendants(control_type="Document"):
            return tuple(el.element_info.runtime_id)
    except Exception:  # window busy or closed
        pass
    return None


def _where() -> str:
    """'browser', 'browser save' (its Save dialog), 'explorer' or '': which hard-stop checks apply."""
    import win32gui
    h = desk.agent_hwnd()
    if not h:
        return ""
    exe = _window_exe(h)
    try:
        cls, title = win32gui.GetClassName(h), win32gui.GetWindowText(h)
    except Exception:  # window gone
        return ""
    if exe in webguard.BROWSERS:
        return "browser save" if cls == "#32770" and title.lower().startswith("save") else "browser"
    return "explorer" if exe == "explorer.exe" and cls in ("CabinetWClass", "ExploreWClass") else ""


def _link(ref) -> tuple[str, str]:
    """(name, link address) of a UIA element; a link's text or picture answers for the link around it."""
    name, el = "", ref
    for _ in range(4):
        try:
            info = el.element_info
            name = name or (info.name or "")
            if info.control_type == "Hyperlink":
                return info.name or name, el.iface_value.CurrentValue or ""
            if info.control_type in ("Document", "Window", "Pane"):
                break
            el = el.parent()
        except Exception:  # no ValuePattern or no parent
            break
    return name, ""


def _focused():
    try:
        from pywinauto.controls.uiawrapper import UIAWrapper
        from pywinauto.uia_defines import IUIA
        from pywinauto.uia_element_info import UIAElementInfo
        return UIAWrapper(UIAElementInfo(IUIA().iuia.GetFocusedElement()))
    except Exception:  # nothing focused
        return None


def _at(x: float, y: float):
    try:
        return Desktop(backend="uia").from_point(*_xy(_work_monitor(), x, y))
    except Exception:  # nothing readable there
        return None


def _value_of(field) -> str | None:
    try:
        return field.iface_value.CurrentValue or ""
    except Exception:  # control gone or no value
        return None


def _has_focus(field) -> bool:
    try:
        from pywinauto.uia_defines import IUIA
        iuia = IUIA().iuia
        target, el = field.element_info.element, iuia.GetFocusedElement()
        walker = iuia.ControlViewWalker
        for _ in range(4):   # the field itself, or a box inside it (a combo box's edit part, 12-26)
            if el is None:
                return False
            if iuia.CompareElements(el, target):
                return True
            el = walker.GetParentElement(el)
        return False
    except Exception:  # cannot tell: trust set_focus
        return True


def _visible_windows() -> set:
    import win32gui
    out = set()

    def each(h, _):
        if win32gui.IsWindowVisible(h):
            out.add(h)
        return True
    win32gui.EnumWindows(each, None)
    return out


def _close_pages(handles: set) -> None:
    """Close browser windows that earlier rows of this job opened (12-28: 200 rows would leave 200 Edge windows).
    A window with more than one tab stays: someone may have used it."""
    import win32con
    import win32gui
    for h in handles:
        try:
            if _window_exe(h) == "msedge.exe" and not re.search(r" and \d+ more pages? - ", win32gui.GetWindowText(h)):
                win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        except Exception:  # already closed
            continue


# ---------------------------------------------------------------- small pieces of server functions, by platform

def window_rect(h: int) -> tuple[int, int, int, int]:
    import win32gui
    return win32gui.GetWindowRect(h)


def restore(w) -> None:
    """Un-minimize without taking the user's focus."""
    import win32con
    import win32gui
    win32gui.ShowWindow(w.handle, win32con.SW_SHOWNOACTIVATE)


def check_there(ref) -> None:  # noqa: ARG001  same shape as host_x11
    """Linux only."""


def is_password(ref) -> bool:
    try:
        return bool(ref.element_info.element.CurrentIsPassword)
    except Exception:  # cannot tell
        return False


def agent_is_browser() -> bool:
    return "Edge" in _window_title()


def refuse_input(action: str) -> str | None:  # noqa: ARG001  same shape as host_x11
    return None


def hotkey(*keys: str) -> None:
    pyautogui.hotkey(*keys)


def press(key: str) -> None:
    pyautogui.press(key)


def write(text: str, interval: float = 0.005) -> None:
    pyautogui.write(text, interval=interval)


def wheel(dy: int) -> None:
    pyautogui.scroll(dy * 100)


def ocr_file(path: str) -> tuple[str | None, str]:
    """(lines as top, left, height, text) or (None, why not)."""
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", OCR_PS1, path],  # noqa: S603,S607
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    return (r.stdout, "") if r.returncode == 0 else (None, f"Windows OCR failed: {r.stderr.strip()[:200]}")
