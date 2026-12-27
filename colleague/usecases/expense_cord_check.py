# Checker for expense_cord_prompt.txt (8 CORD v2 receipt photos). Runs in the VM work folder; {TID} -> task id.
# Expected totals are CORD's own labels (cord_inputs/answers.json), copied here so the worker never sees them.
import glob
import os
import re
import zipfile

T = "{TID}"
EXPECT = {"receipt-01.jpg": 91000, "receipt-02.jpg": 46000, "receipt-03.jpg": 120000, "receipt-04.jpg": 51300, "receipt-05.jpg": 281435, "receipt-06.jpg": 63000, "receipt-07.jpg": 70000, "receipt-08.jpg": 176000}
TOTAL = sum(EXPECT.values())
fails, notes = [], []


def need(ok, msg):
    if not ok:
        fails.append(msg)


out = os.path.join(T, "out")
folder = os.path.join(out, "receipts")
moved = sorted(f for f in os.listdir(folder) if f.startswith("receipt-")) if os.path.isdir(folder) else []
need(moved == sorted(EXPECT), f"out/receipts has {moved}")
left = [f for f in os.listdir(os.path.join(T, "in")) if f.startswith("receipt-")] if os.path.isdir(os.path.join(T, "in")) else []
need(not left, f"photos still in in/ (copied, not moved): {left}")
for f in ("receipts.xlsx", "receipts.pdf", "memo.txt"):
    need(os.path.isfile(os.path.join(out, f)), f"missing out/{f}")

xl = os.path.join(out, "receipts.xlsx")
if os.path.isfile(xl):
    import openpyxl
    ws = openpyxl.load_workbook(xl).worksheets[0]
    vals = openpyxl.load_workbook(xl, data_only=True).worksheets[0]
    head = [str(ws.cell(1, c).value or "").strip().lower() for c in range(1, 3)]
    need(head == ["receipt", "total idr"], f"headers {head}")
    got, formula = {}, None
    for r in range(2, 14):
        name = str(vals.cell(r, 1).value or "").strip()
        if name.lower() == "total":
            formula = str(ws.cell(r, 2).value or "")
            need(round(float(vals.cell(r, 2).value or 0)) == sum(got.values()), "Total cell is not the sum of the rows")
            break
        if name:
            got[name] = round(float(vals.cell(r, 2).value or 0))
    need(formula is not None and formula.upper().startswith("=SUM("), f"Total row formula {formula!r}")
    amounts = list(got.values())
    need(amounts == sorted(amounts, reverse=True) and len(amounts) == 8, f"rows not 8 sorted largest first: {amounts}")
    right = [k for k, v in EXPECT.items() if got.get(k) == v]
    wrong = {k: (got.get(k), v) for k, v in EXPECT.items() if got.get(k) != v}
    notes.append(f"receipts read exactly: {len(right)} of 8")
    need(not wrong, f"amounts that differ from CORD's labels (got, label): {wrong}")
    need(len(ws._charts) >= 1 or any("chart" in n for n in zipfile.ZipFile(xl).namelist()), "no chart in xlsx")

memo = os.path.join(out, "memo.txt")
if os.path.isfile(memo):
    m = open(memo, encoding="utf-8", errors="replace").read()
    need("TBD" not in m, "memo still says TBD")
    need(f"{TOTAL:,}" in m, f"memo lacks the total {TOTAL:,}")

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
print("\n".join(notes))
print("\n".join(f"FAIL {x}" for x in fails) or "all checks passed")
print("VERDICT", "FAIL" if fails else "PASS")
