"""Offline checks for the settings file and the control panel. Run: python tests/test_config.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
TMP = tempfile.mkdtemp(prefix="gc-settings-")
os.environ["LOCAL_SCREEN_SETTINGS"] = os.path.join(TMP, "settings.json")
for k in [k for k in os.environ if k.startswith("LOCAL_SCREEN_") and k != "LOCAL_SCREEN_SETTINGS"]:
    del os.environ[k]
import gcconfig  # noqa: E402


def test_precedence():
    assert gcconfig.get("takeover") == "off", "default when no file"
    p = gcconfig.save({"takeover": "work", "dry_run": "1", "bogus": "x"})
    with open(p, encoding="utf-8") as f:
        assert "bogus" not in json.load(f), "unknown keys are dropped"
    assert gcconfig.get("takeover") == "work", "file beats default"
    os.environ["LOCAL_SCREEN_TAKEOVER"] = "on"
    assert gcconfig.get("takeover") == "on", "env beats file"
    os.environ["LOCAL_SCREEN_TAKEOVER"] = ""
    assert gcconfig.get("takeover") == "work", "empty env (as .mcp.json passes it) does not count"
    os.stat(p)
    gcconfig.save({"takeover": "off"})
    os.utime(p, (os.path.getatime(p), os.path.getmtime(p) + 2))  # force a new mtime even on coarse clocks
    assert gcconfig.get("takeover") == "off", "a changed file is re-read live"
    assert gcconfig.get("dry_run") == "0", "a key missing from the new file falls back to the default"


def test_panel():
    import tkinter as tk
    import panel
    root = tk.Tk()
    root.withdraw()
    p = panel.Panel(root)
    vals = p.values()
    assert set(vals) <= set(gcconfig.DEFAULTS), set(vals) - set(gcconfig.DEFAULTS)
    assert {"monitor", "takeover", "confirm", "dry_run", "rules", "brain", "glimmer_url", "url"} <= set(vals)
    p.vars["brain"].set("glimmer")
    p.vars["cooldown"].set("abc")
    p.save()
    assert "Not saved" in p.status.cget("text"), "non-numbers are refused"
    p.vars["cooldown"].set("2")
    p.save()
    assert "Saved" in p.status.cget("text")
    os.utime(gcconfig.path(), (0, os.path.getmtime(gcconfig.path()) + 4))
    assert gcconfig.get("brain") == "glimmer" and gcconfig.get("cooldown") == "2"
    assert panel._probe("ftp://x").startswith("not an http")
    root.destroy()


if __name__ == "__main__":
    for t in (test_precedence, test_panel):
        t()
        print("ok", t.__name__)
    print("PASS")
