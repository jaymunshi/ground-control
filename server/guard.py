"""Ground Control safety layer. It runs outside the model: nothing an MCP caller sends can turn it off.

- Work-screen pin: the one monitor the agent may read and act on (LOCAL_SCREEN_MONITOR).
- Takeover: if the user moves the mouse on the work screen between agent actions, the agent pauses.
- Stop: Ctrl+Alt+Q stops the agent, also in the middle of a drag. (Not Esc: the user presses Esc in other
  apps while working side by side.) The user's own mouse and typing never stop or pause it by default.
- Physical confirm: resuming (and, with LOCAL_SCREEN_CONFIRM=all, every action) needs a real mouse click on a
  dialog. While the dialog is open, injected (synthetic) mouse clicks and keys are dropped, so an agent cannot
  approve itself.
- HUD: a small status strip on the work screen. It is hidden from screen capture and clicks pass through it.
"""
from __future__ import annotations

import ctypes
import os
import queue
import threading
import time
from ctypes import wintypes

import mss

import gcconfig

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

DEADBAND_PX = 24          # cursor movement smaller than this is not a takeover
KEY_POLL_S = 0.03
VK_CONTROL, VK_MENU, VK_Q = 0x11, 0x12, 0x51   # Ctrl+Alt+Q = stop
CONFIRM_TIMEOUT_S = 60    # no click in time = deny
WDA_EXCLUDEFROMCAPTURE = 0x11


class PinError(RuntimeError):
    """The work screen is not set or not found."""


# ---------------------------------------------------------------- work-screen pin

def monitors() -> list[dict]:
    """Monitors numbered left to right, then top to bottom. Windows' own order can change after sleep."""
    with mss.MSS() as sct:
        return sorted(sct.monitors[1:], key=lambda m: (m["left"], m["top"]))


def pick_monitor(value: str, mons: list[dict]) -> dict:
    """value: '' (only allowed with one monitor), a 1-based number, 'left', 'right' or 'primary'."""
    v = (value or "").strip().lower()
    if not mons:
        raise PinError("no monitors found")
    if v in ("", "0"):
        if len(mons) == 1:
            return mons[0]
        raise PinError(f"{len(mons)} monitors and no work screen set. Set LOCAL_SCREEN_MONITOR to left, right, "
                       "primary or a number (1 = leftmost), then restart Claude Code.")
    if v == "left":
        return mons[0]
    if v == "right":
        return mons[-1]
    if v == "primary":
        hits = [m for m in mons if m.get("is_primary")]
        if hits:
            return hits[0]
        raise PinError("no monitor reports itself as primary")
    if v.isdigit() and 1 <= int(v) <= len(mons):
        return mons[int(v) - 1]
    raise PinError(f"LOCAL_SCREEN_MONITOR={value!r} does not match the {len(mons)} monitor(s) found")


def work_monitor() -> dict:
    return pick_monitor(gcconfig.get("monitor"), monitors())


def inside(m: dict, x: int, y: int) -> bool:
    return m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]


def cursor() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


# ---------------------------------------------------------------- takeover and stop

class Control:
    """Agent state: 'ready', 'paused' (optional takeover) or 'stopped' (Ctrl+Alt+Q). Thread-safe."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state = "ready"
        self.reason = ""
        self.left_at: tuple[int, int] | None = None   # where the agent left the cursor
        self.quiet_until = 0.0                        # ignore the stop keys while the agent itself sends keys

    def set(self, state: str, reason: str = "") -> None:
        with self.lock:
            self.state, self.reason = state, reason
        hud_update()

    def after_action(self) -> None:
        with self.lock:
            self.left_at = cursor()

    def check(self) -> str | None:
        """None if the agent may act now, else the reason it may not."""
        mode = gcconfig.get("takeover").lower()  # side-by-side: user activity only delays real input
        with self.lock:
            if self.state != "ready":
                return self.reason
            if self.left_at is None or mode == "off":
                return None
            x, y = cursor()
            moved = abs(x - self.left_at[0]) + abs(y - self.left_at[1]) > DEADBAND_PX
        if not moved:
            return None
        if mode == "work":
            try:
                if not inside(work_monitor(), x, y):
                    return None      # the user is working on another screen: not a takeover
            except PinError:
                pass
        self.set("paused", "PAUSED: you moved the mouse on the work screen, so the agent stopped. "
                           "To continue, the agent calls screen_act(action='resume') and you click Allow.")
        return self.reason

    def stopped(self) -> bool:
        with self.lock:
            return self.state == "stopped"

    def quiet(self, seconds: float = 0.4) -> None:
        with self.lock:
            self.quiet_until = time.time() + seconds


CONTROL = Control()


def _key(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _stop_watcher() -> None:
    down = False
    while True:
        time.sleep(KEY_POLL_S)
        now_down = _key(VK_CONTROL) and _key(VK_MENU) and _key(VK_Q)
        if now_down and not down and time.time() > CONTROL.quiet_until:
            CONTROL.set("stopped", "STOPPED: the user pressed Ctrl+Alt+Q. To continue, the agent calls "
                                   "screen_act(action='resume') and the user clicks Allow.")
        down = now_down


# ---------------------------------------------------------------- UI thread: HUD and physical confirm

_ui_q: queue.Queue = queue.Queue()
_ui_ready = threading.Event()
_ui_ok = False
_last_action = ""

# low-level hook plumbing (64-bit safe signatures)
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE  # 64-bit handle: the default int cut it and the hooks failed


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


BUTTON_MSGS = {0x201, 0x202, 0x203, 0x204, 0x205, 0x207, 0x208}
LLMHF_INJECTED, LLKHF_INJECTED = 0x1, 0x10
_blocked = {"mouse": 0, "keys": 0}


@HOOKPROC
def _mouse_hook(code, wparam, lparam):
    if code == 0 and wparam in BUTTON_MSGS:
        info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        if info.flags & LLMHF_INJECTED:
            _blocked["mouse"] += 1
            return 1                                 # drop synthetic clicks while a confirm is open
    return user32.CallNextHookEx(None, code, wparam, lparam)


@HOOKPROC
def _key_hook(code, wparam, lparam):
    if code == 0:
        info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if info.flags & LLKHF_INJECTED:
            _blocked["keys"] += 1
            return 1                                 # drop synthetic keys while a confirm is open
    return user32.CallNextHookEx(None, code, wparam, lparam)


def _root_hwnd(widget) -> int:
    return user32.GetAncestor(widget.winfo_id(), 2) or widget.winfo_id()  # GA_ROOT


def _hide_from_capture(widget, click_through: bool) -> None:
    hwnd = _root_hwnd(widget)
    user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
    if click_through:  # layered + transparent + toolwindow + no-activate
        ex = user32.GetWindowLongPtrW(hwnd, -20)
        user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x20 | 0x80 | 0x8000000)


def _ui_thread() -> None:
    global _ui_ok
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        hud = _make_hud(tk, root) if gcconfig.get("hud") != "0" else None
        ghost = _make_ghost(tk, root) if gcconfig.get("ghost") != "0" else None
        _ui_ok = True
    except Exception:  # no display or no Tk: confirm and HUD are unavailable, actions needing them are refused
        _ui_ready.set()
        return
    _ui_ready.set()

    def pump():
        try:
            while True:
                kind, payload = _ui_q.get_nowait()
                if kind == "hud" and hud is not None:
                    _paint_hud(hud)
                elif kind == "confirm":
                    _show_confirm(tk, root, *payload)
                elif kind == "ghost" and ghost is not None:
                    _glide(root, ghost, *payload)
                elif kind == "ghost_vis":
                    if ghost is not None and ghost._xy is not None:   # never shown yet: stay hidden
                        ghost.attributes("-alpha", 1.0 if payload[0] else 0.0)
                        ghost.update_idletasks()
                    if payload[1] is not None:
                        payload[1].set()
        except queue.Empty:
            pass
        root.after(50, pump)

    root.after(50, pump)
    root.mainloop()


def _make_hud(tk, root):
    m = work_monitor()
    top = tk.Toplevel(root)
    top.overrideredirect(True)
    top.attributes("-topmost", True)
    top.attributes("-alpha", 0.85)
    top.title("")
    label = tk.Label(top, font=("Segoe UI", 10, "bold"), fg="white", bg="#1f7a3a", padx=12, pady=3)
    label.pack()
    top.update_idletasks()
    top._label = label
    top._monitor = m
    _paint_hud(top)
    _hide_from_capture(top, click_through=True)
    return top


GHOST = 46            # ghost cursor window size, px
GHOST_KEY = "#ff00fe"  # transparent colour


def _make_ghost(tk, root):
    """A second pointer drawn on the work screen: where the agent acts. Click-through; recorders see it, the
    agent's own screenshots do not (it is hidden for the moment of capture)."""
    g = tk.Toplevel(root)
    g.overrideredirect(True)
    g.attributes("-topmost", True)
    g.configure(bg=GHOST_KEY)
    g.attributes("-transparentcolor", GHOST_KEY)
    c = tk.Canvas(g, width=GHOST, height=GHOST, bg=GHOST_KEY, highlightthickness=0)
    c.pack()
    g._ring = c.create_oval(3, 3, GHOST - 3, GHOST - 3, outline="#ff8c1a", width=3)
    c.create_polygon(GHOST // 2, GHOST // 2, GHOST // 2, GHOST // 2 + 20, GHOST // 2 + 6, GHOST // 2 + 15,
                     GHOST // 2 + 14, GHOST // 2 + 15, fill="#ff8c1a", outline="white")
    g._canvas = c
    g._xy = None
    m = work_monitor()
    g.geometry(f"+{m['left'] + m['width'] // 2}+{m['top'] + m['height'] // 2}")
    g.update_idletasks()
    g.attributes("-alpha", 0.0)               # hidden until the first action
    hwnd = _root_hwnd(g)
    ex = user32.GetWindowLongPtrW(hwnd, -20)
    user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x20 | 0x80 | 0x8000000)
    return g


def _glide(root, g, x: int, y: int, click: bool) -> None:
    """Move the ghost to (x, y) over ~200 ms, then pulse if it is a click."""
    tx, ty = x - GHOST // 2, y - GHOST // 2
    sx, sy = g._xy or (tx, ty)
    g.attributes("-alpha", 1.0)
    steps = 8

    def step(i: int) -> None:
        f = i / steps
        g.geometry(f"+{int(sx + (tx - sx) * f)}+{int(sy + (ty - sy) * f)}")
        if i < steps:
            root.after(25, step, i + 1)
        else:
            g._xy = (tx, ty)
            if click:
                g._canvas.itemconfigure(g._ring, outline="white", width=5)
                root.after(180, lambda: g._canvas.itemconfigure(g._ring, outline="#ff8c1a", width=3))
    step(1)


def ghost(x: int, y: int, click: bool = True) -> None:
    """Show where the agent acts (screen pixels on the work screen)."""
    if _ui_ok:
        _ui_q.put(("ghost", (int(x), int(y), click)))


class ghost_hidden:
    """with ghost_hidden(): capture the screen without the ghost in it."""

    def __enter__(self):
        if _ui_ok:
            ev = threading.Event()
            _ui_q.put(("ghost_vis", (False, ev)))
            ev.wait(1.0)
            time.sleep(0.05)

    def __exit__(self, *exc):
        if _ui_ok:
            _ui_q.put(("ghost_vis", (True, None)))
        return False


def _paint_hud(top) -> None:
    with CONTROL.lock:
        state = CONTROL.state
    colours = {"ready": "#1f7a3a", "paused": "#b26a00", "stopped": "#a61b1b"}
    text = f"GROUND CONTROL  {state.upper()}"
    if _last_action:
        text += f"   {_last_action[:70]}"
    text += "   Ctrl+Alt+Q = stop"
    top._label.configure(text=text, bg=colours.get(state, "#333333"))
    top.update_idletasks()
    m = top._monitor
    w = top.winfo_reqwidth()
    top.geometry(f"+{m['left'] + (m['width'] - w) // 2}+{m['top'] + 4}")


def _show_confirm(tk, root, question: str, done: threading.Event, result: dict) -> None:
    m = work_monitor()
    win = tk.Toplevel(root)
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.configure(bg="#202020", padx=18, pady=14)
    tk.Label(win, text="Ground Control asks", font=("Segoe UI", 10, "bold"), fg="#ffcc66",
             bg="#202020").pack(anchor="w")
    tk.Label(win, text=question, font=("Segoe UI", 11), fg="white", bg="#202020", wraplength=520,
             justify="left").pack(anchor="w", pady=(4, 12))
    row = tk.Frame(win, bg="#202020")
    row.pack(anchor="e")
    hooks = []

    def finish(allowed: bool) -> None:
        if done.is_set():
            return
        result["allowed"] = allowed
        for h in hooks:
            user32.UnhookWindowsHookEx(h)
        win.destroy()
        done.set()

    buttons = {}
    for text, val, bg in (("Deny", False, "#444444"), ("Allow", True, "#1f7a3a")):
        buttons[text] = tk.Button(row, text=text, width=10, takefocus=0, fg="white", bg=bg, activebackground=bg,
                                  relief="flat", command=lambda v=val: finish(v))
        buttons[text].pack(side="left", padx=4)
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    win.geometry(f"+{m['left'] + (m['width'] - w) // 2}+{m['top'] + (m['height'] - h) // 2}")
    win.update()
    b = buttons["Allow"]  # screen centre of Allow, for the live test's synthetic-click check
    result["allow_xy"] = (b.winfo_rootx() + b.winfo_width() // 2, b.winfo_rooty() + b.winfo_height() // 2)
    _hide_from_capture(win, click_through=False)
    hmod = kernel32.GetModuleHandleW(None)
    hooks.extend(h for h in (user32.SetWindowsHookExW(14, _mouse_hook, hmod, 0),
                             user32.SetWindowsHookExW(13, _key_hook, hmod, 0)) if h)
    if len(hooks) != 2:              # without both hooks the click cannot be proven physical: deny
        finish(False)
        return
    root.after(int(CONFIRM_TIMEOUT_S * 1000), lambda: finish(False))


def start() -> None:
    """Start the stop-key watcher and the UI thread once. Safe to call more than once."""
    if getattr(start, "done", False):
        return
    start.done = True
    threading.Thread(target=_stop_watcher, name="gc-stop", daemon=True).start()
    try:
        work_monitor()
    except PinError:
        _ui_ready.set()              # no pin: no HUD; every tool reports the pin error anyway
        return
    threading.Thread(target=_ui_thread, name="gc-ui", daemon=True).start()
    _ui_ready.wait(5)


def hud_update(action: str | None = None) -> None:
    global _last_action
    if action is not None:
        _last_action = action
    if _ui_ok:
        _ui_q.put(("hud", None))


def confirm(question: str, result: dict | None = None) -> bool:
    """Show the question on the work screen; True only if a person clicks Allow with the real mouse."""
    start()
    if not _ui_ok:
        return False
    done = threading.Event()
    result = {} if result is None else result
    result["allowed"] = False
    _ui_q.put(("confirm", (question, done, result)))
    done.wait(CONFIRM_TIMEOUT_S + 5)
    return bool(result["allowed"])
