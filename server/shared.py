"""Small pieces that the server (screen_server.py) and the platform code (host_win.py, host_x11.py) both need."""
from __future__ import annotations

import re

import gcconfig
import guard



def _setting_float(name: str) -> float:
    try:
        return float(gcconfig.get(name))
    except ValueError:
        return 0.0


def _work_monitor() -> dict:
    """The pinned work screen. Raises guard.PinError if it is not set (with 2+ monitors) or not found."""
    return guard.work_monitor()
EXPECT: dict = {}   # in a replay: the recorded window an open step ended on, so the splash wait can end early
JOB_WAIT_S = 10.0    # how long a replayed step waits for its window and control


def _plain_title(title: str) -> str:
    """A window title without the parts that vary between runs (unsaved marks, Edge's tab count and profile)."""
    t = re.sub(r" and \d+ more pages?| - (Personal|Work|Profile \d+) - Microsoft.*Edge$", "", title)
    t = re.sub(r"\b(Untitled|Document|Book|Presentation)( ?)\d+", r"\1", t)   # new windows are numbered
    return re.sub(r"^[*\u2022\s]+|[*\s]+$", "", t)


def _xy(mon: dict, fx: float, fy: float) -> tuple[int, int]:
    """A 0-1 fraction of the work screen as a pixel that is always inside it."""
    return (mon["left"] + min(int(fx * mon["width"]), mon["width"] - 1),
            mon["top"] + min(int(fy * mon["height"]), mon["height"] - 1))
