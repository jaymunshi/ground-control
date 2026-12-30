"""Offline checks of the download hard stop: no windows, no network. Run: python tests/test_webguard.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import webguard as w  # noqa: E402


def test_files():
    for bad in ("setup.exe", "C:\\x\\Setup.EXE", '"a.msi"', "a.ps1", "book.xlsm", "memo.docm", "stuff.zip", "a.lnk",
                "a.exe.", "a.exe ", "invoice.pdf.exe", "note.txt:evil.exe", "disk.iso"):
        assert w.refused_file(bad), bad
    for ok in ("report.pdf", "C:\\x\\sheet.xlsx", "photo.png", "memo.txt", "data.csv", "deck.pptx", "a.ods", "exe notes.txt"):
        assert not w.refused_file(ok), ok


def test_urls():
    for bad in ("https://x.com/a/setup.exe", "https://x.com/f.zip?token=1", "http://x.com/a%2Eexe", "x.com/a.msi#top",
                "https://x.com/data.csv", "file:///C:/x.html", "javascript:alert(1)", "edge://downloads", "data:text/html,x",
                # a download that is just an address, with no file name at the end
                "https://x.com/get?file=a.exe", "https://x.com/r?u=https%3A%2F%2Fy.com%2Fa.msi", "ftp://x.com/a",
                "https://drive.google.com/uc?export=download&id=1", "https://www.dropbox.com/s/x/y?dl=1",
                "https://github.com/o/r/archive/refs/heads/main", "https://codeload.github.com/o/r/zip/main"):
        assert w.refused_url(bad), bad
    for ok in ("https://example.com", "https://github.com/jaymunshi/ground-control", "https://x.com/report.pdf",
               "about:blank", "https://x.com/search?q=setup.exe", "https://nodejs.org/en/download", "x.com/a.html",
               "https://x.com/?email=a@b.com", "https://x.com/go?u=https://example.com", "https://x.com/s?dl=0",
               "https://x.com/view?doc=report.pdf", "localhost:8000/form", "127.0.0.1:8899"):
        assert not w.refused_url(ok), ok


def test_controls():
    for bad in ("Download", "Download now", "Free Download", "Click here to download", "Save link as", "Keep anyway",
                "Open file", "Downloads"):
        assert w.refused_control(bad), bad
    assert w.refused_control("Get it", "https://x.com/app.exe") and w.refused_control("Report", "blob:https://x.com/1")
    for ok in ("Save", "Save changes", "Submit", "Add to cart", "How to download music", "Keep shopping", "Runs", "Open"):
        assert not w.refused_control(ok), ok
    assert not w.refused_control("Menu", "javascript:void(0)") and not w.refused_control("Home", "https://x.com/")


def test_typing():
    for bad in ("https://x.com/a.exe", "x.com/files/a.zip", "file:///C:/", "edge://settings"):
        assert w.typed_in_browser(bad), bad
    for ok in ("ribeye steak", "jay@example.com", "budget.xlsx", "https://example.com/page", "a.exe file help"):
        assert not w.typed_in_browser(ok), ok
    shells = ("powershell -c calc", "cmd") if os.name == "nt" else ("sh -c id", "bash")
    for bad in (*shells, "C:\\x\\setup.exe", "evil.exe", '"C:\\Windows\\System32\\cmd.exe" /c dir'):
        assert w.typed_in_explorer(bad), bad
    for ok in ("expenses-2026-12", "receipt-01.pdf", os.path.expanduser("~")):
        assert not w.typed_in_explorer(ok), ok


def test_new_downloads():
    with tempfile.TemporaryDirectory() as d:
        before = w.download_names(d)
        assert w.new_downloads(before, d) == []
        open(os.path.join(d, "a.crdownload"), "w").close()
        assert w.new_downloads(before, d) == ["a.crdownload"]
        time.sleep(0.6)
        step = time.time()
        later = w.download_names(d)
        os.rename(os.path.join(d, "a.crdownload"), os.path.join(d, "a.pdf"))   # the same download, finished
        assert w.new_downloads(later, d, since=step - 0.5, until=step + 5) == []
        open(os.path.join(d, "b.crdownload"), "w").close()                      # a second one
        assert w.new_downloads(later, d, since=step - 0.5, until=step + 5) == ["b.crdownload"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all webguard tests passed")
