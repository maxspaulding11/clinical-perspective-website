# -*- coding: utf-8 -*-
"""What one admissions cycle looked like, measured.

Max asked for the numbers nobody publishes: how many programs and professors
took students, how hard it was to find out, how many different ways
universities say it, how many pages were out of date, and who never said
anything at all. Every figure here is counted from three sources and nothing
else:

  data/programs.json             the tracker's own record, read by hand
  Tracker Snapshots/pages/       the text of every program page, as last read
  Tracker Snapshots/deep/        deep_sweep.py's faculty-page findings

RECORD ONLY. It writes a JSON file and prints a summary beside the deep sweep
findings, outside the repo. Nothing here is on the site until someone decides
it should be.

    python scripts/cycle_metrics.py
"""
import collections
import datetime
import glob
import io
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
ROOT = os.path.dirname(SITE)
sys.path.insert(0, HERE)
import sweep  # noqa: E402

PAGES = os.path.join(ROOT, "Tracker Snapshots", "pages")
DEEP = os.path.join(ROOT, "Tracker Snapshots", "deep")

# The ways a page says it, each counted by the number of PROGRAM PAGES that use
# it at least once. Measured on the 258-page snapshot in December 2026; every
# pattern was found on a real page before it was put here.
PHRASINGS = [
    ("yes", "accepting students or applications",
     r"accept(?:ing|s)?\s+(?:new\s+)?(?:doctoral\s+|graduate\s+)?(?:students|applicants|applications)"),
    ("yes", "admitting students",
     r"admit(?:ting|s)?\s+(?:new\s+)?(?:doctoral\s+|graduate\s+)?students?"),
    ("yes", "reviewing applications", r"review(?:ing|s)\s+(?:new\s+)?applications?"),
    ("yes", "considering applications",
     r"consider(?:ing|s)?\s+(?:new\s+)?(?:applications|applicants)"),
    ("yes", "plans, hopes or expects to take",
     r"(?:plan|hope|expect|intend)\w*\s+to\s+(?:accept|admit|take|recruit)"),
    ("yes", "taking students",
     r"tak(?:ing|es)\s+(?:on\s+)?(?:a\s+|new\s+)?(?:doctoral\s+|graduate\s+)?students?"),
    ("yes", "recruiting", r"recruit(?:ing|s)?\s+(?:new\s+)?(?:doctoral\s+|graduate\s+)?students?"),
    ("yes", "seeking students", r"seek(?:ing|s)?\s+(?:new\s+)?(?:doctoral\s+|graduate\s+)?students?"),
    ("yes", "will review applications", r"will\s+(?:be\s+)?review(?:ing)?\s+(?:new\s+)?applications?"),
    ("yes", "has an opening or space", r"(?:has|have|having)\s+(?:an?\s+)?(?:openings?|space|slots?)"),
    ("yes", "inviting applications", r"invit(?:ing|es)\s+applications?"),
    ("yes", "anticipates an opening", r"anticipat\w*\s+(?:having\s+)?(?:an?\s+)?openings?"),
    ("no",  "not accepting", r"not\s+(?:be\s+)?(?:currently\s+)?accept(?:ing)?"),
    ("no",  "not reviewing or considering", r"not\s+(?:be\s+)?(?:currently\s+)?(?:review|consider)\w*"),
    ("no",  "not taking", r"not\s+(?:be\s+)?(?:currently\s+)?tak(?:ing|e)"),
    ("no",  "not recruiting", r"not\s+(?:be\s+)?(?:currently\s+)?recruit(?:ing)?"),
    ("structure", "asterisk or footnote meaning 'not'", r"asterisk|\(\*\)"),
    ("structure", "a Yes / No column", r"accepting[^.\n]{0,40}\?\s*(?:yes|no)\b"),
]


def latest_deep():
    files = sorted(glob.glob(os.path.join(DEEP, "deep-*.json")))
    return json.load(io.open(files[-1], encoding="utf-8")) if files else None


def main():
    data = json.load(io.open(os.path.join(SITE, "data", "programs.json"), encoding="utf-8"))
    P = data["programs"]
    year = int(re.search(r"\d{4}", data.get("cycle", "Fall 2027")).group(0))
    cyc = sweep.cycle_re(year)

    status = collections.Counter(p["status"] for p in P)
    posted = [p for p in P if p["status"] == "posted"]
    accepting = sum(len(p.get("accepting") or []) for p in posted)
    maybe = sum(len(p.get("maybe") or []) for p in posted)
    declined = sum(len(p.get("notAccepting") or []) for p in posted)
    schools = {p["school"] for p in P}
    schools_posted = {p["school"] for p in posted}

    texts = {}
    if os.path.isdir(PAGES):
        for fn in os.listdir(PAGES):
            texts[fn[:-4]] = io.open(os.path.join(PAGES, fn), encoding="utf-8",
                                     errors="replace").read()

    # 1. who took students
    took = {
        "cycle": data.get("cycle"),
        "programs_checked": len(P),
        "institutions_checked": len(schools),
        "programs_that_published_a_list": len(posted),
        "institutions_that_published_a_list": len(schools_posted),
        "programs_cohort_admission": status.get("cohort", 0),
        "programs_no_list": status.get("pending", 0),
        "programs_closed": status.get("closed", 0),
        "faculty_named_accepting": accepting,
        "faculty_named_maybe": maybe,
        "faculty_named_not_accepting": declined,
        "median_accepting_per_posted_program":
            sorted(len(p.get("accepting") or []) for p in posted)[len(posted) // 2] if posted else 0,
    }

    # 2. how hard it was to find
    scan_found = sum(1 for p in posted if p["id"] in texts and sweep.scan(texts[p["id"]], year))
    scan_total = sum(1 for p in posted if p["id"] in texts)
    hard = {
        "posted_lists_an_automated_scan_finds": f"{scan_found} of {scan_total}",
        "scan_recall_pct": round(100 * scan_found / scan_total) if scan_total else None,
        "posted_lists_that_never_name_the_year":
            sum(1 for p in posted if p["id"] in texts and not cyc.search(texts[p["id"]])),
        "programs_where_no_program_page_answers_it":
            status.get("pending", 0) + status.get("cohort", 0),
    }

    # 3. the ways it is said
    ways = []
    for kind, label, pat in PHRASINGS:
        rx = re.compile(pat, re.I)
        n = sum(1 for t in texts.values() if rx.search(t))
        if n:
            ways.append({"kind": kind, "phrasing": label, "program_pages": n})
    ways.sort(key=lambda w: (w["kind"], -w["program_pages"]))

    # 4. out of date, and 5. silence -- from the deep sweep where it ran
    deep = latest_deep()
    stale_pages, silent, deep_summary = [], 0, {}
    if deep:
        v = collections.Counter()
        for prog in deep["programs"]:
            v.update(prog["verdicts"])
            for person in prog["people"]:
                for s in person["statements"]:
                    if s["year"].startswith("other:"):
                        stale_pages.append({"program": prog["id"], "name": person["name"],
                                            "says": s["year"][6:], "url": s["url"],
                                            "quote": s["quote"]})
        silent = v.get("no-statement", 0)
        found_yes = v.get("accepting", 0)
        found_no = v.get("not-accepting", 0)
        deep_summary = {
            "ran": deep["ran"],
            "programs_read_deeply": len(deep["programs"]),
            "faculty_pages_read": sum(p["faculty"] for p in deep["programs"]),
            "found_accepting_for_the_cycle": found_yes,
            "found_not_accepting_for_the_cycle": found_no,
            "statement_with_no_year": v.get("accepting-undated", 0) + v.get("not-accepting-undated", 0),
            # "2026-2027" means last cycle on some pages and this one on
            # others, so it is counted here rather than guessed into either.
            "names_2026_2027_ambiguously": v.get("ambiguous-year", 0),
            "said_nothing_either_way": silent,
            "page_could_not_be_read": v.get("unreadable", 0),
            "university_blocks_automated_reading": v.get("blocked", 0) + v.get("robots-disallowed", 0),
            "profile_link_dead": v.get("dead-profile", 0),
            "verdicts": dict(v),
        }
    outdated = {
        "faculty_pages_still_describing_an_earlier_cycle": len({(s["program"], s["name"]) for s in stale_pages}),
        "examples": stale_pages[:20],
    }

    out = {
        "_readme": "Written by Website/scripts/cycle_metrics.py. RECORD ONLY.",
        "computed": datetime.date.today().isoformat(),
        "who_took_students": took,
        "how_hard_to_find": hard,
        "ways_it_is_said": ways,
        "out_of_date": outdated,
        "deep_sweep": deep_summary,
    }
    os.makedirs(DEEP, exist_ok=True)
    path = os.path.join(DEEP, f"metrics-{out['computed']}.json")
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)

    print(f"wrote {path}\n")
    print("WHO TOOK STUDENTS")
    for k, val in took.items():
        print(f"  {k:<44} {val}")
    print("\nHOW HARD IT WAS TO FIND")
    for k, val in hard.items():
        print(f"  {k:<44} {val}")
    print(f"\nWAYS IT IS SAID  ({len(ways)} distinct, by number of program pages)")
    for w in ways:
        print(f"  {w['kind']:<10} {w['program_pages']:>4}  {w['phrasing']}")
    print("\nOUT OF DATE")
    print(f"  faculty pages still describing an earlier cycle: "
          f"{outdated['faculty_pages_still_describing_an_earlier_cycle']}")
    if deep_summary:
        print("\nDEEP SWEEP")
        for k, val in deep_summary.items():
            if k != "verdicts":
                print(f"  {k:<44} {val}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
