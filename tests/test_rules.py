"""Offline checks for server/rules.py. Run: python tests/test_rules.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import rules  # noqa: E402

CASES = [
    ("open notepad", {"action": "open_app", "app": "notepad"}),
    ("Launch Excel", {"action": "open_app", "app": "Excel"}),
    ("go to example.com", {"action": "browse", "text": "https://example.com"}),
    ("open https://www.nps.gov/stli", {"action": "browse", "text": "https://www.nps.gov/stli"}),
    ("go to settings", None),
    ("press ctrl+s", {"action": "key", "keys": "ctrl+s"}),
    ("press Enter", {"action": "key", "keys": "enter"}),
    ("press ctrl + shift + t", {"action": "key", "keys": "ctrl+shift+t"}),
    ("type 'hello world'", {"action": "type", "text": "hello world"}),
    ("type hello", None),
    ("click the Save button", {"action": "click", "target": "the Save button"}),
    ("press the OK button", {"action": "click", "target": "the OK button"}),
    ("double-click Report.docx", {"action": "double_click", "target": "Report.docx"}),
    ("switch to Outlook", {"action": "switch", "text": "Outlook"}),
    ("scroll down", {"action": "scroll", "dy": -5}),
    ("scroll up 3", {"action": "scroll", "dy": 3}),
    ("wait 2 seconds", {"action": "wait", "seconds": 2.0}),
    ("book me a table for two at 7", None),
    ("", None),
]
ELEMENTS = [{"name": "Save"}, {"name": "Save As"}, {"name": "Cancel"}, {"name": "Search box"}, {"name": "OK"},
            {"name": "OK"}, {"name": "Settings and more"}]
MATCHES = [("the Save button", 0), ("save", 0), ("cancel", 2), ("search", 3), ("the search box", 3),
           ("OK", None), ("Settings", 6), ("Sa", None), ("Print", None)]


def main() -> int:
    bad = 0
    for text, want in CASES:
        got = rules.parse(text)
        if got != want:
            bad += 1
            print(f"FAIL parse({text!r}) = {got!r}, want {want!r}")
    for what, want in MATCHES:
        got = rules.match_element(what, ELEMENTS)
        if got != want:
            bad += 1
            print(f"FAIL match({what!r}) = {got!r}, want {want!r}")
    print("PASS" if not bad else f"FAIL ({bad})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
