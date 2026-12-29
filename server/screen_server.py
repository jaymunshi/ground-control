"""Ground Control: MCP server that gives Claude eyes and hands on this Windows PC, with a LOCAL vision model.

Claude plans; this server reads the screen and acts. Screenshots never leave the machine: they go only to a
local llama-server (Muse Glimmer 1.5 or any OpenAI-compatible vision model). Claude receives text.

Tools
  screen_look  - foreground window title + numbered UI Automation elements (no model call, ~0.2 s);
                 describe=true adds a short local-model description of the screenshot.
  screen_find  - "which element is <what>?" answered by the local model from the marked screenshot.
  screen_act   - click / double_click an element (checked against its expected name first), click_xy, type,
                 key, scroll, open_app, wait. Returns the new element list. Risky keys are refused.

Safety outside the model lives in guard.py: work-screen pin, side-by-side agent window (desk.py), Ctrl+Alt+Q stop, physical confirm, HUD, ghost cursor.
Bounded: HTTP timeout, element cap, text cap, wait cap. Configuration: docs/configuration.md.
"""
from __future__ import annotations

import base64
import ctypes
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time

import mss
import pyautogui
import requests
from mcp.server.mcpserver import MCPServer
from mcp.types import ImageContent, TextContent, ToolAnnotations
from PIL import Image, ImageDraw
from pywinauto import Desktop

import desk
import gcconfig
import guard
import jobs
import rules
import webguard

def _vision_url() -> str:
    return gcconfig.get("url").rstrip("/") + "/v1/chat/completions"
HTTP_TIMEOUT = 180
MAX_ELEMENTS = 120
MAX_FILTERED = 300
SHOT_WIDTH = 1024
MAX_TYPE_CHARS = 4000  # one paste can fill a whole small sheet (TSV)
MAX_WAIT_S = 10
REFUSED_KEYS = {"alt+f4", "ctrl+w", "ctrl+q", "win+l", "win+r", "delete", "shift+delete", "ctrl+shift+delete",
                "ctrl+alt+delete", "win+x",
                "ctrl+enter", "alt+s"}  # send in Outlook/Mail: sending is the user's call
MAX_DRAG_POINTS = 50
CLICKABLE = {"Button", "MenuItem", "ListItem", "TabItem", "Hyperlink", "CheckBox", "RadioButton",
             "ComboBox", "Edit", "TreeItem", "SplitButton", "Document", "DataItem", "Text", "Image"}

pyautogui.FAILSAFE = True  # mouse into a screen corner aborts an action

mcp = MCPServer(
    name="ground-control",
    instructions=(
        "Eyes and hands on the user's Windows desktop. Screenshots stay on this PC and are read by a local "
        "vision model; you get text. Start with screen_look. Act on elements by number with screen_act, passing "
        "expect_name from the latest list. One action per call; read the returned list before the next. "
        "Never close, delete, send, buy or submit anything the user did not ask for. Closing windows and "
        "lock/run keys are refused: ask the user to do those. The agent works on ONE pinned screen "
        "(LOCAL_SCREEN_MONITOR): screenshots, elements and click_xy/drag fractions refer to it, and nothing on "
        "another screen is read or touched. Side-by-side: you work on your own window there (the one you opened "
        "or switched to) while the user keeps using the PC; prefer element clicks and type-with-n, which act "
        "directly without the user's mouse. WAITING means the user is busy and real input was not sent: wait "
        "and retry later. If a reply starts with PAUSED or STOPPED, the user took over: stop "
        "and tell them; call screen_act(action='resume') only when they ask you to continue (they confirm with a "
        "real click)."),
)


# Settings are read live from gcconfig (control panel file; a LOCAL_SCREEN_* env var wins): cooldown (seconds
# of idle before each screen_act), url_type_s (per-character delay for typed URLs), confirm (off | all), dry_run.


def _setting_float(name: str) -> float:
    try:
        return float(gcconfig.get(name))
    except ValueError:
        return 0.0
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
EDGE_A11Y = "--force-renderer-accessibility"   # else the first page after a cold start lists no page controls (12-27)


def _work_monitor() -> dict:
    """The pinned work screen. Raises guard.PinError if it is not set (with 2+ monitors) or not found."""
    return guard.work_monitor()


def _on_work_monitor() -> bool:
    """True when the agent has a window on the work screen (it need not be in focus: side-by-side mode)."""
    return desk.agent_hwnd() is not None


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


def _switch(title: str) -> str:
    """Bring one window on the work screen to the front by part of its title; restores it if minimized."""
    wins = _work_windows()   # front to back (z-order)
    pick = 0
    m = re.fullmatch(r"(.*\S)\s+#(\d{1,2})", title.strip())
    if m:
        title, pick = m.group(1), int(m.group(2))
    hits = [w for w in wins if title.lower() in w.window_text().lower()]
    names = "; ".join(sorted({w.window_text()[:60] for w in wins})) or "(none)"
    if not hits:
        return f"NOT DONE: no window on the work screen matches {title!r}. Windows there: {names}"
    if len(hits) > 1 and not 1 <= pick <= len(hits):
        same = "; ".join(f"{w.window_text()[:60]} #{i}" for i, w in enumerate(hits, 1))
        return (f"NOT DONE: {len(hits)} windows match {title!r}, front to back: {same}. "
                f"Pass the one you mean with its number, for example '{title} #2'.")
    w = hits[pick - 1 if pick else 0]
    import win32con
    import win32gui
    if w.is_minimized():
        win32gui.ShowWindow(w.handle, win32con.SW_SHOWNOACTIVATE)  # restore without taking the user's focus
        time.sleep(0.4)
    desk.adopt(w.handle)
    if os.environ.get("LOCAL_SCREEN_WORKBENCH") == "1":   # the agent's own PC: no user focus to protect, so show it
        if not desk._focus(w.handle):
            return (f"NOT DONE: Windows kept another window in front of '{w.window_text()[:60]}'. "
                    "Minimize that one, then switch again")
        return f"switched to '{w.window_text()[:60]}' (in front)"
    if not desk.is_foreground(w.handle):
        return (f"switched to '{w.window_text()[:60]}': the next steps act on it. It may still be behind another "
                "window; it does not need focus")
    return f"switched to '{w.window_text()[:60]}' (it does not need focus)"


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


EXPECT: dict = {}   # in a replay: the recorded window an open step ended on, so the splash wait can end early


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


def _monitor() -> dict:
    """The screen every screenshot and fraction refers to: always the pinned work screen."""
    return _work_monitor()


def _elements(contains: str | None = None, cap: int = MAX_ELEMENTS) -> tuple[list[dict], str]:
    try:
        root = desk.agent_root()
    except Exception as exc:  # window closed while reading
        return [], f"(agent window not readable: {type(exc).__name__})"
    if root is None:
        return [], "(no window on the work screen: use open_app or browse, or move a window there)"
    mon = _work_monitor()
    out = []
    for el in root.descendants():
        if len(out) >= cap:
            break
        info = el.element_info
        ctype = info.control_type or ""
        name = (info.name or "").strip()
        if ctype not in CLICKABLE or not (name or ctype == "Edit"):
            continue
        if contains and contains.lower() not in name.lower():
            continue
        r = info.rectangle
        if r.width() <= 2 or r.height() <= 2 or not info.visible:
            continue
        if not guard.inside(mon, (r.left + r.right) // 2, (r.top + r.bottom) // 2):
            continue  # part of a window that hangs over onto another screen: never listed, never clicked
        out.append({"type": ctype, "name": name[:60], "rect": (r.left, r.top, r.right, r.bottom), "ref": el,
                    "state": _tick(el, ctype)})
    return out, root.window_text()


SEEN = {"title": None, "rows": None}  # the last list the caller saw, so screen_act can report only changes
DELTA_ROWS = 40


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


def _row(e: dict) -> str:
    return f"{e['type']}: {e['name']}{e.get('state', '')}"


def _listing(elements: list[dict], title: str, keep: list[int] | None = None) -> str:
    """Numbered rows. keep = indices to show (numbers stay those of the full list)."""
    idx = range(len(elements)) if keep is None else keep
    rows = "\n".join(f"[{i}] {_row(elements[i])}" for i in idx) or "(no elements)"
    SEEN.update(title=title, rows=[_row(e) for e in elements])
    return f"Window: {title}\nElements ({len(idx)} of {len(elements)}):\n{rows}"


def _delta(elements: list[dict], title: str) -> str:
    """What changed since the caller's last list; the full list only on a new window or page."""
    rows = [_row(e) for e in elements]
    old = SEEN["rows"]
    if old is None or SEEN["title"] != title:
        if len(elements) <= DELTA_ROWS:
            return _listing(elements, title)
        head = _listing(elements, title, list(range(DELTA_ROWS)))
        return (head + f"\n... {len(elements) - DELTA_ROWS} more: use screen_look(contains=...) or "
                "screen_text to find what you need")
    if rows == old:
        return f"Window: {title}\n(no change in the {len(rows)} elements)"
    oldset = set(old)
    new = [i for i, r in enumerate(rows) if r not in oldset]
    gone = len(oldset - set(rows))
    SEEN.update(title=title, rows=rows)
    shown = new[:DELTA_ROWS]
    lines = "\n".join(f"[{i}] {rows[i]}" for i in shown)
    more = f"\n... {len(new) - len(shown)} more new" if len(new) > len(shown) else ""
    return (f"Window: {title}\n{len(rows)} elements; {len(new)} new, {gone} gone "
            f"(numbers are full-list numbers):\n{lines or '(none new)'}{more}")


def pinned(fn):
    """Tool wrapper: a missing or wrong work-screen pin becomes a plain NOT DONE message."""
    import functools

    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except guard.PinError as exc:
            return f"NOT DONE: {exc}"
    return run


def _shot(elements: list[dict]) -> tuple[str, dict]:
    mon = _monitor()
    with guard.ghost_hidden(), mss.MSS() as sct:
        raw = sct.grab(mon)
    img = Image.frombytes("RGB", raw.size, raw.rgb)
    d = ImageDraw.Draw(img)
    for i, e in enumerate(elements):
        x0, y0, x1, y1 = (e["rect"][0] - mon["left"], e["rect"][1] - mon["top"],
                          e["rect"][2] - mon["left"], e["rect"][3] - mon["top"])
        d.rectangle((x0, y0, x1, y1), outline=(255, 0, 0), width=2)
        d.rectangle((x0, y0, x0 + 22, y0 + 14), fill=(255, 0, 0))
        d.text((x0 + 2, y0), str(i), fill=(255, 255, 255))
    img = img.resize((SHOT_WIDTH, int(img.height * SHOT_WIDTH / img.width)))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode(), mon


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


class VisionDown(RuntimeError):
    """The vision server did not answer."""


def _ask_local(question: str, elements: list[dict], title: str, max_tokens: int = 400) -> str:
    shot, _ = _shot(elements)
    body = {
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": f"{_listing(elements, title)}\n\n{question}"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{shot}"}}]}],
        "temperature": 0.2, "max_tokens": max_tokens,
        "chat_template_kwargs": {"reasoning_effort": "low"},
    }
    try:
        resp = requests.post(_vision_url(), json=body, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise VisionDown(f"the local vision model at {_vision_url()} is not answering ({type(e).__name__}); "
                         "screen_look, screen_text (ocr=true too) and screen_act still work without it") from e
    content = resp.json()["choices"][0]["message"].get("content") or ""
    return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
@pinned
def screen_look(describe: bool = False, contains: str | None = None) -> str:
    """List the foreground window's UI elements, numbered. contains="$" lists only elements whose text contains
    it (searches up to 300 elements; numbers are the full-list numbers, so they work in screen_act). describe=true also asks the local vision model for a short description of the screen
    (slower, ~10-30 s; the screenshot stays local)."""
    elements, title = _elements(None, MAX_FILTERED) if contains else _elements()
    keep = [i for i, e in enumerate(elements) if contains.lower() in e["name"].lower()] if contains else None
    text = _listing(elements, title, keep)
    if contains:
        text = text.replace("Elements (", f"Elements containing {contains!r} (", 1)
    if describe:
        try:
            text += "\n\nLocal model's view:\n" + _ask_local(
                "Describe what is on this screen in at most 3 sentences: the app, what is open, anything that needs "
                "attention (dialogs, errors).", elements, title, 300)
        except VisionDown as e:
            text += f"\n\nLocal model's view: unavailable: {e}"
    return text


MAX_TEXT_CHARS = 12000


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


def _ocr_rows(raw: str) -> list[str]:
    """ocr.ps1 lines (top, left, height, text) -> rows: lines whose tops are within half a line join, left to right."""
    items = []
    for ln in raw.splitlines():
        parts = ln.split("\t", 3)
        if len(parts) == 4 and all(p.lstrip("-").isdigit() for p in parts[:3]):
            items.append((int(parts[0]), int(parts[1]), max(int(parts[2]), 1), parts[3]))
    rows: list[list] = []
    for y, x, h, t in sorted(items):
        if rows and abs(y - rows[-1][0]) <= h * 0.6:
            rows[-1][1].append((x, t))
        else:
            rows.append([y, [(x, t)]])
    return [_ocr_digits("   ".join(t for _, t in sorted(cells))) for _, cells in rows]


def _ocr_digits(line: str) -> str:
    """Common OCR slips in numbers (12-25 receipts): '2026-12-1 1' -> '2026-12-11', '22. ee' -> '22.00',
    '4 .50' -> '4.50'. Letters become zeros only right after a decimal point."""
    line = re.sub(r"\b(\d{4}-\d{2}-\d)\s(\d)\b", r"\1\2", line)
    line = re.sub(r"(\d)\s?\.\s?([0-9oOeE]{2})\b", lambda m: m.group(1) + "." + re.sub("[oOeE]", "0", m.group(2)), line)
    return line


CAPTURE = threading.Lock()   # one window capture at a time: the server froze once as two came together (12-28, cause not proven)


def _window_image(h: int):
    with CAPTURE:
        return _capture(h)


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


def _ocr_window() -> str:
    """Windows' own OCR on the agent window (pictures, scanned PDFs, image-only apps). Local, no model.
    A second pass on a contrast-enhanced, larger copy runs when the first finds few lines with digits."""
    h = desk.agent_hwnd()
    if not h:
        return "NOT DONE: no window on the work screen"
    img = _window_image(h)
    if img is None:
        return "NOT DONE: could not capture the window"
    first = _ocr_image(img, 2)
    if first.startswith("NOT DONE") or _numeric_rows(first) >= 5:
        return first
    second = _ocr_image(_enhance(img), 3)   # 12-26: faint or small receipt photos read nothing at 2x
    if second.startswith("NOT DONE") or _numeric_rows(second) <= _numeric_rows(first):
        return first
    return second + "\n(read from a contrast-enhanced copy)"


def _numeric_rows(text: str) -> int:
    return sum(1 for ln in text.splitlines() if re.search(r"\d", ln))


def _enhance(img):
    from PIL import ImageFilter, ImageOps
    g = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=2)
    return g.filter(ImageFilter.SHARPEN).convert("RGB")


def _ocr_image(img, scale: int) -> str:
    import tempfile
    scale = max(1, min(scale, 9000 // max(img.width, img.height, 1)))   # Windows OCR: at most 10000 px a side
    if img.width < 2400 and scale > 1:   # small text reads far better upscaled
        img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(path)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", OCR_PS1, path],  # noqa: S603,S607
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    finally:
        os.remove(path)
    if r.returncode != 0:
        return f"NOT DONE: Windows OCR failed: {r.stderr.strip()[:200]}"
    return "\n".join(_ocr_rows(r.stdout)) or "(OCR found no text)"


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
@pinned
def screen_text(contains: str | None = None, max_chars: int = 6000, ocr: bool = False) -> str:
    """The focused window's readable text in one call (whole web page or document, prices kept whole, e.g.
    "$16.94"), falling back to all element names joined. contains="Duracell" returns only lines with it (plus
    the 8 lines after each: price, rating, delivery). ocr=true reads the window's PIXELS with Windows' own OCR
    instead (pictures, photos of receipts, scanned PDFs, apps with no accessible text); local, no model.
    Text only; nothing is clicked. Max 12000 chars."""
    if not _on_work_monitor():
        return "(no window on the work screen: not read)"
    text = _ocr_window() if ocr else _document_text()
    if ocr and text.startswith("NOT DONE"):
        return text
    if text is None:
        elements, _ = _elements(cap=MAX_FILTERED)
        text = "\n".join(e["name"] for e in elements)
        text += "\n(only the window's controls were readable; for text inside a picture use ocr=true)"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if contains:
        keep = set()
        for i, ln in enumerate(lines):
            if contains.lower() in ln.lower():
                keep.update(range(i, i + 9))
        lines = [lines[i] for i in sorted(keep) if i < len(lines)]
    out = "\n".join(lines)
    cap = max(500, min(int(max_chars), MAX_TEXT_CHARS))
    return out[:cap] + (f"\n... ({len(out) - cap} more chars; narrow with contains)" if len(out) > cap else "")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
@pinned
def screen_shot(max_width: int = 1400) -> list:
    """A picture of the agent's window, for things only pixels show (a drawing, a chart, tangled wires).
    OFF unless the user turned on "share screenshots" in the control panel: by default no picture leaves the PC.
    Only the agent window is captured, never the whole screen."""
    if gcconfig.get("share_screenshots") != "1" and os.environ.get("LOCAL_SCREEN_WORKBENCH") != "1":
        return [TextContent(type="text", text="NOT DONE: screenshots stay on this PC (share screenshots is off in "
                            "the control panel). Use screen_look, screen_text(ocr=true) or screen_find instead.")]
    h = desk.agent_hwnd()
    img = _window_image(h) if h and _on_work_monitor() else None
    if img is None:
        return [TextContent(type="text", text="NOT DONE: no agent window on the work screen to capture")]
    w = max(400, min(int(max_width), 2000))
    if img.width > w:
        img = img.resize((w, int(img.height * w / img.width)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    import win32gui
    return [ImageContent(type="image", data=base64.b64encode(buf.getvalue()).decode(), mimeType="image/jpeg"),
            TextContent(type="text", text=f"Window: {win32gui.GetWindowText(h)} ({img.width}x{img.height})")]


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
@pinned
def screen_find(what: str) -> str:
    """Ask the local vision model which numbered element matches `what` (e.g. "the Save button", "the search box").
    Returns JSON {"n": <number or null>, "name": ..., "why": ...}. The screenshot stays local."""
    elements, title = _elements()
    if gcconfig.get("rules") == "1":
        hit = rules.match_element(what, elements)
        if hit is not None:  # one element carries that name: no vision call needed
            e = elements[hit]
            return json.dumps({"n": hit, "name": e["name"], "type": e["type"], "why": "name match (rule, no model)"})
    try:
        reply = _ask_local(
            f'Which numbered element is: {what}? Reply with JSON only: {{"n": <number or null>, "why": "<short>"}}. '
            "Use null if none matches.", elements, title, 200)
    except VisionDown as e:
        return json.dumps({"n": None, "why": f"NOT DONE: {e}. Pick the element from screen_look by its name."})
    m = re.search(r"\{.*\}", reply, flags=re.S)
    try:
        obj = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        obj = {}
    n = obj.get("n")
    if isinstance(n, int) and 0 <= n < len(elements):
        return json.dumps({"n": n, "name": elements[n]["name"], "type": elements[n]["type"], "why": obj.get("why")})
    return json.dumps({"n": None, "why": obj.get("why") or reply[:200]})


REFUSED_CLICK_WORDS = ("checkout", "check out", "place order", "place your order", "pay now", "pay $", "buy now",
                       "submit order", "confirm order", "complete order", "complete purchase", "send", "delete",
                       "remove account", "payment method", "add card", "change address", "add tip", "tip amount")


def _refused_click(name: str) -> str | None:
    low = name.lower()
    for w in REFUSED_CLICK_WORDS:
        if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
            return f"REFUSED: '{name}' looks like ordering, paying, sending or deleting; the user does that themselves"
    return None


def _target(n: int | None, expect_name: str | None) -> tuple[dict | None, str | None]:
    """Re-read the screen and check element n still is what the caller saw, so a stale list never misclicks."""
    if n is None:
        return None, "n is required"
    elements, _ = _elements(None, MAX_FILTERED)
    want = None if expect_name is None else expect_name.strip()

    def is_it(e: dict) -> bool:  # the name alone, or the row as listed ("Document: Text editor")
        return want in (e["name"], _row(e))
    if want is not None and (not 0 <= n < len(elements) or not is_it(elements[n])):
        same = [i for i, e in enumerate(elements) if is_it(e)]
        if len(same) == 1:
            n = same[0]
    if not 0 <= n < len(elements):
        return None, f"no element [{n}] now ({len(elements)} elements); call screen_look again"
    el = elements[n]
    refused = _refused_click(el["name"])
    if refused:
        return None, refused
    if want is not None and not is_it(el):
        return None, f"element [{n}] is now '{el['name']}', not '{expect_name}'; call screen_look again"
    return el, None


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


TYPEABLE = {"Edit", "Document", "ComboBox"}
SHEET_APPS = ("LibreOffice Calc", "Excel")  # window title endings whose grid accepts a TSV paste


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


def _browse(url: str) -> str:
    """Navigate the agent's Edge window on the work screen (address bar, real keys), or open a new Edge window."""
    if "Edge" in _window_title():
        return _type_url(url) + " (same window)"
    if _setting_float("url_type_s"):  # demo mode: open a blank Edge window so the URL is typed where the viewer can see it
        res = _open_app("about:blank")
        return _type_url(url) + f" ({res})"
    return _open_app(url).replace("open_app", "browse", 1)


def _page_id():
    """Identity of the web page shown in the agent window: a new page, or the same one reloaded, gets a new one."""
    try:
        for el in desk.agent_root().descendants(control_type="Document"):
            return tuple(el.element_info.runtime_id)
    except Exception:  # window busy or closed
        pass
    return None


def _type_url(url: str) -> str:
    before = _page_id() if EXPECT else None
    with desk.real_input(desk.agent_hwnd()):
        res = _type_url_keys(url)
    end = time.time() + JOB_WAIT_S
    while before and time.time() < end:   # in a replay: wait for the new page, so nothing goes into the old one
        time.sleep(0.15)
        if _page_id() not in (None, before):
            time.sleep(0.3)
            return res
    if not before:
        time.sleep(3.0)  # page load, after the user's focus is back
    return res


def _type_url_keys(url: str) -> str:
    pyautogui.hotkey("ctrl", "l")
    time.sleep(0.3)
    pyautogui.write(url, interval=_setting_float("url_type_s") or 0.005)
    time.sleep(0.4 if _setting_float("url_type_s") else 0)
    pyautogui.press("enter")
    return f"browse {url}"


def _xy(mon: dict, fx: float, fy: float) -> tuple[int, int]:
    """A 0-1 fraction of the work screen as a pixel that is always inside it."""
    return (mon["left"] + min(int(fx * mon["width"]), mon["width"] - 1),
            mon["top"] + min(int(fy * mon["height"]), mon["height"] - 1))


def _off_screen(points: list[tuple[int, int]]) -> str | None:
    mon = _work_monitor()
    bad = [p for p in points if not guard.inside(mon, *p)]
    return f"NOT DONE: {bad[0]} is not on the work screen; nothing on other screens is touched" if bad else None


def _describe(action: str, n, expect_name, text, keys, x, y, app, dy, path) -> str:
    """One line for the HUD, the confirm dialog and dry-run replies."""
    detail = {"click": f"[{n}] {expect_name or ''}", "double_click": f"[{n}] {expect_name or ''}",
              "click_xy": f"{x},{y}", "type": f"{len(text or '')} chars", "key": keys or "",
              "scroll": str(dy), "open_app": app or "", "browse": text or app or "",
              "switch": text or app or "", "drag": f"{len(path or [])} points"}.get(action, "")
    return f"{action} {detail}".strip()[:120]


def _gate(action: str, summary: str, allowed: bool = False) -> str | None:
    """Checks that run before every action, outside the model. None = go ahead."""
    if action == "resume":
        return None
    blocked = guard.CONTROL.check()
    if blocked:
        return blocked
    cooldown = _setting_float("cooldown")
    if cooldown:  # GPU rest between steps: long continuous load made the Z13 hibernate itself
        time.sleep(cooldown)
    if action not in ("open_app", "browse", "wait", "switch") and not _on_work_monitor():
        return ("NOT DONE: there is no window on the work screen (LOCAL_SCREEN_MONITOR). "
                "Use open_app, browse or switch, or ask the user to move a window there.")
    if gcconfig.get("confirm").lower() == "all" and action != "wait" and not allowed:
        if not guard.confirm(f"Allow this action?\n\n{summary}"):
            return "DENIED: the user did not click Allow (or no one was there within 60 s); nothing was done"
    return None


def _resume() -> str:
    with guard.CONTROL.lock:
        state, reason = guard.CONTROL.state, guard.CONTROL.reason
    if state == "ready":
        return "DONE: already running; nothing to resume"
    note = "stopped (Ctrl+Alt+Q)" if state == "stopped" else "paused (you took the mouse)"
    if not guard.confirm(f"The agent was {note}. Let it continue?"):
        return f"NOT DONE: the user did not allow it to continue. {reason}"
    guard.CONTROL.set("ready")
    guard.CONTROL.left_at = None
    return "DONE: resumed; call screen_look before the next action"


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
@pinned
def screen_act(action: str, n: int | None = None, expect_name: str | None = None, text: str | None = None,
               keys: str | None = None, x: float | None = None, y: float | None = None, app: str | None = None,
               dy: int | None = None, seconds: float | None = None, path: list[list[float]] | None = None) -> str:
    """Do ONE action on the agent's window on the work screen, then return what changed (the full list only for
    a new page). Side-by-side: the user may be using the PC. Clicks, selections, field values and scrolling go
    through UI Automation where the control allows, without touching the user's mouse, keyboard or focus; the
    reply says "direct" or "real mouse/keyboard". Real input waits until the user is idle (reply WAITING if not).
    action: click | double_click (n + expect_name from the latest list) | click_xy (x, y as 0-1 fractions of the
    work screen) | type (text, max 4000 chars: into field n if given, else the field last clicked; a direct set
    REPLACES the field's text; in a spreadsheet grid it types from the selected cell, Tab = next cell, newline =
    next row, formulas stay formulas) | key (keys, e.g. "ctrl+l", "enter") | scroll (dy, negative = down) | open_app (app name; known apps
    launch directly; with text = a file path it opens that document in that app, e.g. app "edge" + a PDF, app
    "photos" or "paint" + a picture, app "file explorer" + a folder: use this instead of double-clicking files,
    which can raise a 'Pick an app' dialog) | browse (text = https URL; reuses the agent's Edge window on the work screen, opens one if
    needed) | switch (text = part of a window title on the work screen: makes it the agent window,
    without taking focus) | wait (seconds, max 10) | drag (path: [[x, y], ...] as 0-1 fractions, 2-50 points; holds the left
    button along it, for drawing) | resume (after PAUSED or STOPPED, only when the user asks; they confirm with a
    real click). Closing windows, delete, lock/run and send keys are refused. When the agent window opens a dialog
    that blocks it (Save As, Replace?, Text Import), the dialog becomes the agent window until it closes.
    Check boxes and radio buttons are listed with [x] or [ ]. If a step is NOT DONE, steps sent together with
    it are skipped: send one step, read the reply, then the next."""
    return _run_action(action, n, expect_name, text, keys, x, y, app, dy, seconds, path)


LAST_FAIL = {"t": 0.0, "what": ""}
BATCH_GAP_S = 1.0   # a model needs longer than this to read a reply: anything sooner was sent with the failed step


HIT = {"copy": None}                  # the control the current step acts on, read before acting (for recording)
STEP = {"owner": None, "before": set()}   # the replayed step before this one: a dialog it opened becomes the window


def _id(ref) -> str:
    try:
        return ref.element_info.automation_id or ""
    except Exception:  # gone
        return ""


def _control(ref) -> dict | None:
    if ref is None:
        return None
    try:
        info = ref.element_info
        try:
            password = bool(info.element.CurrentIsPassword)
        except Exception:  # cannot tell
            password = False
        return {"name": (info.name or "").strip()[:60], "type": info.control_type or "", "id": _id(ref),
                "password": password, "state": _tick(ref, info.control_type or "")}
    except Exception:  # gone
        return None


def _mark(ref) -> None:
    """Remember the control before acting: Save closes its dialog, and then the name reads as '' (12-27)."""
    if jobs.REC["name"]:
        HIT["copy"] = _control(ref)


def _window_id() -> dict:
    h = desk.agent_hwnd()
    return {"exe": _window_exe(h) if h else "", "title": _window_title() if h else ""}


WATCH = {"had": None, "since": 0.0, "until": 0.0}   # Downloads as it was before the last browser step
WATCH_S = 5.0   # a file that appears this soon after a browser step counts as started by it


def _download_stop() -> str | None:
    """A page can start a download from any button: stop, and leave the file to the user."""
    if WATCH["had"] is None:
        return None
    got = webguard.new_downloads(WATCH["had"], since=WATCH["since"], until=WATCH["until"])
    if not got:
        return None
    WATCH["had"] = None
    why = (f"STOPPED: a file appeared in Downloads during a browser step ({', '.join(got)[:120]}). Do not open it. "
           "Tell the user: they decide what to do with it, and can let you continue (resume).")
    guard.CONTROL.set("stopped", why)
    return why


def _run_action(action, n=None, expect_name=None, text=None, keys=None, x=None, y=None, app=None, dy=None,
                seconds=None, path=None, job: bool = False) -> str:
    """screen_act's checked path, shared with screen_do and job_run: describe, gate, dry run, act, then the delta.
    job: a replayed step. The user allowed the whole job, and the next step waits for its own control, so there
    is no fixed pause and no element list."""
    guard.start()
    summary = _describe(action, n, expect_name, text, keys, x, y, app, dy, path)
    blocked = (None if action == "resume" else _download_stop()) or _gate(action, summary, job)
    if blocked:
        return blocked
    if action == "resume":
        return _resume()
    if gcconfig.get("dry_run") == "1":
        return f"DRY RUN: would {summary}; nothing was done"
    if action not in ("wait", "resume") and time.time() - LAST_FAIL["t"] < BATCH_GAP_S:
        return (f"NOT DONE: skipped, because the action just before it ({LAST_FAIL['what']}) was not done. Look "
                "at the screen, then send the next step on its own.")
    owner = desk.agent_hwnd() if action not in ("switch", "open_app", "browse") else None
    before = desk.owned_windows(owner)
    had, began = webguard.download_names(), time.time()
    HIT["copy"] = None
    window = _window_id() if jobs.REC["name"] and not job else {}
    try:
        done = _act(action, n, expect_name, text, keys, x, y, app, dy, seconds, path)
    except desk.Busy as exc:
        done = str(exc)
    if done.startswith(("NOT DONE", "REFUSED", "WAITING")):
        LAST_FAIL.update(t=time.time(), what=summary[:80])   # 12-25: queued steps ran on after a refusal
        return done
    if not done.startswith(("NOT DONE", "REFUSED", "STOPPED")):
        guard.CONTROL.after_action()
        guard.hud_update(summary)
    if not done.startswith("DONE: "):
        return done
    time.sleep(0.15 if job else 0.8 if action != "open_app" else 2.0)
    if action not in ("wait", "scroll") and _where().startswith("browser"):
        WATCH.update(had=had, since=began - 0.5, until=time.time() + WATCH_S)
    late = _download_stop()
    if late:
        return late
    if job:
        STEP.update(owner=owner, before=before)
        return done
    new = desk.owned_windows(owner) - before if owner else set()
    if new and desk.STATE.get("hwnd") == owner:
        desk.adopt_dialog(sorted(new)[0], owner)   # act on the dialog this step opened until it closes
    elements, title = _elements()
    if jobs.REC["name"]:
        jobs.add(action, {"text": text, "keys": keys, "app": app, "dy": dy, "seconds": seconds}, HIT["copy"],
                 window, _window_id())
    return f"{done}\n\n{_delta(elements, title)}"


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
@pinned
def screen_do(request: str) -> str:
    """Try a plain one-step request with fixed rules, no model call: "open notepad", "go to example.com",
    "press ctrl+s", "type 'hello'", "click Save", "double-click Report.docx", "switch to Outlook",
    "scroll down 3", "wait 2". Clicks need exactly one element with that name on the work screen. The same
    checks, refusals and confirmations as screen_act apply. Replies NO RULE when the request needs judgment:
    then use screen_look and screen_act."""
    if gcconfig.get("rules") != "1":
        return "NO RULE: rules are off in the control panel; use screen_look and screen_act"
    step = rules.parse(request)
    if step is None:
        return "NO RULE: not a plain one-step request; use screen_look and screen_act"
    target = step.pop("target", None)
    if target is not None:
        elements, _title = _elements()
        hit = rules.match_element(target, elements)
        if hit is None:
            return (f"NO RULE: no single element named {target!r} on the work screen; use screen_look, then "
                    "screen_find or screen_act")
        step.update(n=hit, expect_name=elements[hit]["name"])
    return _run_action(**step)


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
        return Desktop(backend="uia").from_point(*_xy(_monitor(), x, y))
    except Exception:  # nothing readable there
        return None


def _hard_stop(action, text=None, keys=None, x=None, y=None) -> str | None:
    """Downloads and programs: refused whatever the settings say. Clicks on listed elements: _click_stop."""
    if action == "browse" or (action == "open_app" and (text or "").lower().startswith(("http://", "https://"))):
        return webguard.refused_url(text) if text else None
    if action not in ("click_xy", "type", "key"):
        return None
    where, combo = _where(), (keys or "").lower().replace(" ", "")
    if where == "browser save":
        return None if combo in ("esc", "escape") else f"REFUSED: this is the browser's Save dialog. {webguard.WHY}"
    if where == "browser":
        if action == "type":
            return webguard.typed_in_browser(text or "")
        if combo in webguard.SAVE_KEYS:
            return f"REFUSED: {combo} in a browser saves or opens files. {webguard.WHY}"
        ref = None
        if action == "click_xy" and x is not None and y is not None:
            ref = _at(x, y)
        elif combo.split("+")[-1] in ("enter", "return", "space"):
            ref = _focused()
        return webguard.refused_control(*_link(ref)) if ref is not None else None
    if where == "explorer":
        if action == "type":
            return webguard.typed_in_explorer(text or "")
        if combo in ("enter", "return") and not desk.win32_focus_is_edit(desk.agent_hwnd()) \
                and _focused_type() not in TYPEABLE:
            return webguard.refused_open(desk.agent_hwnd())
    return None


def _click_stop(el: dict, double: bool) -> str | None:
    """The same hard stop for a click on a listed element."""
    where = _where()
    if where == "browser save":
        return None if el["name"].lower() in ("cancel", "close") else \
            f"REFUSED: this is the browser's Save dialog; only Cancel is allowed. {webguard.WHY}"
    if where == "browser":
        name, url = _link(el["ref"])
        return webguard.refused_control(el["name"] or name, url)
    if where == "explorer":
        full = (el["ref"].element_info.name or "").strip()   # the list shortens names to 60 characters
        if double and el["type"] in ("ListItem", "DataItem", "TreeItem"):
            return webguard.refused_open(desk.agent_hwnd(), full)
        if el["type"] in ("MenuItem", "Button", "SplitButton") and \
                re.match(r"(open|run|install|extract|edit|mount|merge)\b", full, re.I):
            return webguard.refused_open(desk.agent_hwnd())
    return None


def _act(action, n, expect_name, text, keys, x, y, app, dy, seconds, path) -> str:
    """Carry out one checked action. Returns 'DONE: ...' or a NOT DONE / REFUSED / STOPPED / WAITING reason."""
    stop = _hard_stop(action, text or (app if action in ("browse", "open_app") else None), keys, x, y)
    if stop:
        return stop
    if action in ("click", "double_click"):
        return _click(n, expect_name, action == "double_click")
    if action in ("click_xy", "drag") and any(w in _window_title().lower() for w in ("checkout", "payment")):
        return "REFUSED: blind clicks are off on checkout or payment pages; the user finishes those"
    if action == "click_xy":
        if x is None or y is None or not (0 <= x <= 1 and 0 <= y <= 1):
            return "NOT DONE: click_xy needs x and y between 0 and 1"
        px = _xy(_monitor(), x, y)
        guard.ghost(*px)
        with desk.real_input(desk.agent_hwnd()):
            desk.clear_path(desk.agent_hwnd(), *px)
            pyautogui.click(*px)
        return f"DONE: click_xy {x:.3f},{y:.3f} (real mouse)"
    if action == "type":
        return _type(text, n, expect_name)
    if action == "key":
        combo = (keys or "").lower().replace(" ", "")
        if not combo:
            return "NOT DONE: key needs keys"
        if combo in REFUSED_KEYS or combo == "ctrl+alt+q":
            return f"REFUSED: {combo} closes, deletes, locks or is the user's stop key; ask the user to do it"
        try:
            with desk.real_input(desk.agent_hwnd()):
                desk.send_combo(combo.split("+"))
        except ValueError as exc:
            return f"NOT DONE: {exc}"
        return f"DONE: key {combo} (real keyboard)"
    if action == "scroll":
        return _scroll(dy)
    if action in ("open_app", "browse", "switch"):
        return _window_action(action, text, app)
    if action == "drag":
        return _drag(path)
    if action == "wait":
        time.sleep(min(float(seconds or 1), MAX_WAIT_S))
        return "DONE: waited"
    return f"NOT DONE: unknown action {action!r}"


def _window_action(action, text, app) -> str:
    if action == "open_app":
        if not app:
            return "NOT DONE: open_app needs app"
        res = _open_file(app, text) if text and not text.strip().lower().startswith(("http://", "https://")) \
            else _open_app(app)
    elif action == "browse":
        url = (text or app or "").strip()
        if not url.startswith(("http://", "https://")):
            return "NOT DONE: browse needs an http(s) URL in text"
        res = _browse(url)
    else:
        name = (text or app or "").strip()
        if not name:
            return "NOT DONE: switch needs text = part of the window title"
        res = _switch(name)
    return res if res.startswith(("NOT DONE", "REFUSED")) else f"DONE: {res}"


def _click(n, expect_name, double: bool) -> str:
    """Press the element through UI Automation if it allows (no cursor, no focus); else borrow the real mouse."""
    el, err = _target(n, expect_name)
    if err:
        return err if err.startswith("REFUSED") else f"NOT DONE: {err}"
    _mark(el["ref"])
    stop = _click_stop(el, double)
    if stop:
        return stop
    cx, cy = (el["rect"][0] + el["rect"][2]) // 2, (el["rect"][1] + el["rect"][3]) // 2
    box = el["type"] in ("RadioButton", "CheckBox")
    if box and desk.label_only():
        cx = min(cx, el["rect"][0] + (el["rect"][3] - el["rect"][1]) // 2)   # the circle or box itself
    bad = _off_screen([(cx, cy)])
    if bad:
        return bad
    what = "double_click" if double else "click"
    guard.ghost(cx, cy)
    if el["type"] in TYPEABLE:
        desk.STATE["field"] = (desk.agent_hwnd(), el["ref"])   # where a later type goes
    pick_only = el["type"] == "ComboBox" and desk.pick_only(el["ref"])   # a drop-down one cannot type in
    via = desk.direct_click(el["ref"], double) if el["type"] not in TYPEABLE or pick_only else None
    if via:
        return f"DONE: {what} [{n}] {el['type']} '{el['name']}' (direct: {via}, your mouse untouched)"
    before = _tick(el["ref"], el["type"]) if box and not double else ""
    with desk.real_input(desk.agent_hwnd()):
        desk.clear_path(desk.agent_hwnd(), cx, cy)
        (pyautogui.doubleClick if double else pyautogui.click)(cx, cy)
    if before and not _box_changed(el, before):
        return (f"NOT DONE: clicked [{n}] {el['type']} '{el['name']}' (real mouse) but it still shows{before}; it may "
                "be greyed out, or need another option first")
    return f"DONE: {what} [{n}] {el['type']} '{el['name']}' (real mouse)"


def _box_changed(el, before: str) -> bool:
    """After a real click on a radio button or check box: did it take? True when there is no way to tell."""
    for _ in range(6):
        now = _tick(el["ref"], el["type"])
        if now != before or not now or (el["type"] == "RadioButton" and now == " [x]"):
            return True
        time.sleep(0.15)
    return False


def _type(text, n, expect_name) -> str:
    """Set a field's text directly (ValuePattern, replaces it) when possible; else paste with the real keyboard."""
    if not text or len(text) > MAX_TYPE_CHARS:
        return f"NOT DONE: type needs text of 1-{MAX_TYPE_CHARS} chars"
    h = desk.agent_hwnd()
    field, el_rect = None, None
    if n is not None:
        el, err = _target(n, expect_name)
        if err:
            return err if err.startswith("REFUSED") else f"NOT DONE: {err}"
        field, el_rect = el["ref"], el["rect"]
    elif desk.STATE.get("field") and desk.STATE["field"][0] == h:
        field = desk.STATE["field"][1]
    if field is not None:
        _mark(field)
    if field is not None and desk.pick_only(field):
        return "NOT DONE: that is a drop-down list, not a text field: click it, then click the item in the new list"
    multi = "\t" in text or "\n" in text          # TSV for spreadsheets
    keyboard = desk.set_value_unreliable()       # dialogs and LibreOffice may ignore a direct set
    if field is not None and not multi and not keyboard and desk.direct_type(field, text):
        return f"DONE: set the field to {len(text)} chars (direct: Value, your keyboard untouched)"
    with desk.real_input(h):
        focused = field is None or _focus_field(field, el_rect)
        if not focused and not multi and desk.focus_is_opaque() and (el_rect or _rect_of(field)):
            # LibreOffice dialog: focus cannot be read, and a direct set shows as done but is lost (chart title,
            # 12-28). Click the field, type like a person, then read the field back.
            r = el_rect or _rect_of(field)
            x, y = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
            desk.clear_path(h, x, y)
            pyautogui.click(x, y)
            time.sleep(0.2)
            desk.send_combo(["ctrl", "a"])
            _paste(text)
            time.sleep(0.2)
            got = _value_of(field)
            if got == text:
                return f"DONE: typed {len(text)} chars (real keyboard, read back)"
            return (f"NOT DONE: typed, but the field reads {got!r:.80}, not the text. It may have gone into another box: "
                    "look at the window before the next step")
        if not focused:
            if not multi and desk.direct_type(field, text):   # read back inside: the field now holds the text
                return (f"DONE: set the field to {len(text)} chars (direct: Value, read back; the keyboard focus "
                        "could not be confirmed there)")
            return ("NOT DONE: could not put the keyboard focus in that field, so nothing was typed (it would have "
                    "gone into another box). Click the field, then type without n.")
        focus = _focused_type()
        sheet = _window_title().endswith(SHEET_APPS) and focus not in TYPEABLE   # the grid itself has focus
        if focus not in TYPEABLE and not sheet and desk.win32_focus_is_edit(h):
            focus = "Edit"   # a classic edit box UIA reports as its list item (Explorer rename, 12-26)
        if focus not in TYPEABLE and not sheet:
            return (f"NOT DONE: no text field has focus (focus is on a {focus or 'nothing'}); click the field "
                    "first, or use browse with a search URL. To rename in File Explorer: select the item, key f2, "
                    "then type")
        if sheet and text.isascii():
            _keystrokes(text)   # 12-25: a paste opened Text Import and =SUM() landed as text
            return (f"DONE: typed {len(text)} chars into the sheet as keys from the selected cell (Tab = next "
                    "cell, newline = next row; formulas are entered as formulas)")
        if field is not None and keyboard:
            desk.send_combo(["ctrl", "a"])   # a direct set replaces the text: do the same by keyboard
        _paste(text)
    return f"DONE: typed {len(text)} chars (real keyboard)"


def _rect_of(field):
    try:
        r = field.rectangle()
        return (r.left, r.top, r.right, r.bottom) if r.right > r.left and r.bottom > r.top else None
    except Exception:  # control gone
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


def _focus_field(field, rect) -> bool:
    """Focus a field and check it really has focus; else click it with the real mouse (12-26: text meant for
    Replace went into Find, both replies DONE)."""
    try:
        field.set_focus()
    except Exception:  # cannot focus it through UIA
        pass
    time.sleep(0.1)
    if _has_focus(field) and _focused_type() in TYPEABLE:
        return True
    if rect:
        x, y = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        desk.clear_path(desk.agent_hwnd(), x, y)
        pyautogui.click(x, y)
        time.sleep(0.25)
        return _has_focus(field) and _focused_type() in TYPEABLE
    return False


def _keystrokes(text: str) -> None:
    """Type into a spreadsheet grid key by key. Ends with Enter so the last cell is entered."""
    for line_no, line in enumerate(text.rstrip("\n").split("\n")):
        if line_no:
            pyautogui.press("enter")
        for i, cell in enumerate(line.split("\t")):
            if i:
                pyautogui.press("tab")
            pyautogui.write(cell, interval=0.005)
    pyautogui.press("enter")


def _scroll(dy) -> str:
    """Scroll the agent window directly (ScrollPattern); else park the pointer on it and use the wheel."""
    import win32gui
    dy = int(dy if dy is not None else -5)
    root = desk.agent_root()
    if root is None:
        return "NOT DONE: no window on the work screen"
    if desk.direct_scroll(root, dy):
        return f"DONE: scroll {dy} (direct: Scroll, your mouse untouched)"
    mon = _work_monitor()
    left, top, right, bottom = win32gui.GetWindowRect(desk.agent_hwnd())
    cx = min(max((left + right) // 2, mon["left"] + 1), mon["left"] + mon["width"] - 2)
    cy = min(max((top + bottom) // 2, mon["top"] + 1), mon["top"] + mon["height"] - 2)
    guard.ghost(cx, cy, click=False)
    with desk.real_input(desk.agent_hwnd()):
        pyautogui.moveTo(cx, cy)
        pyautogui.scroll(dy * 100)
    return f"DONE: scroll {dy} (real mouse wheel)"


def _drag(path) -> str:
    pts = path or []
    if not 2 <= len(pts) <= MAX_DRAG_POINTS or any(
            len(p) != 2 or not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in p) for p in pts):
        return f"NOT DONE: drag needs 2-{MAX_DRAG_POINTS} points [x, y], each between 0 and 1"
    mon = _monitor()
    px = [_xy(mon, p[0], p[1]) for p in pts]
    guard.ghost(*px[0], click=False)
    with desk.real_input(desk.agent_hwnd()):
        desk.clear_path(desk.agent_hwnd(), *px[0])
        pyautogui.moveTo(*px[0])
        pyautogui.mouseDown()
        try:
            for i, xy in enumerate(px[1:], 1):
                if guard.CONTROL.stopped():  # Ctrl+Alt+Q during a drag: let go at once
                    return f"STOPPED: drag aborted after {i} of {len(px)} points; the user pressed Ctrl+Alt+Q"
                pyautogui.moveTo(*xy, duration=0.05)
        finally:
            pyautogui.mouseUp()
    guard.ghost(*px[-1], click=False)
    return f"DONE: drag through {len(px)} points (real mouse)"


# ---------------------------------------------------------------- saved jobs: learn once, replay with no model call
JOB_WAIT_S = 10.0    # how long a replayed step waits for its window and control


def _plain_title(title: str) -> str:
    """A window title without the parts that vary between runs (unsaved marks, Edge's tab count and profile)."""
    t = re.sub(r" and \d+ more pages?| - (Personal|Work|Profile \d+) - Microsoft.*Edge$", "", title)
    t = re.sub(r"\b(Untitled|Document|Book|Presentation)( ?)\d+", r"\1", t)   # new windows are numbered
    return re.sub(r"^[*\u2022\s]+|[*\s]+$", "", t)


def _await_step(step: dict) -> tuple[dict | None, str]:
    """Wait until the screen is as recorded for this step. Returns the screen_act arguments, or why not."""
    args = {"action": step["action"], **{k: step[k] for k in jobs.ARGS if k in step}}
    if step["action"] in ("open_app", "browse", "switch", "wait"):
        return args, ""
    why, end, pause = "", time.time() + JOB_WAIT_S, 0.1
    while True:
        owner = STEP["owner"]
        if owner and desk.STATE.get("hwnd") == owner:
            new = desk.owned_windows(owner) - STEP["before"]
            if new:
                desk.adopt_dialog(sorted(new)[0], owner)
        now, want = _window_id(), step["window"]
        if now["exe"] != want["exe"]:
            why = f"the window is {now['exe'] or 'missing'} '{now['title'][:60]}', not {want['exe']}"
        elif step.get("target"):
            elements, _ = _elements(None, MAX_FILTERED)
            same = [e for e in elements if (e["name"], e["type"]) == (step["target"]["name"], step["target"]["type"])]
            if len(same) > 1:
                for e in same:
                    e["id"] = _id(e["ref"])
            n, why = jobs.match(step["target"], elements)
            if n is not None and jobs.already(step["target"], elements[n]):
                return {}, ""
            if n is not None:
                return {**args, "n": n, "expect_name": _row(elements[n]) if len(same) > 1 else elements[n]["name"]}, ""
        elif _plain_title(now["title"]) == _plain_title(want["title"]):
            return args, ""
        else:
            why = f"the window title is '{now['title'][:60]}', not '{want['title'][:60]}'"
        if time.time() >= end or guard.CONTROL.stopped():
            return None, why
        time.sleep(pause)
        pause = min(pause * 1.5, 0.6)


def _job_check(check: str | None, last: dict) -> str | None:
    """After the last step: the check text is on the screen, or the window is the recorded one."""
    end = time.time() + JOB_WAIT_S
    while True:
        elements, title = _elements(None, MAX_FILTERED)
        if check:
            if check in title or any(check in e["name"] for e in elements):
                return None
            why = f"'{check}' is not on the screen (the window is '{title[:60]}')"
        else:
            now = _window_id()
            if (now["exe"], _plain_title(now["title"])) == (last["exe"], _plain_title(last["title"])):
                return None
            why = f"the window is '{now['title'][:60]}', not '{last['title'][:60]}'"
        if time.time() >= end:
            return why
        time.sleep(0.3)


@mcp.tool()
def job_record(name: str) -> str:
    """Start recording a job so it can be replayed later with no model. Then do the job once with screen_act /
    screen_do, using named controls (click_xy and drag cannot be replayed). Finish with job_save. Steps that fail
    are not recorded. name: letters, digits, spaces, - and _. An empty name cancels the recording."""
    if not name.strip():
        jobs.REC.update(name=None, steps=[])
        return "DONE: recording cancelled; nothing was saved"
    if jobs.file_of(name) is None:
        return "NOT DONE: use letters, digits, spaces, - and _ (max 60)"
    jobs.REC.update(name=name.strip(), steps=[])
    return f"DONE: recording '{name.strip()}'. Do the job now, starting with open_app, browse or switch; then job_save"


@mcp.tool()
def job_save(blanks: dict[str, str] | None = None, check: str | None = None, replace: bool = False,
             fixed: bool = False) -> str:
    """Save the recorded job. blanks: EVERY value that can differ next time (names, dates, amounts, choices picked in
    lists or radio buttons, file names), as {"company": "Acme", "region": "West"}: that text becomes a blank
    everywhere in the steps, and job_run fills it in. Without blanks a replay enters this same data again. fixed: true
    only for a job that must do exactly the same every time. check: text that must be on the screen when the job worked (it may contain
    blank values); always give one if you can. replace: overwrite a saved job of the same name, only when the user
    agreed. Passwords are never saved."""
    name = jobs.REC["name"]
    if not name:
        return "NOT DONE: nothing is being recorded; start with job_record"
    if os.path.exists(jobs.file_of(name)) and not replace:
        return f"NOT DONE: a job named '{name}' exists; ask the user, then call again with replace=true"
    if not blanks and not fixed:
        used = "; ".join(jobs.line(s) for s in jobs.REC["steps"])
        return ("NOT DONE: no blanks given, so every replay would enter the same data again. Call job_save again with "
                f"blanks for each value that can change, or fixed=true if nothing ever does. Steps: {used[:900]}")
    job, bad = jobs.build(name, jobs.REC["steps"], blanks, check)
    if bad:
        return f"NOT DONE: {bad}"
    if check and _job_check(check, {}):
        return f"NOT DONE: the check text '{check}' is not on the screen now, so it could never pass"
    path = jobs.save(job)
    jobs.REC.update(name=None, steps=[])
    steps = "\n".join(f"{i}. {jobs.line(s)}" for i, s in enumerate(job["steps"], 1))
    return f"DONE: saved {len(job['steps'])} steps to {path}\n{steps}"


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def job_list() -> str:
    """The saved jobs, with the values each one needs and its number of steps."""
    out = []
    for n in jobs.names():
        job, bad = jobs.load(n)
        out.append(f"{n}: {bad}" if bad else f"{n}: {len(job['steps'])} steps; values: "
                   + (", ".join(f"{k} (last: {v})" for k, v in job["blanks"].items()) or "none: it always enters the same data"))
    return "\n".join(out) or "(no saved jobs)"


MAX_ROWS = 200


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
@pinned
def job_run(name: str, values: dict[str, str] | None = None, start_at: int = 1,
            rows: list[dict[str, str]] | None = None) -> str:
    """Replay a saved job with no model call: much faster than doing it step by step. values: one for each blank
    (see job_list). rows: instead of values, a list of them, to run the job once per row (for example each line of
    a spreadsheet into a web form); it stops at the first row that fails and says which rows are done. A replay stops
    at the first step where the screen is not as recorded, and says which: look at the screen, do that step yourself
    with screen_act, then call job_run again with start_at = the next step. Never repeat a step or a row that may
    already have worked (a save, a submit) without checking first."""
    if jobs.REC["name"]:
        return "NOT DONE: a recording is running; finish it with job_save or cancel it with job_record('')"
    job, bad = jobs.load(name)
    if bad:
        return f"NOT DONE: {bad}"
    if rows is not None and (values or start_at != 1 or not 1 <= len(rows) <= MAX_ROWS):
        return f"NOT DONE: rows needs 1 to {MAX_ROWS} rows, without values or start_at"
    plans = []
    for k, v in enumerate(rows if rows is not None else [values], 1):   # check every row before the first click
        steps, check, bad = jobs.ready(job, v)
        if bad:
            return f"NOT DONE: {f'row {k}: ' if rows is not None else ''}{bad}"
        plans.append((steps, check))
    if not 1 <= start_at <= len(job["steps"]):
        return f"NOT DONE: start_at must be 1 to {len(job['steps'])}"
    todo = list(enumerate(plans[0][0], 1))[start_at - 1:]
    times = f"\n\nIt runs {len(plans)} times, once per row. These are the steps for row 1." if len(plans) > 1 else ""
    if gcconfig.get("dry_run") == "1":
        return f"DRY RUN: would replay{times}\n" + "\n".join(f"{i}. {jobs.line(s)}" for i, s in todo)
    guard.start()
    if gcconfig.get("confirm").lower() == "all":
        shown = "\n".join(f"{i}. {jobs.line(s)}" for i, s in todo[:14])
        more = f"\n... and {len(todo) - 14} more" if len(todo) > 14 else ""
        if not guard.confirm(f"Replay the saved job '{job['name']}'?{times}\n\n{shown}{more}"):
            return "DENIED: the user did not click Allow (or no one was there within 60 s); nothing was done"
    t0, old = time.time(), set()
    for k, (steps, check) in enumerate(plans, 1):
        win = {"opened": set(), "used": set()}
        res = _replay(job["name"], steps, check, start_at, win)
        if rows is None:
            return res
        if not res.startswith("DONE"):
            return (f"{res}\n(row {k} of {len(rows)}; rows 1 to {k - 1} are done and checked)" if k > 1 else
                    f"{res}\n(row 1 of {len(rows)}; no row is finished)")
        # This row is done and checked: the windows of the row before it can go. The last row's window stays.
        _close_pages(old - win["used"])
        old = (old & win["used"]) | win["opened"]
    return f"DONE: job '{job['name']}' ran for {len(rows)} rows in {time.time() - t0:.1f} s, no model calls; every check passed"


def _asks_submit() -> bool:
    """Must a person allow each Save or Submit of a replay? Always on the user's own PC. The office VM is the agent's
    PC and nobody sits at it, so there it does not ask unless ask_submit=1 (Jay's decision, 12-28)."""
    return os.environ.get("LOCAL_SCREEN_WORKBENCH") != "1" or gcconfig.get("ask_submit") == "1"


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


def _replay(name: str, steps: list[dict], check: str | None, start_at: int, win: dict) -> str:
    """One run of a job whose values are filled in and which the user allowed. win collects the browser windows this
    run opened itself and every window it worked in."""
    todo = list(enumerate(steps, 1))[start_at - 1:]
    STEP.update(owner=None, before=set())
    t0 = time.time()
    for i, step in todo:
        where = f"at step {i} of {len(steps)} ({jobs.line(step)})"
        if step.get("secret"):
            return f"NOT DONE: stopped {where}: the user types this password; then job_run with start_at={i + 1}"
        args, why = _await_step(step)
        if args is None:
            return f"NOT DONE: stopped {where}: {why}. Steps before it are done; nothing was done for this one"
        if not args:
            continue   # the check box already has the wanted tick
        if step["action"] in ("click", "double_click") and jobs.WRITES.search(args.get("expect_name") or "") \
                and _where().startswith("browser") and _asks_submit():
            if not guard.confirm(f"This changes data on a web page. Allow it?\n\n{jobs.line(step)}\n{_window_title()[:80]}"):
                return f"DENIED {where}: the user did not click Allow; steps before it are done"
        EXPECT.clear()
        opens = step["action"] in ("open_app", "browse") and bool(step["after"].get("title"))
        if opens:
            EXPECT.update(step["after"])
        there = _visible_windows() if opens else set()
        try:
            res = _run_action(**args, job=True)
            h = desk.agent_hwnd()
            win["used"].add(h)
            if opens and h and h not in there and EXPECT["exe"] == "msedge.exe" and _is_expected(h):
                win["opened"].add(h)   # new, and it shows the recorded page: not a window the user just opened
        finally:
            EXPECT.clear()
        if not res.startswith("DONE"):
            return f"{res}\n(stopped {where}; steps before it are done)"
    why = _job_check(check, steps[-1]["after"])
    took = f"{len(todo)} steps in {time.time() - t0:.1f} s, no model calls"
    if why:
        return f"NOT DONE: all steps ran ({took}), but the result check failed: {why}. Look at the screen"
    return f"DONE: job '{name}': {took}; check passed: {check or 'window as recorded'}"


def _freeze_log(path: str, after: float = 45.0, every: float = 10.0) -> None:
    """If all of Python stands still (12-28: not even an HTTP answer), write where every thread is to `path`.
    The timer runs outside the interpreter; a healthy server resets it every few seconds."""
    import faulthandler
    out = open(path, "a", encoding="utf-8")  # noqa: SIM115  stays open for the life of the server

    def beat():
        while True:
            faulthandler.dump_traceback_later(after, file=out)
            time.sleep(every)
    threading.Thread(target=beat, daemon=True, name="freeze-log").start()


def _work_gate() -> str | None:
    """Workbench tools honour the stop key and the pause, like screen_act."""
    return guard.CONTROL.check()


if os.environ.get("LOCAL_SCREEN_WORKBENCH") == "1":  # office VM only: scripts and files in its work folder
    import workbench
    workbench.register(mcp, _work_gate)


if __name__ == "__main__":
    if os.environ.get("LOCAL_SCREEN_TRANSPORT", "stdio") == "http":
        # Captive box (Windows Sandbox): serve over HTTP to the host. The secret path is the password.
        token = os.environ.get("LOCAL_SCREEN_TOKEN", "")
        if len(token) < 24:
            raise SystemExit("LOCAL_SCREEN_TOKEN (24+ chars) is required for the http transport")
        if os.environ.get("LOCAL_SCREEN_WORKBENCH") == "1":
            _freeze_log(os.path.join(tempfile.gettempdir(), "ground-control-freeze.txt"))
        mcp.run("streamable-http", host=os.environ.get("LOCAL_SCREEN_HOST", "0.0.0.0"),  # noqa: S104  sandbox NAT only
                port=int(os.environ.get("LOCAL_SCREEN_PORT", "8765")), streamable_http_path=f"/mcp/{token}")
    else:
        mcp.run("stdio")
