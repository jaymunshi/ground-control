"""Offline checks of saved jobs: no windows. Run: python tests/test_jobs.py"""
import os
import sys
import tempfile

TMP = tempfile.TemporaryDirectory()
os.environ["APPDATA"] = TMP.name
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
import jobs  # noqa: E402

WIN = {"exe": "x.exe", "title": "Report 2026-12"}


def record(*steps):
    jobs.REC.update(name="t", steps=[])
    for action, args, target in steps:
        jobs.add(action, args, target, WIN, WIN)
    return jobs.REC["steps"]


def test_round_trip():
    steps = record(("type", {"text": "Total 2026-12 {x}"}, {"name": "Memo", "type": "Edit", "id": "a"}),
                   ("click", {}, {"name": "Save 2026-12", "type": "Button"}))
    job, bad = jobs.build("Month end", steps, {"month": "2026-12"}, "Saved 2026-12")
    assert not bad, bad
    assert job["steps"][0]["text"] == "Total {month} {{x}}"
    assert jobs.save(job).startswith(TMP.name), "tests must not touch the real settings folder"
    back, bad = jobs.load("month END")
    assert back == job and not bad
    done, check, bad = jobs.ready(back, {"month": "2027-01"})
    assert not bad and done[0]["text"] == "Total 2027-01 {x}" and check == "Saved 2027-01"
    assert done[1]["target"]["name"] == "Save 2027-01" and done[1]["window"]["title"] == "Report 2027-01"


def test_values_must_fit():
    job, _ = jobs.build("t", record(("type", {"text": "abc"}, None)), {"a": "abc"})
    assert "missing values: a" in jobs.ready(job, {})[2]
    assert "unknown values: b" in jobs.ready(job, {"a": 1, "b": 2})[2]
    assert "do not appear" in jobs.build("t", record(("type", {"text": "abc"}, None)), {"a": "zzz"})[1]


def test_refused():
    assert jobs.build("t", [])[1]
    assert "no name" in jobs.build("t", record(("click", {}, {"name": "", "type": "Button"})))[1]
    assert "cannot be replayed" in jobs.build("t", record(("click_xy", {"x": 0.5}, None)))[1]
    assert jobs.file_of("../evil") is None and jobs.file_of("a/b") is None and jobs.load("..\\x")[1]


def test_password_is_never_kept():
    s = record(("type", {"text": "hunter2"}, {"name": "Password", "type": "Edit", "password": True}))
    assert "hunter2" not in str(s) and s[0]["secret"]


def test_check_box():
    s = record(("click", {}, {"name": "News", "type": "CheckBox", "state": " [ ]"}))
    t = jobs.build("t", s)[0]["steps"][0]["target"]
    assert not jobs.already(t, {"state": " [ ]"}) and jobs.already(t, {"state": " [x]"})
    assert not jobs.already({"name": "Save", "type": "Button"}, {"state": ""})


def test_match():
    e = [{"name": "Save", "type": "Button", "id": "1"}, {"name": "Save", "type": "Button", "id": "2"},
         {"name": "Open", "type": "Button", "id": "3"}]
    assert jobs.match({"name": "Open", "type": "Button", "id": "other"}, e)[0] == 2
    assert jobs.match({"name": "Save", "type": "Button", "id": "2"}, e)[0] == 1
    assert jobs.match({"name": "Save", "type": "Button", "id": ""}, e)[0] is None, "two matches: never guess"
    assert jobs.match({"name": "Save as", "type": "Button", "id": ""}, e)[0] is None, "renamed: never guess"


def test_writes():
    assert jobs.WRITES.search("Save contact") and jobs.WRITES.search("Submit") and not jobs.WRITES.search("Saved views")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all jobs tests passed")
