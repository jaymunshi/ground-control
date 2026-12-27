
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
    import openpyxl
    src = rows("contacts.csv")
    want = sorted({r["email"].strip().lower() for r in src})
    ws = openpyxl.load_workbook(f"{T}/out/contacts_clean.xlsx", data_only=True).active
    data = [[c for c in r] for r in ws.iter_rows(values_only=True)]
    hdr = [str(h).strip().lower() for h in data[0]]
    e = hdr.index("email")
    got = [r[e] for r in data[1:] if r[e]]
    verdict(got == want and all(str(r[hdr.index("name")]) == str(r[hdr.index("name")]).strip() for r in data[1:]),
            f"got {len(got)} want {len(want)}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
