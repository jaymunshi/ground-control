"""Linux (X11) side of guard.py: cursor, stop keys, overlay windows and the proof that a click is physical.

guard_win.py is the same set of names for Windows. X11 cannot drop synthetic input, so PhysicalGate asks the
X server which device each click came from: xdotool, PyAutoGUI and this server all send through the XTEST
device, and a click from there never counts as Allow. Wayland hides other windows from programs, so there
every tool refuses (problem()).
"""
from __future__ import annotations

import os
import struct
import threading
import time
from collections import deque

from Xlib import XK, display
from Xlib.ext import shape, xinput

HIDDEN_FROM_CAPTURE = False      # X11 cannot hide a window from capture: guard hides the HUD for that moment
blocked = {"mouse": 0, "keys": 0}
PROOF_S = 1.5                    # a click on Allow must match a physical press this recent
_local = threading.local()
_checked: dict = {}


def _display():
    """One X connection per thread."""
    if getattr(_local, "d", None) is None:
        _local.d = display.Display()
    return _local.d


def _xi(d) -> None:
    """Announce XInput 2.2: from that version on, raw events name the device they came from."""
    v = xinput.XIQueryVersion(display=d.display, opcode=d.display.get_extension_major(xinput.extname),
                              major_version=2, minor_version=2)
    if (v.major_version, v.minor_version) < (2, 2):
        raise RuntimeError(f"XInput {v.major_version}.{v.minor_version}")


def _find_problem() -> str | None:
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return ("this is a Wayland session. Ground Control on Linux needs an X11 (Xorg) session: log out and choose "
                "one on the login screen, for example 'Xfce' or 'Cinnamon'")
    if not os.environ.get("DISPLAY"):
        return "no X11 display was found (DISPLAY is not set)"
    try:
        d = _display()
        _xi(d)
        for ext in ("XTEST", "SHAPE", "MIT-SCREEN-SAVER"):
            if not d.has_extension(ext):
                return f"this X server has no {ext} extension, which the safety checks need"
        if not _xtest_devices(d):
            return "this X server does not say which clicks are synthetic, so Allow could not be proven"
    except Exception as exc:  # no connection, no XInput 2.2
        return f"the X11 display does not support the safety checks ({type(exc).__name__}: {exc})"
    return None


def problem() -> str | None:
    """Why the safety layer cannot work on this desktop, or None. Checked once."""
    if "answer" not in _checked:
        _checked["answer"] = _find_problem()
    return _checked["answer"]


def cursor() -> tuple[int, int]:
    p = _display().screen().root.query_pointer()
    return p.root_x, p.root_y


def stop_keys_down() -> bool:
    d = _display()
    down = d.query_keymap()

    def held(*names: str) -> bool:
        for name in names:
            code = d.keysym_to_keycode(XK.string_to_keysym(name))
            if code and down[code // 8] & (1 << (code % 8)):
                return True
        return False
    return held("Control_L", "Control_R") and held("Alt_L", "Alt_R") and held("q")


# ---------------------------------------------------------------- overlay windows

def _windows_of(widget) -> list:
    """The Tk window and the wrapper window Tk puts around it."""
    widget.update()
    d = _display()
    w = d.create_resource_object("window", widget.winfo_id())
    parent, root = w.query_tree().parent, d.screen().root
    return [w] if parent == root or not parent else [w, parent]


def _click_through(widget) -> None:
    for w in _windows_of(widget):
        w.shape_rectangles(shape.SO.Set, shape.SK.Input, 0, 0, 0, [])
    _display().sync()


def style_overlay(widget, hide: bool) -> None:  # noqa: ARG001  hide: Windows only
    _click_through(widget)


def _ghost_mask(size: int) -> list[tuple[int, int, int, int]]:
    """The ring and the arrow as one-pixel-high strips: X11 has no 'transparent colour'."""
    from PIL import Image, ImageDraw
    img = Image.new("1", (size, size), 0)
    d, c = ImageDraw.Draw(img), size // 2
    d.ellipse((1, 1, size - 2, size - 2), fill=1)
    d.ellipse((7, 7, size - 8, size - 8), fill=0)
    d.polygon([(c, c), (c, c + 20), (c + 6, c + 15), (c + 14, c + 15)], fill=1)
    out = []
    for y in range(size):
        x = 0
        while x < size:
            start = x
            while x < size and img.getpixel((x, y)):
                x += 1
            if x > start:
                out.append((start, y, x - start, 1))
            x += 1
    return out


def style_ghost(widget, key_colour: str, size: int) -> None:  # noqa: ARG001  key_colour: Windows only
    rects = _ghost_mask(size)
    for w in _windows_of(widget):
        w.shape_rectangles(shape.SO.Set, shape.SK.Bounding, 0, 0, 0, rects)
    _click_through(widget)


def style_dialog(widget) -> None:
    widget.lift()


def show(widget, visible: bool) -> None:
    if visible:
        widget.deiconify()
        widget.lift()
    else:
        widget.withdraw()
    widget.update()


# ---------------------------------------------------------------- a physical click, proven

def _xtest_devices(d) -> set[int]:
    return {i.deviceid for i in d.xinput_query_device(xinput.AllDevices).devices if "xtest" in str(i.name).lower()}


class PhysicalGate:
    """While it is open, notes for every mouse button event whether a real device sent it."""

    def __init__(self) -> None:
        self.seen: deque = deque(maxlen=64)      # (time, event type, physical)
        self.done = threading.Event()
        self.ready = threading.Event()
        self.ok = False

    def start(self) -> bool:
        threading.Thread(target=self._listen, name="gc-gate", daemon=True).start()
        self.ready.wait(3)
        return self.ok

    def _listen(self) -> None:
        d = None
        try:
            d = display.Display()
            _xi(d)
            fake = _xtest_devices(d)
            d.screen().root.xinput_select_events(
                [(xinput.AllMasterDevices, xinput.RawButtonPressMask | xinput.RawButtonReleaseMask)])
            d.sync()
            self.ok = bool(fake)
            self.ready.set()
            while not self.done.is_set():
                while d.pending_events():
                    self._note(d.next_event(), fake)
                time.sleep(0.01)
        except Exception:  # connection lost: accept() then finds no proof
            self.ok = False
            self.ready.set()
        finally:
            if d is not None:
                d.close()

    def _note(self, event, fake: set[int]) -> None:
        kind = getattr(event, "evtype", None)
        if kind not in (xinput.RawButtonPress, xinput.RawButtonRelease) or not isinstance(event.data, bytes):
            return
        _device, _time, button, source, _n = struct.unpack("<HIIHH", event.data[:14])
        physical = source != 0 and source not in fake
        if button <= 3:
            self.seen.append((time.time(), kind, physical))

    def accept(self) -> bool:
        """The button was pressed: by a hand? Needs a physical press and release, and no synthetic one near it."""
        end = time.time() + 0.3
        while True:
            recent = [(kind, physical) for t, kind, physical in list(self.seen) if time.time() - t < PROOF_S]
            kinds = {kind for kind, physical in recent if physical}
            if self.ok and all(p for _, p in recent) and {xinput.RawButtonPress, xinput.RawButtonRelease} <= kinds:
                return True
            if time.time() > end:
                blocked["mouse"] += 1
                return False
            time.sleep(0.02)

    def stop(self) -> None:
        self.done.set()
