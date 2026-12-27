"""Office suite for the colleague: 10 tasks with fixed inputs and fixed checkers (ours, not the worker's).

  python suite.py make                 write the inputs to suite_inputs/ (deterministic, seed 7)
  python suite.py run [--only N ...]   run tasks one after another through colleague.run; results to suite_results.json

Each checker runs INSIDE the VM through run_script, recomputes the expected answer from the task's own inputs,
and prints "VERDICT PASS" or "VERDICT FAIL ...". {TID} is replaced by the task id.
Heavy: one VM checkpoint and one Claude worker per task. Run only when the laptop is otherwise idle.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
INPUTS = os.path.join(HERE, "suite_inputs")
CHECKERS = os.path.join(HERE, "suite_checkers")

COMMON = '''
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
    return "\\n".join(parts)
'''

TASKS = [
    {"name": "budget", "inputs": ["expenses.csv"],
     "prompt": "in/expenses.csv lists expenses (date, category, amount). Make out/budget.xlsx with a sheet named "
               "'Summary': one row per category (column A category, column B total as a SUMIF formula over a 'Data' "
               "sheet that holds the raw rows), and a final row labelled 'Total' with the grand total formula.",
     "check": '''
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
'''},
    {"name": "clean_contacts", "inputs": ["contacts.csv"],
     "prompt": "in/contacts.csv is messy: extra spaces, mixed-case emails, duplicate people (same email, any case). "
               "Make out/contacts_clean.xlsx with columns name, email, phone: names trimmed, emails trimmed and "
               "lowercase, one row per unique email (keep the first), sorted by email.",
     "check": '''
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
'''},
    {"name": "pivot", "inputs": ["sales.csv"],
     "prompt": "in/sales.csv has region, product, month, units, price. Make out/pivot.xlsx with a sheet 'Pivot': "
               "regions down column A (sorted), products across row 1 (sorted), each cell = revenue (units*price) "
               "for that region and product, plus a 'Total' column at the right.",
     "check": '''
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
'''},
    {"name": "memo", "inputs": ["sales.csv"],
     "prompt": "From in/sales.csv write out/memo.docx: title 'Sales Memo', one paragraph stating total revenue "
               "(units*price summed, formatted like 123,456.78) and naming the top region by revenue, and a table "
               "of revenue by region.",
     "check": '''
s = rows("sales.csv")
tot = sum(int(r["units"]) * float(r["price"]) for r in s)
byr = {}
for r in s:
    byr[r["region"]] = byr.get(r["region"], 0) + int(r["units"]) * float(r["price"])
top = max(byr, key=byr.get)
txt = docx_text(f"{T}/out/memo.docx")
verdict("Sales Memo" in txt and f"{tot:,.2f}" in txt and top in txt and all(k in txt for k in byr),
        f"want total {tot:,.2f}, top {top}")
'''},
    {"name": "loan", "inputs": [],
     "prompt": "Make out/loan.xlsx: an amortization schedule for a 250,000 loan at 6% yearly interest, 30 years, "
               "monthly payments. Put inputs in labelled cells, the monthly payment as a PMT formula labelled "
               "'Payment', and a 360-row schedule (month, payment, interest, principal, balance) using formulas.",
     "check": '''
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
'''},
    {"name": "join", "inputs": ["orders.csv", "customers.csv"],
     "prompt": "Join in/orders.csv with in/customers.csv on customer_id. Make out/orders_joined.xlsx with every "
               "order and the customer's name and city added (columns order_id, customer_id, name, city, amount), "
               "sorted by order_id.",
     "check": '''
import openpyxl
o = rows("orders.csv"); c = {r["customer_id"]: r for r in rows("customers.csv")}
ws = openpyxl.load_workbook(f"{T}/out/orders_joined.xlsx", data_only=True).active
d = list(ws.iter_rows(values_only=True)); h = [str(x).strip().lower() for x in d[0]]
got = {str(r[h.index("order_id")]): r for r in d[1:] if r[0] is not None}
ok = len(got) == len(o) and all(got[r["order_id"]][h.index("name")] == c[r["customer_id"]]["name"]
                                 and got[r["order_id"]][h.index("city")] == c[r["customer_id"]]["city"] for r in o)
verdict(ok, f"rows {len(got)} want {len(o)}")
'''},
    {"name": "chart", "inputs": ["monthly.csv"],
     "prompt": "Make out/chart.xlsx from in/monthly.csv (month, revenue): the data on a sheet and a column chart "
               "of revenue by month titled 'Revenue by month'.",
     "check": '''
z = zipfile.ZipFile(f"{T}/out/chart.xlsx")
charts = [n for n in z.namelist() if n.startswith("xl/charts/chart")]
xml = z.read(charts[0]).decode("utf-8", "replace") if charts else ""
verdict(bool(charts) and "Revenue by month" in xml and ("barChart" in xml), f"charts={charts}")
'''},
    {"name": "grades", "inputs": ["grades.csv"],
     "prompt": "in/grades.csv has student, hw, midterm, final. Make out/grades.xlsx with a weighted score formula "
               "(hw 20%, midterm 30%, final 50%) in a column 'score' and a letter in column 'letter' by IF formula: "
               "A >= 90, B >= 80, C >= 70, D >= 60, else F.",
     "check": '''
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
'''},
    {"name": "invoice", "inputs": ["items.csv"],
     "prompt": "Write out/invoice.docx from in/items.csv (item, qty, unit_price): heading 'Invoice', a table with "
               "columns Item, Qty, Unit price, Line total (one row per item), then 'Subtotal', 'Tax (8%)' and "
               "'Total' lines with amounts to 2 decimals.",
     "check": '''
it = rows("items.csv")
sub = sum(int(r["qty"]) * float(r["unit_price"]) for r in it)
txt = docx_text(f"{T}/out/invoice.docx")
verdict("Invoice" in txt and all(r["item"] in txt for r in it) and f"{sub:.2f}" in txt.replace(",", "")
        and f"{sub*1.08:.2f}" in txt.replace(",", ""), f"sub {sub:.2f} total {sub*1.08:.2f}")
'''},
    {"name": "pdf_report", "inputs": ["monthly.csv"],
     "prompt": "Make out/report.xlsx with in/monthly.csv data and a 'Total' row (SUM formula), then export it to "
               "out/report.pdf.",
     "check": '''
m = rows("monthly.csv")
v = list(gcwork.values(f"{T}/out/report.xlsx").values())[0]
tot = find_label_value(v, "Total")
pdf = f"{T}/out/report.pdf"
okpdf = os.path.exists(pdf) and open(pdf, "rb").read(5) == b"%PDF-"
verdict(okpdf and near(tot, sum(float(r["revenue"]) for r in m)), f"pdf={okpdf} total={tot}")
'''},
]


def _write(name: str, header: list[str], data: list[list]) -> None:
    with open(os.path.join(INPUTS, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(data)


def make() -> None:
    rnd = random.Random(7)
    os.makedirs(INPUTS, exist_ok=True)
    os.makedirs(CHECKERS, exist_ok=True)
    cats = ["Rent", "Food", "Travel", "Software", "Utilities"]
    _write("expenses.csv", ["date", "category", "amount"],
           [[f"2026-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}", rnd.choice(cats), round(rnd.uniform(5, 900), 2)]
            for _ in range(60)])
    people = [("Ana Ruiz", "ana@ex.com"), ("Bo Chen", "bo@ex.com"), ("Cy Patel", "cy@ex.com"), ("Di Kim", "di@ex.com"),
              ("Ed Moss", "ed@ex.com"), ("Fay Ito", "fay@ex.com")]
    cont = []
    for n, e in people * 2:
        cont.append([f"  {n} " if rnd.random() < .5 else n, f" {e.upper()}" if rnd.random() < .5 else e,
                     f"555-01{rnd.randint(10, 99)}"])
    rnd.shuffle(cont)
    _write("contacts.csv", ["name", "email", "phone"], cont)
    _write("sales.csv", ["region", "product", "month", "units", "price"],
           [[rnd.choice(["East", "West", "North", "South"]), rnd.choice(["Widget", "Gadget", "Gizmo"]),
             f"2026-{rnd.randint(7, 9):02d}", rnd.randint(1, 40), rnd.choice([9.99, 19.5, 24.0])] for _ in range(80)])
    _write("customers.csv", ["customer_id", "name", "city"],
           [[f"C{i}", n, rnd.choice(["Austin", "Boston", "Denver"])] for i, (n, _) in enumerate(people)])
    _write("orders.csv", ["order_id", "customer_id", "amount"],
           [[f"O{i:03d}", f"C{rnd.randint(0, 5)}", round(rnd.uniform(10, 500), 2)] for i in range(25)])
    _write("monthly.csv", ["month", "revenue"], [[f"2026-{m:02d}", round(rnd.uniform(1000, 9000), 2)] for m in range(1, 13)])
    _write("grades.csv", ["student", "hw", "midterm", "final"],
           [[f"S{i:02d}", rnd.randint(50, 100), rnd.randint(40, 100), rnd.randint(40, 100)] for i in range(15)])
    _write("items.csv", ["item", "qty", "unit_price"],
           [["Consulting hour", 12, 150.0], ["Workshop", 1, 1200.0], ["Travel", 1, 342.18], ["Licence", 3, 49.99]])
    for i, t in enumerate(TASKS, 1):
        with open(os.path.join(CHECKERS, f"{i:02d}_{t['name']}.py"), "w", encoding="utf-8") as f:
            f.write(COMMON + "try:\n" + "\n".join("    " + ln for ln in t["check"].strip().splitlines())
                    + "\nexcept Exception as exc:\n    verdict(False, f'{type(exc).__name__}: {exc}')\n")
    print(f"inputs in {INPUTS}, {len(TASKS)} checkers in {CHECKERS}")


def run(only: list[int] | None) -> None:
    sys.path.insert(0, HERE)
    import colleague
    out = os.path.join(HERE, "suite_results.json")
    res = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
    for i, t in enumerate(TASKS, 1):
        if only and i not in only:
            continue
        files = [os.path.join(INPUTS, n) for n in t["inputs"]]
        chk = os.path.join(CHECKERS, f"{i:02d}_{t['name']}.py")
        st = colleague.run(t["prompt"], files, minutes=25, checker=chk)
        res[t["name"]] = {k: st.get(k) for k in ("id", "status", "reason", "minutes")}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        print(f"{i:02d} {t['name']:15} {st['status']}  {st.get('minutes')} min  {st.get('reason', '')[:80]}")
    n = sum(1 for v in res.values() if v["status"] == "PASS")
    print(f"SCORE {n}/{len(res)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["make", "run"])
    ap.add_argument("--only", type=int, nargs="*")
    a = ap.parse_args()
    make() if a.cmd == "make" else run(a.only)
