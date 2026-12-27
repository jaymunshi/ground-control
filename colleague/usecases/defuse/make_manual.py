"""DEFUSE IT bomb manual (manual.pdf). The rules here must match wireAnswer/codeAnswer in index.html."""
import os

LINES = [
    ("H", "DEFUSE IT - FIELD MANUAL"),
    ("s", "Two modules. Disarm both before the timer reaches zero."),
    ("s", "Two strikes and the device detonates. Each strike speeds up the timer."),
    ("", ""),
    ("H", "1. READ THE STATUS PANEL"),
    ("s", "Status LED: count how many times it blinks before it pauses (1, 2 or 3)."),
    ("s", "Serial: note the LAST digit of the serial number."),
    ("", ""),
    ("H", "2. MODULE A - WIRES (cut exactly one)"),
    ("s", "Left ends are numbered 1, 2, 3 ... from the top. Right ends are terminals"),
    ("s", "A, B, C ... from the top. The wires are tangled."),
    ("s", "  1. Target terminal: if the LED blinks 3 times, the LAST terminal."),
    ("s", "     Otherwise count the serial's last digit from A (1 = A, 2 = B ...;"),
    ("s", "     0 counts as 10); past the last terminal, keep counting from A."),
    ("s", "  2. Trace the wire that ENDS at that terminal back to its left end."),
    ("s", "  3. Cut it at its left end."),
    ("s", "Example: 5 terminals, 1 blink, serial ends 7: A B C D E A B -> B."),
    ("s", "B's wire starts at 4 -> cut wire 4."),
    ("", ""),
    ("H", "3. MODULE B - KEYPAD"),
    ("s", "Work out the code from the word on the keypad display:"),
    ("s", "  1. Take its first 4 letters."),
    ("s", "  2. Each letter's place in the alphabet, last digit only (N = 14 -> 4)."),
    ("s", "  3. Add the serial's last digit to each, last digit only (7 + 5 -> 2)."),
    ("s", "  4. If the LED blinks exactly 2 times, reverse the 4 digits."),
    ("s", "Then press ENTER. A wrong code is a strike; press CLR to start over."),
    ("s", "Example: NOVA, serial ends 2 -> 4 5 2 1 -> 6 7 4 3 -> enter 6743."),
    ("", ""),
    ("m", "  A1  B2  C3  D4  E5  F6  G7  H8  I9  J10 K11 L12 M13"),
    ("m", "  N14 O15 P16 Q17 R18 S19 T20 U21 V22 W23 X24 Y25 Z26"),
    ("", ""),
    ("s", "Stay calm. Read twice, cut once."),
]


def main() -> None:
    y, ops = 790, []
    for kind, text in LINES:
        size = 17 if kind == "H" else 12
        esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        font = "/F2" if kind == "H" else "/F1"
        if kind == "H":
            y -= 6
        ops.append(f"BT {font} {size} Tf 46 {y} Td ({esc}) Tj ET")
        y -= size + 9
    body = "\n".join(ops)
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
            f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual.pdf")
    with open(path + ".part", "wb") as f:
        f.write(out)
    os.replace(path + ".part", path)
    print("wrote", path, len(out), "bytes")


if __name__ == "__main__":
    main()
