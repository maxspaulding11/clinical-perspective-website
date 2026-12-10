"""The faculty whose pages the university keeps automated readers away from.

Those pages are never worked around: no browser disguise, no solving bot
checks. They are checked by a person instead, and this writes the list to
work from -- a spreadsheet, most useful first:

  1  program publishes no list -- the faculty page is the only answer
  2  program publishes a list, but this person is not on it
  3  program publishes a list and this person is on it -- already answered
  4  cohort or closed program -- faculty do not take individual students

The empty columns at the right are for what you find. Leave the file where
it is when done; a later script can read it back.

    python scripts/manual_check_list.py
"""
import csv
import datetime
import glob
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
DEEP = os.path.join(SITE, "..", "Tracker Snapshots", "deep")
sys.path.insert(0, HERE)
import field_metrics  # noqa: E402

REASON = {
    "http-403": "Site refuses automated visitors",
    "bot-challenge": "Bot-check page (firewall challenge)",
    "block-page": "Site shows a block page",
    "sign-in-required": "Profile needs a university sign-in",
    "http-429": "Site turns away automated requests (too many requests)",
    "robots-disallowed": "Site asks automated readers to stay out (robots.txt)",
}
PRIORITY = {1: "1 - only source", 2: "2 - not on program list",
            3: "3 - already on program list", 4: "4 - cohort/closed program"}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    path = sorted(glob.glob(os.path.join(DEEP, "deep-all-*.json")))[-1]
    deep = json.load(io.open(path, encoding="utf-8"))
    data = json.load(io.open(os.path.join(SITE, "data", "programs.json"), encoding="utf-8"))
    star = json.load(io.open(os.path.join(SITE, "data", "star-map.json"), encoding="utf-8"))["map"]
    P = {p["id"]: p for p in data["programs"]}
    on_list = field_metrics.official_index(data["programs"], star)
    label = {"accepting": "Accepting", "maybe": "Maybe", "notAccepting": "Not accepting"}

    rows = []
    for prog in deep["programs"]:
        p = P.get(prog["id"], {})
        for x in prog["people"]:
            if x["verdict"] not in ("blocked", "robots-disallowed"):
                continue
            st = x["pages"][0]["status"] if x["pages"] else ""
            listed = on_list.get(x.get("id"))
            if p.get("status") in ("cohort", "closed"):
                pri = 4
            elif p.get("status") == "posted":
                pri = 3 if listed and listed[0] == prog["id"] else 2
            else:
                pri = 1
            rows.append({
                "Priority": PRIORITY[pri],
                "School": prog["school"],
                "Program": prog["program"],
                "Professor": x["name"],
                "Profile link": x.get("profile") or "",
                "Why it could not be read": REASON.get(st, st),
                "Program's list says": (label[listed[1]] if listed and listed[0] == prog["id"]
                                        else "Not on a list" if p.get("status") == "posted"
                                        else "No list published"),
                "Program page": p.get("url") or "",
                "Accepting for " + deep["cycle"] + "? (Yes / No / Not stated)": "",
                "Exact words on the page": "",
                "Date checked": "",
                "Notes": "",
            })
    rows.sort(key=lambda r: (r["Priority"], r["School"], r["Professor"]))
    stamp = deep["cycle"].replace(" ", "-").lower()
    out = os.path.join(DEEP, f"manual-check-{stamp}.csv")
    # utf-8-sig so Excel shows accented names correctly.
    with io.open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out}  ({len(rows)} faculty, from {os.path.basename(path)})")
    import collections
    for k, n in sorted(collections.Counter(r["Priority"] for r in rows).items()):
        print(f"  {n:>4}  {k}")
    by_school = collections.Counter((r["Priority"][0], r["School"]) for r in rows)
    print("\n  by school (priority 1 and 2):")
    for (pr, s), n in sorted(by_school.items(), key=lambda kv: (kv[0][0], -kv[1])):
        if pr in "12":
            print(f"    {pr}  {n:>3}  {s}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
