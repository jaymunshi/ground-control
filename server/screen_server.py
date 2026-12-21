"""Ground Control: MCP server that gives Claude eyes and hands on this Windows PC, with a LOCAL vision model.

Claude plans; this server reads the screen and acts. Screenshots never leave the machine: they go only to a
local llama-server (Muse Glimmer 1.5 or any OpenAI-compatible vision model). Claude receives text.

Tools
  screen_look  - foreground window title + numbered UI Automation elements (no model call, ~0.2 s);
                 describe=true adds a short local-model description of the screenshot.
  screen_find  - "which element is <what>?" answered by the local model from the marked screenshot.
  screen_act   - click / double_click an element (checked against its expected name first), click_xy, type,
                 key, scroll, open_app, wait. Returns the new element list. Risky keys are refused.

Bounded: HTTP timeout, element cap, text cap, wait cap. Env: LOCAL_SCREEN_URL (default http://127.0.0.1:8090).
"""
from __future__ import annotations

import base64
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
from mcp.types import ToolAnnotations
from PIL import Image, ImageDraw
from pywinauto import Desktop

URL = os.environ.get("LOCAL_SCREEN_URL", "http://127.0.0.1:8090").rstrip("/") + "/v1/chat/completions"
HTTP_TIMEOUT = 180
MAX_ELEMENTS = 120
MAX_FILTERED = 300
SHOT_WIDTH = 1024
MAX_TYPE_CHARS = 1000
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
        "lock/run keys are refused: ask the user to do those. Screenshots and click_xy/drag fractions refer to "
        "the work screen if LOCAL_SCREEN_MONITOR is set (actions are refused while the focused window is "
        "elsewhere), else the monitor that holds the foreground window."),
)


WORK_MONITOR = int(os.environ.get("LOCAL_SCREEN_MONITOR", "0"))  # 1-based; 0 = follow the foreground window
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


def _work_monitor() -> dict | None:
    if not WORK_MONITOR:
        return None
    with mss.mss() as sct:
        mons = sct.monitors[1:]
    if not 1 <= WORK_MONITOR <= len(mons):
        raise ValueError(f"LOCAL_SCREEN_MONITOR={WORK_MONITOR} but there are {len(mons)} monitors")
    return mons[WORK_MONITOR - 1]


def _on_work_monitor() -> bool:
    """True when no work monitor is set, or the foreground window's centre is on it."""
    m = _work_monitor()
    if m is None:
        return True
    try:
        r = Desktop(backend="uia").window(active_only=True).wrapper_object().rectangle()
    except Exception:  # no foreground window: nothing to act on
        return False
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    return m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]


NEW_WINDOW_WAIT_S = 10


def _top_windows() -> dict:
    """Visible top-level windows with a title: handle -> wrapper."""
    out = {}
    for w in Desktop(backend="win32").windows():
        try:
            if w.is_visible() and w.window_text():
                out[w.handle] = w
        except Exception:  # window vanished while listing
            continue
    return out


def _launch_on_work_monitor(launch) -> str:
    """Run launch(), wait for a NEW top-level window, move exactly that window to the work monitor and focus it.
    Never moves a window that existed before the launch."""
    before = set(_top_windows())
    launch()
    m = _work_monitor()
    t0 = time.time()
    while time.time() - t0 < NEW_WINDOW_WAIT_S:
        time.sleep(0.5)
        new = [w for h, w in _top_windows().items() if h not in before]
        if new:
            win = new[-1]
            if m is not None:
                win.move_window(m["left"] + 40, m["top"] + 40, m["width"] - 80, m["height"] - 120)
            win.set_focus()
            time.sleep(0.5)
            return f"new window '{win.window_text()[:50]}'" + (" on the work screen" if m else "")
    return "no new window appeared (an existing window may have been reused)"


def _monitor() -> dict:
    """The work monitor if set, else the monitor holding the foreground window's centre; primary if none."""
    m = _work_monitor()
    if m is not None:
        return m
    with mss.mss() as sct:
        mons = sct.monitors[1:]
    try:
        r = Desktop(backend="uia").window(active_only=True).wrapper_object().rectangle()
        cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    except Exception:  # no foreground window: fall back to the primary monitor
        return mons[0]
    for m in mons:
        if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
            return m
    return mons[0]


def _elements(contains: str | None = None, cap: int = MAX_ELEMENTS) -> tuple[list[dict], str]:
    if not _on_work_monitor():
        return [], "(focused window is not on the work screen: not read)"
    try:
        root = Desktop(backend="uia").window(active_only=True).wrapper_object()
    except Exception as exc:  # no foreground window, e.g. the bare desktop
        return [], f"(no foreground window: {type(exc).__name__})"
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
        out.append({"type": ctype, "name": name[:60], "rect": (r.left, r.top, r.right, r.bottom)})
    return out, root.window_text()


def _listing(elements: list[dict], title: str) -> str:
    rows = "\n".join(f"[{i}] {e['type']}: {e['name']}" for i, e in enumerate(elements)) or "(no elements)"
    return f"Window: {title}\nElements ({len(elements)}):\n{rows}"


def _shot(elements: list[dict]) -> tuple[str, dict]:
    mon = _monitor()
    with mss.mss() as sct:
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


def _ask_local(question: str, elements: list[dict], title: str, max_tokens: int = 400) -> str:
    shot, _ = _shot(elements)
    body = {
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": f"{_listing(elements, title)}\n\n{question}"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{shot}"}}]}],
        "temperature": 0.2, "max_tokens": max_tokens,
        "chat_template_kwargs": {"reasoning_effort": "low"},
    }
    resp = requests.post(URL, json=body, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"].get("content") or ""
    return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def screen_look(describe: bool = False, contains: str | None = None) -> str:
    """List the foreground window's UI elements, numbered. contains="$" lists only elements whose text contains
    it (up to 300, e.g. prices on a long page; numbers then refer to this filtered list, so act only after an
    unfiltered look). describe=true also asks the local vision model for a short description of the screen
    (slower, ~10-30 s; the screenshot stays local)."""
    elements, title = _elements(contains, MAX_FILTERED) if contains else _elements()
    text = _listing(elements, title)
    if contains:
        text = text.replace("Elements (", f"Elements containing {contains!r} (", 1)
    if describe:
        text += "\n\nLocal model's view:\n" + _ask_local(
            "Describe what is on this screen in at most 3 sentences: the app, what is open, anything that needs "
            "attention (dialogs, errors).", elements, title, 300)
    return text


MAX_TEXT_CHARS = 12000


def _document_text() -> str | None:
    """Whole visible text of the focused window's document (web page, editor) via UIA TextPattern, else None."""
    root = Desktop(backend="uia").window(active_only=True).wrapper_object()
    docs = [root] if root.element_info.control_type == "Document" else root.descendants(control_type="Document")
    for doc in docs[:3]:
        try:
            text = doc.iface_text.DocumentRange.GetText(-1)
        except Exception:  # no TextPattern on this element
            continue
        if text and text.strip():
            return text
    return None


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def screen_text(contains: str | None = None, max_chars: int = 6000) -> str:
    """The focused window's readable text in one call (whole web page or document, prices kept whole, e.g.
    "$16.94"), falling back to all element names joined. contains="Duracell" returns only lines with it (plus
    the 8 lines after each: price, rating, delivery). Text only; nothing is clicked. Max 12000 chars."""
    if not _on_work_monitor():
        return "(focused window is not on the work screen: not read)"
    text = _document_text()
    if text is None:
        elements, _ = _elements(cap=MAX_FILTERED)
        text = "\n".join(e["name"] for e in elements)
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
def screen_find(what: str) -> str:
    """Ask the local vision model which numbered element matches `what` (e.g. "the Save button", "the search box").
    Returns JSON {"n": <number or null>, "name": ..., "why": ...}. The screenshot stays local."""
    elements, title = _elements()
    reply = _ask_local(
        f'Which numbered element is: {what}? Reply with JSON only: {{"n": <number or null>, "why": "<short>"}}. '
        "Use null if none matches.", elements, title, 200)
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
    elements, _ = _elements()
    if not 0 <= n < len(elements):
        return None, f"no element [{n}] now ({len(elements)} elements); call screen_look again"
    el = elements[n]
    refused = _refused_click(el["name"])
    if refused:
        return None, refused
    if expect_name is not None and expect_name.strip() != el["name"]:
        return None, f"element [{n}] is now '{el['name']}', not '{expect_name}'; call screen_look again"
    return el, None


APPS = {"notepad": "notepad.exe", "paint": "mspaint.exe", "mspaint": "mspaint.exe", "settings": "ms-settings:",
        "windows settings": "ms-settings:", "snipping tool": "snippingtool.exe", "calculator": "calc.exe",
        "file explorer": "explorer.exe", "explorer": "explorer.exe", "outlook": "outlook:", "mail": "outlook:"}


def _open_app(app: str) -> str:
    """Launch directly when the app is known or app is an http(s) URL; otherwise fall back to Start search."""
    key = app.strip().lower()
    target = APPS.get(key) or (app.strip() if key.startswith(("http://", "https://", "ms-settings:")) else None)
    if key.startswith(("http://", "https://")) and os.path.exists(EDGE):
        m = _work_monitor()
        args = [EDGE, "--new-window"]
        if m is not None:
            args += [f"--window-position={m['left'] + 40},{m['top'] + 40}",
                     f"--window-size={m['width'] - 80},{m['height'] - 120}"]
        res = _launch_on_work_monitor(lambda: subprocess.Popen(args + [app.strip()]))  # noqa: S603  own window
        return f"open_app {app} (Edge: {res})"
    if target:
        res = _launch_on_work_monitor(lambda: os.startfile(target))  # noqa: S606  fixed allowlist or a URL
        return f"open_app {app} ({target}: {res})"
    pyautogui.press("win")
    time.sleep(0.8)
    pyautogui.write(app, interval=0.02)
    time.sleep(1.0)
    pyautogui.press("enter")
    return f"open_app {app} (via Start search)"


TYPEABLE = {"Edit", "Document", "ComboBox"}


def _focused_type() -> str:
    """Control type of the element with keyboard focus ('' if unknown)."""
    try:
        from pywinauto.uia_defines import IUIA
        el = IUIA().iuia.GetFocusedElement()
        return {50004: "Edit", 50030: "Document", 50003: "ComboBox"}.get(el.CurrentControlType, str(el.CurrentControlType))
    except Exception:  # UIA unavailable: treat as unknown
        return ""


def _window_title() -> str:
    try:
        return Desktop(backend="uia").window(active_only=True).wrapper_object().window_text()
    except Exception:  # no foreground window
        return ""


def _browse(url: str) -> str:
    """Navigate the focused Edge window on the work screen (address bar), or open one Edge window if none has focus."""
    try:
        title = Desktop(backend="uia").window(active_only=True).wrapper_object().window_text()
    except Exception:  # no foreground window
        title = ""
    if "Edge" in title and _on_work_monitor():
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.3)
        pyautogui.write(url, interval=0.005)
        pyautogui.press("enter")
        time.sleep(3.0)
        return f"browse {url} (same window)"
    return _open_app(url).replace("open_app", "browse", 1)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
def screen_act(action: str, n: int | None = None, expect_name: str | None = None, text: str | None = None,
               keys: str | None = None, x: float | None = None, y: float | None = None, app: str | None = None,
               dy: int | None = None, seconds: float | None = None, path: list[list[float]] | None = None) -> str:
    """Do ONE action on the desktop, then return the new element list.
    action: click | double_click (n + expect_name from the latest list) | click_xy (x, y as 0-1 fractions of the
    screen) | type (text, max 1000 chars, into the focused field) | key (keys, e.g. "ctrl+l", "enter") |
    scroll (dy, negative = down) | open_app (app name; known apps launch directly) |
    browse (text = https URL; reuses the agent's Edge window on the work screen, opens one if needed) | wait (seconds, max 10) |
    drag (path: [[x, y], ...] as 0-1 screen fractions, 2-50 points; holds the left button along it, for drawing).
    Closing windows, delete, lock/run and send keys are refused."""
    if action not in ("open_app", "browse", "wait") and not _on_work_monitor():
        return ("NOT DONE: the window in focus is not on the work screen (LOCAL_SCREEN_MONITOR). "
                "Use open_app, or ask the user to bring the window to the work screen.")
    if action in ("click", "double_click"):
        el, err = _target(n, expect_name)
        if err:
            return err if err.startswith("REFUSED") else f"NOT DONE: {err}"
        cx, cy = (el["rect"][0] + el["rect"][2]) // 2, (el["rect"][1] + el["rect"][3]) // 2
        (pyautogui.click if action == "click" else pyautogui.doubleClick)(cx, cy)
        done = f"{action} [{n}] {el['type']} '{el['name']}'"
    elif action in ("click_xy", "drag") and any(w in _window_title().lower() for w in ("checkout", "payment")):
        return "REFUSED: blind clicks are off on checkout or payment pages; the user finishes those"
    elif action == "click_xy":
        if x is None or y is None or not (0 <= x <= 1 and 0 <= y <= 1):
            return "NOT DONE: click_xy needs x and y between 0 and 1"
        mon = _monitor()
        pyautogui.click(int(mon["left"] + x * mon["width"]), int(mon["top"] + y * mon["height"]))
        done = f"click_xy {x:.3f},{y:.3f}"
    elif action == "type":
        if not text or len(text) > MAX_TYPE_CHARS:
            return f"NOT DONE: type needs text of 1-{MAX_TYPE_CHARS} chars"
        focus = _focused_type()
        if focus not in TYPEABLE:
            return (f"NOT DONE: no text field has focus (focus is on a {focus or 'nothing'}); click the field "
                    "first, or use browse with a search URL")
        pyautogui.write(text, interval=0.01)
        done = f"typed {len(text)} chars"
    elif action == "key":
        combo = (keys or "").lower().replace(" ", "")
        if not combo:
            return "NOT DONE: key needs keys"
        if combo in REFUSED_KEYS:
            return f"REFUSED: {combo} closes, deletes or locks; ask the user to do it"
        pyautogui.hotkey(*combo.split("+"))
        done = f"key {combo}"
    elif action == "scroll":
        pyautogui.scroll(int(dy if dy is not None else -5) * 100)
        done = f"scroll {dy}"
    elif action == "open_app":
        if not app:
            return "NOT DONE: open_app needs app"
        done = _open_app(app)
    elif action == "browse":
        url = (text or app or "").strip()
        if not url.startswith(("http://", "https://")):
            return "NOT DONE: browse needs an http(s) URL in text"
        done = _browse(url)
    elif action == "drag":
        pts = path or []
        if not 2 <= len(pts) <= MAX_DRAG_POINTS or any(
                len(p) != 2 or not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in p) for p in pts):
            return f"NOT DONE: drag needs 2-{MAX_DRAG_POINTS} points [x, y], each between 0 and 1"
        mon = _monitor()
        px = [(int(mon["left"] + p[0] * mon["width"]), int(mon["top"] + p[1] * mon["height"])) for p in pts]
        pyautogui.moveTo(*px[0])
        pyautogui.mouseDown()
        try:
            for xy in px[1:]:
                pyautogui.moveTo(*xy, duration=0.05)
        finally:
            pyautogui.mouseUp()
        done = f"drag through {len(px)} points"
    elif action == "wait":
        time.sleep(min(float(seconds or 1), MAX_WAIT_S))
        done = "waited"
    else:
        return f"NOT DONE: unknown action {action!r}"
    time.sleep(0.8 if action != "open_app" else 2.0)
    elements, title = _elements()
    return f"DONE: {done}\n\n{_listing(elements, title)}"


if __name__ == "__main__":
    mcp.run("stdio")
