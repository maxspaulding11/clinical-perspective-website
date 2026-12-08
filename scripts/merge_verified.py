# -*- coding: utf-8 -*-
"""Tell readers when a page was last LOOKED at, not just when it last changed.

`checked` on a program entry is the date someone last edited that entry, which
is the date its quoted sentence was read. That is the right date to put beside
the quote, and the wrong one to use as a freshness signal, because an entry
that has not changed since September never gets a newer one.

Meanwhile sweep.py has been re-reading every page every two days and recording
the date in its own snapshot manifest. In December 2026 that manifest said 174
pages were last read on 3 November, while their entries on the site still said
September. The tracker was understating its own freshness by seven weeks -- on
the page whose entire argument is that it is current and dated.

This copies the snapshot's date onto each entry as `verified`, so the two
questions have two answers:

  checked   when this entry's content was last confirmed or corrected
  verified  when the program's page was last read and found unchanged

Run it after a sweep, before build.py. The snapshot lives outside the repo, so
this is a local step and `verified` is what gets committed.

    python scripts/merge_verified.py
    python scripts/merge_verified.py --dry-run
"""
import argparse
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
ROOT = os.path.dirname(SITE)
PROGRAMS = os.path.join(SITE, "data", "programs.json")
MANIFEST = os.path.join(ROOT, "Tracker Snapshots", "manifest.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(MANIFEST):
        print(f"no snapshot at {MANIFEST} -- nothing to merge, and that is not")
        print("an error: it only exists on a machine that has run sweep.py.")
        return 0

    pages = json.load(io.open(MANIFEST, encoding="utf-8")).get("pages", {})
    data = json.load(io.open(PROGRAMS, encoding="utf-8"))

    set_, ahead, behind, missing = 0, 0, 0, 0
    for p in data["programs"]:
        seen = (pages.get(p["id"]) or {}).get("checked")
        if not seen:
            missing += 1
            continue
        # The sweep can only ever have looked on or after the day the entry was
        # written, so a snapshot older than `checked` means the page has not
        # been re-read since the edit. Keep the later of the two rather than
        # publishing a freshness date that goes backwards.
        if p.get("checked") and seen < p["checked"]:
            behind += 1
            seen = p["checked"]
        elif p.get("checked") and seen > p["checked"]:
            ahead += 1
        # Counted AFTER the clamp, against the value actually written. Comparing
        # before it reported the two clamped entries as changed on every run,
        # so a sweep that altered nothing still claimed it had -- in the one
        # line of output anybody reads to decide whether to look closer.
        if p.get("verified") != seen:
            set_ += 1
        if not args.dry_run:
            p["verified"] = seen

    if not args.dry_run:
        with io.open(PROGRAMS, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")

    print(f"{'would set' if args.dry_run else 'set'} `verified` on {set_} entries")
    print(f"  {ahead} were re-read AFTER their last edit -- these were the stale-looking ones")
    print(f"  {behind} had no re-read since their edit; kept the edit date")
    print(f"  {missing} not in the snapshot (never swept)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
