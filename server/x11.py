"""X11 windows, keyboard and mouse for Ground Control on Linux. Used by desk_x11.py and host_x11.py.

One X connection, used under host_x11.LOCK (one tool call at a time). Input goes through XTEST.
"""
from __future__ import annotations

import os
import subprocess
import time

from Xlib import XK, X, display, error, protocol
from Xlib.ext import composite, screensaver, xtest  # noqa: F401  loads the extension methods

_conn: dict = {}
SKIP_TYPES = {"_NET_WM_WINDOW_TYPE_" + t for t in ("DESKTOP", "DOCK", "SPLASH", "TOOLTIP", "NOTIFICATION", "MENU",
                                                   "DROPDOWN_MENU", "POPUP_MENU", "COMBO", "DND", "TOOLBAR")}


def dpy():
    if "d" not in _conn:
        _conn["d"] = display.Display()
    return _conn["d"]


def root():
    return dpy().screen().root


def win(h: int):
    return dpy().create_resource_object("window", h)


def _prop(w, name: str):
    try:
        got = w.get_full_property(dpy().intern_atom(name), X.AnyPropertyType)
    except error.XError:  # window gone
        return None
    return None if got is None else got.value


def _atoms(w, name: str) -> set[str]:
    val = _prop(w, name)
    return set() if val is None else {dpy().get_atom_name(a) for a in val if a}


def _text(val) -> str:
    return val.decode("utf-8", "replace") if isinstance(val, bytes) else str(val or "")


def exists(h: int | None) -> bool:
    if not h:
        return False
    try:
        return win(h).get_attributes().map_state is not None
    except error.XError:
        return False


def stack() -> list[int]:
    """Application windows, topmost first."""
    val = _prop(root(), "_NET_CLIENT_LIST_STACKING")
    if val is None:
        val = _prop(root(), "_NET_CLIENT_LIST")
    return [int(h) for h in reversed(val)] if val is not None else []


def title(h: int) -> str:
    w = win(h)
    return _text(_prop(w, "_NET_WM_NAME") or _prop(w, "WM_NAME")).replace("\x00", "")


def pid(h: int) -> int:
    val = _prop(win(h), "_NET_WM_PID")
    return int(val[0]) if val is not None and len(val) else 0


def wm_class(h: int) -> str:
    return _text(_prop(win(h), "WM_CLASS")).replace("\x00", " ").strip().lower()


def exe(h: int) -> str:
    p = pid(h)
    try:
        return os.path.basename(os.readlink(f"/proc/{p}/exe").replace(" (deleted)", "")).lower() if p else ""
    except OSError:  # another user's process, or gone
        return ""


def states(h: int) -> set[str]:
    return _atoms(win(h), "_NET_WM_STATE")


def normal(h: int) -> bool:
    """An application window or dialog: not a panel, splash, tooltip or menu."""
    return not _atoms(win(h), "_NET_WM_WINDOW_TYPE") & SKIP_TYPES


def minimized(h: int) -> bool:
    return "_NET_WM_STATE_HIDDEN" in states(h)


def owner(h: int) -> int:
    """The window this dialog belongs to (WM_TRANSIENT_FOR), else 0."""
    val = _prop(win(h), "WM_TRANSIENT_FOR")
    return int(val[0]) if val is not None and len(val) else 0


def rect(h: int) -> tuple[int, int, int, int]:
    """The window's contents on screen, without the title bar the window manager draws."""
    w = win(h)
    g = w.get_geometry()
    p = root().translate_coords(w, 0, 0)
    return p.x, p.y, p.x + g.width, p.y + g.height


def shadow(h: int) -> tuple[int, int, int, int]:
    """Invisible border that GTK windows draw around themselves: left, right, top, bottom."""
    val = _prop(win(h), "_GTK_FRAME_EXTENTS")
    return tuple(int(v) for v in val[:4]) if val is not None and len(val) >= 4 else (0, 0, 0, 0)


def frame(h: int) -> tuple[int, int, int, int]:
    """What the user sees as the window: title bar included, shadow left out."""
    left, top, right, bottom = rect(h)
    val = _prop(win(h), "_NET_FRAME_EXTENTS")
    el, er, et, eb = (int(v) for v in val[:4]) if val is not None and len(val) >= 4 else (0, 0, 0, 0)
    sl, sr, st, sb = shadow(h)
    return left - el + sl, top - et + st, right + er - sr, bottom + eb - sb


def popups(p: int, w: int, ht: int) -> list[tuple[int, int]]:
    """Places of the menus and pop-ups of process p that have this size. The window manager does not list them."""
    out = []
    for c in root().query_tree().children:
        try:
            if c.get_attributes().map_state != X.IsViewable or not c.get_attributes().override_redirect:
                continue
            g = c.get_geometry()
            if (g.width, g.height) == (w, ht) and pid(c.id) in (0, p):
                out.append((g.x, g.y))
        except error.XError:  # closed meanwhile
            continue
    return out


def active() -> int:
    val = _prop(root(), "_NET_ACTIVE_WINDOW")
    return int(val[0]) if val is not None and len(val) else 0


def _ask_wm(h: int, name: str, data: list[int]) -> None:
    ev = protocol.event.ClientMessage(window=win(h), client_type=dpy().intern_atom(name),
                                      data=(32, (data + [0] * 5)[:5]))
    root().send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
    dpy().sync()


def activate(h: int) -> None:
    _ask_wm(h, "_NET_ACTIVE_WINDOW", [2, X.CurrentTime, 0])


def raise_only(h: int) -> None:
    """To the front without the keyboard focus."""
    _ask_wm(h, "_NET_RESTACK_WINDOW", [2, 0, X.Above])


def unminimize(h: int) -> None:
    win(h).map()
    dpy().sync()


def place(h: int, x: int, y: int, w: int, ht: int) -> None:
    d = dpy()
    _ask_wm(h, "_NET_WM_STATE", [0, d.intern_atom("_NET_WM_STATE_MAXIMIZED_VERT"),
                                 d.intern_atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2])
    _ask_wm(h, "_NET_MOVERESIZE_WINDOW", [1 | 0xF << 8 | 2 << 12, x, y, w, ht])


def idle_seconds() -> float:
    return root().screensaver_query_info().idle / 1000.0


def image(h: int):
    """The window's own pixels, also when other windows cover it. None if the X server cannot give them."""
    from PIL import Image
    d, top = dpy(), win(h)
    try:
        while True:                                  # the window manager's frame is what has a picture
            up = top.query_tree().parent
            if not up or up == root():
                break
            top = up
        d.composite_query_version()
        top.composite_redirect_window(composite.RedirectAutomatic)
        d.sync()
        time.sleep(0.05)
        pix = top.composite_name_window_pixmap()
        g = pix.get_geometry()
        if g.width < 20 or g.height < 20:
            return None
        raw = pix.get_image(0, 0, g.width, g.height, X.ZPixmap, 0xFFFFFFFF)
        pix.free()
        return Image.frombytes("RGB", (g.width, g.height), raw.data, "raw", "BGRX")
    except (error.XError, ValueError, AttributeError):  # window gone, or no Composite extension
        return None


# ---------------------------------------------------------------- keyboard and mouse (XTEST)

KEYS = {"ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "win": "Super_L", "enter": "Return", "esc": "Escape",
        "escape": "Escape", "tab": "Tab", "space": "space", "backspace": "BackSpace", "delete": "Delete",
        "insert": "Insert", "home": "Home", "end": "End", "pageup": "Prior", "pgup": "Prior", "pagedown": "Next",
        "pgdn": "Next", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "apps": "Menu", "menu": "Menu",
        **{f"f{i}": f"F{i}" for i in range(1, 13)}}


def _code(key: str) -> tuple[int, bool]:
    """(keycode, needs Shift) of a key name or a single character."""
    sym = XK.string_to_keysym(KEYS.get(key, key)) or (XK.string_to_keysym(f"U{ord(key):04X}") if len(key) == 1 else 0)
    if not sym and len(key) == 1:
        sym = ord(key)
    for code, index in dpy().keysym_to_keycodes(sym) if sym else []:
        if index in (0, 1):
            return code, index == 1 and key not in KEYS
    raise ValueError(f"unknown key {key!r}")


def combo(keys: list[str]) -> None:
    codes: list[int] = []
    for k in keys:
        code, shift = _code(k)
        if shift and "shift" not in keys:
            codes.append(_code("shift")[0])
        codes.append(code)
    d = dpy()
    try:
        for c in codes:
            d.xtest_fake_input(X.KeyPress, c)
            d.sync()
            time.sleep(0.02)
    finally:
        for c in reversed(codes):
            d.xtest_fake_input(X.KeyRelease, c)
            d.sync()
            time.sleep(0.02)


def write(text: str, interval: float = 0.005) -> None:
    """Type any characters, also ones the keyboard layout lacks. Through stdin: arguments show in the process list."""
    delay = str(max(2, int(interval * 1000)))
    subprocess.run(["xdotool", "type", "--clearmodifiers", "--delay", delay, "--file", "-"],  # noqa: S603,S607
                   input=text, text=True, check=True, timeout=30 + len(text) * (interval + 0.03))


def _clip(args: list[str], text: str | None = None) -> str | None:
    try:
        r = subprocess.run(["xclip", "-selection", "clipboard", *args], input=text, text=True, timeout=5,  # noqa: S603,S607
                           stdout=subprocess.PIPE if text is None else subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)
    except subprocess.TimeoutExpired:
        return None
    return r.stdout if r.returncode == 0 else None


def paste(text: str) -> None:
    """Type by pasting. The user's clipboard text is put back."""
    old = _clip(["-o", "-t", "UTF8_STRING"])
    _clip(["-i"], text)
    try:
        combo(["ctrl", "v"])
        time.sleep(0.4)          # let the target read the clipboard before it is restored
    finally:
        _clip(["-i"], old or "")


class FailSafe(RuntimeError):
    """The mouse is in a screen corner: the user's sign to stop."""


class Pointer:
    """The few PyAutoGUI calls the server uses."""
    FAILSAFE = True

    def _event(self, kind: int, button: int = 0) -> None:
        dpy().xtest_fake_input(kind, button)
        dpy().sync()
        time.sleep(0.02)

    def moveTo(self, x: int, y: int, duration: float = 0.0) -> None:  # noqa: N802  PyAutoGUI's name
        p, g = root().query_pointer(), root().get_geometry()
        if self.FAILSAFE and p.root_x in (0, g.width - 1) and p.root_y in (0, g.height - 1):
            raise FailSafe("the mouse is in a screen corner, so nothing was done")
        steps = max(1, int(duration / 0.01))
        for i in range(1, steps + 1):
            dpy().xtest_fake_input(X.MotionNotify, x=int(p.root_x + (x - p.root_x) * i / steps),
                                   y=int(p.root_y + (y - p.root_y) * i / steps))
            dpy().sync()
            time.sleep(0.01)

    def mouseDown(self, button: int = 1) -> None:  # noqa: N802
        self._event(X.ButtonPress, button)

    def mouseUp(self, button: int = 1) -> None:  # noqa: N802
        self._event(X.ButtonRelease, button)

    def click(self, x: int, y: int) -> None:
        self.moveTo(x, y)
        time.sleep(0.05)
        self.mouseDown()
        self.mouseUp()

    def doubleClick(self, x: int, y: int) -> None:  # noqa: N802
        self.click(x, y)
        time.sleep(0.05)
        self.mouseDown()
        self.mouseUp()


def warp(x: int, y: int) -> None:
    root().warp_pointer(x, y)
    dpy().sync()


def wheel(dy: int) -> None:
    for _ in range(min(abs(dy), 60)):
        dpy().xtest_fake_input(X.ButtonPress, 4 if dy > 0 else 5)
        dpy().xtest_fake_input(X.ButtonRelease, 4 if dy > 0 else 5)
        dpy().sync()
        time.sleep(0.01)
