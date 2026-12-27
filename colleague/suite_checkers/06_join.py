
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
    o = rows("orders.csv"); c = {r["customer_id"]: r for r in rows("customers.csv")}
    ws = openpyxl.load_workbook(f"{T}/out/orders_joined.xlsx", data_only=True).active
    d = list(ws.iter_rows(values_only=True)); h = [str(x).strip().lower() for x in d[0]]
    got = {str(r[h.index("order_id")]): r for r in d[1:] if r[0] is not None}
    ok = len(got) == len(o) and all(got[r["order_id"]][h.index("name")] == c[r["customer_id"]]["name"]
                                     and got[r["order_id"]][h.index("city")] == c[r["customer_id"]]["city"] for r in o)
    verdict(ok, f"rows {len(got)} want {len(o)}")
except Exception as exc:
    verdict(False, f'{type(exc).__name__}: {exc}')
