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
import re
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
    ("I currently plan to take on new doctoral students looking to start in the Fall of 2026.",
     "yes", "other"),
    ("I am not planning to admit a graduate student into my lab in the 2022 application / 2023 "
     "admission cycle.", "no", "other"),
    # An earlier cycle "and beyond" includes this one (Utah).
    ("I will NOT be recruiting graduate students for Fall 2026 and beyond.", "no", "2027"),
    # A year in the NEXT sentence must not date this one (Maine, full run).
    ("Allen is not accepting new graduate students for Fall 2025. Applications for Fall 2027 "
     "close on December 1.", "no", "other"),
    # --- 2026-2027: the word after it decides -----------------------------
    # UCF publishes its Fall 2027 list under "the 2026-2027 application round".
    ("The following faculty members are recruiting a new student for the 2026-2027 application "
     "round: Dr. Jacqueline Woerner, Dr. Amie Newins.", "yes", "2027", "Jacqueline Woerner"),
    # The same header on the page of someone it does NOT name says nothing about them.
    ("The following faculty members are recruiting a new student for the 2026-2027 application "
     "round: Dr. Jacqueline Woerner, Dr. Amie Newins.", "drop", None, "Jeffrey Bedwell"),
    ("Warren is accepting PhD applications for the 2026-2027 cycle.", "yes", "2027"),
    ("Kent will not be reviewing doctoral program applications for the 2026-2027 admissions "
     "cycle.", "no", "2027"),
    # Rochester names THIS cycle "2027-2028 academic year", so 2026-2027 is the last one.
    ("Professor Toth will not be accepting applications for graduate students for the 2026-2027 "
     "academic year.", "no", "other"),
    # Anything else naming 2026-2027 stays ambiguous.
    ("Professor Lee will be accepting graduate students for 2026-2027.", "yes", "ambiguous"),
    # --- abbreviations used to end the sentence --------------------------
    ("Fischer is NOT accepting Ph.D. students for the Fall 2027 application cycle.", "no", "2027"),
    ("Bai will be admitting a clinical psychology doctoral student to be co-mentored with Dr. "
     "Smith in Fall 2027.", "yes", "2027"),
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
    # Undergraduate RAs are not doctoral students, even with a cycle nearby.
    ("The PETAL lab is not currently recruiting undergraduate research assistants.", "drop", None),
    ("The C-CAP Lab is no longer recruiting Undergraduate Research Assistants (URAs) for the Fall "
     "2025 semester.", "drop", None),
    # "Help-seeking" is a research topic, not a professor seeking students.
    ("Help Seeking during Suicidal Crises PI: Aubrey Dueweke, Ph.D. This project examines "
     "treatment-seeking among doctoral students.", "drop", None),
    # A publication title.
    ("Safran, J. D., & Muran, J. C. (2000). Considering the alliance: doctoral students and "
     "rupture repair. Journal of Psychotherapy Integration.", "drop", None),
    # A directory's filter widget, present on every profile (University of Alabama).
    ("Department of Psychology Bradley White Filter View All Faculty & Staff Faculty (60) Staff "
     "(19) Accepting graduate students Not accepting students Emeritus (15)", "drop", None),
    # The same widget further along, where "Emeritus (15)" is out of reach.
    ("Instructors (3) Professors (35) Accepting Students Accepting graduate students Accepting "
     "research assistants Accepting undergraduate students Not accepting students Specialty "
     "All Specialties Clinical Psychology (19)", "drop", None, "Beverly Thorn"),
    # A pointer to where the answer is.
    ("and prospective PhD applicants interested in being mentored by me (including whether I "
     "will be considering PhD applications during an upcoming application cycle)--refer to the "
     "Applying page.", "drop", None),
    # "graduate students" inside "undergraduate students".
    ("Director, CARE Lab Curriculum Vitae ORCID Currently accepting undergraduate students Not "
     "currently accepting undergraduate students Tags: Clinical Samples", "drop", None),
    # --- a "Accepting students?" field label, and the answer after it (UNM) --
    ("Implementation strategies to improve the healthcare system Profile: Accepting students?",
     "drop", None),
    ("Profile: Accepting students? Dr. Erickson will not be accepting a new student for Fall "
     "2026.", "no", "other"),
    ("Profile: Accepting students? I hope to accept a new graduate student to begin Fall 2027 "
     "and so will be reviewing applications.", "yes", "2027"),
    # A bare year after "in" is a start date (UNM).
    ("Opportunities for Future Graduate Students Dr. Smith does not plan to take a new graduate "
     "student in 2024.", "no", "other"),
    ("I plan to take a new graduate student in 2027.", "yes", "2027"),
    # A structured likelihood field (UNM): "high" is yes, "low" must be no.
    ("Lab Likelihood of taking on graduate students is high.", "yes", "undated"),
    ("Lab Likelihood of taking on graduate students is low.", "no", "undated"),
    # --- field labels: read the ANSWER, never the label (whole-field audit) --
    ("Website Accepting Students: Not at this time Accepting Students: Dr Weiss will not be "
     "accepting new doctoral graduate students for the 2027-2028 academic year.", "no", "2027"),
    ("Office Location: Chafee 108 Accepting Students: Dr Beevers will not be accepting new "
     "doctoral graduate students for the 2027-2028 academic year.", "no", "2027",
     "Christopher G. Beevers"),
    ("Click Here For Representative Publications Accepting Graduate Students Yes Contact "
     "Kathryn A. Roecklein", "yes", "undated", "Kathryn A. Roecklein"),
    ("Accepting Graduate Students No Contact Daphne A. Henry PhD", "no", "undated",
     "Daphne A. Henry"),
    ("Does Dr Smith plan to recruit a doctoral student for the next incoming class? Yes",
     "yes", "undated", "Jane Smith"),
    # A question with no answer after it (Kent State).
    ("Graduate Areas: Clinical - Child Clinical Does Dr Flessner plan to recruit a doctoral "
     "student for the next incoming class? Specialty: Child and Adolescent", "drop", None,
     "Christopher Flessner"),
    # An area field: clinical counts, another area says nothing (Virginia Tech).
    ("Accepting students in Clinical Science Research Center/Lab Relationships and Stress Lab "
     "Short Bio", "yes", "undated"),
    ("Accepting students in Cognitive Neuroscience & Biopsychology Web Link Fralin Biomedical",
     "drop", None),
    ("Updated: 12/01/26 Faculty Core Faculty Accepting RA's Clinical Experience Degrees Ph.D.",
     "drop", None),
    # --- about someone else, or about faculty in general --------------------
    ("Dr Conley does not plan to accept a new graduate student for Fall 2027.", "drop", None,
     "Maria Kalantzis"),
    ("Dr Conley does not plan to accept a new graduate student for Fall 2027.", "no", "2027",
     "Colleen Conley"),
    ("Faculty members who are interested in accepting applications for PhD students in the "
     "2027 application cycle are noted below.", "drop", None),
    ("Unless otherwise noted below, all core faculty are accepting doctoral students.",
     "drop", None),
    # --- menus and study recruitment ---------------------------------------
    ("FAQs for Graduate Program Applicants Faculty Accepting Graduate Students Research "
     "Tenure-Track Faculty by Program Area Clinical", "drop", None),
    ("Graduate PhD Program Overview Apply Programs and Admitting Faculty Behavioral "
     "Neuroscience Program Handbook Clinical Psychology Program Handbook", "drop", None),
    ("All Psychology Faculty Clinical Psychology Faculty Recruiting Clinical PhD Candidates "
     "Bonita Klein-Tasman Professor", "drop", None),
    ("Current Research Ongoing Studies Seeking Participants People Publications Contact "
     "graduate students", "drop", None),
    # --- recruiting for ANOTHER program is a no for clinical ----------------
    ("Reviewing graduate applications for Fall 2027 (Not recruiting Clinical Area applicants).",
     "no", "2027"),
    ("For Fall 2027 applications, Dr Alvarez is recruiting for the Biological and Health "
     "program only.", "no", "2027", "Gabriella Alvarez"),
    # --- third whole-field audit --------------------------------------------
    ("Dr Ehrenreich-May will NOT be reviewing applications for the Clinical Psychology PhD "
     "program in the 2026-2027 graduate application cycle.", "no", "2027", "Jill Ehrenreich-May"),
    ("Dr Farris WILL be reviewing applications for admissions for the Clinical Psychology PhD "
     "program for Fall 2027.", "drop", None, "Brianna Altman"),
    ("Her teaching style emphasizes creating a safe and welcoming environment for students in "
     "the PhD program.", "drop", None),
    ("Health related quality of life of rural clients seeking telepsychology services for "
     "graduate students.", "drop", None),
    ("For future Clinical Psychology PhD applicants, Dr Stough is not planning on accepting a "
     "graduate student for the 202 6-2027 school year.", "no", "other", "Cathy Stough"),
    # --- second whole-field audit -------------------------------------------
    ("Dr Schiffman is not accepting PhD students for Fall 2027. However, Dr Martin is "
     "accepting students and the UCI Psychological Sciences Department is accepting PhD "
     "applications for Fall 2027.", "no", "2027", "Jason Schiffman"),
    ("Interim Dean, Graduate School Dr Shaffer is not currently supervising undergraduate "
     "researchers or accepting new graduate students.", "no", "undated", "Anne Shaffer"),
    ("ACCEPTING NEW GRADUATE STUDENTS ? Yes, Dr Waldstein is accepting a new graduate student "
     "for Fall 2025.", "yes", "other", "Shari Waldstein"),
    ("Prospective Graduate Students The SPIRIT Lab will be considering applications for Fall "
     "202 7 admissions.", "yes", "2027"),
    ("Our graduate students are trained in the clinic. The lab does not admit graduate "
     "students directly.", "drop", None),
    ("I am accepting applications for Clinical and Applied Psychological Sciences PhD students "
     "for the incoming 2018-2019 academic year.", "yes", "other"),
    ("Lab Area: Developmental Psychology Actively Recruiting Undergraduate Researchers: Yes "
     "Actively Recruiting Graduate Students: Yes Genes, Environment", "drop", None),
    ("Dr Su is accepting new graduate students in the Developmental Psychology PhD program.",
     "drop", None, "Jinni Su"),
    ("Auburn psychology researcher seeking to improve treatment options for alcohol use "
     "disorder. Education PhD, Clinical Psychology", "drop", None),
    ("A program for graduate students and therapists seeking certification in the PhD "
     "clinical model.", "drop", None),
    ("Guidelines for designing, reporting, and reviewing research using qualitative methods "
     "for graduate students.", "drop", None),
    ("Parenting Preferences & Styles We're recruiting! Graduate students in our PhD lab",
     "drop", None),
    ("Sorry, but my PhD lab is full for this academic year. Well, I am reviewing applications "
     "for the Clinical Psychology PhD Program for Fall 2027 admission.", "no", "undated"),
    ("The UCI Psychological Sciences Department is accepting PhD applications for Fall 2027.",
     "drop", None, "Jason Schiffman"),
    # --- a directory's own status label, directly before the person's name --
    ("Directors Directory Department of Psychology Not accepting students Beverly E. Thorn "
     "Filter View All Faculty & Staff Faculty (60) Staff (19)", "no", "undated", "Beverly Thorn"),
    ("Directors Directory Department of Psychology Accepting graduate students Randall T. "
     "Salekin Filter View All Faculty & Staff Faculty (60) Staff (19)", "yes", "undated",
     "Randall Salekin"),
    ("Department of Psychology Not accepting students Forrest R. Scogin Jr. Filter View All "
     "Faculty & Staff Faculty (60)", "no", "undated", "Forrest Scogin Jr."),
]


def main():
    bad = 0
    for case in CASES:
        text, says, year = case[:3]
        name = case[3] if len(case) > 3 else None
        got = d.statements(text, 2027, name)
        if says == "drop":
            ok = not got
            shown = "dropped" if ok else f"KEPT as {got[0]['says']}/{got[0]['year']}"
        else:
            ok = bool(got) and got[0]["says"] == says and got[0]["year"].split(":")[0] == year
            shown = f"{got[0]['says']}/{got[0]['year']}" if got else "nothing found"
        bad += not ok
        want = "drop" if says == "drop" else f"{says}/{year}"
        print(f"  {'ok  ' if ok else 'FAIL'}  want {want:<14} got {shown:<22} {text[:60]}")
    # Shared pages: only this person's stretch of a listing is read.
    page = ("Faculty Kim Ohr, PhD Not taking new students Associate Professor. "
            "Allegra Anderson, PhD Associate Professor of Psychology, Director. "
            "Joseph R. Scardapane, PhD Not taking new students Assistant Provost. "
            "Ademola Fawole, Psy.D. , Adjunct Professor. Not currently accepting students "
            "Staff Sherri Vega, Program Assistant")
    others = ("Allegra Anderson", "Joseph R. Scardapane", "Ademola Fawole")
    for who, want in (("Allegra Anderson", None), ("Joseph R. Scardapane", "no"),
                      ("Ademola Fawole", "no")):
        sec = d.own_section(page, who, [o for o in others if o != who])
        got = d.statements(sec, 2027, who, listing=True)
        says = got[0]["says"] if got else None
        ok = says == want
        bad += not ok
        print(f"  {'ok  ' if ok else 'FAIL'}  shared page: {who:<22} want {want} got {says}")
    # Next season: every case, with every year moved on by one, read for the
    # next cycle, must give the same answers. This is what catches a year
    # written into a pattern instead of built by year_patterns().
    def shift(s):
        s = re.sub(r"\b(?:19|20)\d\d\b", lambda m: str(int(m.group()) + 1), s)
        s = re.sub(r"(?<=\d[-–/])\d\d\b", lambda m: f"{(int(m.group()) + 1) % 100:02d}", s)
        return re.sub(r"\b202 (\d)\b", lambda m: f"202 {int(m.group(1)) + 1}", s)

    def key(found, y):
        return [(x["says"], x["year"].split(":")[0].replace(str(y), "Y")) for x in found]

    moved = 0
    for case in CASES:
        name = case[3] if len(case) > 3 else None
        if key(d.statements(case[0], 2027, name), 2027) != \
                key(d.statements(shift(case[0]), 2028, name), 2028):
            moved += 1
            print(f"  FAIL  reads differently as Fall 2028: {shift(case[0])[:70]}")
    bad += moved
    total = len(CASES) * 2 + 3
    print(f"\n{total - bad} of {total} correct (each case read for Fall 2027 and for Fall 2028)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
