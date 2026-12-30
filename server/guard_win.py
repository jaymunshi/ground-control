"""Windows side of guard.py: cursor, stop keys, overlay windows and the proof that a click is physical.

guard_x11.py is the same set of names for Linux. Moved out of guard.py unchanged where possible.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
VK_CONTROL, VK_MENU, VK_Q = 0x11, 0x12, 0x51   # Ctrl+Alt+Q = stop
WDA_EXCLUDEFROMCAPTURE = 0x11
HIDDEN_FROM_CAPTURE = True                     # the HUD never shows in a screenshot


def problem() -> str | None:
    """Why the safety layer cannot work on this desktop. Windows always has what it needs."""
    return None


def cursor() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _key(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def stop_keys_down() -> bool:
    return _key(VK_CONTROL) and _key(VK_MENU) and _key(VK_Q)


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
blocked = {"mouse": 0, "keys": 0}


@HOOKPROC
def _mouse_hook(code, wparam, lparam):
    if code == 0 and wparam in BUTTON_MSGS:
        info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        if info.flags & LLMHF_INJECTED:
            blocked["mouse"] += 1
            return 1                                 # drop synthetic clicks while a confirm is open
    return user32.CallNextHookEx(None, code, wparam, lparam)


@HOOKPROC
def _key_hook(code, wparam, lparam):
    if code == 0:
        info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if info.flags & LLKHF_INJECTED:
            blocked["keys"] += 1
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


def style_overlay(widget, hide: bool) -> None:
    """The HUD: clicks pass through it and screen capture does not see it."""
    _hide_from_capture(widget, click_through=hide)


def style_ghost(widget, key_colour: str, size: int) -> None:  # noqa: ARG001  size: used on Linux
    widget.attributes("-transparentcolor", key_colour)
    hwnd = _root_hwnd(widget)
    ex = user32.GetWindowLongPtrW(hwnd, -20)
    user32.SetWindowLongPtrW(hwnd, -20, ex | 0x80000 | 0x20 | 0x80 | 0x8000000)


def style_dialog(widget) -> None:
    _hide_from_capture(widget, click_through=False)


def show(widget, visible: bool) -> None:
    widget.attributes("-alpha", 1.0 if visible else 0.0)
    widget.update_idletasks()


class PhysicalGate:
    """While it is open, synthetic clicks and keys are dropped before any window sees them."""

    def __init__(self) -> None:
        self.hooks: list = []

    def start(self) -> bool:
        hmod = kernel32.GetModuleHandleW(None)
        self.hooks = [h for h in (user32.SetWindowsHookExW(14, _mouse_hook, hmod, 0),
                                  user32.SetWindowsHookExW(13, _key_hook, hmod, 0)) if h]
        return len(self.hooks) == 2

    def accept(self) -> bool:
        return True                 # a synthetic click never reached the button

    def stop(self) -> None:
        for h in self.hooks:
            user32.UnhookWindowsHookEx(h)
        self.hooks = []
