# -*- coding: utf-8 -*-
"""Put what faculty say on their own pages into the tracker's record.

deep_sweep.py read every faculty page behind the 39 programs that publish no
list, and found that 19 of them DO answer the question -- not on the program
page, but faculty by faculty, on their own profile or lab site. The tracker
had been labelling all 19 "No list published", which was true at the program
level and the wrong thing to tell an applicant: LSU had seven faculty saying
they were accepting for Fall 2027.

This copies those findings into data/programs.json as `facultyStatements`, a
field of its own. Deliberately NOT into `accepting` / `notAccepting`: those
mean "the program published this list", and these did not come from one.
Keeping the provenance separate is what lets the page say exactly where each
answer was found.

  accepting     said, naming this cycle, that they are taking a student
  notAccepting  said, naming this cycle, that they are not
  noYear        said either, without naming a year (a directory status
                label, "for the upcoming academic year"); shown, never badged
  earlierCycle  a page still describing a previous cycle; counted, not shown
                as anyone's status

Every entry carries the sentence it rests on, the URL and the date it was
read. Run after deep_sweep.py and before build.py:

    python scripts/apply_deep.py
    python scripts/apply_deep.py --dry-run
"""
import argparse
import glob
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
DEEP = os.path.join(os.path.dirname(SITE), "Tracker Snapshots", "deep")
PROGRAMS = os.path.join(SITE, "data", "programs.json")
PROFESSORS = os.path.join(SITE, "data", "professors.json")


def best(statements, year):
    """The statement a verdict rests on: this cycle first, then undated."""
    for want in (str(year), "undated"):
        for s in statements:
            if s["year"] == want:
                return s
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    # Only the no-list runs. The whole-field run (deep-all-*.json) is record
    # only, and its name sorts after theirs, so a plain "deep-*.json" would
    # have picked it and put it on the site.
    files = sorted(f for f in glob.glob(os.path.join(DEEP, "deep-*.json"))
                   if not os.path.basename(f).startswith("deep-all-"))
    if not files:
        print("no deep sweep findings to apply")
        return 1
    deep = json.load(io.open(files[-1], encoding="utf-8"))
    if not deep.get("complete"):
        print(f"{os.path.basename(files[-1])} is a partial run -- refusing to apply it")
        return 1
    year = int(deep["cycle"].split()[-1])
    read = deep["ran"]

    data = json.load(io.open(PROGRAMS, encoding="utf-8"))
    by_id = {p["id"]: p for p in data["programs"]}
    ids = {(f["school"], f["program"], f["name"]): f["id"] for f in
           json.load(io.open(PROFESSORS, encoding="utf-8"))["professors"]}

    applied = {"programs": 0, "accepting": 0, "notAccepting": 0, "noYear": 0,
               "earlierCycle": 0}
    for prog in deep["programs"]:
        p = by_id.get(prog["id"])
        if not p:
            continue
        # Only where the program itself still publishes nothing. If a list has
        # since appeared, that list is the better source and this is not needed.
        if p["status"] != "pending":
            p.pop("facultyStatements", None)
            continue
        fs = {"read": read, "source": "each faculty member's own university or lab page",
              "accepting": [], "notAccepting": [], "noYear": [], "earlierCycle": []}
        for person in prog["people"]:
            v = person["verdict"]
            pid = ids.get((p["school"], p["program"], person["name"]))
            if v in ("accepting", "not-accepting", "accepting-undated", "not-accepting-undated"):
                s = best(person["statements"], year)
                if not s:
                    continue
                entry = {"name": person["name"], "quote": s["quote"], "url": s["url"]}
                if pid:
                    entry["id"] = pid
                if v == "accepting":
                    fs["accepting"].append(entry)
                elif v == "not-accepting":
                    fs["notAccepting"].append(entry)
                else:
                    entry["says"] = s["says"]
                    fs["noYear"].append(entry)
            elif v == "stale-only":
                s = person["statements"][0]
                fs["earlierCycle"].append({"name": person["name"], "names": s["year"][6:],
                                           "url": s["url"]})
        if any(fs[k] for k in ("accepting", "notAccepting", "noYear", "earlierCycle")):
            for k in ("accepting", "notAccepting", "noYear", "earlierCycle"):
                fs[k].sort(key=lambda e: e["name"])
                applied[k] += len(fs[k])
            p["facultyStatements"] = fs
            applied["programs"] += 1
        else:
            p.pop("facultyStatements", None)

    if not args.dry_run:
        with io.open(PROGRAMS, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")
    print(f"{'would apply' if args.dry_run else 'applied'} {os.path.basename(files[-1])} "
          f"to {applied['programs']} programs:")
    for k in ("accepting", "notAccepting", "noYear", "earlierCycle"):
        print(f"  {applied[k]:>4}  {k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
