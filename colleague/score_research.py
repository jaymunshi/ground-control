"""Score one research.json against a reference research.json (same task, other brain).

  python score_research.py <candidate research.json> <reference research.json> [--tol 0.005]

A figure matches when both are numbers within tol (relative; 0.5% default, covers rounding and units of
thousands vs millions written as millions) or both are null. Reports coverage, per-field accuracy, and every miss.
The reference is not ground truth: disagreements are listed so a human can check the 10-K line.
"""
from __future__ import annotations

import argparse
import json

FIELDS = ["revenue", "revenue_prior", "operating_income", "net_income", "cash", "total_debt"]


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", "").replace("$", "").strip())
        except ValueError:
            return None
    return None


def match(a, b, tol: float) -> bool:
    x, y = _num(a), _num(b)
    if x is None and y is None:
        return True
    if x is None or y is None:
        return False
    return abs(x - y) <= tol * max(abs(x), abs(y), 1.0)


def score(cand: dict, ref: dict, tol: float) -> dict:
    rc = {c["ticker"].upper(): c for c in ref.get("companies", [])}
    cc = {c.get("ticker", "").upper(): c for c in cand.get("companies", [])}
    per = {f: [0, 0] for f in FIELDS}
    misses = []
    for t, r in rc.items():
        c = cc.get(t)
        for f in FIELDS:
            per[f][1] += 1
            if c is not None and match(c.get(f), r.get(f), tol):
                per[f][0] += 1
            else:
                misses.append((t, f, None if c is None else c.get(f), r.get(f)))
    right = sum(v[0] for v in per.values())
    total = sum(v[1] for v in per.values())
    return {"reference_companies": len(rc), "candidate_companies": len(cc),
            "covered": len(set(rc) & set(cc)), "extra": sorted(set(cc) - set(rc)),
            "accuracy": round(right / total, 3) if total else 0.0, "right": right, "total": total,
            "per_field": {f: f"{v[0]}/{v[1]}" for f, v in per.items()}, "misses": misses}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("candidate")
    ap.add_argument("reference")
    ap.add_argument("--tol", type=float, default=0.005)
    a = ap.parse_args()
    res = score(json.load(open(a.candidate, encoding="utf-8")), json.load(open(a.reference, encoding="utf-8")), a.tol)
    print(f"covered {res['covered']}/{res['reference_companies']} companies, accuracy {res['accuracy']:.1%} "
          f"({res['right']}/{res['total']} figures)")
    for f, v in res["per_field"].items():
        print(f"  {f:17} {v}")
    for t, f, c, r in res["misses"][:60]:
        print(f"  MISS {t:5} {f:17} candidate={c}  reference={r}")


if __name__ == "__main__":
    main()
