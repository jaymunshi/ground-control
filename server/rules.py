"""Rules before the model: plain requests that map to one action with no planner or vision call.

parse(request) -> dict of screen_act arguments, or None when no rule matches (the caller falls back to
screen_look / screen_act). match_element(what, elements) -> the index of the one element whose name matches
`what`, or None when zero or several match (the caller then asks the vision model). Pure functions: no screen,
no network, so tests/test_rules.py checks them offline.
"""
from __future__ import annotations

import re

KEY_WORDS = {"enter", "tab", "esc", "escape", "space", "backspace", "up", "down", "left", "right", "home", "end",
             "pageup", "pagedown", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"}
MODIFIERS = ("ctrl", "alt", "shift", "win")
FILLER = re.compile(r"^(the|a|an)\s+|\s+(button|link|tab|box|field|menu|item|icon|checkbox)$", re.I)
DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?$", re.I)


def _url(text: str) -> str | None:
    t = text.strip().strip("'\"")
    if t.lower().startswith(("http://", "https://")):
        return t
    if DOMAIN.match(t):
        return "https://" + t
    return None


def _keys(text: str) -> str | None:
    combo = text.strip().lower().replace(" + ", "+").replace(" ", "")
    parts = combo.split("+")
    if not parts or not parts[-1]:
        return None
    if all(p in MODIFIERS for p in parts[:-1]) and (parts[-1] in KEY_WORDS or len(parts[-1]) == 1):
        return combo
    return None


def _open_or_browse(verb: str, rest: str) -> dict | None:
    url = _url(rest)
    if url:
        return {"action": "browse", "text": url}
    if verb in ("go to", "browse", "visit", "navigate to"):
        return None  # "go to settings" is a click, not an app: leave it to the planner
    return {"action": "open_app", "app": rest}


def _scroll(rest: str) -> dict | None:
    m = re.fullmatch(r"(up|down)(?:\s+(\d+))?", rest.strip().lower())
    if not m:
        return None
    amount = int(m.group(2) or 5)
    return {"action": "scroll", "dy": amount if m.group(1) == "up" else -amount}


VERBS = (  # (regex, builder); the first rule that builds an action wins
    (r"(open|launch|start|go to|browse|visit|navigate to)\s+(.+)", lambda m: _open_or_browse(m[1].lower(), m[2])),
    (r"(?:press|hit|key)\s+(.+)", lambda m: ({"action": "key", "keys": k} if (k := _keys(m[1])) else None)),
    (r"(?:type|enter)\s+[\"'](.+)[\"']", lambda m: {"action": "type", "text": m[1]}),
    (r"(?:click|press|tap)\s+(?:on\s+)?(.+)", lambda m: {"action": "click", "target": m[1]}),
    (r"double[- ]click\s+(?:on\s+)?(.+)", lambda m: {"action": "double_click", "target": m[1]}),
    (r"(?:switch to|focus)\s+(.+)", lambda m: {"action": "switch", "text": m[1]}),
    (r"scroll\s+(.+)", lambda m: _scroll(m[1])),
    (r"wait\s+(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds)?", lambda m: {"action": "wait", "seconds": float(m[1])}),
)


def parse(request: str) -> dict | None:
    """One action for a plain request, or None. Click targets come back as 'target' (a name to match)."""
    text = " ".join((request or "").split()).rstrip(".")
    if not text or len(text) > 300:
        return None
    if text.lower().startswith("double"):  # before the plain click rule
        m = re.fullmatch(VERBS[4][0], text, flags=re.I)
        return VERBS[4][1](m) if m else None
    for pattern, build in VERBS:
        m = re.fullmatch(pattern, text, flags=re.I)
        found = build(m) if m else None
        if found:  # a verb that does not fit ("press the OK button" is no key) falls through to the next rule
            return found
    return None


def _norm(name: str) -> str:
    n = " ".join(str(name).lower().split())
    prev = None
    while prev != n:
        prev, n = n, FILLER.sub("", n).strip()
    return n.strip("'\"")


def match_element(what: str, elements: list[dict]) -> int | None:
    """The index of the single element whose name equals `what` (case, articles and kind words ignored);
    if none equals it, the single one whose name starts with it. None when zero or several match."""
    want = _norm(what)
    if not want:
        return None
    names = [_norm(e.get("name", "")) for e in elements]
    exact = [i for i, n in enumerate(names) if n == want]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    prefix = [i for i, n in enumerate(names) if n.startswith(want) and len(want) >= 3]
    return prefix[0] if len(prefix) == 1 else None
