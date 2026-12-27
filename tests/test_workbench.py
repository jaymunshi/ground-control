"""Offline test of server/workbench.py with a temporary work folder and the host's Python."""
import base64
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "server"))
tmp = tempfile.mkdtemp()
os.environ["LOCAL_SCREEN_WORK"] = tmp
os.environ["LOCAL_SCREEN_WORK_PY"] = sys.executable
import workbench  # noqa: E402


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self, **_kw):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


m = FakeMCP()
stopped = {"v": None}
workbench.register(m, lambda: stopped["v"])
t = m.tools
assert set(t) == {"run_script", "file_put", "file_get", "file_list"}, t
assert t["file_put"]("in/a.txt", text="hello").startswith("DONE")
assert t["file_get"]("in/a.txt") == "hello"
assert t["file_put"]("../escape.txt", text="x").startswith("NOT DONE")
assert t["file_put"]("C:/x.txt", text="x").startswith("NOT DONE")
assert t["file_get"]("..\\..\\Windows\\win.ini").startswith("NOT DONE")
assert t["file_put"]("b.bin", base64_data=base64.b64encode(b"\x00\x01").decode()).startswith("DONE")
assert base64.b64decode(t["file_get"]("b.bin", as_base64=True)) == b"\x00\x01"
assert "in" in t["file_list"]() and "a.txt" in t["file_list"]()
# a file larger than one piece comes back whole when read in pieces (12-25: a 519 KB PDF overflowed one response)
big = os.urandom(workbench.CHUNK * 2 + 1234)
assert t["file_put"]("big.bin", base64_data=base64.b64encode(big).decode()).startswith("DONE")
pieces = [base64.b64decode(t["file_get"]("big.bin", as_base64=True, offset=o, length=workbench.CHUNK))
          for o in range(0, len(big), workbench.CHUNK)]
assert b"".join(pieces) == big and len(pieces) == 3
assert len(base64.b64decode(t["file_get"]("big.bin", as_base64=True, offset=0, length=10**9))) == workbench.CHUNK
r = t["run_script"]("print(open('in/a.txt').read().upper())")
assert r.startswith("exit 0") and "HELLO" in r, r
r = t["run_script"]("import time; time.sleep(30)", seconds=5)
assert "past 5 s" in r, r
stopped["v"] = "STOPPED: the user pressed Ctrl+Alt+Q"
assert t["run_script"]("print(1)").startswith("STOPPED")
print("workbench offline tests passed")
