"""Print every kept statement from the latest deep sweep, for a person to read.

The step that made the deep sweep trustworthy in December 2026 was reading
what it kept, line by line: three audits of the whole-field run found three
rounds of reading errors (field labels, menus, shared listing pages, other
people's sentences) that no count would have shown. This prints exactly what
those audits looked at:

  1. faculty pages that disagree with their program's published list
     (from the latest field-metrics file -- run field_metrics.py first)
  2. conflicting and ambiguous-year verdicts, every statement
  3. every undated verdict, with the statement that decided it
  4. with --dated, every Fall-cycle verdict too (the long list)

Each wrong reading found goes into test_deep_statements.py with its right
answer, then fix, re-run, and audit again until a pass finds nothing new.

    python scripts/audit_deep.py            # latest deep-all-*.json
    python scripts/audit_deep.py --dated    # include every dated verdict
    python scripts/audit_deep.py --file "../Tracker Snapshots/deep/deep-2026-12-08.json"
"""
import argparse
import glob
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEEP = os.path.join(HERE, "..", "..", "Tracker Snapshots", "deep")


def driving(person, year):
    """The statement the verdict rests on: this cycle, then ambiguous, then undated."""
    for want in (str(year), "ambiguous", "undated", "other"):
        for s in person["statements"]:
            if s["year"].startswith(want):
                return s
    return None


def short(q, n=150):
    q = re.sub(r"\s+", " ", q)
    m = re.search(r"(?i)(?:not\s+|no\s+longer\s+)?(?:accept|recruit|review|consider|tak|admit|"
                  r"seek|plan|open|hope)\w*", q)
    i = max(0, (m.start() if m else 0) - 50)
    return ("…" if i else "") + q[i:i + n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--dated", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    path = args.file or (sorted(glob.glob(os.path.join(DEEP, "deep-all-*.json"))) or [None])[-1]
    if not path:
        print("no deep-all-*.json -- run: python scripts/deep_sweep.py --all")
        return 1
    deep = json.load(io.open(path, encoding="utf-8"))
    year = int(deep["cycle"].split()[-1])
    print(f"{os.path.basename(path)}  ({deep['cycle']}, complete={deep.get('complete')})\n")

    fm = sorted(glob.glob(os.path.join(DEEP, "field-metrics-*.json")))
    if fm and not args.file:
        dis = json.load(io.open(fm[-1], encoding="utf-8"))[
            "agreement_with_published_lists"]["disagreements"]
        print(f"===== PAGE DISAGREES WITH THE PROGRAM'S LIST ({len(dis)}) =====")
        print("  Check both pages live before calling one real.")
        for x in dis:
            print(f"  {x['program'][:24]:<24} {x['name'][:20]:<20} list={x['list']} "
                  f"page={x['page']}\n      {short(x['quote'])}\n      {x['url']}")
        print()

    buckets = ["conflicting", "conflicting-undated", "ambiguous-year",
               "accepting-undated", "not-accepting-undated"]
    if args.dated:
        buckets += ["accepting", "not-accepting", "stale-only"]
    for v in buckets:
        rows = [(prog["id"], p) for prog in deep["programs"] for p in prog["people"]
                if p["verdict"] == v]
        print(f"===== {v.upper()} ({len(rows)}) =====")
        for pid, p in rows:
            shared = f" [shared page of {p['shared_page']}]" if p.get("shared_page") else ""
            if v.startswith(("conflicting", "ambiguous")):
                print(f"  {pid[:24]:<24} {p['name']}{shared}")
                for s in p["statements"]:
                    print(f"      [{s['says']}/{s['year'][:18]}] {short(s['quote'])}")
            else:
                s = driving(p, year)
                print(f"  {pid[:24]:<24} {p['name'][:20]:<20} [{s['says']}]{shared} "
                      f"{short(s['quote'], 120)}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
