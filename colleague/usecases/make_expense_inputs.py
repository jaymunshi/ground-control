"""Make the SAMPLE receipts for the expense-report use case: 3 text PDFs and 3 image-only PNGs.
Made-up shops; every receipt says SAMPLE. Run once; outputs go to expense_inputs/."""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "expense_inputs")
# shop, date, category, lines (item, amount); total = sum
RECEIPTS = [
    ("Bluefin Coffee Co.", "2026-12-03", "Meals", [("Latte x2", 11.50), ("Bagel", 4.25)]),
    ("Metro Rail Kiosk", "2026-12-01", "Travel", [("Weekly pass", 34.00)]),
    ("Paperclip Office Supply", "2026-12-09", "Supplies", [("Printer paper", 18.99), ("Pens (12)", 7.49)]),
    ("Harbor Taxi", "2026-12-05", "Travel", [("Fare", 27.80), ("Tip", 5.00)]),
    ("Lantern Noodle House", "2026-12-11", "Meals", [("Lunch set", 16.75), ("Tea", 3.20)]),
    ("Gridline Print Shop", "2026-12-07", "Supplies", [("Poster print A2", 22.00)]),
]


def lines_for(shop, date, cat, items):
    total = round(sum(a for _, a in items), 2)
    rows = ["SAMPLE RECEIPT - TEST DATA", shop, f"Date: {date}", f"Category: {cat}", ""]
    rows += [f"{n:<22}{a:>8.2f}" for n, a in items]
    rows += ["", f"{'TOTAL USD':<22}{total:>8.2f}", "", "Thank you"]
    return rows


def pdf(path, rows):
    """A one-page text PDF (Courier), written by hand so no library is needed."""
    esc = [r.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for r in rows]
    body = "BT /F1 12 Tf 60 760 Td 16 TL " + " ".join(f"({r}) '" for r in esc) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 820] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    with open(path, "wb") as f:
        f.write(out)


def png(path, rows):
    font = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 26)
    im = Image.new("RGB", (620, 70 + 38 * len(rows)), (250, 248, 240))
    d = ImageDraw.Draw(im)
    for i, r in enumerate(rows):
        d.text((36, 30 + 38 * i), r, fill=(30, 30, 30), font=font)
    im.rotate(1.5, expand=True, fillcolor=(250, 248, 240)).save(path)


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    for i, (shop, date, cat, items) in enumerate(RECEIPTS, 1):
        rows = lines_for(shop, date, cat, items)
        name = f"receipt-{i:02d}"
        (pdf if i % 2 else png)(os.path.join(OUT, name + (".pdf" if i % 2 else ".png")), rows)
    print("\n".join(sorted(os.listdir(OUT))))
    print("grand total", round(sum(sum(a for _, a in r[3]) for r in RECEIPTS), 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
