"""Side-by-side mode: the agent works on ITS OWN window on the work screen while the user keeps the PC.

- Agent window: the window the agent acts on. It need not be in focus.
  Order: the window the agent last opened or switched to, if it is still on the work screen; else the focused
  window, if it is on the work screen; else the topmost window on the work screen.
- Direct actions use UI Automation patterns (Invoke, SelectionItem, Toggle, ExpandCollapse, Value, Scroll),
  so the real cursor, keyboard focus and clipboard are not touched.
- Real input (keys, drags, click_xy, controls with no pattern) waits until the user has been idle, focuses the
  agent window, acts, then gives focus and the cursor back to where the user had them.
"""
from __future__ import annotations

import ctypes
import os
import time
from contextlib import contextmanager
from ctypes import wintypes

import win32con
import win32gui
from pywinauto import Desktop

import gcconfig
import guard

user32 = ctypes.windll.user32
IDLE_S = float(gcconfig.get("idle_s"))  # a short gap in the user's activity is enough
REAL_WAIT_S = 120                                             # look for a gap this long, then give up
SCROLL_MAX_STEPS = 60
STATE = {"hwnd": None}                                        # the window the agent last opened or switched to


class Busy(RuntimeError):
    """The user kept using the PC; real input was not sent."""


# ---------------------------------------------------------------- agent window

def _centre_on_work(h: int, m: dict) -> bool:
    try:
        left, top, right, bottom = win32gui.GetWindowPlacement(h)[4]  # normal position, works when minimized
    except Exception:  # window gone
        return False
    return guard.inside(m, (left + right) // 2, (top + bottom) // 2)


def own_window(h) -> bool:
    """Our status strip, ghost cursor and confirm windows (Tk, titled 'tk'): never the agent's window (12-25)."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value == os.getpid()


def cloaked(h) -> bool:
    """DWM-cloaked windows count as visible but are not on screen (Paint and other modern apps keep spare
    copies; 12-25 'switch' saw three 'receipt-04 - Paint' windows where one was shown)."""
    val = ctypes.c_int(0)
    try:
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(h), 14, ctypes.byref(val), ctypes.sizeof(val))
    except OSError:  # no DWM: nothing is cloaked
        return False
    return val.value != 0


def _usable(h) -> bool:
    return (bool(h) and win32gui.IsWindow(h) and win32gui.IsWindowVisible(h) and bool(win32gui.GetWindowText(h))
            and not own_window(h) and not cloaked(h))


def _topmost_on_work(m: dict) -> int | None:
    found = []

    def each(h, _):
        if not found and _usable(h) and not win32gui.IsIconic(h) and _centre_on_work(h, m):
            ex = win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
            if not ex & win32con.WS_EX_TOOLWINDOW:   # skip the HUD, tray pop-ups and the like
                found.append(h)
        return True
    win32gui.EnumWindows(each, None)                 # z-order: topmost first
    return found[0] if found else None


def _modal_dialog(h: int) -> int | None:
    """The enabled dialog that h is waiting on (Save As, Replace?, Text Import), or None. Only when h itself is
    disabled, so tooltips and tool palettes are never followed. Follows a dialog's own dialog, 3 deep."""
    found = None
    for _ in range(3):
        try:
            if win32gui.IsWindowEnabled(h):
                break
            pop = win32gui.GetWindow(h, 6)   # GW_ENABLEDPOPUP: returns h itself when there is none
        except Exception:  # window gone
            break
        if not pop or pop == h or not _usable(pop):
            break
        found = h = pop
    return found


def agent_hwnd() -> int | None:
    """The window actions go to. A modal dialog of it takes its place until the dialog closes (12-25: keys and
    typing went to the Calc window behind 'Save As', and the file name was lost)."""
    m = guard.work_monitor()
    h = STATE["hwnd"]
    if not _usable(h) and _usable(STATE.get("owner")):
        h = STATE["hwnd"] = STATE.pop("owner")   # the dialog closed: back to the window that opened it
    if _usable(h) and _centre_on_work(h, m):
        dlg = _modal_dialog(h)
        if dlg:
            STATE["owner"] = STATE.get("owner") or h
            STATE["hwnd"] = dlg
            return dlg
        return h
    fg = win32gui.GetForegroundWindow()
    if _usable(fg) and _centre_on_work(fg, m):
        STATE["hwnd"] = fg
        return fg
    h = _topmost_on_work(m)
    STATE["hwnd"] = h
    return h


def adopt(h: int) -> None:
    """Make h the agent window (after open_app or switch)."""
    STATE["hwnd"] = h
    STATE.pop("owner", None)


def owned_windows(h: int | None) -> set:
    """Visible, titled windows owned by h (its dialogs, modal or not)."""
    out = set()
    if not h:
        return out

    def each(w, _):
        try:
            # a title bar: tooltips and key hints are owned and titled too ("PopupHost"), and were taken for
            # a dialog, so the agent looked at the hint instead of the app (12-27)
            bar = win32gui.GetWindowLong(w, win32con.GWL_STYLE) & win32con.WS_CAPTION == win32con.WS_CAPTION
            if bar and win32gui.GetWindow(w, win32con.GW_OWNER) == h and _usable(w):
                out.add(w)
        except Exception:  # window vanished
            pass
        return True
    win32gui.EnumWindows(each, None)
    return out


def adopt_dialog(dlg: int, owner: int) -> None:
    """A dialog the last step opened (Find and Replace is not modal, 12-26): act on it until it closes."""
    STATE["owner"] = STATE.get("owner") or owner
    STATE["hwnd"] = dlg


def win32_focus_is_edit(h: int) -> bool:
    """Is keyboard focus in a classic edit box of h's thread (Explorer's rename box, dialog fields)?
    UI Automation can report the list item instead (12-26: a rename was refused, yet it worked)."""
    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                    ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                    ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]
    gti = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    tid = user32.GetWindowThreadProcessId(h, None)
    if not user32.GetGUIThreadInfo(tid, ctypes.byref(gti)) or not gti.hwndFocus:
        return False
    try:
        return win32gui.GetClassName(gti.hwndFocus).lower() in ("edit", "richedit20w", "richedit50w", "richeditd2dpt")
    except Exception:  # window gone
        return False


def set_value_unreliable() -> bool:
    """Windows' common dialogs (#32770) and LibreOffice accept ValuePattern.SetValue but may ignore it when the
    dialog acts (12-25: Save As kept 'Untitled 1'; a chart title was lost). There the keyboard is used."""
    h = agent_hwnd()
    try:
        return bool(h) and win32gui.GetClassName(h) in ("#32770", "SALFRAME", "SALSUBFRAME", "SALTMPSUBFRAME")
    except Exception:  # window gone
        return False


EXTENDED = {"up", "down", "left", "right", "home", "end", "pageup", "pagedown", "pgup", "pgdn", "insert", "delete",
            "del", "divide", "numlock", "apps", "win", "winleft", "winright", "printscreen"}


def send_combo(keys: list[str]) -> None:
    """Press keys together, arrows and the like as EXTENDED keys. pyautogui sends them as numpad keys, so
    shift+down selected nothing in Calc (12-25): with NumLock on, Shift turns numpad arrows into plain arrows."""
    import pyautogui._pyautogui_win as pw
    vks = []
    for k in keys:
        vk = pw.keyboardMapping.get(k)
        if vk is None:
            raise ValueError(f"unknown key {k!r}")
        vks.append((vk & 0xFF, 0x1 if k in EXTENDED else 0x0))
    for vk, ext in vks:
        user32.keybd_event(vk, 0, ext, 0)
        time.sleep(0.02)
    for vk, ext in reversed(vks):
        user32.keybd_event(vk, 0, ext | 0x2, 0)   # KEYEVENTF_KEYUP
        time.sleep(0.02)


def agent_root():
    """UIA wrapper of the agent window, or None."""
    h = agent_hwnd()
    if not h:
        return None
    return Desktop(backend="uia").window(handle=h).wrapper_object()


def is_foreground(h: int | None) -> bool:
    return bool(h) and win32gui.GetForegroundWindow() == h


# ---------------------------------------------------------------- direct actions (no cursor, no focus)

def _try(fn) -> bool:
    try:
        fn()
        return True
    except Exception:  # pattern not supported or call refused: the caller falls back to real input
        return False


def direct_click(el, double: bool = False) -> str | None:
    """Press an element through UIA. Returns the pattern used, or None if it has none."""
    ctype = el.element_info.control_type or ""
    if double:   # double-click opens an item: Invoke does that in Explorer and most lists
        if ctype in ("ListItem", "DataItem", "TreeItem") and _try(lambda: el.iface_invoke.Invoke()):
            return "Invoke"
        return None
    if ctype in ("TabItem", "RadioButton", "CheckBox") and _is_libreoffice():
        return None   # LibreOffice answers Select/Toggle and does not change (sheet tabs 12-25, 'All' 12-26): real click
    if ctype in ("ListItem", "TabItem", "TreeItem", "DataItem", "RadioButton") and \
            _try(lambda: el.iface_selection_item.Select()):
        if _selected(el):
            if ctype == "ListItem" and _is_web():
                _close_list(el)
            return "Select"
        return None   # Select reported success but changed nothing (Calc sheet tabs): use the real mouse
    if ctype in ("CheckBox",) and _try(lambda: el.iface_toggle.Toggle()):
        return "Toggle"
    if ctype != "ComboBox" and _try(lambda: el.iface_invoke.Invoke()):
        return "Invoke"
    if ctype in ("ComboBox", "MenuItem", "SplitButton", "TreeItem"):
        state = None
        try:
            state = el.iface_expand_collapse.CurrentExpandCollapseState
        except Exception:  # no ExpandCollapse pattern
            return None
        if state == 3:     # leaf node: nothing to expand
            return None
        op = (lambda: el.iface_expand_collapse.Collapse()) if state == 1 else (lambda: el.iface_expand_collapse.Expand())
        return "ExpandCollapse" if _try(op) else None
    return None


def _is_web() -> bool:
    h = agent_hwnd()
    try:
        return bool(h) and win32gui.GetClassName(h).startswith(("Chrome_WidgetWin", "MozillaWindowClass"))
    except Exception:  # window gone
        return False


def pick_only(el) -> bool:
    """A web page's drop-down list (<select>): it opens directly. A search box that suggests answers is a ComboBox
    too, but holds editable text and needs the focus a real click gives it."""
    if not _is_web():
        return False
    try:
        el.iface_expand_collapse.CurrentExpandCollapseState
    except Exception:  # cannot be opened directly
        return False
    try:
        el.iface_text.DocumentRange
        return False
    except Exception:  # no editable text
        return True


def _close_list(el) -> None:
    """After picking an item in a web drop-down: the list stays open until it is closed."""
    for _ in range(3):
        try:
            el = el.parent()
            if el.element_info.control_type == "ComboBox":
                if el.iface_expand_collapse.CurrentExpandCollapseState == 1:
                    el.iface_expand_collapse.Collapse()
                return
        except Exception:  # no parent or no pattern
            return


def _is_libreoffice() -> bool:
    h = agent_hwnd()
    try:
        return bool(h) and win32gui.GetClassName(h).startswith("SAL")   # LibreOffice windows and its own dialogs
    except Exception:  # window gone
        return False


def label_only() -> bool:
    """LibreOffice: a radio button or check box answers a click on its circle, box or text, not on the empty rest of
    its row. The middle of a short one ('All') is empty."""
    return _is_libreoffice()


def _selected(el) -> bool:
    """After Select: is the item selected now? Some apps accept the call and do nothing."""
    for _ in range(4):
        try:
            if el.iface_selection_item.CurrentIsSelected:
                return True
        except Exception:  # no way to tell: trust the call
            return True
        time.sleep(0.15)
    return False


def direct_type(el, text: str) -> bool:
    """Set a field's text through ValuePattern. Replaces what was in the field."""
    try:
        v = el.iface_value
        if v.CurrentIsReadOnly:
            return False
        v.SetValue(text)
        time.sleep(0.1)
        return (v.CurrentValue or "") == text   # read back: some controls accept the call and keep their text
    except Exception:  # no ValuePattern: use real input
        return False


def _scrollable(root):
    if _try(lambda: root.iface_scroll.CurrentVerticallyScrollable) and root.iface_scroll.CurrentVerticallyScrollable:
        return root
    for i, el in enumerate(root.descendants()):
        if i > 400:
            break
        try:
            if el.iface_scroll.CurrentVerticallyScrollable:
                return el
        except Exception:  # no ScrollPattern
            continue
    return None


def direct_scroll(root, dy: int) -> bool:
    """Scroll the agent window's main scroll area. dy < 0 = down, one step = one small increment x3."""
    target = _scrollable(root)
    if target is None:
        return False
    amount = 4 if dy < 0 else 1            # ScrollAmount: SmallIncrement = 4 (down), SmallDecrement = 1 (up)
    steps = min(abs(int(dy)) * 3, SCROLL_MAX_STEPS)
    try:
        before = target.iface_scroll.CurrentVerticalScrollPercent
    except Exception:  # pattern vanished
        return False
    done = sum(_try(lambda: target.iface_scroll.Scroll(2, amount)) for _ in range(steps))  # 2 = NoAmount
    try:
        moved = target.iface_scroll.CurrentVerticalScrollPercent != before
    except Exception:  # cannot read it back: trust the calls
        moved = done > 0
    at_end = done > 0 and before == (100.0 if dy < 0 else 0.0)   # already at that end: nothing to move
    return moved or at_end


# ---------------------------------------------------------------- real input, borrowed politely

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO))
    user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


def _bring_to_front(h: int) -> None:
    """SetForegroundWindow, past Windows' foreground lock: a background process (the VM's scheduled-task
    server, an HTTP-served box) is often refused. Attach to the foreground thread's input first; if that
    is still refused, a lone Alt tap counts as user input and unlocks it."""
    if win32gui.IsIconic(h):
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
    fg = win32gui.GetForegroundWindow()
    me = ctypes.windll.kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(other) and other != me and bool(user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(h)
        user32.SetForegroundWindow(h)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)
    if win32gui.GetForegroundWindow() != h:
        user32.keybd_event(win32con.VK_MENU, 0, 0, 0)
        user32.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        user32.SetForegroundWindow(h)


def _is_notification(h: int | None) -> bool:
    """Windows' pop-up notification window. It stays, empty and invisible, after the pop-up has gone."""
    try:
        return (bool(h) and win32gui.GetClassName(h) == "Windows.UI.Core.CoreWindow" and any(
            c.element_info.automation_id == "ToastCenterScrollViewer"
            for c in Desktop(backend="uia").window(handle=h).wrapper_object().children()))
    except Exception:  # window gone
        return False


def _put_notification_away(h: int | None) -> bool:
    """If h is a Windows notification, move it to the Notification Center with its own button: nothing in it is
    accepted, and the user can still read it there. One held the keyboard, and as Windows leaves these windows out
    of its list, switch could not find it: two jobs ended there (12-28)."""
    if not _is_notification(h):
        return False
    done = False
    try:
        for b in Desktop(backend="uia").window(handle=h).wrapper_object().descendants(control_type="Button"):
            if b.element_info.automation_id == "DismissButton":
                b.iface_invoke.Invoke()
                time.sleep(0.5)
                done = True
                break
    except Exception:  # it closed by itself
        pass
    return done


def _click_title_bar(h: int) -> None:
    """Take the keyboard back with one real click on an empty part of h's title bar. A notification's empty window
    can keep it, and then every call to change the foreground is refused (12-28: 9 other ways were tried)."""
    left, top, right, _bottom = win32gui.GetWindowRect(h)
    for f in (0.5, 0.6, 0.7, 0.4, 0.3, 0.8, 0.2):
        for dy in (8, 14, 20):
            x, y = int(left + (right - left) * f), top + dy
            hit = ctypes.c_size_t(0)
            asked = user32.SendMessageTimeoutW(wintypes.HWND(h), 0x0084, 0, wintypes.LPARAM((y & 0xFFFF) << 16 | (x & 0xFFFF)),
                                               2, 300, ctypes.byref(hit))   # WM_NCHITTEST
            if not asked or hit.value != 2 or not guard.inside(guard.work_monitor(), x, y):   # 2 = title bar
                continue
            if user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2) != h:
                continue
            was = guard.cursor()
            user32.SetCursorPos(x, y)
            user32.mouse_event(2, 0, 0, 0, 0)
            user32.mouse_event(4, 0, 0, 0, 0)
            time.sleep(0.2)
            user32.SetCursorPos(*was)
            return


def _focus(h: int) -> bool:
    """Bring h to the front and say whether it really is there. Keys sent without this check went to
    whatever window had focus (12-25: a Calc shortcut landed in the wrong workbook, Edge typing failed)."""
    for k in range(4):
        _put_notification_away(win32gui.GetForegroundWindow())   # before we attach to its input, not after (12-28)
        try:
            _bring_to_front(h)
            if k and win32gui.GetForegroundWindow() != h:
                user32.SwitchToThisWindow(h, True)
            if k and _is_notification(win32gui.GetForegroundWindow()):
                _click_title_bar(h)
        except Exception:  # window gone or call refused: checked below
            pass
        time.sleep(0.25)
        if win32gui.GetForegroundWindow() == h:
            return True
    return False


class NotFocused(Busy):
    """The agent window could not be brought to the front; no real input was sent."""


def _in_the_way(h: int, x: int, y: int) -> str | None:
    """Title of another app's window at screen point (x, y), where a click for h would land; None if the way is clear."""
    at = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    root = user32.GetAncestor(at, 2) if at else 0                    # GA_ROOT
    if not root or root == h or own_window(root):
        return None
    if user32.GetAncestor(root, 3) == user32.GetAncestor(h, 3):      # GA_ROOTOWNER: its own dialog or menu
        return None
    return win32gui.GetWindowText(root) or None                      # no title: a menu, list or the taskbar


def clear_path(h: int, x: int, y: int) -> None:
    """Make sure a real click at (x, y) lands in h. A window can have the focus and still be covered: a click meant
    for a spreadsheet went into Notepad (12-28). Raises NotFocused, before any click, if another window stays on top."""
    for _ in range(3):
        other = _in_the_way(h, x, y)
        if not other:
            return
        if _put_notification_away(user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)):
            continue
        for after in (win32con.HWND_TOPMOST, win32con.HWND_NOTOPMOST):   # up and back: works without focus rights
            _try(lambda a=after: win32gui.SetWindowPos(h, a, 0, 0, 0, 0, win32con.SWP_NOMOVE | win32con.SWP_NOSIZE |
                                                       win32con.SWP_NOACTIVATE))
        time.sleep(0.15)
    other = _in_the_way(h, x, y)
    if other:
        raise NotFocused(f"NOT DONE: the window '{other[:60]}' covers that spot, so nothing was clicked. Switch to "
                         "it and minimize it, or switch to the window you want.")


def focus_is_opaque() -> bool:
    """LibreOffice dialogs report the whole dialog as the focused element, never the field in it (12-28)."""
    try:
        from pywinauto.uia_defines import IUIA
        return _is_libreoffice() and IUIA().iuia.GetFocusedElement().CurrentControlType == 50032   # Window
    except Exception:  # UIA unavailable
        return False


@contextmanager
def real_input(h: int):
    """Borrow the real mouse and keyboard for one action on window h, then hand them back."""
    t0 = time.time()
    while idle_seconds() < IDLE_S:
        if time.time() - t0 > REAL_WAIT_S:
            raise Busy(f"WAITING: this step needs the real mouse or keyboard, and the user had no "
                       f"{IDLE_S} s pause in {REAL_WAIT_S} s. Nothing was done; try again shortly.")
        time.sleep(0.2)
    prev_fg, prev_xy = win32gui.GetForegroundWindow(), guard.cursor()
    if not h:
        raise NotFocused("NOT DONE: no agent window on the work screen; open_app or switch first")
    if prev_fg != h and not _focus(h):
        front = win32gui.GetForegroundWindow()
        name = win32gui.GetWindowText(front)[:60] if front else ""
        hint = (f" The window in front is '{name}' and it keeps the focus (often a dialog such as 'Pick an app'): "
                f"switch to '{name}', deal with it (for example key esc), then switch back." if name else
                " Try switch to it again, or click_xy on its title bar.")
        raise NotFocused(f"NOT DONE: Windows would not bring '{win32gui.GetWindowText(h)[:60]}' to the front, so "
                         f"no keys or clicks were sent (they would have gone to another window).{hint}")
    try:
        yield
    finally:
        # never hand the keyboard back to a notification: that blocked every next step (12-28). In the office VM keep
        # it: there is no user to give it to, and Explorer drops its naming box when the window loses it (12-28).
        own_pc = os.environ.get("LOCAL_SCREEN_WORKBENCH") == "1"
        if prev_fg and prev_fg != h and not own_pc and win32gui.IsWindow(prev_fg) and not _is_notification(prev_fg):
            try:
                _focus(prev_fg)
            except Exception:  # Windows can refuse a focus change; the user clicks their window
                pass
        user32.SetCursorPos(*prev_xy)
