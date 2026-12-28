import os, re, zipfile, gcwork
T = "{TID}"
def verdict(ok, why=""):
    print("VERDICT PASS" if ok else f"VERDICT FAIL {why}")
def nums(text):
    out = []
    for m in re.finditer(r"(?<![\w.])-?\$?\d[\d,]*\.?\d*", text):
        s = m.group().replace("$", "").replace(",", "")
        try:
            out.append(float(s))
        except ValueError:
            pass
    return out
try:
    o = f"{T}/out"
    need = ["DATA.txt", "NVDA_model.xlsx", "NVDA_report.docx", "NVDA_report.pdf"]
    miss = [n for n in need if not os.path.exists(f"{o}/{n}")]
    if miss:
        raise AssertionError(f"missing {miss}")
    data = open(f"{o}/DATA.txt", encoding="utf-8").read()
    assert data.count("wikipedia.org") >= 10, "DATA.txt has fewer than 10 sourced lines"
    z = zipfile.ZipFile(f"{o}/NVDA_model.xlsx")
    wbxml = z.read("xl/workbook.xml").decode("utf-8", "replace")
    assert "Financials" in wbxml and "Peers" in wbxml, "sheets Financials and Peers required"
    assert any(n.startswith("xl/charts/") for n in z.namelist()), "no chart in the model"
    import openpyxl
    wb = openpyxl.load_workbook(f"{o}/NVDA_model.xlsx")
    nform = sum(1 for ws in wb.worksheets for r in ws.iter_rows() for c in r if isinstance(c.value, str) and c.value.startswith("="))
    assert nform >= 12, f"only {nform} formulas"
    assert any("MEDIAN" in str(c.value).upper() for row in wb["Peers"].iter_rows() for c in row), "no MEDIAN formula on Peers"
    vals = gcwork.values(f"{o}/NVDA_model.xlsx")
    pool = nums(data)
    for sheet in vals.values():
        for row in sheet:
            for v in row:
                if isinstance(v, (int, float)):
                    pool += [float(v), float(v) * 100]
    import docx
    d = docx.Document(f"{o}/NVDA_report.docx")
    heads = [p.text.strip() for p in d.paragraphs if p.style.name.lower().startswith(("heading", "title"))]
    want = ["Summary", "Business", "Financial performance", "Peer comparison", "Balance sheet",
            "What the data does not show", "Source check", "Sources"]
    lost = [h for h in want if not any(h.lower() == x.lower() for x in heads)]
    assert not lost, f"missing headings {lost}"
    body = "\n".join(p.text for p in d.paragraphs) + "\n" + "\n".join(c.text for t in d.tables for r in t.rows for c in r.cells)
    assert "not advice" in body.lower(), "the 'not advice' label is missing"
    # "This note gives no rating, price target or investment view" is the label we ask for, not a rating (12-28)
    claims = re.sub(r"[^.\n]*\bnote gives no\b[^.\n]*\.", "", body, flags=re.I)
    assert not re.search(r"\b(buy|sell|hold|price target|outperform|underperform)\b", claims, re.I), "contains a rating word"
    def traced(x):
        if abs(x) < 13 or 1900 <= x <= 2100:  # small counts, list numbers and years are not claims
            return True
        return any(abs(x - p) <= max(0.051, abs(p) * 0.005) for p in pool)
    bad = sorted({x for x in nums(body) if not traced(x)})
    assert len(bad) <= 2, f"untraced numbers in the report: {bad[:12]}"
    verdict(True, f"{nform} formulas, {len(nums(body))} numbers in the report, untraced {bad}")
except Exception as exc:
    verdict(False, f"{type(exc).__name__}: {exc}")
