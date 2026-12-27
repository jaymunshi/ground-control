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
import rules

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
    for w in Desktop(backend="win32").windows():
        try:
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
        time.sleep(0.5)
        for h, w in _top_windows().items():
            if h in before or h in moved:
                continue
            if exe and _window_exe(h) != exe:
                continue
            if not exe and moved:
                continue
            try:
                left, top, right, bottom = win32gui.GetWindowRect(h)
                if right - left < MIN_APP_W or bottom - top < MIN_APP_H:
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


def _window_image(h: int):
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
NEVER_OPEN = (".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".msi", ".lnk", ".scr", ".hta",
              ".reg", ".cpl", ".url")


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
    if full.lower().endswith(NEVER_OPEN):
        return "REFUSED: programs and scripts are never opened; documents and pictures only"
    if exe == "photos":
        launch = lambda: os.startfile("ms-photos:viewer?fileName=" + full)  # noqa: E731,S606  a document, not a program
        proc = None
    else:
        args = [exe, "--new-window", full] if exe == EDGE else [exe, full]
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
        args = [EDGE, "--new-window"]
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


def _type_url(url: str) -> str:
    with desk.real_input(desk.agent_hwnd()):
        res = _type_url_keys(url)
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


def _gate(action: str, summary: str) -> str | None:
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
    if gcconfig.get("confirm").lower() == "all" and action != "wait":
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


def _run_action(action, n=None, expect_name=None, text=None, keys=None, x=None, y=None, app=None, dy=None,
                seconds=None, path=None) -> str:
    """screen_act's checked path, shared with screen_do: describe, gate, dry run, act, then the delta."""
    guard.start()
    summary = _describe(action, n, expect_name, text, keys, x, y, app, dy, path)
    blocked = _gate(action, summary)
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
    time.sleep(0.8 if action != "open_app" else 2.0)
    new = desk.owned_windows(owner) - before if owner else set()
    if new and desk.STATE.get("hwnd") == owner:
        desk.adopt_dialog(sorted(new)[0], owner)   # act on the dialog this step opened until it closes
    elements, title = _elements()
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


def _act(action, n, expect_name, text, keys, x, y, app, dy, seconds, path) -> str:
    """Carry out one checked action. Returns 'DONE: ...' or a NOT DONE / REFUSED / STOPPED / WAITING reason."""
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
    cx, cy = (el["rect"][0] + el["rect"][2]) // 2, (el["rect"][1] + el["rect"][3]) // 2
    bad = _off_screen([(cx, cy)])
    if bad:
        return bad
    what = "double_click" if double else "click"
    guard.ghost(cx, cy)
    if el["type"] in TYPEABLE:
        desk.STATE["field"] = (desk.agent_hwnd(), el["ref"])   # where a later type goes
    via = desk.direct_click(el["ref"], double) if el["type"] not in TYPEABLE else None
    if via:
        return f"DONE: {what} [{n}] {el['type']} '{el['name']}' (direct: {via}, your mouse untouched)"
    with desk.real_input(desk.agent_hwnd()):
        (pyautogui.doubleClick if double else pyautogui.click)(cx, cy)
    return f"DONE: {what} [{n}] {el['type']} '{el['name']}' (real mouse)"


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
    multi = "\t" in text or "\n" in text          # TSV for spreadsheets
    keyboard = desk.set_value_unreliable()       # dialogs and LibreOffice may ignore a direct set
    if field is not None and not multi and not keyboard and desk.direct_type(field, text):
        return f"DONE: set the field to {len(text)} chars (direct: Value, your keyboard untouched)"
    with desk.real_input(h):
        if field is not None and not _focus_field(field, el_rect):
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
        pyautogui.click((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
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
        mcp.run("streamable-http", host=os.environ.get("LOCAL_SCREEN_HOST", "0.0.0.0"),  # noqa: S104  sandbox NAT only
                port=int(os.environ.get("LOCAL_SCREEN_PORT", "8765")), streamable_http_path=f"/mcp/{token}")
    else:
        mcp.run("stdio")
