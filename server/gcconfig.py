"""Ground Control settings: one JSON file written by the control panel (panel.py), read live by the server.

Order: a non-empty LOCAL_SCREEN_* environment variable wins (scripts, the office VM), then the settings file,
then the default. The file is re-read when it changes, so most settings apply to the next action without a
restart. Location: %APPDATA%\\ground-control\\settings.json (Linux:
~/.config/ground-control/settings.json; LOCAL_SCREEN_SETTINGS overrides).
"""
import json
import os

DEFAULTS = {
    "monitor": "",            # left | right | primary | 1, 2 ... (needed with 2+ screens)
    "takeover": "off",        # off | pause: your mouse on the work screen pauses the agent
    "confirm": "off",         # off | all: a real click before every action
    "ask_submit": "0",        # office VM: 1 = saved jobs ask before Save/Submit on a web page (your own PC always asks)
    "dry_run": "0",           # 1: describe actions, do nothing
    "hud": "1",               # the status strip on the work screen
    "ghost": "1",             # the agent's cursor marker
    "cooldown": "0",          # seconds of rest before each action (GPU heat)
    "idle_s": "0.7",          # how long you must be idle before the agent borrows the real mouse/keyboard
    "url_type_s": "0",        # per-character delay when typing URLs (demo videos)
    "url": "http://127.0.0.1:8090",  # the local vision server
    "rules": "1",             # 1: simple requests (screen_do) and exact name matches skip the models
    "brain": "claude",        # colleague planner: claude | glimmer | qwen
    "glimmer_url": "http://127.0.0.1:8080",  # set your Glimmer/llama-server URL in the panel
    "voice_hotkey": "ctrl+alt+space",
    "share_screenshots": "0",  # 1: screen_shot may send the agent window's picture to the planner (off: pixels stay local)
}


def path() -> str:
    custom = os.environ.get("LOCAL_SCREEN_SETTINGS", "")
    if custom:
        return custom
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser(
        "~" if os.name == "nt" else "~/.config")
    return os.path.join(base, "ground-control", "settings.json")


class _Cache:  # one instance; holds the parsed file and its mtime
    mtime = None
    data: dict = {}


def load() -> dict:
    """The settings file as a dict (empty when missing or unreadable; the server then uses defaults)."""
    p = path()
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        _Cache.mtime, _Cache.data = None, {}
        return {}
    if mtime != _Cache.mtime:
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            _Cache.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _Cache.data = {}
        _Cache.mtime = mtime
    return _Cache.data


def get(name: str) -> str:
    env = os.environ.get("LOCAL_SCREEN_" + name.upper(), "")
    if env:
        return env
    value = load().get(name)
    if value is not None and str(value) != "":
        return str(value)
    return DEFAULTS[name]


def save(values: dict) -> str:
    """Write the settings atomically (temp file + replace). Unknown keys are dropped. Returns the path."""
    clean = {k: str(v) for k, v in values.items() if k in DEFAULTS}
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=1)
    os.replace(tmp, p)
    return p
