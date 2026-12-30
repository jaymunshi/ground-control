"""Side-by-side mode on Linux (X11): the agent works on ITS OWN window on the work screen. See desk.py (Windows)
for the ideas; this file has the same names. Direct actions go through AT-SPI, real input through XTEST."""
from __future__ import annotations

import os
import time
from contextlib import contextmanager

import atspi_tree
import gcconfig
import guard
import x11
from atspi_tree import El, R, S, ask

IDLE_S = float(gcconfig.get("idle_s"))
REAL_WAIT_S = 120
STATE = {"hwnd": None}
# Password prompts are the user's: never the agent's window, never listed
SECRET_WINDOWS = ("polkit", "gcr-prompter", "pinentry", "ssh-askpass", "gksu", "kdesu", "seahorse", "lightdm",
                  "keepass", "bitwarden", "1password")
BLOCKING: set = set()      # (program, control) pairs that open a dialog a direct press would freeze on
PRESS = ("click", "press", "activate", "toggle", "jump", "open", "check", "select")


class Busy(RuntimeError):
    """The user kept using the PC; real input was not sent."""


class NotFocused(Busy):
    """The agent window could not be brought to the front; no real input was sent."""


# ---------------------------------------------------------------- agent window

def own_window(h: int) -> bool:
    return x11.pid(h) == os.getpid()


def secret(h: int) -> bool:
    who = f"{x11.exe(h)} {x11.wm_class(h)}"
    return any(s in who for s in SECRET_WINDOWS)


def usable(h: int | None) -> bool:
    try:
        return bool(h) and x11.exists(h) and bool(x11.title(h)) and x11.normal(h) and not own_window(h) and not secret(h)
    except Exception:  # window vanished while asking
        return False


def on_work(h: int, m: dict) -> bool:
    try:
        left, top, right, bottom = x11.rect(h)
    except Exception:  # window gone
        return False
    return guard.inside(m, (left + right) // 2, (top + bottom) // 2)


def _dialogs_of(h: int) -> list[int]:
    return [w for w in x11.stack() if w != h and usable(w) and x11.owner(w) == h]


def _modal_dialog(h: int) -> int | None:
    """The modal dialog h is waiting on, 3 deep."""
    found = None
    for _ in range(3):
        modal = [w for w in _dialogs_of(h) if "_NET_WM_STATE_MODAL" in x11.states(w)]
        if not modal:
            break
        found = h = modal[0]
    return found


def agent_hwnd() -> int | None:
    m = guard.work_monitor()
    h = STATE["hwnd"]
    if not usable(h) and usable(STATE.get("owner")):
        h = STATE["hwnd"] = STATE.pop("owner")
    if usable(h) and on_work(h, m):
        dlg = _modal_dialog(h)
        if dlg:
            STATE["owner"] = STATE.get("owner") or h
            STATE["hwnd"] = dlg
            return dlg
        return h
    fg = x11.active()
    order = [fg] if usable(fg) and on_work(fg, m) else \
        [w for w in x11.stack() if usable(w) and not x11.minimized(w) and on_work(w, m)]
    STATE["hwnd"] = order[0] if order else None
    return STATE["hwnd"]


def adopt(h: int) -> None:
    STATE["hwnd"] = h
    STATE.pop("owner", None)


def owned_windows(h: int | None) -> set:
    return set(_dialogs_of(h)) if h else set()


def adopt_dialog(dlg: int, owner: int) -> None:
    STATE["owner"] = STATE.get("owner") or owner
    STATE["hwnd"] = dlg


def agent_root() -> El | None:
    h = agent_hwnd()
    if not h:
        return None
    for _ in range(10):                       # a new window reaches AT-SPI a moment after X11
        el = atspi_tree.of_window(h)
        if el is not None:
            return el
        time.sleep(0.2)
    raise atspi_tree.Gone("this program does not report its controls (AT-SPI)")


def is_foreground(h: int | None) -> bool:
    return bool(h) and x11.active() == h


# ---------------------------------------------------------------- what kind of program

def is_web() -> bool:
    import webguard
    h = agent_hwnd()
    return bool(h) and webguard.is_browser(x11.exe(h), x11.wm_class(h))


def is_libreoffice() -> bool:
    h = agent_hwnd()
    return bool(h) and (x11.exe(h).startswith("soffice") or "libreoffice" in x11.wm_class(h))


def set_value_unreliable() -> bool:
    """Web pages and LibreOffice may take a direct set without acting on it: use the keyboard there."""
    return is_web() or is_libreoffice()


def label_only() -> bool:
    return False


def focus_is_opaque() -> bool:
    return False


def win32_focus_is_edit(h: int) -> bool:  # noqa: ARG001  a Windows question; the Linux answer is always no
    return False


def pick_only(el: El) -> bool:
    """A drop-down list one cannot type in."""
    if el.control_type != "ComboBox":
        return False
    return not any(c.control_type == "Edit" and c.has(S.EDITABLE) for c in el.children())


# ---------------------------------------------------------------- direct actions (no pointer, no focus)

def _who(el: El) -> tuple[str, str]:
    h = agent_hwnd()
    return (x11.exe(h) if h else "", el.name)


def _unfreeze(el: El, h: int, before: set) -> str | None:
    """A GTK 3 program that opens a modal dialog from a direct press cannot answer until that dialog closes, so
    nothing in it can be read (2026-12-30). Close the dialog just opened with Esc; the caller then uses the real mouse,
    which has no such problem. If no dialog appeared, the program is only slow, and the press counts as done."""
    new = [w for w in x11.stack() if w not in before and x11.pid(w) == x11.pid(h)]
    if not new:
        return "still busy"
    BLOCKING.add((x11.exe(h), el.name))
    with real_input(new[0]):
        x11.combo(["esc"])
    for _ in range(20):
        if not x11.exists(new[0]) or new[0] not in x11.stack():
            break
        time.sleep(0.1)
    else:
        return "still busy: it opened a dialog that cannot be read; ask the user to close it"
    if el.control_type == "MenuItem":
        raise NotFocused("NOT DONE: the menu closed. Open it and click this item again: the real mouse is used then")
    return None


def _press(el: El) -> str | None:
    """Do the control's own action."""
    act, h = ask(el.acc.get_action_iface), agent_hwnd()
    if act is None or _who(el) in BLOCKING or el.name.endswith(("...", "\u2026")):   # "Save As..." opens a dialog
        return None
    before = set(x11.stack())
    for i in range(min(ask(act.get_n_actions, 0), 8)):
        name = (ask(lambda i=i: act.get_action_name(i)) or "").lower()
        if any(name.startswith(p) for p in PRESS):
            atspi_tree.Atspi.set_timeout(1500, 6000)
            try:
                return name if act.do_action(i) else None
            except atspi_tree.GLib.Error as exc:
                late = any(w in str(exc).lower() for w in ("timeout", "timed out", "reply"))
                return _unfreeze(el, h, before) if late else None
            finally:
                atspi_tree.Atspi.set_timeout(3000, 6000)
    return None


def _select(el: El) -> bool:
    up = ask(el.acc.get_parent)
    sel = ask(up.get_selection_iface) if up is not None else None
    if sel is None:
        return False
    ask(lambda: sel.select_child(el.acc.get_index_in_parent()))
    for _ in range(4):
        if el.has(S.SELECTED):
            return True
        time.sleep(0.1)
    return False


def direct_click(el: El, double: bool = False) -> str | None:
    """Press a control through AT-SPI. Returns how, or None: then the real mouse does it."""
    kind = el.control_type
    if double:
        return None
    if kind in ("ListItem", "TabItem", "DataItem", "TreeItem"):
        in_menu = any(ask(p.get_role) in (R.COMBO_BOX, R.MENU) for p in [ask(el.acc.get_parent)] if p is not None)
        return "Select" if not in_menu and _select(el) else None
    if kind in ("CheckBox", "RadioButton"):
        before = el.has(S.CHECKED)
        if kind == "RadioButton" and before:
            return "already chosen"
        if not _press(el):
            return None
        for _ in range(5):
            if el.has(S.CHECKED) != before:
                return "Toggle"
            time.sleep(0.1)
        return None
    if kind in ("Button", "MenuItem", "Hyperlink", "ComboBox"):
        if not el.has(S.SENSITIVE):
            return None
        how = _press(el)
        return f"Action {how}" if how else None
    return None


def direct_type(el: El, text: str) -> bool:
    """Set a field's text. Replaces what was in it; read back, because some programs keep their own text."""
    if not el.has(S.EDITABLE):
        return False
    edit = ask(el.acc.get_editable_text_iface)
    if edit is None or not ask(lambda: edit.set_text_contents(text), False):
        return False
    time.sleep(0.1)
    return el.text() == text


def direct_scroll(root: El, dy: int) -> bool:
    """Move the main vertical scroll bar. dy < 0 = down."""
    for el in root.walk():
        if el.role != R.SCROLL_BAR or not el.has(S.VERTICAL):
            continue
        val = ask(el.acc.get_value_iface)
        if val is None:
            continue
        low, high, now = (ask(f, 0.0) for f in (val.get_minimum_value, val.get_maximum_value, val.get_current_value))
        if high <= low:
            continue
        step = max(ask(val.get_minimum_increment, 0.0) * 3, (high - low) / 40)
        want = min(max(now - dy * step, low), high)
        if want == now:
            return False              # at an end, or nothing to move here: let the wheel try
        ask(lambda val=val, want=want: val.set_current_value(want))
        time.sleep(0.1)
        if ask(val.get_current_value, now) != now:
            return True
    return False


# ---------------------------------------------------------------- real input, borrowed politely

def idle_seconds() -> float:
    return x11.idle_seconds()


def send_combo(keys: list[str]) -> None:
    x11.combo(keys)


def _bring_to_front(h: int) -> None:
    if x11.minimized(h):
        x11.unminimize(h)
    x11.activate(h)


def _focus(h: int) -> bool:
    for _ in range(4):
        _bring_to_front(h)
        for _ in range(8):
            time.sleep(0.05)
            if x11.active() == h:
                return True
    return False


def _family(h: int) -> int:
    for _ in range(5):
        up = x11.owner(h)
        if not up or up == x11.root().id:
            break
        h = up
    return h


def _in_the_way(h: int, x: int, y: int) -> str | None:
    """Title of another program's window at (x, y), where a click for h would land."""
    for w in x11.stack():
        if own_window(w) or x11.minimized(w):
            continue
        left, top, right, bottom = x11.frame(w)
        if left <= x < right and top <= y < bottom:
            return None if w == h or _family(w) == _family(h) else (x11.title(w) or "(no title)")
    return None


def clear_path(h: int, x: int, y: int) -> None:
    for _ in range(3):
        if not _in_the_way(h, x, y):
            return
        x11.raise_only(h)
        time.sleep(0.15)
    other = _in_the_way(h, x, y)
    if other:
        raise NotFocused(f"NOT DONE: the window '{other[:60]}' covers that spot, so nothing was clicked. Switch to "
                         "it and minimize it, or switch to the window you want.")


@contextmanager
def real_input(h: int):
    """Borrow the real mouse and keyboard for one action on window h, then hand them back."""
    t0 = time.time()
    while idle_seconds() < IDLE_S:
        if time.time() - t0 > REAL_WAIT_S:
            raise Busy(f"WAITING: this step needs the real mouse or keyboard, and the user had no "
                       f"{IDLE_S} s pause in {REAL_WAIT_S} s. Nothing was done; try again shortly.")
        time.sleep(0.1)
    prev, prev_xy = x11.active(), guard.cursor()
    if not h:
        raise NotFocused("NOT DONE: no agent window on the work screen; open_app or switch first")
    if prev != h and not _focus(h):
        raise NotFocused(f"NOT DONE: '{x11.title(h)[:60]}' did not come to the front, so no keys or clicks were sent "
                         "(they would have gone to another window). Try switch to it again.")
    try:
        yield
    finally:
        if prev and prev != h and x11.exists(prev):
            _focus(prev)
        x11.warp(*prev_xy)


