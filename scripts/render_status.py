# -*- coding: utf-8 -*-
"""Publish what the build knows about itself, to /status.json.

On 7 December 2026 a local clone 34 days out of date made a month of
published work look like it had never shipped, and the diagnosis that followed
-- "the daily build died on 3 November" -- was wrong in every particular. It
took a rejected push to find out. Nothing on the site could have settled it,
because the site published its content but never published its state.

This is that missing fact, written by the build itself at the moment it runs,
so "is it alive, and what has it got?" is one fetch of a 400-byte file and the
answer comes from the thing actually doing the work:

    curl -s https://theclinicalperspective.org/status.json

It is deliberately not in data/, which robots.txt disallows, and deliberately
boring: counts and dates, nothing that needs interpreting. The weekly check in
.github/workflows/health-check.yml reads it and fails the run -- which is how
GitHub emails you -- when the numbers stop making sense.
"""
import datetime
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
OUT = os.path.join(SITE, "status.json")


def _load(*parts):
    p = os.path.join(SITE, *parts)
    if not os.path.exists(p):
        return None
    with io.open(p, encoding="utf-8") as f:
        return json.load(f)


def render(published, scheduled):
    """published / scheduled: the two lists build.py has already split."""
    today = datetime.date.today().isoformat()

    progs = _load("data", "programs.json") or {}
    P = progs.get("programs", [])
    posted = [p for p in P if p.get("status") == "posted"]

    reels = (_load("data", "reels.json") or {}).get("posts", [])
    upcoming = sorted(e["day"] for e in reels if e["day"] >= today)

    fac_dir = os.path.join(SITE, "faculty")
    faculty = (len([f for f in os.listdir(fac_dir) if f.endswith(".html")])
               if os.path.isdir(fac_dir) else 0)

    status = {
        "_readme": ("Written by scripts/render_status.py on every build. If "
                    "builtOn is not recent, the daily build is not running."),
        "builtOn": today,
        "studies": {
            "published": len(published),
            "newest": published[-1]["date"] if published else None,
            "queued": len(scheduled),
            "next": scheduled[0]["date"] if scheduled else None,
        },
        "reels": {
            "queued": len(upcoming),
            "next": upcoming[0] if upcoming else None,
            "last": upcoming[-1] if upcoming else None,
        },
        "tracker": {
            "programs": len(P),
            "posted": len(posted),
            "acceptingFaculty": sum(len(p.get("accepting") or []) for p in posted),
            "updated": progs.get("updated"),
            "cycle": progs.get("cycle"),
            "cycleClosed": progs.get("cycleClosed"),
        },
        "facultyPages": faculty,
    }

    with io.open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(status, f, indent=1)
        f.write("\n")
    return status
