# -*- coding: utf-8 -*-
"""Read every faculty page behind the programs that publish no list.

sweep.py reads one URL per program. For 39 programs that is the wrong page:
21 spread the answer across individual lab sites and 18 tell applicants to
contact faculty directly, so the program page says nothing and the tracker
said "No list published" -- true at the program level, and the wrong thing to
tell an applicant when the answer is sitting one click away. Tulsa is the
example: its answer is on six lab sites, and only one was ever read.

For each faculty member on those programs' rosters this reads their
university profile and up to two lab sites linked from it, and records every
sentence that says whether they are taking students -- with the exact quote,
the URL, which way it points, and which year it is about. Nothing is claimed
without the sentence that says it.

RECORD ONLY. This writes a findings file and a summary. It does not touch
data/programs.json, and nothing it finds goes on the site until a person has
read it. Page text is third-party, so the findings live beside the Website
folder like sweep.py's snapshots, not in git.

    python scripts/deep_sweep.py                 # the 39
    python scripts/deep_sweep.py --program university-of-tulsa-phd
    python scripts/deep_sweep.py --limit 3       # calibration run

Polite by construction: it identifies itself and gives an address, obeys
robots.txt, reads one page at a time from any one university with a pause
between, and skips profile links already known to be dead.
"""
import argparse
import collections
import concurrent.futures as cf
import datetime
import functools
import http.cookiejar
import html as html_mod
import io
import json
import os
import re
import sys
import threading
import types
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import sweep  # noqa: E402  -- same vocabulary, same page reading

OUT_DIR = os.path.join(os.path.dirname(SITE), "Tracker Snapshots", "deep")
URLCACHE = os.path.join(HERE, "profile-urls.json")

UA = ("Mozilla/5.0 (compatible; TCPResearch/1.0; "
      "+https://theclinicalperspective.org/about.html; "
      "theclinicalperspective@gmail.com)")
PAUSE = 1.5          # seconds between two requests to the same university
MAX_LAB_LINKS = 2

PEOPLE = re.compile(r"\b(?:students?|applicants?|applications?|mentees?|trainees?|"
                    r"graduate|doctoral|ph\.?\s?d)\b", re.I)
# A lab recruiting an undergraduate RA is not a lab taking a doctoral student,
# and it is the commonest false "accepting" on a faculty page.
NOT_DOCTORAL = re.compile(r"undergraduate|research assistants?|\bRAs?\b|post-?doc|"
                          r"volunteer|summer intern|high school", re.I)
# \b before "doctoral": "Postdoctoral Research Associate" in a bio was being
# read as a statement about doctoral students (UAB, full run).
# \b before "graduate" too: "graduate students" matched inside "under-graduate
# students", so UT Dallas's undergraduate tag widget passed as doctoral.
DOCTORAL = re.compile(r"\bgraduate students?|\bdoctoral|ph\.?\s?d|\bpsy\.?\s?d|clinical psychology "
                      r"program|\bgrad students?", re.I)
# "whether I will be considering PhD applications... refer to the Applying
# page" (Montclair) is a pointer to where the answer is, not the answer.
CONDITIONAL = re.compile(r"\b(?:whether|if)\b[^.]{0,30}$", re.I)
# Never about doctoral admission, whatever else the sentence says. An MA
# student "seeking to complete a clinical research externship under my
# supervision" read as accepting (Montclair, full run).
NEVER_ADMISSION = re.compile(r"externship|practicum|\bM\.?A\.? (?:clinical|program|student)|"
                             r"master'?s (?:student|program)", re.I)
# A negation counts only when it sits immediately before the verb. Reading it
# anywhere in a 400-character chunk let a stray "not" flip the meaning on pages
# with no full stops.
NEG_NEAR = re.compile(r"\b(?:not|no longer|won'?t|will not|isn'?t|aren'?t|unable to|"
                      r"do(?:es)? not|cannot|can'?t|never)\b(?:\W+\w+){0,3}\W*$", re.I)
TRIGGER_NEG = re.compile(r"\bdo(?:es)? not\s+(?:admit|take|accept|mentor|supervise)\b|"
                         r"\bno\s+(?:new\s+)?(?:openings?|space|slots?|positions?)\b|"
                         r"\blab is full\b|\bnot accepting students\b", re.I)
# "2026-2027" is decided by the word after it, on evidence rather than guess:
#   UCF publishes its Fall 2027 list as "recruiting a new student for the
#   2026-2027 application round" -- applying during 2026-27 for Fall 2027.
#   Rochester names this cycle "the 2027-2028 academic year", so its "2026-2027
#   academic year" is the cycle before.
# Anything else naming 2026-2027 is left ambiguous and counted on its own.
#
# Every pattern that names a year is built by year_patterns(year) below, from
# the cycle being read (--year), so the same rules work for Fall 2028 next
# season. The examples in these comments use the Fall 2027 cycle they came
# from: "2026-2027" means "the year before the cycle, to the cycle".
#
# A bare year as the time of entry: "take a new graduate student in 2024"
# (UNM). Only after a word that makes it a start date, because bare years are
# everywhere else on a faculty page -- publications, "since 2015".
# A structured "likelihood" field (UNM): "Likelihood of taking on graduate
# students is high" is a yes; the same field saying "low" must not be.
LIKELY_NO = re.compile(r"(?:likelihood|chance|probability)[^.]{0,70}?\b(?:is|are)\s+"
                       r"(?:very\s+)?(?:low|unlikely|none|zero|minimal|slim)\b", re.I)
BEYOND = re.compile(r"\s*(?:and\s+(?:beyond|later|after|thereafter)|onwards?|going forward)",
                    re.I)
# Earlier cycles written as "fall of 2026", "Fall, 2025", or "the 2022
# application / 2023 admission cycle" (Utah) are OTHER_EXTRA in
# year_patterns(); OTHER_YEAR there only knew "Fall 2026" and plain ranges.
# A professor recruiting is not "help-seeking", "care-seeking" or
# "treatment-seeking": ETSU's project on "Help Seeking during Suicidal Crises"
# read as a professor seeking students.
NOT_RECRUITING = re.compile(r"(?:help|care|treatment|service|information)[- ]seeking|"
                            r"seeking\s+(?:\w+\s+)?(?:help|care|treatment|services?|support)",
                            re.I)
# Publication lists. A citation is never an admissions statement, and its
# title words -- "suicidal adolescents", "therapists' eyes" -- were read as
# one (Adelphi).
CITATION = re.compile(r"\(\s*(?:19|20)\d\d[a-z]?\s*\)|\bet al\b|\bdoi\b|journal of|"
                      r"\bvol\.|\bpp\.", re.I)
# A directory page whose filter widget offers "Accepting graduate students" and
# "Not accepting students" as options, on every profile. At the University of
# Alabama that made every faculty member read as accepting, whatever their own
# status said.
#
# But the same pages DO carry each person's own status, as a label directly
# before their name: "Not accepting students Beverly E. Thorn", "Accepting
# graduate students Randall T. Salekin". The widget's labels are followed by
# more labels, never a name. So inside a directory's facet area a status is
# kept only when the person's own surname follows it.
DIRECTORY_FILTER = re.compile(r"filter view all|all specialties|"
                              r"(?:faculty|staff|emeritus|instructors|professors|adjunct|"
                              r"lecturers?)\s*\(\d+\)", re.I)
NAME_SUFFIX = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv", "phd", "ph.d.", "md"}


# The answer after a field label or a question.
ANSWER = re.compile(r"\s*[:\-]?\s*(yes|no|not at this time|not currently|not this (?:year|cycle))\b",
                    re.I)
LABEL_ANSWER = re.compile(r"(?:\s+(?:new\s+)?(?:graduate|doctoral|phd)?\s*"
                          r"(?:students|applicants|applications))?\s*[:?]?\s*"
                          r"(yes|no|not at this time|not currently|not this (?:year|cycle))\b",
                          re.I)
AREA_LABEL = re.compile(r"\s+students\s+in\s+(.{3,50})")
# A colon label whose answer is a whole sentence: "Accepting Students: Dr
# Beevers will not be accepting...". The label must be skipped, or -- sharing
# a sentence with the real answer -- it would be read first, as "yes".
LABEL_COLON = re.compile(r"(?:\s+(?:new\s+)?(?:graduate|doctoral|phd)?\s*"
                         r"(?:students|applicants|applications))?\s*:", re.I)
# Study recruitment, not admissions: "Ongoing Studies Seeking Participants".
PARTICIPANTS = re.compile(r"(?:seeking|recruiting)\s+(?:research\s+|study\s+)?participants|"
                          r"participants?\s+(?:needed|wanted)", re.I)
GENERIC_SUBJECT = re.compile(r"\b(?:faculty(?:\s+members)?|all\s+(?:core\s+)?faculty|"
                             r"the\s+following\s+(?:faculty|mentors|labs)|these\s+faculty)"
                             r"(?:\s+\w+){0,6}\s*$", re.I)
# Only a name that is the SUBJECT: "Adjunct Professor. Not currently
# accepting" (Rowan) is a title and a sentence end, not a "Professor Not".
OTHER_PERSON = re.compile(r"\b(?:Dr|Prof|Professor)\s+([A-Z][A-Za-z'\-]+)"
                          r"(?=\s+(?:[A-Z][A-Za-z'\-]+\s+)?(?i:is|will|does|did|has|had|"
                          r"plans?|was|would|may|might|can|cannot|currently|anticipates|"
                          r"expects|hopes|intends)\b)")
NOT_CLINICAL = re.compile(r"\bnot\s+recruiting\s+clinical\b", re.I)
ONLY_PROGRAM = re.compile(r"\b(?:for|in)\s+the\s+([\w&,\- ]{2,60}?)\s+(?:program|area|track|"
                          r"concentration)\s+only\b", re.I)
# The subject is an institution, not this person: "the UCI Psychological
# Sciences Department is accepting PhD applications" (Irvine).
INSTITUTION_SUBJECT = re.compile(r"\b(?:department|program|university|school|college)"
                                 r"(?:\s+(?:is|are|will|has|have|be|been|currently|now|"
                                 r"also|not|still))+\s*$", re.I)
# A professor in ANOTHER area: "Lab Area: Developmental Psychology ...
# Actively Recruiting Graduate Students: Yes" (Arizona State), "accepting new
# graduate students in the Developmental Psychology PhD program".
AREA_FIELD = re.compile(r"\bArea:\s*([A-Z][\w&,\- ]{2,40}?)\s+(?:Actively|Accepting|"
                        r"Recruiting|Lab\b)", re.I)
OTHER_PROGRAM = re.compile(r"\b(?:in|for|to|into)\s+(?:the|our|my)\s+([\w&,\- ]{2,50}?)\s+"
                           r"(?:PhD\s+|doctoral\s+|graduate\s+)?(?:program|area|track)\b", re.I)
FIELD_WORD = re.compile(r"developmental|social|cognitive|neuroscience|quantitative|"
                        r"industrial|organizational|counseling|school psychology|experimental|"
                        r"biological|behavioral neuro|perception|human factors|"
                        r"community psychology", re.I)
# What follows the verb is not a person: "seeking to improve treatment",
# "therapists seeking certification", "reviewing research using qualitative
# methods", "seeking training in MRI methods".
BAD_OBJECT = re.compile(r"\s*(?:to\s+(?!(?:accept|take|recruit|admit|mentor|work|supervise|"
                        r"bring|add|welcome|have|hire)\b)\w+|certification|training|research\b|"
                        r"funding|grants?\b|manuscripts?|papers?\b|articles?\b|!|"
                        r"(?:and\s+\w+\s+)?(?:environment|atmosphere|space|community|"
                        r"classroom|culture)\b)", re.I)
# "The lab does not admit graduate students directly": a pointer to the
# program's admissions, not a refusal (Southern Miss).
DIRECTLY = re.compile(r"\badmit\w*\b[^.]{0,40}\bdirectly\b", re.I)
# "not currently supervising undergraduate researchers or accepting new
# graduate students" (Georgia): the "not" covers both verbs.
NEG_OR = re.compile(r"\b(?:not|no longer|neither|never)\b[^.;:!?]{0,80}\b(?:or|nor)\s+$", re.I)
# A clause with its own time words does not borrow a year from its
# neighbours: "my lab is full for this academic year" sat next to "Fall 2027"
# and became a Fall 2027 refusal (Kentucky).
OWN_TIME = re.compile(r"\bthis\s+(?:academic\s+|school\s+)?(?:year|semester|term)\b|"
                      r"\bcurrent\s+(?:academic|school)\s+year\b", re.I)
_CONNECTORS = {"and", "of", "for", "the", "by", "in", "to", "a", "an", "or", "&", "/", "-"}


def menu_like(text, a, b):
    """A title-case menu link rather than a sentence.

    Only a verb that itself starts with a capital qualifies, and only when the
    words around it are mostly capitalised too -- "Faculty Accepting Graduate
    Students Research Tenure-Track Faculty by Program Area" -- because a
    sentence has lower-case words in it and a menu does not.
    """
    if not text[a].isupper():
        return False
    words = [w for w in re.findall(r"[A-Za-z][\w'\-]*", text[max(0, a - 60): b + 60])
             if w.lower() not in _CONNECTORS]
    if len(words) < 6:
        return False
    caps = sum(1 for w in words if w[0].isupper())
    return caps / len(words) >= 0.75


def same_person(found, name):
    """Is the "Dr <found>" in a sentence the person whose page this is?"""
    f = found.lower().strip("'-")
    parts = [w.lower().strip(".,") for w in (name or "").replace("-", " - ").split()]
    full = (name or "").lower()
    return f in full or any(p and (p == f or f.startswith(p) or p.startswith(f))
                            for p in parts if len(p) > 2)


def surname(name):
    parts = [w for w in (name or "").replace(",", " ").split()
             if w.lower() not in NAME_SUFFIX]
    return parts[-1] if parts else ""
# Full stops inside abbreviations ended sentences early: "Fischer is NOT
# accepting Ph." and "co-mentored with Dr." Normalised before splitting.
# "Dr." becomes "Dr " with its space kept: "Dr.Farchione" (BU) had come out
# as "DrFarchione".
ABBREV = [(re.compile(r"\bPh\.\s?D\.", re.I), "PhD"), (re.compile(r"\bPsy\.\s?D\.", re.I), "PsyD"),
(re.compile(r"\bDr\.\s*"), "Dr "),
          (re.compile(r"\bM\.\s?A\.", re.I), "MA"), (re.compile(r"\bU\.S\."), "US"),
          (re.compile(r"\bProf\."), "Prof")]
NEG = re.compile(r"\b(?:not|no longer|won'?t|will not|isn'?t|aren'?t|unable to|"
                 r"do(?:es)? not|cannot|can'?t)\b[^.;:]{0,45}?\b(?:accept|tak|recruit|"
                 r"review|consider|admit|seek|mentor|supervis|open|plan)", re.I)
NO_OPENINGS = re.compile(r"\bno\s+(?:new\s+)?(?:openings?|space|slots?|positions?)\b|"
                         r"\bsabbatical\b|\bon leave\b|\blab is full\b", re.I)
@functools.lru_cache(maxsize=None)
def year_patterns(year):
    """Every year-dependent pattern, built for the cycle being read.

    Until December 2026 these were written out for Fall 2027 ("2026-2027",
    "2027", "20(?:1\\d|2[0-6])"), which would have read Fall 2028 pages as
    out of date. Y is the cycle (Fall Y); P = Y-1.
    """
    Y, P = year, year - 1
    y2 = f"{Y % 100:02d}"

    def alt(years, two_digit=False):
        return "(?:" + "|".join(f"{y % 100:02d}" if two_digit else str(y) for y in years) + ")"

    before = range(2010, Y)                # every earlier entry year
    before2 = range(2010, Y - 1)           # earlier, excluding the year before
    other_fall = list(before) + [Y + 1]    # a fall that is not this one
    rng = rf"\b{P}\s*[-–/]\s*(?:20)?{y2}"
    starts = r"\b(?:in|for|during|beginning|starting|start|begin)\s+(?:the\s+)?"
    return types.SimpleNamespace(
        RANGE_THIS=re.compile(rng + r"\s+(?:(?:graduate|doctoral|phd)\s+)?"
                              r"(?:application|admissions?|cycle|round)", re.I),
        BARE_THIS=re.compile(starts + rf"(?:fall\s+|autumn\s+)?{Y}\b", re.I),
        BARE_OTHER=re.compile(starts + r"(?:fall\s+|autumn\s+|spring\s+|summer\s+)?"
                              rf"({alt(before)})\b", re.I),
        RANGE_LAST=re.compile(rng + r"\s+(?:academic\s+year|school\s+year|year|class)", re.I),
        AMBIG_YEAR=re.compile(rng + r"\b", re.I),
        OTHER_EXTRA=re.compile(rf"(?:fall|autumn)\s*(?:of\s+|,\s*){alt(before)}\b|"
                               rf"\b{alt(before2)}\s+(?:application|admissions?)\b", re.I),
        OTHER_YEAR=re.compile(rf"(?:fall|autumn)\s*'?\s*({alt(other_fall)}|"
                              rf"{alt(other_fall, True)}\b)|"
                              rf"\b({alt(before2)})\s*[-–/]\s*(?:20)?\d\d\b|"
                              rf"\b({Y + 1})\s*[-–/]\s*(?:20)?{(Y + 2) % 100:02d}\b", re.I),
    )
SOCIAL = re.compile(r"twitter\.com|x\.com|linkedin|facebook|instagram|youtube|"
                    r"scholar\.google|researchgate|orcid|bsky|mailto:|\.pdf(?:$|\?)", re.I)
# When the STUDENT is the one considering or seeking -- "for students
# considering graduate school", "applicants seeking a mentor" -- the sentence
# says nothing about whether the professor is taking anyone. Calibration on
# Tulsa marked Takakuni Suzuki as accepting from exactly that sentence.
STUDENT_SUBJECT = re.compile(
    r"\b(?:students?|applicants?|those|you|individuals|undergraduates?)\s+"
    r"(?:who\s+are\s+|that\s+are\s+)?(?:considering|seeking|interested|"
    r"applying|looking|planning|hoping)", re.I)
# A page's banner reads as one long "sentence" because there is no full stop
# until the first paragraph. Tulsa's lab site produced "Perinatal
# Psychobiology Laboratory - at The University of Tulsa Skip to content...".
CHROME = re.compile(r"skip to (?:main )?content|main menu|toggle navigation|"
                    r"search this site|\bhome\s*\||please type your desired tags|"
                    r"is this you\?|powered by|create your own unique website", re.I)
LABLINK = re.compile(r"\blab\b|laboratory|research group|lab website|"
                     r"personal (?:web)?site|faculty website|research website", re.I)
ANCHOR = re.compile(r"<a\b[^>]*href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)

_host_lock = collections.defaultdict(threading.Lock)
_host_last = {}
_robots = {}
_robots_lock = threading.Lock()

# Certificates are checked by Windows, as a browser checks them. Wyoming's
# server sends an incomplete certificate chain; browsers fetch the missing
# piece, Python's own check refuses the connection (9 profiles, Dec 2026).
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

# Cookies are kept, as every browser keeps them. Fordham sets one and
# redirects; without it the request bounced to a login page and 15 public
# profiles read as unreadable.
_opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

# Why a page was not read, in two kinds. BLOCKED: the university keeps
# automated readers out on purpose -- never worked around; those faculty go
# on a list to be checked by hand. Anything else is a failure on our side or
# a dead link, and is worth fixing.
BLOCKED = {"http-403", "bot-challenge", "block-page", "sign-in-required", "http-429",
           "robots-disallowed"}
DEAD = {"http-404", "http-410"}
SIGN_IN = re.compile(r"login\.microsoftonline\.com|/cas/login|/idp/profile/SAML|"
                     r"shibboleth|/adfs/ls|okta\.com/login|gateway_login", re.I)
RETRY = {"URLError", "TimeoutError", "ConnectionResetError", "RemoteDisconnected",
         "IncompleteRead", "http-500", "http-502", "http-503", "http-504", "http-520",
         "http-521", "http-522", "http-523", "http-524"}


# The whole request, not each piece of it. A socket timeout only fires when
# NOTHING arrives for that long, so a server dripping a byte every few seconds
# never trips it -- and r.read(n) then waits to fill n bytes. The second full
# run in December 2026 sat for 24 hours without finishing because of exactly
# this. Every request now has a wall-clock budget it cannot exceed.
REQUEST_BUDGET = 30
_robots_root_lock = collections.defaultdict(threading.Lock)


def _fetch(url, limit, budget=REQUEST_BUDGET):
    """(bytes, content_type, final_url, status, headers) within `budget`
    seconds total, or an exception."""
    deadline = time.time() + budget
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with _opener.open(req, timeout=15) as r:
        ctype = r.headers.get("Content-Type", "")
        chunks, total = [], 0
        while total < limit:
            if time.time() > deadline:
                raise TimeoutError(f"over {budget}s")
            # read1 returns whatever has arrived instead of waiting to fill
            # the buffer, so the deadline is checked as the bytes trickle in.
            b = r.read1(65536)
            if not b:
                break
            chunks.append(b)
            total += len(b)
        return b"".join(chunks), ctype, r.geturl(), r.status, r.headers


def pdf_text(raw):
    """The text of a PDF. Wright State's clinical faculty list is one."""
    try:
        import pypdf
        doc = pypdf.PdfReader(io.BytesIO(raw))
        return " \n".join((pg.extract_text() or "") for pg in doc.pages[:40])
    except Exception:
        return ""


def allowed(url):
    """Obey robots.txt. Fetched once per university, never under a shared lock.

    The first version held ONE lock for every university while downloading a
    robots.txt, so a single slow server froze every thread in the run. Now
    only requests to that same university wait for it, and the fetch has the
    same wall-clock budget as everything else.
    """
    parts = urllib.parse.urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    with _robots_lock:
        rp = _robots.get(root)
    if rp is None:
        with _robots_root_lock[root]:
            with _robots_lock:
                rp = _robots.get(root)
            if rp is None:
                rp = urllib.robotparser.RobotFileParser(root + "/robots.txt")
                try:
                    raw = _fetch(root + "/robots.txt", 500_000, budget=15)[0]
                    rp.parse(raw.decode("utf-8", "replace").splitlines())
                except Exception:
                    rp.parse([])      # unreadable robots.txt: allow, as browsers do
                with _robots_lock:
                    _robots[root] = rp
    return rp.can_fetch(UA, url)


def get(url):
    """(html, status). One request at a time per university, paced, bounded.

    A failure that may be passing -- a dropped connection, a 5xx -- is tried
    once more after a pause (Wisconsin Psychiatry failed during the run and
    loaded fine an hour later). A refusal is never retried.
    """
    host = urllib.parse.urlsplit(url).netloc
    if not allowed(url):
        return None, "robots-disallowed"
    for attempt in (1, 2):
        html, status = _get_once(url, host)
        if status not in RETRY or attempt == 2:
            return html, status
        time.sleep(5)


def _get_once(url, host):
    with _host_lock[host]:
        wait = PAUSE - (time.time() - _host_last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        try:
            raw, ctype, final, code, headers = _fetch(url, 2_000_000)
            # Amazon's firewall answers a bot check with 202 and an empty
            # page (all of PHSU's catalog).
            if headers.get("x-amzn-waf-action") or (code == 202 and not raw):
                return None, "bot-challenge"
            if SIGN_IN.search(final) or (len(raw) < 3000 and SIGN_IN.search(
                    raw.decode("utf-8", "replace"))):
                return None, "sign-in-required"
            if "pdf" in ctype.lower():
                text = pdf_text(raw)
                return (html_mod.escape(text), "ok") if text.strip() else (None, "not-html")
            if "html" not in ctype and "text" not in ctype:
                return None, "not-html"
            return raw.decode("utf-8", "replace"), "ok"
        except urllib.error.HTTPError as e:
            if SIGN_IN.search(e.headers.get("Location", "") or ""):
                return None, "sign-in-required"
            return None, f"http-{e.code}"
        except Exception as e:
            return None, type(e).__name__
        finally:
            _host_last[host] = time.time()


def lab_links(html, base):
    out = []
    for href, label in ANCHOR.findall(html):
        text = re.sub(r"<[^>]+>|\s+", " ", label).strip()
        if not (LABLINK.search(text) or LABLINK.search(href)):
            continue
        url = urllib.parse.urljoin(base, href.strip())
        if not url.startswith(("http://", "https://")) or SOCIAL.search(url):
            continue
        if url.split("#")[0].rstrip("/") == base.split("#")[0].rstrip("/"):
            continue
        if url not in out:
            out.append(url)
        if len(out) >= MAX_LAB_LINKS:
            break
    return out


def _clause(text, a, b, reach=200):
    """The sentence around text[a:b], or a bounded window where there is none.

    Faculty pages often have no full stops for hundreds of characters -- a
    sidebar of courses, advisees and society memberships -- so the first
    version, which split on full stops, handed back 400-character blocks in
    which the actual claim was impossible to see. This anchors on the verb and
    stops at the nearest sentence end in each direction.
    """
    lo = max(0, a - reach)
    cut = max(text.rfind(c, lo, a) for c in ".!?")
    start = cut + 1 if cut >= lo else lo
    ends = [i for i in (text.find(c, b, b + reach) for c in ".!?") if i != -1]
    end = min(ends) + 1 if ends else min(len(text), b + reach)
    return start, end


def statements(text, year, name=None, listing=False):
    """Every statement saying whether this person is taking doctoral students.

    Anchored on the recruiting verb rather than on sentences, because the
    meaning lives in the few words around it: who is doing it, whether there is
    a "not" directly in front, and which cycle is named. Every rule below came
    from a statement that was wrongly read on a real page.
    """
    cyc = sweep.cycle_re(year)
    text = html_mod.unescape(text)
    for rx, rep in ABBREV:
        text = rx.sub(rep, text)
    text = re.sub(r"\s+", " ", text)
    # Markup splitting a year: "Fall 202<span>7</span>" (Southern Miss,
    # Cincinnati) came out as "Fall 202 7" and read as undated.
    text = re.sub(r"\b(20[0-3])\s(\d)\b", r"\1\2", text)
    hits = [(m.start(), m.end(), False) for m in sweep.VERB.finditer(text)]
    hits += [(m.start(), m.end(), True) for m in TRIGGER_NEG.finditer(text)]
    found, seen = [], set()
    for a, b, forced_neg in sorted(hits):
        start, end = _clause(text, a, b)
        clause = text[start:end].strip()
        near = text[max(0, a - 80): b + 80]
        if clause in seen or not PEOPLE.search(near) or CHROME.search(clause):
            continue
        if NOT_RECRUITING.search(near) or PARTICIPANTS.search(near):
            continue
        # A pointer to where the answer lives, not the answer.
        if CONDITIONAL.search(text[max(0, a - 40): a]):
            continue
        # A field label is never an answer -- but it is often followed by one,
        # and the answer is what to read. Four shapes, all from real pages:
        #   "Accepting students? I hope to accept..."   (UNM: the reply is
        #       its own sentence, caught on its own)
        #   "Does Dr X plan to recruit ...? Yes"         (Kent State Q&A)
        #   "Accepting Students: Not at this time"        (Rhode Island)
        #   "Accepting Graduate Students Yes Contact ..." (Pitt)
        label_answer = None
        ends = [i for i in (text.find(c, b, b + 220) for c in ".!?") if i != -1]
        if ends and text[min(ends)] == "?":
            m_ans = ANSWER.match(text, min(ends) + 1)
            if not m_ans:
                continue
            # "ACCEPTING NEW GRADUATE STUDENTS? Yes, Dr Waldstein is
            # accepting a new graduate student for Fall 2025" (UMBC): the
            # answer is a sentence with its own verb and year, read on its
            # own. The bare "Yes" would hide that it is two cycles old.
            rest = text[m_ans.end(): m_ans.end() + 150]
            stop = min([i for i in (rest.find(c) for c in ".!?") if i != -1] or [len(rest)])
            if sweep.VERB.search(rest[:stop]):
                continue
            label_answer = m_ans.group(1)
        else:
            m_lab = LABEL_ANSWER.match(text, b)
            if m_lab:
                label_answer = m_lab.group(1)
            elif LABEL_COLON.match(text, b):
                continue
            elif sweep.VERB.match(text, a) and text[a].isupper():
                # "Accepting students in Clinical Science" (Virginia Tech): an
                # area field. Clinical is a yes; another area says nothing
                # about the clinical program, so it is not counted at all.
                m_area = AREA_LABEL.match(text, b)
                if m_area:
                    if not re.search(r"clinical", m_area.group(1), re.I):
                        continue
                    label_answer = "yes"
        # Inside a directory's facet area, only a label followed by this
        # person's own name is about them; the rest is the filter widget.
        status_field = label_answer is not None
        if DIRECTORY_FILTER.search(near) and not status_field:
            sn = surname(name)
            if not (sn and re.search(r"\b" + re.escape(sn) + r"\b", text[b: b + 70])):
                continue
            status_field = True
        if not status_field:
            # A menu link, not a sentence: "Faculty Accepting Graduate
            # Students" (Georgia State, ~20 people), "Programs and Admitting
            # Faculty" (Ohio State), "Faculty Recruiting Clinical PhD
            # Candidates" (Milwaukee).
            if menu_like(text, a, b):
                continue
            # About faculty in general -- a list's header -- not this person:
            # "Faculty members who are interested in accepting ... are noted
            # below" (Rowan), "all core faculty are" (Hofstra).
            # Unless the list in the same sentence names this person: UCF's
            # "The following faculty members are recruiting...: Dr Jacqueline
            # Woerner, Dr Amie Newins" is a statement about Woerner.
            if GENERIC_SUBJECT.search(text[max(0, a - 70): a]):
                sn = surname(name)
                if not (sn and re.search(r"\b" + re.escape(sn) + r"\b", clause)):
                    continue
            if INSTITUTION_SUBJECT.search(text[max(0, a - 60): a]):
                continue
            if BAD_OBJECT.match(text, b):
                continue
        if DIRECTLY.search(clause):
            continue
        # A professor in another area, or recruiting into another program.
        m_area = AREA_FIELD.search(text[max(0, a - 150): a])
        if m_area and not re.search(r"clinical", m_area.group(1), re.I):
            continue
        m_prog = OTHER_PROGRAM.search(text[b: b + 90])
        if (m_prog and FIELD_WORD.search(m_prog.group(1)) and not ONLY_PROGRAM.search(clause)
                and not re.search(r"clinical", m_prog.group(1), re.I)):
            continue
        # About a DIFFERENT named person. "Dr Conley does not plan to accept"
        # was credited to a colleague whose page carried it (Loyola).
        m_who = None
        for m_who in OTHER_PERSON.finditer(text[max(0, a - 60): b]):
            pass
        if m_who and name and not same_person(m_who.group(1), name):
            continue
        if label_answer is not None:
            neg = label_answer.lower().startswith("n")
        else:
            neg = (forced_neg or bool(NEG_NEAR.search(text[max(0, a - 40): a]))
                   or bool(NEG_OR.search(text[max(0, a - 100): a]))
                   or bool(LIKELY_NO.search(clause)))
        # Recruiting, but for ANOTHER program, is a no for the clinical one:
        # "(Not recruiting Clinical Area applicants)" (Indiana), "recruiting
        # for the Biological and Health program only" (Pitt).
        if NOT_CLINICAL.search(clause):
            neg = True
        m_only = ONLY_PROGRAM.search(clause)
        if m_only and not re.search(r"clinical", m_only.group(1), re.I):
            neg = True
        # The student is the one considering or seeking.
        if not neg and STUDENT_SUBJECT.search(text[max(0, a - 50): b]):
            continue
        if NEVER_ADMISSION.search(near):
            continue
        # What is being recruited is the few words AFTER the verb. "Not
        # currently recruiting undergraduate research assistants" (Sam
        # Houston, Maine) was read as refusing PhD students because a
        # doctoral word appeared elsewhere in the wider window.
        # 35, not 60: "Accepting RA's Clinical Experience Degrees PhD" (Arizona)
        # reached a "PhD" further along and passed as doctoral.
        obj = text[b: b + 35]
        if NOT_DOCTORAL.search(obj) and not DOCTORAL.search(obj):
            continue
        if NOT_DOCTORAL.search(near) and not DOCTORAL.search(near):
            continue
        when = _which_cycle(clause, near, text[max(0, start - 160): end + 160], cyc, year)
        # An undated statement about "students" on a faculty page is usually
        # about teaching -- "making them more open to change", "plan to take
        # Duquesne students abroad" -- or a publication title. Naming a cycle
        # is what makes a sentence about admissions, so only undated ones must
        # name doctoral study and sit away from a citation.
        # A directory status label is a structured field the department keeps
        # for exactly this question, so it does not need the prose test.
        # So is one person's entry on a listing page: Rowan's "Ademola Fawole,
        # PsyD, Adjunct Professor ... Not currently accepting students".
        if when == "undated" and not status_field and not listing and (
                not DOCTORAL.search(near) or CITATION.search(near)):
            continue
        seen.add(clause)
        # Long clauses are cut around the verb, so the quote shows the claim
        # itself rather than the sidebar in front of it (Vanderbilt, Rochester).
        if len(clause) > 240:
            quote = text[max(start, a - 110): min(end, b + 130)].strip()
        else:
            quote = clause
        found.append({"quote": quote, "says": "no" if neg else "yes", "year": when})
    return found


def _which_cycle(clause, near, ctx, cyc, year):
    """Which cycle a statement names. The statement's own words decide first.

    A year in a neighbouring sentence is weaker evidence than one in this one:
    Maine's "no longer recruiting Undergraduate Research Assistants for the
    Fall 2025 semester" was dated Fall 2027 because 2027 appeared nearby. So
    the clause is read for a year of its own, and only a clause that names no
    year at all takes one from its surroundings.
    """
    yp = year_patterns(year)
    RANGE_THIS, RANGE_LAST, AMBIG_YEAR = yp.RANGE_THIS, yp.RANGE_LAST, yp.AMBIG_YEAR
    BARE_THIS, BARE_OTHER = yp.BARE_THIS, yp.BARE_OTHER
    OTHER_YEAR, OTHER_EXTRA = yp.OTHER_YEAR, yp.OTHER_EXTRA

    def other(m):
        return "other:" + re.sub(r"\s+", " ", m.group(0)).strip()

    # Ranges before single years: "2026-2027 application" contains the words
    # "2027 application", which on its own would read as this cycle.
    if RANGE_THIS.search(clause):
        return str(year)
    if RANGE_LAST.search(clause):
        return other(RANGE_LAST.search(clause))
    if cyc.search(AMBIG_YEAR.sub(" ", clause)):
        return str(year)
    if AMBIG_YEAR.search(clause):
        return "ambiguous:" + AMBIG_YEAR.search(clause).group(0)
    if BARE_THIS.search(clause):
        return str(year)
    m = OTHER_YEAR.search(clause) or OTHER_EXTRA.search(clause) or BARE_OTHER.search(clause)
    if m:
        # "for Fall 2026 and beyond" (Utah) names an earlier cycle and every
        # one after it, so it is a statement about this cycle too -- not an
        # out-of-date page.
        if BEYOND.match(clause, m.end()):
            return str(year)
        return other(m)
    if OWN_TIME.search(clause):
        return "undated"
    if cyc.search(AMBIG_YEAR.sub(" ", near)) or cyc.search(AMBIG_YEAR.sub(" ", ctx)):
        return str(year)
    return "undated"


def verdict(stmts, year):
    """One answer per person, preferring the most specific evidence.

    A statement naming this cycle beats everything. One naming "2026-2027"
    comes next -- it is dated, just not unambiguously -- and is reported as
    its own verdict rather than folded into either cycle. Undated statements
    come after, and a page that only names an earlier cycle is "stale-only".
    """
    def one(pool, suffix):
        says = {s["says"] for s in pool}
        if len(says) > 1:
            return "conflicting" + suffix
        return ("accepting" if "yes" in says else "not-accepting") + suffix

    dated = [s for s in stmts if s["year"] == str(year)]
    if dated:
        return one(dated, "")
    if any(s["year"].startswith("ambiguous:") for s in stmts):
        return "ambiguous-year"
    undated = [s for s in stmts if s["year"] == "undated"]
    if undated:
        return one(undated, "-undated")
    return "stale-only" if stmts else "no-statement"


CREDENTIALED = re.compile(r"\b([A-Z][A-Za-z'\-]+),\s*(?:Ph\.?\s?D|Psy\.?\s?D|Ed\.?\s?D|M\.?D)\b")


def own_section(text, name, others):
    """The part of a SHARED page that is about this person.

    197 faculty have, as their "profile", a page that lists many people -- a
    catalog, a program's faculty page. Read whole, every status on it was
    credited to all of them: Hofstra's "Ohr, PhD Not taking new students"
    went to two colleagues, Rowan's page gave Fawole ten statements about
    ten people. So only the stretch from this person's name to the next
    colleague's name is read. A page that never names them says nothing.
    """
    def spots(n):
        sn = surname(n)
        return [m.start() for m in re.finditer(r"\b" + re.escape(sn) + r"\b", text)] if sn else []

    mine = spots(name)
    if not mine:
        return ""
    mine_sn = (surname(name) or "").lower()
    theirs = {i for o in others if (surname(o) or "").lower() != mine_sn for i in spots(o)}
    # People on the page who are not on our roster still end a section:
    # Hofstra's "Ohr, PhD Not taking new students" ran on into Anderson's.
    theirs |= {m.start() for m in CREDENTIALED.finditer(text)
               if m.group(1).lower() != mine_sn}
    theirs = sorted(theirs)
    parts = []
    for i in mine:
        nxt = next((j for j in theirs if j > i), len(text))
        parts.append(text[i: min(nxt, i + 1500)])
    return " . ".join(parts)


def read_person(f, dead, year, others=(), colleagues=()):
    rec = {"name": f["name"], "id": f.get("id"), "profile": f.get("url"),
           "pages": [], "statements": []}
    url = f.get("url") or ""
    if not url.startswith(("http://", "https://")):
        rec["verdict"] = "no-profile"
        return rec
    if url in dead:
        rec["verdict"] = "dead-profile"
        return rec
    html, st = get(url)
    rec["pages"].append({"url": url, "status": st})
    if not html:
        rec["verdict"] = ("robots-disallowed" if st == "robots-disallowed" else
                          "blocked" if st in BLOCKED else
                          "dead-profile" if st in DEAD else "unreadable")
        return rec
    text = sweep.visible_text(html)
    if sweep.BLOCK_PAGE.search(text[:600]) and len(text) < 2000:
        rec["pages"][-1]["status"] = "block-page"
        rec["verdict"] = "blocked"
        return rec
    # A page naming five or more colleagues is a listing even when its URL is
    # this person's alone (Rowan's faculty page gave Fawole ten people's
    # statuses).
    named = [c for c in colleagues
             if surname(c) and re.search(r"\b" + re.escape(surname(c)) + r"\b", text)]
    if len(named) >= 5:
        others = tuple(set(others) | set(named))
    if others:
        rec["shared_page"] = len(others) + 1
        text = own_section(text, f["name"], others)
    for s in statements(text, year, f["name"], listing=bool(others)):
        rec["statements"].append({**s, "url": url})
    # A shared page's links belong to everyone on it, so none are followed.
    for lab in ([] if others else lab_links(html, url)):
        lh, ls = get(lab)
        rec["pages"].append({"url": lab, "status": ls})
        if lh:
            for s in statements(sweep.visible_text(lh), year, f["name"]):
                rec["statements"].append({**s, "url": lab})
    rec["verdict"] = verdict(rec["statements"], year)
    return rec


def interleave(jobs):
    """Order the work so consecutive jobs hit DIFFERENT universities.

    Requests to one university go one at a time (that is the politeness
    rule), so a queue ordered program by program left every worker waiting on
    the same host's lock while the others sat idle. Fine for 364 faculty;
    for the whole field it would have meant hours. Round-robin by host keeps
    the workers on different universities and the per-host rule intact.
    """
    by_host = collections.defaultdict(collections.deque)
    for j in jobs:
        by_host[urllib.parse.urlsplit(j[2].get("url") or "").netloc].append(j)
    queues = sorted(by_host.values(), key=len, reverse=True)
    out = []
    while queues:
        for q in queues:
            out.append(q.popleft())
        queues = [q for q in queues if q]
    return out


def targets(programs, everything=False):
    """The programs to read. By default the 39 whose program page publishes
    no list and points at faculty instead; with everything=True, every program
    with a roster, so faculty pages can be checked against published lists."""
    if everything:
        return [(p, p["status"]) for p in programs]
    out = []
    for p in programs:
        if p["status"] != "pending":
            continue
        n = (p.get("note") or "").lower()
        if re.search(r"lab (?:site|page)s?|individual (?:lab|faculty)|each faculty|"
                     r"faculty (?:profile|page)s|links? out", n):
            out.append((p, "answer-on-lab-pages"))
        elif re.search(r"contact|email (?:the|faculty|individual)|reach out|directly", n):
            out.append((p, "contact-faculty-directly"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--program", action="append", help="limit to these program ids")
    ap.add_argument("--limit", type=int, help="first N target programs only")
    ap.add_argument("--year", type=int,
                    help="the cycle (Fall YEAR); defaults to programs.json's cycle")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--all", action="store_true",
                    help="every program with a roster, not just the no-list ones")
    args = ap.parse_args()

    pdata = json.load(io.open(os.path.join(SITE, "data", "programs.json"), encoding="utf-8"))
    programs = pdata["programs"]
    if args.year is None:
        args.year = int(re.search(r"\d{4}", pdata.get("cycle", "")).group(0))
    print(f"reading for the Fall {args.year} cycle")
    profs = json.load(io.open(os.path.join(SITE, "data", "professors.json"),
                              encoding="utf-8"))["professors"]
    dead = set()
    if os.path.exists(URLCACHE):
        dead = set(json.load(io.open(URLCACHE, encoding="utf-8")).get("dead", []))

    tg = targets(programs, everything=args.all)
    if args.program:
        tg = [t for t in tg if t[0]["id"] in args.program]
    if args.limit:
        tg = tg[:args.limit]
    roster = collections.defaultdict(list)
    for f in profs:
        roster[(f["school"], f["program"])].append(f)

    sharers = collections.defaultdict(list)
    for f in profs:
        u = (f.get("url") or "").split("#")[0].rstrip("/")
        if u.startswith("http"):
            sharers[u].append(f["name"])

    def others_on(f):
        u = (f.get("url") or "").split("#")[0].rstrip("/")
        return tuple(n for n in sharers.get(u, ()) if n != f["name"])

    jobs = interleave([(p, why, f) for p, why in tg
                       for f in roster[(p["school"], p["program"])]])
    print(f"{len(tg)} programs, {len(jobs)} faculty to read "
          f"(one request at a time per university, {PAUSE}s apart)")

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = datetime.date.today().isoformat()
    # The whole-field run gets its own file, so it never overwrites the
    # no-list run that apply_deep.py has already put on the site.
    out = os.path.join(OUT_DIR, f"deep-{'all-' if args.all else ''}{stamp}.json")
    # A run limited with --program or --limit is a trial. Under the normal
    # name it would replace the day's full run, or become the "latest" one
    # that field_metrics.py, audit_deep.py and apply_deep.py read.
    if args.program or args.limit:
        out = os.path.join(OUT_DIR, f"trial-{'all-' if args.all else ''}{stamp}.json")

    def build_report():
        rep = []
        for p, why in tg:
            people = sorted(results[p["id"]], key=lambda r: r["name"])
            v = collections.Counter(r["verdict"] for r in people)
            rep.append({"id": p["id"], "school": p["school"], "program": p["program"],
                        "why_deep": why, "faculty": len(people),
                        "verdicts": dict(v), "people": people})
        return rep

    def save(rep, complete):
        tmp = out + ".part"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump({"_readme": "Written by Website/scripts/deep_sweep.py. RECORD ONLY: "
                                  "nothing here has been applied to the tracker. Every "
                                  "verdict carries the sentence and URL it came from.",
                       "ran": stamp, "cycle": f"Fall {args.year}", "complete": complete,
                       "faculty_read": done, "faculty_total": len(jobs), "programs": rep},
                      f, indent=1, ensure_ascii=False)
        os.replace(tmp, out)

    # Progress goes out as it happens and the findings are saved every 25
    # people. The run that stalled for 24 hours printed nothing and wrote
    # nothing until the very end, so a stall cost every page already read.
    results = collections.defaultdict(list)
    done = 0
    started = time.time()
    with cf.ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(read_person, f, dead, args.year, others_on(f),
                          tuple(c["name"] for c in roster[(p["school"], p["program"])]
                                if c["name"] != f["name"])): (p, why)
                for p, why, f in jobs}
        for fut in cf.as_completed(futs):
            p, why = futs[fut]
            results[p["id"]].append(fut.result())
            done += 1
            if done % 25 == 0 or done == len(jobs):
                mins = (time.time() - started) / 60
                print(f"  {done}/{len(jobs)}  ({mins:.1f} min)", flush=True)
                save(build_report(), complete=False)

    report = build_report()
    save(report, complete=True)

    total = collections.Counter()
    for r in report:
        total.update(r["verdicts"])
    print(f"\nwrote {out}\n")
    for k, n in total.most_common():
        print(f"  {n:>4}  {k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
