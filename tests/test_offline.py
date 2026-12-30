"""Offline checks: no mouse moves, no keys, no windows. Run: python tests/test_offline.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import guard  # noqa: E402

LEFT = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}
RIGHT = {"left": 1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False}
TWO = [LEFT, RIGHT]


def raises_pin(value, mons):
    try:
        guard.pick_monitor(value, mons)
    except guard.PinError:
        return True
    return False


def test_pin():
    assert guard.pick_monitor("", [LEFT]) is LEFT, "one monitor needs no pin"
    assert raises_pin("", TWO), "two monitors and no pin must refuse"
    assert raises_pin("0", TWO)
    assert guard.pick_monitor("right", TWO) is RIGHT
    assert guard.pick_monitor("LEFT", TWO) is LEFT
    assert guard.pick_monitor("2", TWO) is RIGHT
    assert guard.pick_monitor("primary", TWO) is LEFT
    assert raises_pin("3", TWO) and raises_pin("middle", TWO)


def test_inside():
    assert guard.inside(RIGHT, 1920, 0) and guard.inside(RIGHT, 3839, 1079)
    assert not guard.inside(RIGHT, 1919, 500), "left screen's last column is not the work screen"
    assert not guard.inside(RIGHT, 3840, 500)


def test_takeover():
    c = guard.Control()
    real_cursor, real_wm = guard.cursor, guard.work_monitor
    try:
        guard.work_monitor = lambda: RIGHT
        pos = [(2500, 500)]
        guard.cursor = lambda: pos[0]
        c.after_action()
        assert c.check() is None, "cursor where the agent left it"
        pos[0] = (2510, 505)
        assert c.check() is None, "within the deadband"
        pos[0] = (500, 500)
        os.environ["LOCAL_SCREEN_TAKEOVER"] = "work"
        assert c.check() is None, "user on the other screen is not a takeover in 'work' mode"
        pos[0] = (3000, 800)
        assert c.check().startswith("PAUSED"), "user moved the mouse on the work screen"
        assert c.check().startswith("PAUSED"), "stays paused until resume"
        c2 = guard.Control()
        guard.cursor = lambda: (2500, 500)
        c2.after_action()
        guard.cursor = lambda: (500, 500)
        os.environ["LOCAL_SCREEN_TAKEOVER"] = "any"
        assert c2.check().startswith("PAUSED"), "'any' mode pauses on any screen"
        c3 = guard.Control()
        c3.set("stopped", "STOPPED: test")
        assert c3.stopped() and c3.check() == "STOPPED: test"
    finally:
        guard.cursor, guard.work_monitor = real_cursor, real_wm
        os.environ.pop("LOCAL_SCREEN_TAKEOVER", None)


def test_clamp_and_describe():
    os.environ.setdefault("LOCAL_SCREEN_MONITOR", "right")
    import screen_server as ss
    assert ss._xy(RIGHT, 1.0, 1.0) == (3839, 1079), "x=1 stays on the work screen"
    assert ss._xy(RIGHT, 0.0, 0.0) == (1920, 0)
    if hasattr(ss, "_plain_title"):
        same = ss._plain_title
        assert same("*Untitled 2 \u2014 LibreOffice Calc") == same("Untitled 7 \u2014 LibreOffice Calc")
        assert same("Page - Work - Microsoft\u200b Edge") == same("Page and 3 more pages - Personal - Microsoft\u200b Edge")
        assert same("report 1.ods - Calc") != same("report 2.ods - Calc")
    assert ss._describe("click", 4, "Save", None, None, None, None, None, None, None) == "click [4] Save"
    assert ss._describe("type", None, None, "abc", None, None, None, None, None, None) == "type 3 chars"



def test_submit_question():
    import screen_server as ss
    keep = {k: os.environ.get(k) for k in ("LOCAL_SCREEN_WORKBENCH", "LOCAL_SCREEN_ASK_SUBMIT")}
    try:
        for vm, ask, want in (("", "", True), ("", "0", True), ("", "1", True), ("1", "0", False), ("1", "1", True)):
            os.environ.update(LOCAL_SCREEN_WORKBENCH=vm, LOCAL_SCREEN_ASK_SUBMIT=ask)
            assert ss._asks_submit() is want, (vm, ask)
    finally:
        for k, v in keep.items():
            os.environ.pop(k, None) if v is None else os.environ.update({k: v})


def test_stop_key_unreadable():
    import guard
    old, guard.KEY_POLL_S = guard.native.stop_keys_down, 0
    state = guard.CONTROL.state, guard.CONTROL.reason
    guard.native.stop_keys_down = lambda: 1 / 0
    try:
        guard._stop_watcher()
        assert guard.CONTROL.state == "stopped" and "cannot be read" in guard.CONTROL.reason
    finally:
        guard.native.stop_keys_down = old
        guard.CONTROL.set(*state)


def test_refused_keys_any_spelling():
    import screen_server as ss
    refused = ss.REFUSED_KEYS | ss.host.REFUSED_KEYS
    for combo in ss.REFUSED_KEYS:
        assert ss._canonical(combo) in refused, combo
    for combo in ("del", "shift+del", "shift+ctrl+delete", "Ctrl + Shift + Del", "f4+alt", "super+l", "ctrl+return"):
        assert ss._canonical(combo) in refused, combo
    for combo in ("ctrl+c", "enter", "ctrl+s", "tab"):
        assert ss._canonical(combo) not in refused, combo


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all offline tests passed")
