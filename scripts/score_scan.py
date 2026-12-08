# -*- coding: utf-8 -*-
"""Score sweep.py's scanner against what the tracker actually concluded.

The tracker's statuses were decided by reading pages, not by the scanner, so
they are the answer key. Run the scanner over every snapshot and count:

  recall     posted lists it notices         (higher is better)
  noise      pending / cohort / closed pages it flags anyway (lower is better)

In December 2026 the scanner noticed 68 of 102 posted lists -- it missed a
third, including Kent State's ten accepting faculty and Emory's eight -- while
flagging only 3 of 156 pages with no list. Precise, but blind to a third of
what it exists to find. This exists so any change to the vocabulary is judged
on both numbers at once, not on how plausible a new pattern looks.

    python scripts/score_scan.py
    python scripts/score_scan.py --show-misses
"""
import argparse
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sweep  # noqa: E402

PAGES = os.path.join(os.path.dirname(SITE), "Tracker Snapshots", "pages")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show-misses", action="store_true")
    ap.add_argument("--year", type=int, default=2027)
    args = ap.parse_args()

    progs = {p["id"]: p for p in json.load(io.open(
        os.path.join(SITE, "data", "programs.json"), encoding="utf-8"))["programs"]}
    found = {"posted": [0, 0], "other": [0, 0]}
    misses, noise = [], []
    for fn in sorted(os.listdir(PAGES)):
        p = progs.get(fn[:-4])
        if not p:
            continue
        text = io.open(os.path.join(PAGES, fn), encoding="utf-8", errors="replace").read()
        hit = sweep.scan(text, args.year)
        bucket = "posted" if p["status"] == "posted" else "other"
        found[bucket][0 if hit else 1] += 1
        if bucket == "posted" and not hit:
            misses.append(p["id"])
        if bucket == "other" and hit:
            noise.append((p["id"], p["status"]))

    ph, pm = found["posted"]
    oh, om = found["other"]
    print(f"recall  {ph}/{ph + pm} posted lists noticed  ({100 * ph / (ph + pm):.0f}%)")
    print(f"noise   {oh}/{oh + om} pages with no list flagged anyway")
    if args.show_misses:
        print("\nmissed:")
        for m in misses:
            print("  ", m)
        print("\nnoise:")
        for n, st in noise:
            print(f"   {n}  ({st})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
