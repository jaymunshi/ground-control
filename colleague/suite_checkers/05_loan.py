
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
    v = gcwork.values(f"{T}/out/loan.xlsx")
    pay = None; months = 0; last_bal = None
    for name, rws in v.items():
        p = find_label_value(rws, "Payment")
        pay = pay if pay is not None else p
        nums = [r for r in rws if r and isinstance(r[0], (int, float)) and 1 <= r[0] <= 360 and len(r) >= 5]
        if len(nums) >= 360:
            months = len(nums); last_bal = nums[-1][4]
    verdict(pay is not None and near(abs(pay), 1498.88, 0.02) and months == 360 and last_bal is not None
            and abs(last_bal) < 1 and has_formula(f"{T}/out/loan.xlsx"), f"pay={pay} months={months} last={last_bal}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
