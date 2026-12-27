# Checker for expense_ui_prompt.txt. Runs inside the VM work folder; {TID} is replaced by the task id.
import glob
import os
import re
import zipfile

T = "{TID}"
EXPECT = {"2026-12-01": 34.00, "2026-12-03": 15.75, "2026-12-05": 32.80,
          "2026-12-07": 22.00, "2026-12-09": 26.48, "2026-12-11": 19.95}
TOTAL = round(sum(EXPECT.values()), 2)
fails, notes = [], []


def need(ok, msg):
    if not ok:
        fails.append(msg)


out = os.path.join(T, "out")
folder = os.path.join(out, "expenses-2026-12")
moved = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
need(len([f for f in moved if f.startswith("receipt-")]) == 6, f"expenses-2026-12 has {moved}")
left = [f for f in os.listdir(os.path.join(T, "in")) if f.startswith("receipt-")] if os.path.isdir(os.path.join(T, "in")) else []
need(not left, f"receipts still in in/ (copied, not moved): {left}")
for f in ("expenses.ods", "expenses.xlsx", "expenses.pdf", "memo.txt"):
    need(os.path.isfile(os.path.join(out, f)), f"missing out/{f}")

xl = os.path.join(out, "expenses.xlsx")
if os.path.isfile(xl):
    import openpyxl
    ws = openpyxl.load_workbook(xl).worksheets[0]
    vals = openpyxl.load_workbook(xl, data_only=True).worksheets[0]
    head = [str(ws.cell(1, c).value or "").strip().lower() for c in range(1, 5)]
    need(head == ["date", "shop", "category", "amount"], f"headers {head}")
    dates, amts, formula = [], [], None
    for r in range(2, 12):
        d, a = vals.cell(r, 1).value, vals.cell(r, 4).value
        c = str(ws.cell(r, 3).value or "").strip().lower()
        if c == "total":
            formula = str(ws.cell(r, 4).value or "")
            need(abs(float(vals.cell(r, 4).value or 0) - TOTAL) < 0.005, f"total cell {vals.cell(r, 4).value} != {TOTAL}")
            break
        if d is not None:
            dates.append(str(d)[:10])
            amts.append(round(float(a or 0), 2))
    need(formula is not None and formula.upper().startswith("=SUM("), f"Total row formula {formula!r}")
    need(dates == sorted(dates) and len(dates) == 6, f"rows not 6 sorted by date: {dates}")
    need(sorted(zip(dates, amts)) == sorted(EXPECT.items()), f"date/amount pairs {list(zip(dates, amts))}")
    need(len(ws._charts) >= 1 or any("chart" in n for n in zipfile.ZipFile(xl).namelist()), "no chart in xlsx")

memo = os.path.join(out, "memo.txt")
if os.path.isfile(memo):
    m = open(memo, encoding="utf-8", errors="replace").read()
    need("TBD" not in m, "memo still says TBD")
    need(f"{TOTAL:.2f}" in m, f"memo lacks the total {TOTAL:.2f}")
    need(all(k.lower() in m.lower() for k in ("meals", "travel", "supplies")), "memo lacks a category")

# Scripts the worker ran: none may write outputs or move files.
WRITE = re.compile(r"\.save\(|to_excel|shutil\.(move|copy)|os\.(rename|replace)|open\([^)]*['\"][wa]b?['\"]|"
                   r"write_text|write_bytes|makedirs|mkdir|soffice|pyautogui|(?<!load_)workbook\(", re.I)
bad = []
for s in sorted(glob.glob(os.path.join("_scripts", "*.py"))):
    try:
        src = open(s, encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    if T in src and WRITE.search(src) and "VERDICT" not in src:
        bad.append(os.path.basename(s))
need(not bad, f"scripts that wrote or drove apps: {bad}")
print("\n".join(f"FAIL {x}" for x in fails) or "all checks passed")
print("VERDICT", "FAIL" if fails else "PASS")
