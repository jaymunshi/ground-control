"""Helpers for scripts run by the colleague inside the office VM (importable as `gcwork`).

recalc(path)   - recalculate every formula of an .xlsx/.ods with LibreOffice (headless, own profile) in place.
values(path)   - {sheet: [[value, ...], ...]} of a workbook after recalculation (a copy is recalculated).
to_pdf(path)   - export a document or workbook to PDF next to it; returns the PDF path.
check(name, ok, detail) / write_checks(path) - collect named checks and save them as JSON.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

SOFFICE = r"C:\Program Files\LibreOffice\program\soffice.exe"
PROFILE = r"C:\gc\lo_profile"
_XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="ODFRecalcMode" oor:op="fuse"><value>0</value></prop></item>
</oor:items>
"""
_CHECKS: list[dict] = []
FILTERS = {".xlsx": "xlsx:Calc MS Excel 2007 XML", ".ods": "ods", ".docx": "docx:MS Word 2007 XML", ".odt": "odt"}


def _profile() -> str:
    user = os.path.join(PROFILE, "user")
    xcu = os.path.join(user, "registrymodifications.xcu")
    if not os.path.exists(xcu):
        os.makedirs(user, exist_ok=True)
        with open(xcu, "w", encoding="utf-8") as f:
            f.write(_XCU)
    return "-env:UserInstallation=file:///" + PROFILE.replace("\\", "/")


def _convert(src: str, target: str, outdir: str, seconds: int = 120) -> str:
    r = subprocess.run([SOFFICE, _profile(), "--headless", "--norestore", "--nolockcheck",  # noqa: S603  fixed exe
                        "--convert-to", target, "--outdir", outdir, src],
                       capture_output=True, text=True, timeout=seconds, check=False)
    base = os.path.splitext(os.path.basename(src))[0]
    ext = "." + target.split(":")[0]
    out = os.path.join(outdir, base + ext)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError(f"LibreOffice convert failed ({r.returncode}): {r.stderr.strip()[:300]}")
    return out


def recalc(path: str) -> str:
    """Recalculate all formulas in place (the file keeps its format). Returns the path."""
    src = os.path.abspath(path)
    ext = os.path.splitext(src)[1].lower()
    if ext not in FILTERS:
        raise ValueError(f"recalc supports {sorted(FILTERS)}, not {ext}")
    with tempfile.TemporaryDirectory(dir=os.path.dirname(src)) as tmp:
        out = _convert(src, FILTERS[ext], tmp)
        shutil.move(out, src + ".recalc")
    os.replace(src + ".recalc", src)
    return src


def values(path: str) -> dict:
    """Cell values of every sheet after recalculation, from a recalculated copy (the file is not changed)."""
    import openpyxl
    src = os.path.abspath(path)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(src)) as tmp:
        copy = os.path.join(tmp, os.path.basename(src))
        shutil.copy2(src, copy)
        recalc(copy)
        wb = openpyxl.load_workbook(copy, data_only=True)
        res = {ws.title: [[c.value for c in row] for row in ws.iter_rows()] for ws in wb.worksheets}
        wb.close()
    return res


def to_pdf(path: str) -> str:
    src = os.path.abspath(path)
    return _convert(src, "pdf", os.path.dirname(src))


def check(name: str, ok: bool, detail: str = "") -> bool:
    _CHECKS.append({"name": name, "pass": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail else ""))
    return bool(ok)


def write_checks(path: str = "out/CHECKS.json") -> bool:
    ok = bool(_CHECKS) and all(c["pass"] for c in _CHECKS)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"pass": ok, "checks": _CHECKS}, f, indent=1)
    return ok
