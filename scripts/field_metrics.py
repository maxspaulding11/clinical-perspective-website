# -*- coding: utf-8 -*-
"""What every faculty page in the field says, measured against the programs.

cycle_metrics.py describes programs: who published a list, how hard it was to
find. This describes PEOPLE, from deep_sweep.py --all, which reads every
faculty member's own page across all 258 programs. That makes questions
answerable that a program page alone cannot:

  agreement      Where a program published a list, does each faculty
                 member's own page say the same thing?
  only-own-page  Who states their status on their own page but appears on no
                 program list at all?
  behind         Who is on a current program list, while their own page still
                 describes an earlier cycle? (UCLA's Lara Ray: listed as
                 accepting for Fall 2027, own page still says Fall 2026.)
  staleness      How many cycles out of date are the stale pages?
  where          Is the statement on the profile or on a lab site?
  how            Which verbs and which year formats do individual faculty use?

RECORD ONLY, like the rest of the deep sweep. Reads the newest
Tracker Snapshots/deep/deep-all-*.json and writes field-metrics-<date>.json
beside it.

    python scripts/field_metrics.py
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
DEEP = os.path.join(os.path.dirname(SITE), "Tracker Snapshots", "deep")

# Verb families as individual faculty actually use them, checked in order:
# the first that matches the quote names it.
VERBS = [
    ("accepting", r"\baccept(?:ing|s|ed)?\b"),
    ("reviewing applications", r"\breview(?:ing|s)?\b"),
    ("considering applications", r"\bconsider(?:ing|s)?\b"),
    ("recruiting", r"\brecruit(?:ing|s)?\b"),
    ("taking a student", r"\btak(?:ing|e|es)\b"),
    ("admitting", r"\badmit(?:ting|s)?\b"),
    ("plans / hopes / intends", r"\b(?:plan|hope|intend|expect)\w*\b"),
    ("seeking", r"\bseek(?:ing|s)?\b"),
    ("has an opening", r"\bopenings?\b|\bspace\b|\bslots?\b"),
    ("mentoring", r"\bmentor(?:ing|s)?\b|\bsupervis\w*"),
]
# Year formats, for statements naming this cycle. Built from the cycle, so
# next season's labels line up with this one's: "Fall Y" is "Fall 2027" for
# the Fall 2027 cycle and "Fall 2028" for the next.
def formats(year):
    Y, P, y2 = year, year - 1, f"{year % 100:02d}"
    n2 = f"{(year + 1) % 100:02d}"
    return [
        ("Fall Y", rf"\bfall\s+{Y}\b"),
        ("fall of Y", rf"\bfall\s+of\s+{Y}\b"),
        ("Fall, Y", rf"\bfall,\s*{Y}\b"),
        ("Y-(Y+1) in full", rf"\b{Y}\s*[-–/]\s*{Y + 1}\b"),
        ("Y-(Y+1) short", rf"\b{Y}\s*[-–/]\s*{n2}\b"),
        ("Autumn Y", rf"\bautumn\s+{Y}\b"),
        ("(Y-1)-Y application cycle",
         rf"\b{P}\s*[-–/]\s*(?:20)?{y2}\s+(?:(?:graduate|doctoral|phd)\s+)?"
         r"(?:application|admissions?|cycle|round)"),
        ("Y admission / entry", rf"\b{Y}\s+(?:admissions?|entry|matriculation|cohort)\b|"
                                rf"(?:entering|incoming)\s+class\s+(?:of\s+)?{Y}"),
        ("in Y", rf"\b(?:in|for|beginning|starting)\s+{Y}\b"),
    ]


# How a "no" is put, most specific first. Counted over every no-statement.
NO_WAYS = [
    ("a status field (Accepting: No / Not taking new students)",
     r"accepting (?:graduate )?students:?\s*no\b|accepting students\?\s*no|"
     r"^\s*not (?:currently )?(?:taking|accepting) (?:new )?students\.?\s*$|"
     r"not taking new students"),
    ("will not be reviewing applications", r"(?:not|n't) be reviewing|not reviewing"),
    ("not accepting / not taking", r"not (?:currently )?(?:be )?(?:accepting|taking)"),
    ("does not plan to", r"(?:not|n't) plan(?:ning)? (?:on|to)"),
    ("no longer", r"no longer"),
    ("lab is full / no openings", r"lab is full|no (?:new )?(?:openings?|space|slots?)"),
    ("does not admit / mentor students at all", r"do(?:es)? not (?:admit|accept|mentor|train)"),
    ("recruiting for another program only", r"only|not recruiting clinical"),
]


def official_index(programs, star_map):
    """professor id -> (program id, field) for every published list."""
    out = {}
    for p in programs:
        if p.get("status") != "posted":
            continue
        for field in ("accepting", "maybe", "notAccepting"):
            for n in p.get(field) or []:
                pid = star_map.get(f"{p['school']}|||{p['program']}|||{n}")
                if pid:
                    out[pid] = (p["id"], field)
    return out


def cycles_old(label, year):
    """How many cycles behind a stale statement is: 'Fall 2026' -> 1."""
    yrs = [int(y) for y in re.findall(r"20\d\d", label)]
    if not yrs:
        return None
    # "2025-2026" describes entry in fall 2025 under "academic year" usage,
    # but the earliest year is the safest single number to report.
    return max(0, year - min(yrs))


def compute(deep, programs, star_map, year):
    P = {p["id"]: p for p in programs}
    off = official_index(programs, star_map)

    people = [(prog, person) for prog in deep["programs"] for person in prog["people"]]
    verdicts = collections.Counter(person["verdict"] for _, person in people)
    read = sum(1 for _, x in people if any(pg["status"] == "ok" for pg in x["pages"]))

    def dated(person):
        return next((s for s in person["statements"] if s["year"] == str(year)), None)

    # --- coverage -----------------------------------------------------------
    said = [x for _, x in people if x["verdict"] in
            ("accepting", "not-accepting", "conflicting")]
    undated = [x for _, x in people if x["verdict"].endswith("-undated")]
    coverage = {
        "faculty_in_field": len(people),
        "pages_read": read,
        # Two different things: a page that failed on our side, and a
        # university that keeps automated readers out on purpose (403s,
        # bot challenges, sign-in walls, robots.txt). The second kind is
        # never worked around; those faculty go on the manual-check list.
        "unreadable": verdicts.get("unreadable", 0),
        "blocked_by_the_university": verdicts.get("blocked", 0),
        "blocked_by_robots_txt": verdicts.get("robots-disallowed", 0),
        "dead_profile_link": verdicts.get("dead-profile", 0),
        "state_status_for_this_cycle": len(said),
        "state_status_without_a_year": len(undated),
        "only_describe_an_earlier_cycle": verdicts.get("stale-only", 0),
        "say_nothing_either_way": verdicts.get("no-statement", 0),
        "pct_of_readable_pages_naming_this_cycle":
            round(100 * len(said) / read, 1) if read else None,
    }

    # --- by program type ----------------------------------------------------
    by_status = collections.defaultdict(lambda: collections.Counter())
    for prog, x in people:
        st = P.get(prog["id"], {}).get("status", "?")
        by_status[st]["faculty"] += 1
        if x["verdict"] in ("accepting", "not-accepting", "conflicting"):
            by_status[st]["state_this_cycle"] += 1
    by_degree = collections.defaultdict(lambda: collections.Counter())
    for prog, x in people:
        deg = "PsyD" if "psyd" in prog["id"] else "PhD"
        by_degree[deg]["faculty"] += 1
        if x["verdict"] in ("accepting", "not-accepting", "conflicting"):
            by_degree[deg]["state_this_cycle"] += 1

    # --- agreement with published lists ------------------------------------
    agree, disagree, page_silent, page_behind = [], [], 0, []
    only_own_page = []
    for prog, x in people:
        pid = x.get("id")
        on = off.get(pid)
        s = dated(x)
        stale = [st for st in x["statements"] if st["year"].startswith("other:")]
        if on and on[0] == prog["id"]:
            listed = on[1]
            if s:
                page_says = "accepting" if s["says"] == "yes" else "notAccepting"
                same = (page_says == listed) or (listed == "maybe")
                (agree if same else disagree).append(
                    {"program": prog["id"], "name": x["name"], "list": listed,
                     "page": page_says, "quote": s["quote"], "url": s["url"]})
            elif stale and not s:
                page_behind.append({"program": prog["id"], "name": x["name"],
                                    "list": listed, "page_names": stale[0]["year"][6:],
                                    "url": stale[0]["url"]})
            else:
                page_silent += 1
        elif s and P.get(prog["id"], {}).get("status") == "posted":
            only_own_page.append({"program": prog["id"], "name": x["name"],
                                  "says": s["says"], "quote": s["quote"], "url": s["url"]})
    agreement = {
        "listed_faculty_whose_page_names_this_cycle": len(agree) + len(disagree),
        "agree_with_the_list": len(agree),
        "disagree_with_the_list": len(disagree),
        "listed_but_page_silent": page_silent,
        "listed_but_page_still_on_an_earlier_cycle": len(page_behind),
        "state_status_on_own_page_but_on_no_program_list": len(only_own_page),
        "disagreements": disagree,
        "page_behind_list": page_behind[:40],
        "only_on_own_page": only_own_page[:60],
    }

    # --- staleness ----------------------------------------------------------
    ages = collections.Counter()
    oldest = None
    for prog, x in people:
        if x["verdict"] != "stale-only":
            continue
        lab = x["statements"][0]["year"][6:]
        n = cycles_old(lab, year)
        if n is not None:
            ages[n] += 1
            if oldest is None or n > oldest[0]:
                oldest = (n, prog["id"], x["name"], lab, x["statements"][0]["url"])
    staleness = {
        "stale_pages_by_cycles_out_of_date": {str(k): v for k, v in sorted(ages.items())},
        "oldest": ({"cycles_out_of_date": oldest[0], "program": oldest[1],
                    "name": oldest[2], "names": oldest[3], "url": oldest[4]}
                   if oldest else None),
    }

    # --- where and how ------------------------------------------------------
    where = collections.Counter()
    verbs = collections.Counter()
    fmts = collections.Counter()
    year_formats = formats(year)
    for _, x in people:
        s = dated(x)
        if not s:
            continue
        where["own profile" if s["url"] == x.get("profile") else "lab or personal site"] += 1
        q = s["quote"]
        verbs[next((name for name, rx in VERBS if re.search(rx, q, re.I)), "other")] += 1
        fmts[next((name for name, rx in year_formats if re.search(rx, q, re.I)),
                     "cycle named nearby, not in the sentence")] += 1

    # --- how hard it is to find out -----------------------------------------
    # Per program, the easiest place an applicant can learn who is taking
    # students: the program's own list; else faculty pages (how many of them
    # say so); else nowhere at all.
    tiers = collections.Counter()
    page_share = collections.Counter()
    silent_programs = []
    for prog in deep["programs"]:
        p = P.get(prog["id"], {})
        n = len(prog["people"])
        stating = sum(1 for x in prog["people"] if dated(x))
        if p.get("status") == "posted":
            tiers["program publishes a list"] += 1
            continue
        if stating:
            tiers["no list; some faculty pages say"] += 1
            share = stating / n if n else 0
            page_share["most faculty pages say (50%+)" if share >= .5 else
                       "a few faculty pages say (under 50%)"] += 1
        else:
            tiers["no list; no faculty page says either"] += 1
            silent_programs.append({"program": prog["id"], "faculty": n})
    findability = {
        "programs_by_easiest_source": dict(tiers),
        "no_list_programs_by_faculty_page_share": dict(page_share),
        "silent_programs": sorted(silent_programs, key=lambda r: -r["faculty"]),
    }

    # --- faculty with no page of their own -----------------------------------
    shared = [x for _, x in people if x.get("shared_page")]
    no_own_page = {
        "faculty_whose_profile_is_a_shared_listing": len(shared),
        "distinct_shared_pages": len({x.get("profile") for x in shared}),
        "of_whom_their_entry_states_a_status": sum(1 for x in shared if x["statements"]),
    }

    # --- how faculty say no ---------------------------------------------------
    no_ways = collections.Counter()
    for _, x in people:
        for s in x["statements"]:
            if s["says"] != "no":
                continue
            q = s["quote"]
            no_ways[next((lab for lab, rx in NO_WAYS if re.search(rx, q, re.I)), "other")] += 1

    return {
        "coverage": coverage,
        "findability": findability,
        "no_page_of_their_own": no_own_page,
        "ways_of_saying_no": dict(no_ways.most_common()),
        "by_program_status": {k: dict(v) for k, v in by_status.items()},
        "by_degree": {k: dict(v) for k, v in by_degree.items()},
        "agreement_with_published_lists": agreement,
        "staleness": staleness,
        "where_statements_live": dict(where),
        "verbs_faculty_use": dict(verbs.most_common()),
        "year_formats_faculty_use": dict(fmts.most_common()),
    }


def latest_all():
    files = sorted(glob.glob(os.path.join(DEEP, "deep-all-*.json")))
    return files[-1] if files else None


def write_archive(deep, m):
    """The season's counts, into the repo, as next season's baseline.

    Counts only. The per-person findings quote university pages and stay
    outside the repo in Tracker Snapshots/deep/.
    """
    verd = collections.Counter(p["verdict"] for prog in deep["programs"]
                               for p in prog["people"])
    a = m["agreement_with_published_lists"]
    out = {
        "_readme": (f"{deep['cycle']} whole-field deep sweep, kept so the next cycle's run can "
                    "be compared with it. Counts only: the per-person findings, with the "
                    "sentences quoted from university pages, stay outside the repo in "
                    "'Tracker Snapshots/deep/'. Written by scripts/field_metrics.py --archive. "
                    "See scripts/DEEP_SWEEP_TODO.md."),
        "cycle": deep["cycle"], "ran": deep["ran"], "programs_read": len(deep["programs"]),
        "faculty_read": deep["faculty_total"],
        "carried_forward_from_an_earlier_run": deep.get("carried_forward"),
        "verdicts": dict(verd.most_common()),
        "coverage": m["coverage"],
        "findability": {k: v for k, v in m["findability"].items() if k != "silent_programs"},
        "silent_program_ids": [r["program"] for r in m["findability"]["silent_programs"]],
        "no_page_of_their_own": m["no_page_of_their_own"],
        "by_program_status": m["by_program_status"], "by_degree": m["by_degree"],
        "agreement_with_published_lists": {k: v for k, v in a.items() if not isinstance(v, list)},
        "staleness_by_cycles_out_of_date": m["staleness"]["stale_pages_by_cycles_out_of_date"],
        "where_statements_live": m["where_statements_live"],
        "verbs_faculty_use": m["verbs_faculty_use"],
        "year_formats_faculty_use": m["year_formats_faculty_use"],
        "ways_of_saying_no": m["ways_of_saying_no"],
    }
    path = os.path.join(SITE, "data", "archive",
                        "deep-sweep-" + deep["cycle"].lower().replace(" ", "-") + ".json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    return path


def main():
    f = latest_all()
    if not f:
        print("no deep-all-*.json yet -- run: python scripts/deep_sweep.py --all")
        return 1
    deep = json.load(io.open(f, encoding="utf-8"))
    if not deep.get("complete"):
        print(f"{os.path.basename(f)} is partial ({deep.get('faculty_read')} of "
              f"{deep.get('faculty_total')}); counts below are provisional\n")
    data = json.load(io.open(os.path.join(SITE, "data", "programs.json"), encoding="utf-8"))
    star_map = json.load(io.open(os.path.join(SITE, "data", "star-map.json"),
                                 encoding="utf-8"))["map"]
    year = int(re.search(r"\d{4}", data.get("cycle", "Fall 2027")).group(0))
    m = compute(deep, data["programs"], star_map, year)

    out = os.path.join(DEEP, f"field-metrics-{datetime.date.today().isoformat()}.json")
    with io.open(out, "w", encoding="utf-8") as fh:
        json.dump({"_readme": "Written by Website/scripts/field_metrics.py from "
                              f"{os.path.basename(f)}. RECORD ONLY.", **m},
                  fh, indent=1, ensure_ascii=False)
    print(f"wrote {out}\n")
    if "--archive" in sys.argv:
        print(f"wrote {write_archive(deep, m)}\n")
    for section in ("coverage", "no_page_of_their_own", "by_program_status", "by_degree"):
        print(section.upper().replace("_", " "))
        for k, v in m[section].items():
            print(f"  {k:<48} {v}")
        print()
    a = m["agreement_with_published_lists"]
    print("AGREEMENT WITH PUBLISHED LISTS")
    for k, v in a.items():
        if not isinstance(v, list):
            print(f"  {k:<48} {v}")
    fd = m["findability"]
    print("\nHOW HARD IT IS TO FIND OUT (per program)")
    for k, v in {**fd["programs_by_easiest_source"],
                 **fd["no_list_programs_by_faculty_page_share"]}.items():
        print(f"  {k:<48} {v}")
    print("\nSTALENESS")
    print(f"  {m['staleness']['stale_pages_by_cycles_out_of_date']}")
    print(f"  oldest: {m['staleness']['oldest']}")
    for section in ("where_statements_live", "verbs_faculty_use", "year_formats_faculty_use",
                    "ways_of_saying_no"):
        print("\n" + section.upper().replace("_", " "))
        for k, v in m[section].items():
            print(f"  {v:>5}  {k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
