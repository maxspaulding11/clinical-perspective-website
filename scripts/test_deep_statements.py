# -*- coding: utf-8 -*-
"""Every sentence deep_sweep.py has ever read wrongly, and the right answer.

Each case is real text from a faculty page read in December 2026. The ones
marked "drop" were once counted as a statement about doctoral admissions and
are not; the others must be read exactly as shown. Run this after any change
to the reader, before a crawl -- a re-crawl of 364 pages takes fifteen
minutes, this takes under a second.

    python scripts/test_deep_statements.py
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deep_sweep as d  # noqa: E402

CASES = [
    # --- accepting, this cycle -------------------------------------------
    ("Ginley is actively recruiting for a new graduate student to start in Fall 2027.", "yes", "2027"),
    ("Swift is accepting one clinical PhD student for admission in fall 2027.", "yes", "2027"),
    ("Brown is accepting PhD students for admission in the upcoming (2027-2028) academic year.", "yes", "2027"),
    ("He will be accepting a graduate student for admission in Fall, 2027.", "yes", "2027"),
    ("Aubuchon-Endsley will be accepting a graduate student for 2027-2028.", "yes", "2027"),
    ("Advising Zheyue Peng (Graduate Student) Adon Rosen (Post Doctoral Fellow) Will be accepting "
     "new graduate students for Fall 2027 Societies Society for Research in Psychopathology", "yes", "2027"),
    # --- not accepting, this cycle ---------------------------------------
    ("Rieske will NOT be accepting graduate students for admission in fall 2027.", "no", "2027"),
    ("Short does not plan to accept a new PhD student advisee for the Fall 2027 semester.", "no", "2027"),
    ("Van Hecke will not be taking a new clinical psychology graduate student for matriculation "
     "in fall of 2027.", "no", "2027"),
    ("Advising Abigail Snow (Graduate Student) Will not be accepting new graduate students for "
     "Fall 2027 Quick Links Faculty/Staff Openings", "no", "2027"),
    ("Cromer is not reviewing applications for graduate students for Fall 2027.", "no", "2027"),
    # --- not accepting, no year ------------------------------------------
    ("Hames's primary role is clinical training; she does not admit graduate students.", "no", "undated"),
    # --- an earlier cycle ------------------------------------------------
    ("John will be accepting one graduate student for the 2020-2021 academic year through the "
     "Clinical Psychology Ph.D. program.", "yes", "other"),
    ("Allen is not accepting new graduate students for Fall 2025.", "no", "other"),
    ("Moore is accepting graduate student applications for the Fall 2026 cycle.", "yes", "other"),
    # --- 2026-2027: ambiguous, counted on its own --------------------------
    ("Professor Toth will not be accepting applications for graduate students for the 2026-2027 "
     "academic year.", "no", "ambiguous"),
    ("Warren is accepting PhD applications for the 2026-2027 cycle.", "yes", "ambiguous"),
    # --- must be dropped: once read as admissions, and are not -------------
    ("A: For students considering graduate or professional school, it is essential.", "drop", None),
    ("This not only activates students' preconceptions, making them more open to change, but also "
     "fosters a sense of belonging.", "drop", None),
    ("I am very interested in study abroad and plan to take Duquesne students abroad in the near "
     "future.", "drop", None),
    ("Regina Ybarra Not currently accepting undergraduate students Tags: Psychology-Faculty Please "
     "type your desired tags, e.g. research.", "drop", None),
    ("Before joining UAB she was a Postdoctoral Research Associate in the School of Education and "
     "Human Development at the University of Virginia.", "drop", None),
    ("I also supervise students in the MA Clinical Psychology program seeking to complete a "
     "clinical research externship under my supervision.", "drop", None),
    ("Clinical Psychology / Psychopathology Clinical Psychology Please type your desired tags, "
     "e.g. psychology.", "drop", None),
]


def main():
    bad = 0
    for text, says, year in CASES:
        got = d.statements(text, 2027)
        if says == "drop":
            ok = not got
            shown = "dropped" if ok else f"KEPT as {got[0]['says']}/{got[0]['year']}"
        else:
            ok = bool(got) and got[0]["says"] == says and got[0]["year"].split(":")[0] == year
            shown = f"{got[0]['says']}/{got[0]['year']}" if got else "nothing found"
        bad += not ok
        want = "drop" if says == "drop" else f"{says}/{year}"
        print(f"  {'ok  ' if ok else 'FAIL'}  want {want:<14} got {shown:<22} {text[:60]}")
    print(f"\n{len(CASES) - bad} of {len(CASES)} correct")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
