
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
    g = rows("grades.csv")
    def letter(x):
        return "A" if x >= 90 else "B" if x >= 80 else "C" if x >= 70 else "D" if x >= 60 else "F"
    v = list(gcwork.values(f"{T}/out/grades.xlsx").values())[0]
    h = [str(x).strip().lower() if x is not None else "" for x in v[0]]
    got = {r[h.index("student")]: r for r in v[1:] if r and r[0]}
    ok = all(near(got[r["student"]][h.index("score")], 0.2*float(r["hw"])+0.3*float(r["midterm"])+0.5*float(r["final"]))
             and got[r["student"]][h.index("letter")] == letter(0.2*float(r["hw"])+0.3*float(r["midterm"])+0.5*float(r["final"]))
             for r in g)
    verdict(ok and has_formula(f"{T}/out/grades.xlsx"), f"students {len(got)}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
