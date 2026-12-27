
import csv, os, zipfile, gcwork
T = "{TID}"
def rows(name):
    with open(f"{T}/in/{name}", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))
def verdict(ok, why=""):
    print("VERDICT PASS" if ok else f"VERDICT FAIL {why}")
def near(a, b, tol=0.01):
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False
def has_formula(path):
    import openpyxl
    wb = openpyxl.load_workbook(path)
    return any(isinstance(c.value, str) and c.value.startswith("=") for ws in wb.worksheets for r in ws.iter_rows() for c in r)
def find_label_value(sheet_rows, label):
    for r in sheet_rows:
        for i, v in enumerate(r):
            if isinstance(v, str) and v.strip().lower() == label.lower():
                for w in r[i + 1:]:
                    if isinstance(w, (int, float)):
                        return w
    return None
def docx_text(path):
    import docx
    d = docx.Document(path)
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)
try:
    exp = rows("expenses.csv")
    want = {}
    for r in exp:
        want[r["category"]] = want.get(r["category"], 0) + float(r["amount"])
    p = f"{T}/out/budget.xlsx"
    v = gcwork.values(p)
    s = v.get("Summary", [])
    got = {r[0]: r[1] for r in s if r and isinstance(r[0], str) and isinstance(r[1], (int, float))}
    ok_cats = all(near(got.get(k), w) for k, w in want.items())
    total = find_label_value(s, "Total")
    verdict(ok_cats and near(total, sum(want.values())) and has_formula(p), f"cats={ok_cats} total={total}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
