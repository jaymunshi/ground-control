"""Learn once, replay fast: jobs saved as plain steps and replayed with no model call.

A job is one readable JSON file: steps (action + the control's name and type), named blanks such as {month}, and
an optional final check. It holds steps only, never code. Screen work stays in screen_server.py; the functions
here are pure apart from reading and writing the job file, so tests/test_jobs.py checks them offline.
"""
from __future__ import annotations

import json
import os
import re
import time

import gcconfig

NOT_REPLAYABLE = ("click_xy", "drag")           # a position means nothing once the window moves
ARGS = ("text", "keys", "app", "dy", "seconds")
NAME = re.compile(r"[a-z0-9][a-z0-9 _-]{0,59}", re.I)
BLANK = re.compile(r"\{([a-z][a-z0-9_]*)\}")
# In a web page these change someone's records: on the user's own PC they ask for a click on Allow at every replay
WRITES = re.compile(r"^(save|submit|update|create|add|post|publish|apply|confirm|approve|import|merge|convert)\b", re.I)

REC: dict = {"name": None, "steps": []}         # the job being recorded, if any


def folder() -> str:
    return os.path.join(os.path.dirname(gcconfig.path()), "jobs")


def file_of(name: str) -> str | None:
    n = name.strip()
    return os.path.join(folder(), re.sub(r"\s+", "-", n.lower()) + ".json") if NAME.fullmatch(n) else None


def add(action: str, args: dict, target: dict | None, window: dict, after: dict) -> None:
    """Record one step that worked. Text for a password field is never kept."""
    if REC["name"] is None or action == "resume":
        return
    step = {"action": action, **{k: args[k] for k in ARGS if args.get(k) is not None}}
    if target:
        step["target"] = {k: target.get(k, "") for k in ("name", "type", "id")}
        if target.get("type") == "CheckBox" and action == "click" and target.get("state"):
            step["target"]["was"] = target["state"].strip()   # so a replay never unticks a box that is already right
        if target.get("password") and action == "type":
            step["text"] = ""
            step["secret"] = True
    REC["steps"].append({**step, "window": window, "after": after})


def _swap(value, blanks: dict):
    """Replace each blank's recorded value with {blank}, longest value first."""
    if isinstance(value, str):
        value = value.replace("{", "{{").replace("}", "}}")
        for key, old in sorted(blanks.items(), key=lambda kv: -len(kv[1])):
            value = value.replace(old, "{" + key + "}")
        return value
    if isinstance(value, dict):
        return {k: (v if k in ("action", "type", "id", "exe", "was") else _swap(v, blanks)) for k, v in value.items()}
    return value


def fill(value, values: dict):
    """The opposite of _swap: put the values in."""
    if isinstance(value, str):
        return re.sub(r"\{\{|\}\}|\{([a-z][a-z0-9_]*)\}",
                      lambda m: str(values[m[1]]) if m[1] else m[0][0], value)
    if isinstance(value, dict):
        return {k: fill(v, values) for k, v in value.items()}
    return value


def build(name: str, steps: list[dict], blanks: dict | None = None, check: str | None = None) -> tuple[dict, str | None]:
    """The job to save, or why it cannot be saved."""
    blanks = {k: str(v) for k, v in (blanks or {}).items()}
    if not steps:
        return {}, "nothing was recorded"
    bad = sorted({s["action"] for s in steps if s["action"] in NOT_REPLAYABLE})
    if bad:
        return {}, f"{', '.join(bad)} cannot be replayed: record the job again using named controls"
    nameless = [i for i, s in enumerate(steps, 1) if (s["action"] in ("click", "double_click") or "target" in s)
                and not (s.get("target") or {}).get("name")]
    if nameless:
        return {}, f"step {nameless[0]} used a control with no name, so a replay could not find it; record it another way"
    for key, old in blanks.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key) or not old:
            return {}, f"blank {key!r} needs a lower-case name and the value used while recording"
    # a blank is a whole value, so it is swapped in typed text, names, addresses and titles alike
    out = [_swap(s, blanks) for s in steps]
    done = _swap(check, blanks) if check else None
    used = set(blanks_in(out)) | set(blanks_in(done))
    unused = sorted(set(blanks) - used)
    if unused:
        return {}, f"these values do not appear in any step: {', '.join(unused)}"
    return {"name": name.strip(), "version": 1, "saved": time.strftime("%Y-%m-%d %H:%M"), "blanks": blanks,
            "check": done, "steps": out}, None


def blanks_in(value) -> list[str]:
    if isinstance(value, str):
        return BLANK.findall(value.replace("{{", "").replace("}}", ""))
    if isinstance(value, dict):
        value = list(value.values())
    return [b for v in value for b in blanks_in(v)] if isinstance(value, list) else []


def save(job: dict) -> str:
    os.makedirs(folder(), exist_ok=True)
    path = file_of(job["name"])
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(job, f, indent=1, ensure_ascii=False)
    os.replace(path + ".tmp", path)
    return path


def load(name: str) -> tuple[dict | None, str | None]:
    path = file_of(name)
    if not path or not os.path.isfile(path):
        return None, f"no saved job named {name!r}; saved jobs: {', '.join(names()) or '(none)'}"
    try:
        with open(path, encoding="utf-8") as f:
            job = json.load(f)
        if job.get("version") != 1 or not isinstance(job["steps"], list) or not all(s["action"] for s in job["steps"]):
            raise ValueError("unknown format")
        return job, None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, f"the job file could not be read ({exc})"


def names() -> list[str]:
    try:
        return sorted(f[:-5] for f in os.listdir(folder()) if f.endswith(".json"))
    except OSError:
        return []


def ready(job: dict, values: dict | None) -> tuple[list[dict], str | None, str | None]:
    """(steps with values filled in, filled check, problem)."""
    values = {k: str(v) for k, v in (values or {}).items()}
    missing, extra = sorted(set(job["blanks"]) - set(values)), sorted(set(values) - set(job["blanks"]))
    if missing or extra:
        return [], None, "; ".join(filter(None, [
            f"missing values: {', '.join(missing)}" if missing else "",
            f"unknown values: {', '.join(extra)}" if extra else ""]))
    return [fill(s, values) for s in job["steps"]], fill(job.get("check"), values), None


def line(step: dict) -> str:
    """One step in plain words, for the Allow box and replies."""
    t = step.get("target") or {}
    what = {"click": t.get("name"), "double_click": t.get("name"), "key": step.get("keys"),
            "type": "(you type this)" if step.get("secret") else repr(step.get("text", "")[:40]),
            "open_app": " ".join(filter(None, [step.get("app"), step.get("text")])),
            "browse": step.get("text") or step.get("app"), "switch": step.get("text") or step.get("app"),
            "scroll": step.get("dy"), "wait": step.get("seconds")}.get(step["action"], "")
    into = f" into {t['name']}" if step["action"] == "type" and t.get("name") else ""
    return f"{step['action']} {what}{into}".strip()[:90]


def already(target: dict, element: dict) -> bool:
    """A check box that is no longer as it was before the recorded click: it already has the wanted tick."""
    return bool(target.get("was")) and element.get("state", "").strip() not in ("", target["was"])


def match(target: dict, elements: list[dict]) -> tuple[int | None, str]:
    """The one element that is this control: name, type and id, else name and type. Never a guess."""
    same = [i for i, e in enumerate(elements) if e["name"] == target["name"] and e["type"] == target["type"]]
    if len(same) > 1 and target.get("id"):
        exact = [i for i in same if elements[i].get("id") == target["id"]]
        same = exact if len(exact) == 1 else same
    if len(same) == 1:
        return same[0], ""
    return None, f"{len(same)} controls match {target['type']} '{target['name']}'" if same else \
        f"no {target['type']} named '{target['name']}'"
