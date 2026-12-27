"""Fetch a few real receipt photos from CORD v2 (Naver Clova, CC BY 4.0) for the expense use case.

Uses the Hugging Face dataset viewer, which returns single rows, so only the chosen receipts are downloaded
(about 1-3 MB), never the 2.3 GB dataset. Writes cord_inputs/receipt-NN.jpg, cord_inputs/answers.json
(the labelled total of each receipt, in rupiah) and cord_inputs/CREDIT.txt.

    python fetch_cord.py [--count 8]
"""
import argparse
import json
import os
import sys
import urllib.request

API = "https://datasets-server.huggingface.co/rows?dataset=naver-clova-ix/cord-v2&config=default&split=test"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cord_inputs")
MAX_IMAGE = 600_000     # bytes: skip very large photos
MAX_TOTAL = 4_000_000   # bytes: stop before this
CREDIT = """Receipt photos and labels: CORD v2 (Consolidated Receipt Dataset), NAVER Clova AI,
https://huggingface.co/datasets/naver-clova-ix/cord-v2 , licensed CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). Files are unchanged except for renaming.
Paper: Park et al., "CORD: A Consolidated Receipt Dataset for Post-OCR Parsing", NeurIPS 2019 Document
Intelligence Workshop. Selected from the test split; row numbers are in answers.json.
"""


def get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ground-control-usecase/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310  fixed https host
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"response over {limit} bytes")
    return data


def rupiah(text: str) -> int | None:
    digits = text.replace(".", "").replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


def usable(gt: dict) -> int | None:
    """Labelled total if the receipt is a plain one: a total, no discount, 2+ menu lines."""
    p = gt.get("gt_parse", {})
    total = p.get("total", {})
    if not isinstance(total, dict) or "total_price" not in total:
        return None
    if "discount_price" in json.dumps(p) or not isinstance(p.get("menu"), list) or len(p["menu"]) < 2:
        return None
    return rupiah(str(total["total_price"]))


def write_atomic(path: str, data: bytes) -> None:
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=8)
    a = ap.parse_args()
    rows = json.loads(get(f"{API}&offset=0&length=60", 5_000_000))["rows"]   # one call: 60 rows of metadata
    os.makedirs(OUT, exist_ok=True)
    answers, spent, skipped = [], 0, 0
    for r in rows:
        if len(answers) >= a.count:
            break
        total = usable(json.loads(r["row"]["ground_truth"]))
        if total is None:
            skipped += 1
            continue
        try:
            img = get(r["row"]["image"]["src"], MAX_IMAGE)
        except ValueError:
            skipped += 1
            continue
        if spent + len(img) > MAX_TOTAL:
            break
        name = f"receipt-{len(answers) + 1:02d}.jpg"
        write_atomic(os.path.join(OUT, name), img)
        spent += len(img)
        answers.append({"file": name, "cord_test_row": r["row_idx"], "total_idr": total})
    if len(answers) < a.count:
        print(f"only {len(answers)} usable receipts found", file=sys.stderr)
        return 1
    write_atomic(os.path.join(OUT, "answers.json"), json.dumps(answers, indent=1).encode())
    write_atomic(os.path.join(OUT, "CREDIT.txt"), CREDIT.encode())
    print(f"wrote {len(answers)} receipts, {spent / 1e6:.2f} MB, skipped {skipped} rows; "
          f"grand total {sum(x['total_idr'] for x in answers):,} IDR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
