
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
    regions = sorted({r["region"] for r in s}); products = sorted({r["product"] for r in s})
    rev = {}
    for r in s:
        k = (r["region"], r["product"]); rev[k] = rev.get(k, 0) + int(r["units"]) * float(r["price"])
    v = gcwork.values(f"{T}/out/pivot.xlsx")["Pivot"]
    hdr = [str(x) if x is not None else "" for x in v[0]]
    ok = True
    for row in v[1:]:
        if row and row[0] in regions:
            for p in products:
                if p in hdr and not near(row[hdr.index(p)], rev.get((row[0], p), 0)):
                    ok = False
            t = [x for x in hdr if x.strip().lower() == "total"]
            if not t or not near(row[hdr.index(t[0])], sum(rev.get((row[0], p), 0) for p in products)):
                ok = False
    seen = [r[0] for r in v[1:] if r and r[0] in regions]
    verdict(ok and seen == regions and all(p in hdr for p in products), f"regions {seen}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
