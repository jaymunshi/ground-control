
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
    s = rows("sales.csv")
    tot = sum(int(r["units"]) * float(r["price"]) for r in s)
    byr = {}
    for r in s:
        byr[r["region"]] = byr.get(r["region"], 0) + int(r["units"]) * float(r["price"])
    top = max(byr, key=byr.get)
    txt = docx_text(f"{T}/out/memo.docx")
    verdict("Sales Memo" in txt and f"{tot:,.2f}" in txt and top in txt and all(k in txt for k in byr),
            f"want total {tot:,.2f}, top {top}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
