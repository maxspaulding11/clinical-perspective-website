# -*- coding: utf-8 -*-
"""Write, check and publish one study summary a day, with nobody pressing a button.

Run by .github/workflows/daily-build.yml just before the site is built:

    python scripts/auto_study.py              # the real thing
    python scripts/auto_study.py --dry-run    # everything except saving and filing issues
    python scripts/auto_study.py --pick-only  # just show which paper it would choose

What it does, in order:

  1. Stops quietly if the work is already done or not wanted: switched off in
     scripts/auto-study-config.json, no ANTHROPIC_API_KEY, this month's spend
     already at the budget, or a study already dated today (one written by
     hand always wins; this never stacks a second one on the same day).
  2. Picks a paper. Studies readers asked for in the Reader Queue come first,
     most votes first. Otherwise it searches PubMed for recent clinical
     psychology and psychiatry papers with free full text and has Claude
     choose the ones that best fit what the site covers.
  3. Reads the paper: the full text from PubMed Central where there is one,
     otherwise the abstract. The facts on the citation line (journal, authors,
     dates, PMID, DOI) come from PubMed and Crossref through draft.py, never
     from the model.
  4. Claude writes the title, blurb, tag and summary, using recent summaries
     as the model for voice and shape.
  5. It is checked three ways before it can be published:
       - mechanical: lengths, a known tag, no leftover markers;
       - numbers: every figure in the summary must appear in the paper's text;
       - a separate Claude pass, with no stake in the draft, compares every
         claim with the source and fails anything unsupported or overstated.
     If a check fails, the problems go back to the writer once. If it fails
     again, the study is held, not published: it opens a GitHub issue with
     the draft and the problems (GitHub emails the repository owner), and the
     next candidate is tried.
  6. A study that passes is added to scripts/studies-source.json dated today,
     marked "writtenBy", and build.py publishes it with a byline that says an
     AI wrote it and a note explaining how it was checked.

Why the second, separate check: a model checking its own draft in the same
breath tends to agree with itself. A fresh call that only sees the source and
the draft, and is told its job is to find what is wrong, catches more.

Nothing here can publish a summary that has not passed every check. What it
cannot promise is that a check never misses something, which is why every
automatic summary says so on its page and gives the corrections address.
"""
import argparse
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from xml.etree import ElementTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import draft  # noqa: E402  (the PubMed and Crossref helpers live there)

SOURCE = draft.SOURCE
CONFIG = os.path.join(HERE, "auto-study-config.json")
LOG = os.path.join(HERE, "auto-studies-log.json")

MODEL = "claude-opus-5-5"
# Dollars per million tokens for MODEL, used only to keep the monthly budget.
# If the price changes, change these two numbers.
PRICE_IN = 4.00
PRICE_OUT = 20.00

QUEUE_URL = "https://spare.theclinicalperspective.org/api/queue"
SITE_ORIGIN = "https://theclinicalperspective.org"

TAGS = draft.TAGS
TITLE_MAX = 130
BLURB_RANGE = (120, 320)
SUMMARY_RANGE = (1200, 2600)
FULLTEXT_MAX_CHARS = 120_000   # about 30,000 tokens; long papers are cut at the end


# ------------------------------------------------------------------ files

def load(path, default):
    if not os.path.exists(path):
        return default
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, data, indent=1):
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, indent=indent, ensure_ascii=False) + "\n")


def config():
    cfg = {"enabled": True, "monthlyBudgetUSD": 30, "effort": "high",
           "searchWindowDays": [7, 90], "maxAttemptsPerDay": 3}
    cfg.update(load(CONFIG, {}))
    return cfg


def spent_this_month(log, today):
    month = today.isoformat()[:7]
    return sum(r.get("costUSD", 0) for r in log if r.get("date", "")[:7] == month)


# ------------------------------------------------------------------ candidates

def norm_doi(doi):
    return (doi or "").strip().lower().removeprefix("https://doi.org/")


def already_seen(entries, log):
    """PMIDs and DOIs that are covered, or that were tried and should not be
    tried again (published, or held for a person to look at)."""
    pmids = {str(e.get("pmid")) for e in entries if e.get("pmid")}
    dois = {norm_doi(e.get("doi")) for e in entries if e.get("doi")}
    for r in log:
        if r.get("outcome") in ("published", "held", "unusable"):
            if r.get("pmid"):
                pmids.add(str(r["pmid"]))
            if r.get("doi"):
                dois.add(norm_doi(r["doi"]))
    return pmids, dois


def queue_candidates():
    """The Reader Queue, most votes first. Its GET is public."""
    try:
        req = urllib.request.Request(QUEUE_URL, headers={
            "User-Agent": f"{draft.TOOL}/1.0", "Origin": SITE_ORIGIN})
        with urllib.request.urlopen(req, timeout=30) as r:
            items = json.loads(r.read())
    except Exception as err:  # the queue being down is no reason to skip a day
        print(f"  (Reader Queue unavailable: {err})")
        return []
    out = []
    for it in sorted(items, key=lambda x: -x.get("votes", 0)):
        url = it.get("url", "")
        m = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", url)
        doi = None if m else norm_doi(re.sub(r"^https?://(dx\.)?doi\.org/", "", url))
        if not m and not (doi and draft.DOI_RE.match(doi)):
            continue
        out.append({"from": "reader queue", "votes": it.get("votes", 0),
                    "title": it.get("title", ""),
                    "pmid": m.group(1) if m else None, "doi": doi})
    return out


PUBMED_TERM = (
    '('
    '"mental disorders"[MeSH Major Topic] OR "psychotherapy"[MeSH Major Topic] OR '
    'depress*[ti] OR anxiety[ti] OR PTSD[ti] OR posttraumatic[ti] OR '
    '"traumatic stress"[ti] OR "childhood trauma"[ti] OR "adverse childhood"[ti] OR '
    'psychos*[ti] OR schizophreni*[ti] OR bipolar[ti] OR suicid*[ti] OR '
    '"eating disorder*"[ti] OR anorexia[ti] OR bulimi*[ti] OR ADHD[ti] OR autis*[ti] OR '
    '"substance use"[ti] OR alcohol[ti] OR opioid*[ti] OR "personality disorder*"[ti] OR '
    'obsessive[ti] OR psychotherap*[ti] OR "cognitive behavioral"[ti] OR '
    '"cognitive behavioural"[ti] OR "mental health"[ti] OR psychiatric[ti] OR '
    'psilocybin[ti] OR ketamine[ti] OR insomnia[ti]'
    ') AND ('
    'randomized controlled trial[pt] OR meta-analysis[pt] OR systematic review[pt] OR '
    'randomi*[ti] OR meta-analy*[ti] OR cohort[ti] OR trial[ti] OR longitudinal[ti] OR '
    '"population-based"[ti] OR registry[ti]'
    ') AND english[la] AND hasabstract AND "pubmed pmc"[sb] '
    'NOT (comment[pt] OR editorial[pt] OR letter[pt] OR "published erratum"[pt] OR '
    '"retracted publication"[pt] OR "retraction of publication"[pt] OR '
    'protocol[ti] OR "case report"[ti] OR rats[ti] OR mice[ti] OR mouse[ti])'
)


def pubmed_candidates(window, limit=60):
    newest = date.today() - timedelta(days=window[0])
    oldest = date.today() - timedelta(days=window[1])
    term = (PUBMED_TERM + f' AND ("{oldest:%Y/%m/%d}"[edat] : "{newest:%Y/%m/%d}"[edat])')
    found = json.loads(draft.eutils("esearch.fcgi", db="pubmed", retmode="json",
                                    term=term, retmax=limit, sort="relevance"))
    ids = found.get("esearchresult", {}).get("idlist") or []
    if not ids:
        return []
    summ = json.loads(draft.eutils("esummary.fcgi", db="pubmed", retmode="json",
                                   id=",".join(ids)))["result"]
    out = []
    for pmid in ids:
        rec = summ.get(pmid) or {}
        ids_ = {a.get("idtype"): a.get("value") for a in rec.get("articleids", [])}
        out.append({"from": "pubmed search", "pmid": pmid,
                    "doi": norm_doi(ids_.get("doi")),
                    "title": (rec.get("title") or "").rstrip("."),
                    "journal": rec.get("fulljournalname") or rec.get("source") or "",
                    "types": rec.get("pubtype") or [],
                    "pmc": bool(ids_.get("pmc") or ids_.get("pmcid"))})
    return out


# ------------------------------------------------------------------ the paper

def resolve(cand):
    """Citation facts from PubMed and Crossref, the way draft.py does it."""
    pmid = cand.get("pmid") or (draft.pmid_from_doi(cand["doi"]) if cand.get("doi") else None)
    rec = draft.from_pubmed(pmid) if pmid else None
    if rec is None and cand.get("doi"):
        rec = draft.from_crossref(cand["doi"])
    if rec is None:
        return None
    if cand.get("doi") and not rec.get("doi"):
        rec["doi"] = cand["doi"]
    if rec.get("doi"):
        cross = draft.from_crossref(rec["doi"])
        if cross and cross.get("journal"):
            rec["journal"] = cross["journal"]
        if cross and cross.get("authors"):
            rec["authors"] = cross["authors"]
        if cross and cross.get("pubdate") and " " not in (rec.get("pubdate") or "").strip() \
                and " " in cross["pubdate"].strip():
            rec["pubdate"] = cross["pubdate"]
    return rec


def pmc_full_text(pmid):
    """The body of the paper from PubMed Central, without the reference list."""
    try:
        links = json.loads(draft.eutils("elink.fcgi", dbfrom="pubmed", db="pmc",
                                        id=pmid, retmode="json"))
        pmcids = [l for ls in links.get("linksets", [])
                  for db in ls.get("linksetdbs", []) if db.get("linkname") == "pubmed_pmc"
                  for l in db.get("links", [])]
        if not pmcids:
            return ""
        xml = ElementTree.fromstring(draft.eutils("efetch.fcgi", db="pmc",
                                                  id=pmcids[0], retmode="xml"))
    except Exception as err:
        print(f"  (full text not available: {err})")
        return ""
    body = xml.find(".//body")
    if body is None:
        return ""
    parts = []
    for node in body.iter():
        if node.tag in ("title", "p"):
            text = " ".join("".join(node.itertext()).split())
            if text:
                parts.append(("\n## " + text) if node.tag == "title" else text)
    # Tables carry many of a paper's numbers; keep their text too.
    for tw in xml.iter("table-wrap"):
        cap = " ".join("".join(tw.itertext()).split())
        if cap:
            parts.append("[Table] " + cap)
    return "\n".join(parts)[:FULLTEXT_MAX_CHARS]


def read_paper(rec):
    abstract = draft.abstract(rec["pmid"]) if rec.get("pmid") else ""
    full = pmc_full_text(rec["pmid"]) if rec.get("pmid") else ""
    if full and len(full) > 3000:
        return "full text", f"TITLE: {rec['paperTitle']}\n\nABSTRACT:\n{abstract}\n\nFULL TEXT:\n{full}"
    if abstract:
        return "abstract", f"TITLE: {rec['paperTitle']}\n\nABSTRACT:\n{abstract}"
    return None, ""


# ------------------------------------------------------------------ Claude

class Refused(Exception):
    pass


def ask(system, user, schema, effort, usage):
    """One call to Claude that must answer in `schema`. Streaming, because a
    long paper plus thinking can take a while and streaming avoids HTTP
    timeouts. Server-side fallback is on, so a rare false-positive safety
    refusal is retried on the model's default fallback instead of failing."""
    import anthropic
    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=32000,
        system=system,
        messages=[{"role": "user", "content": user}],
        thinking={"type": "adaptive"},
        output_config={"effort": effort,
                       "format": {"type": "json_schema", "schema": schema}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        msg = stream.get_final_message()
    usage["in"] += msg.usage.input_tokens + (msg.usage.cache_read_input_tokens or 0) \
        + (msg.usage.cache_creation_input_tokens or 0)
    usage["out"] += msg.usage.output_tokens
    if msg.stop_reason == "refusal":
        raise Refused(getattr(msg, "stop_details", None))
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("Claude ran out of room before finishing its answer")
    text = "".join(b.text for b in msg.content if b.type == "text")
    return json.loads(text)


def cost(usage):
    return round(usage["in"] / 1e6 * PRICE_IN + usage["out"] / 1e6 * PRICE_OUT, 4)


CHOOSE_SYSTEM = """You choose which recent paper The Clinical Perspective should summarise today.

The Clinical Perspective is an educational site that distils published research in clinical psychology and mental health for clinicians, psychology students and interested general readers. Its stated selection criteria: peer-reviewed, clinically relevant, methodologically interesting.

Prefer: randomised trials, large or long cohort and registry studies, and meta-analyses that answer a question a clinician or student would care about; findings that are surprising, practical, or correct a common belief; established, reputable journals.

Avoid: study protocols, case reports, animal or purely cellular studies, narrow work in other medical specialties with only a passing mental-health angle, very small pilot studies, and journals you do not recognise as reputable. Also avoid repeating the topics covered most recently, so the site stays varied.

Choose up to three, best first. If none is good enough, return an empty list; publishing nothing is better than publishing something weak."""

CHOOSE_SCHEMA = {
    "type": "object",
    "properties": {"picks": {"type": "array", "items": {
        "type": "object",
        "properties": {"number": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["number", "reason"], "additionalProperties": False}}},
    "required": ["picks"], "additionalProperties": False,
}


def choose(cands, recent, effort, usage):
    lines = [f"{i}. {c['title']} | {c['journal']} | {', '.join(c['types'])}"
             for i, c in enumerate(cands, 1)]
    user = ("Covered most recently (most recent first):\n"
            + "\n".join(f"- [{e['tag']}] {e['title']}" for e in recent)
            + "\n\nCandidates:\n" + "\n".join(lines))
    picks = ask(CHOOSE_SYSTEM, user, CHOOSE_SCHEMA, effort, usage)["picks"]
    out = []
    for p in picks:
        if 1 <= p["number"] <= len(cands):
            c = dict(cands[p["number"] - 1])
            c["reason"] = p["reason"]
            out.append(c)
    return out


WRITE_SYSTEM = """You write research summaries for The Clinical Perspective, an educational site that distils published research in clinical psychology and mental health so it is rigorous enough for clinicians and clear enough for interested general readers. The site promises: accuracy over hype; if a finding is preliminary, small or contested, the summary says so; every summary traces to the original paper.

You will be given the paper (its full text, or only its abstract) and recent summaries from the site to match for voice, length and shape.

Rules that are never broken:
1. Every specific fact comes from the paper you are given: every number, sample size, setting, population, measure, design detail, finding and conclusion. Do not add facts from memory or from general knowledge of the field. One or two sentences of plain, uncontroversial background at the start are allowed, kept general.
2. Write numbers as digits only when those exact numbers appear in the paper. Do not calculate new figures. Plain-language restatements of a reported figure ("two in three" for a reported 67%) are fine.
3. Match the strength of language to the design. Observational studies show associations, not causes. Do not call anything a breakthrough, proof or cure.
4. Say what the study cannot show, using limitations that follow from the design as described (or that the authors state): sample size, no control group, cross-sectional design, self-report, a single site, short follow-up, who was and was not included. Do not invent limitations the paper contradicts.
5. Recommendations belong to the authors ("The authors suggest..."). Never give readers advice about their own care.
6. If you only have the abstract, write only what the abstract supports; do not guess at methods or results it does not report.

Shape:
- title: a plain-English statement of the main finding, as a reader would search for it, not the paper's own title. Sentence case, at most 120 characters, no full stop at the end.
- blurb: one or two sentences, 150 to 300 characters: the finding and the key numbers behind it.
- summary: one paragraph of 230 to 320 words. Why the question matters; what was done (design, who, how many, how it was measured); what was found, with the numbers; what the authors conclude; what limits it; then a final sentence with the practical message, stated with the confidence the evidence allows.
- tag: exactly one of the tags listed.
- cardHead and cardAccent: the headline for the Instagram image, read as two halves of one short phrase, the second set in italics. Together at most 44 characters. Examples of the house style: "Two PTSD therapies," + "one hard question"; "Treatment resistance" + "at 28.6%"; "Prescription apps," + "very low evidence". Any number in them must come from the paper, like everything else.
- reel: the script for a 30-second Instagram Reel, read aloud by a narrator while each line appears on screen. Exactly 9 lines in reelBlocks, 55 to 68 words in all. Each line is ONE short spoken sentence (no full stops inside a line). It is spoken, so write numbers in words and round them for the ear ("seventy patients", "five and a half thousand", "two in three"); never digits in the lines. Open with why it matters or a question, then who was studied and how, then the finding, then what it cannot show, and end on the practical message at the strength the evidence allows. The same rules on accuracy apply to every line. Example of the house style:
    "Do steps matter for teenage mental health?" / "A study tracked five and a half thousand young adolescents." / "More steps, fewer mental health problems." / "With no plateau." / "More steps also meant thicker cortex in places." / "Statistically, that mediated the link a year later." / "But this is observation, not an experiment." / "Active children differ in many other ways." / "A promising link, not yet a cause."
- reelStat: the one figure that counts up on screen while a line is spoken: value (a number exactly as the paper reports it, e.g. 67 or 12.5 or 5515), suffix ("%" or ""), label (2 to 5 words saying what it counts, e.g. "STILL HAD SYMPTOMS", "ADOLESCENTS TRACKED"), and block (the 0-based index of the line it accompanies, the line where that figure is spoken).
- reelSymbol: the line-drawn symbol shown at the top of the Reel, the one closest to the subject.
- hashtags: 10 to 15 relevant Instagram hashtags, lowercase, without the # sign and without spaces, specific ones first and broad ones (psychology, mentalhealth, research) last."""

# The symbols scripts/reel_maker.py can draw, by subject.
REEL_SYMBOLS = ["brain", "scales", "phone", "heart", "shield", "bars", "clock", "pill",
                "grid4", "wave", "network", "stack", "clipboard", "map", "donut",
                "monitor", "podium", "flame", "headset", "book", "briefcase"]

WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "tag": {"type": "string", "enum": TAGS},
        "blurb": {"type": "string"},
        "summary": {"type": "string"},
        "cardHead": {"type": "string"},
        "cardAccent": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "reelBlocks": {"type": "array", "items": {"type": "string"}},
        "reelStat": {
            "type": "object",
            "properties": {"value": {"type": "number"}, "suffix": {"type": "string", "enum": ["%", ""]},
                           "label": {"type": "string"}, "block": {"type": "integer"}},
            "required": ["value", "suffix", "label", "block"],
            "additionalProperties": False,
        },
        "reelSymbol": {"type": "string", "enum": REEL_SYMBOLS},
    },
    "required": ["title", "tag", "blurb", "summary", "cardHead", "cardAccent", "hashtags",
                 "reelBlocks", "reelStat", "reelSymbol"],
    "additionalProperties": False,
}


def write(paper, basis, examples, effort, usage, problems=None, previous=None):
    ex = "\n\n".join(json.dumps({k: e[k] for k in ("title", "tag", "blurb", "summary")},
                                ensure_ascii=False) for e in examples)
    user = (f"Recent summaries from the site, for voice and shape:\n{ex}\n\n"
            f"Tags: {', '.join(TAGS)}\n\n"
            f"The paper ({basis} only):\n<paper>\n{paper}\n</paper>")
    if problems:
        user += ("\n\nYour previous draft failed fact-checking. The draft:\n"
                 + json.dumps(previous, ensure_ascii=False)
                 + "\n\nThe problems found:\n- " + "\n- ".join(problems)
                 + "\n\nWrite a corrected version. Fix every problem; where a claim "
                   "cannot be supported by the paper, remove it rather than rephrase it.")
    return ask(WRITE_SYSTEM, user, WRITE_SCHEMA, effort, usage)


CHECK_SYSTEM = """You are the fact-checker for The Clinical Perspective, an educational site that summarises clinical psychology and mental health research. Your job is to find what is wrong with a draft summary before it is published. You did not write it and have no reason to defend it.

Compare every statement in the draft (title, blurb, summary, the image headline cardHead + cardAccent, every line of the Reel script reelBlocks, and the on-screen figure reelStat with its label) with the paper. The Reel lines are spoken, so numbers in them are written in words and rounded; a rounding is fine if it is honest ("seventy" for 70, "five and a half thousand" for 5,515), wrong if it changes the meaning. Ignore the hashtags and the symbol. A statement passes only if the paper directly supports it. Fail it if:
- a number is absent from the paper, attached to the wrong group, outcome or time point, or rounded so it misleads;
- the design, sample, setting, population or measures are described wrongly;
- a finding is stated more strongly or more certainly than the paper reports, or a non-significant result is presented as an effect;
- causal language is used for an observational result;
- something is stated that the paper does not say (background sentences that are general and uncontroversial may pass);
- a limitation contradicts the paper;
- the summary gives readers advice in its own voice rather than attributing recommendations to the authors.

Do not fail a statement for style, word choice or emphasis when it is accurate. Return "pass" only if you found no problems; otherwise "fail", with each problem stated specifically enough that a writer can fix it."""

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
        "problems": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "problems"],
    "additionalProperties": False,
}


def check(paper, basis, d, effort, usage):
    user = (f"The paper ({basis} only):\n<paper>\n{paper}\n</paper>\n\n"
            f"The draft:\n{json.dumps(d, ensure_ascii=False, indent=1)}")
    r = ask(CHECK_SYSTEM, user, CHECK_SCHEMA, effort, usage)
    return r["verdict"] == "pass" and not r["problems"], r["problems"]


# ------------------------------------------------------------------ mechanical checks

NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def numbers(text):
    # The Lancet family writes decimals with a raised dot (22·2) and some
    # publishers use a thin or no-break space as a thousands separator.
    text = re.sub(r"(?<=\d)[\u00b7\u2027](?=\d)", ".", text)
    text = re.sub(r"(?<=\d)[\u2009\u202f\u00a0](?=\d{3}\b)", "", text)
    return {n.replace(",", "") for n in NUM.findall(text)}


def mechanical_problems(d, paper):
    p = []
    if len(d["title"]) > TITLE_MAX:
        p.append(f"The title is {len(d['title'])} characters; keep it to {TITLE_MAX - 10} or fewer.")
    if not BLURB_RANGE[0] <= len(d["blurb"]) <= BLURB_RANGE[1]:
        p.append(f"The blurb is {len(d['blurb'])} characters; it should be 150 to 300.")
    if not SUMMARY_RANGE[0] <= len(d["summary"]) <= SUMMARY_RANGE[1]:
        p.append(f"The summary is {len(d['summary'].split())} words; it should be 230 to 320.")
    card = f"{d['cardHead']} {d['cardAccent']}"
    if len(card) > 48 or not d["cardHead"].strip() or not d["cardAccent"].strip():
        p.append(f"The image headline '{card}' must be two short halves, 44 characters or fewer in all.")
    blocks = d["reelBlocks"]
    words = sum(len(b.split()) for b in blocks)
    if len(blocks) != 9:
        p.append(f"The Reel script has {len(blocks)} lines; it needs exactly 9.")
    if not 50 <= words <= 72:
        p.append(f"The Reel script is {words} words; it needs 55 to 68 to fit 30 seconds.")
    if any(re.search(r"[.!?]\s+\S", b.strip()) for b in blocks):
        p.append("Each Reel line must be one sentence, with no full stop inside it.")
    if any(re.search(r"\d", b) for b in blocks):
        p.append("Write numbers in the Reel lines as words, as they are spoken.")
    st = d["reelStat"]
    if not 0 <= st["block"] < max(1, len(blocks)):
        p.append("reelStat.block must be the index of one of the 9 lines.")
    if not 0 < len(st["label"]) <= 32:
        p.append("reelStat.label must be a few words, 32 characters at most.")
    if d["tag"] not in TAGS:
        p.append(f"'{d['tag']}' is not one of the tags.")
    if any("TODO" in str(d[k]) for k in d):
        p.append("The text contains the placeholder TODO.")
    v = d["reelStat"]["value"]
    stat = f"{v:g}" if isinstance(v, float) and not v.is_integer() else str(int(v))
    missing = sorted(numbers(" ".join((d["title"], d["blurb"], d["summary"],
                                       d["cardHead"], d["cardAccent"], stat)))
                     - numbers(paper), key=lambda x: float(x))
    if missing:
        p.append("These numbers do not appear anywhere in the paper: "
                 + ", ".join(missing) + ". Use only figures the paper reports.")
    return p


# ------------------------------------------------------------------ outcomes

def file_issue(title, body):
    """GitHub emails the repository owner about new issues, which is how a held
    study reaches a person without anyone checking a dashboard."""
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not (token and repo):
        print("  (no GITHUB_TOKEN here, so no issue filed)")
        return
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/issues", method="POST",
        data=json.dumps({"title": title, "body": body, "labels": ["auto-study"]}).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": f"{draft.TOOL}/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"  issue filed: {json.loads(r.read()).get('html_url')}")
    except urllib.error.HTTPError as err:
        print(f"  could not file the issue: {err.code} {err.read()[:200]!r}")


def held_body(rec, cand, basis, d, problems):
    link = f"https://doi.org/{rec['doi']}" if rec.get("doi") else \
        f"https://pubmed.ncbi.nlm.nih.gov/{rec.get('pmid')}/"
    lines = [
        "The automatic writer held this study instead of publishing it, because "
        "it did not pass fact-checking twice.",
        "",
        f"**Paper:** {rec['paperTitle']}",
        f"**Journal:** {rec['journal']} ({rec['pubdate']})",
        f"**Link:** {link}",
        f"**Found via:** {cand['from']} · **Written from:** {basis}",
        "",
        "### Problems the checks found",
        *[f"- {p}" for p in problems],
        "",
        "### The draft",
        f"**{d['title']}** ({d['tag']})",
        "",
        d["blurb"],
        "",
        d["summary"],
        "",
        "**Reel script:**",
        *[f"{i + 1}. {b}" for i, b in enumerate(d.get("reelBlocks", []))],
        f"On screen: {d.get('reelStat', {}).get('value')}{d.get('reelStat', {}).get('suffix', '')} "
        f"{d.get('reelStat', {}).get('label', '')}",
        "",
        "Nothing was published. To publish it anyway, fix the text and add it to "
        "`scripts/studies-source.json` by hand. Close this issue when you are done; "
        "the writer will not try this paper again.",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--pick-only", action="store_true")
    args = ap.parse_args()

    today = date.today()
    cfg = config()
    entries = load(SOURCE, [])
    log = load(LOG, [])

    if not cfg["enabled"]:
        return print("Automatic studies are switched off in scripts/auto-study-config.json.")
    if not os.environ.get("ANTHROPIC_API_KEY") and not args.pick_only:
        return print("No ANTHROPIC_API_KEY, so no automatic study today.")
    if any(e.get("date") == today.isoformat() for e in entries) and not args.pick_only:
        return print("A study is already dated today, so the writer has nothing to do.")
    spent = spent_this_month(log, today)
    if spent >= cfg["monthlyBudgetUSD"]:
        return print(f"This month's budget is used (${spent:.2f} of "
                     f"${cfg['monthlyBudgetUSD']}); no automatic study until next month.")

    seen_pmids, seen_dois = already_seen(entries, log)

    def fresh(c):
        return (str(c.get("pmid")) not in seen_pmids if c.get("pmid") else True) and \
               (norm_doi(c.get("doi")) not in seen_dois if c.get("doi") else True)

    usage = {"in": 0, "out": 0}
    effort = cfg["effort"]
    cands = [c for c in queue_candidates() if fresh(c)]
    print(f"Reader Queue: {len(cands)} not yet covered.")
    if len(cands) < cfg["maxAttemptsPerDay"]:
        found = [c for c in pubmed_candidates(cfg["searchWindowDays"]) if fresh(c)]
        print(f"PubMed: {len(found)} recent candidates not yet covered.")
        if found and not os.environ.get("ANTHROPIC_API_KEY"):
            print("  (no API key: listing the search results instead of choosing)")
            cands += found[:cfg["maxAttemptsPerDay"]]
        elif found:
            recent = sorted(entries, key=lambda e: e.get("date", ""), reverse=True)[:12]
            cands += choose(found, recent, "medium", usage)
    cands = cands[:cfg["maxAttemptsPerDay"]]

    if args.pick_only:
        for c in cands:
            print(f"  - [{c['from']}] {c['title']}  (PMID {c.get('pmid')}, DOI {c.get('doi')})"
                  + (f"\n      {c['reason']}" if c.get("reason") else ""))
        return

    examples = sorted(entries, key=lambda e: e.get("date", ""), reverse=True)[:3]
    record = {"date": today.isoformat(), "attempts": []}
    published = None

    for cand in cands:
        rec = resolve(cand)
        attempt = {"pmid": (rec or cand).get("pmid"), "doi": (rec or cand).get("doi"),
                   "title": (rec or cand).get("paperTitle") or cand.get("title"),
                   "from": cand["from"]}
        record["attempts"].append(attempt)
        if rec is None:
            attempt["outcome"] = "unusable"
            attempt["why"] = "not found at PubMed or Crossref"
            continue
        basis, paper = read_paper(rec)
        if not paper:
            attempt["outcome"] = "unusable"
            attempt["why"] = "no abstract or full text to write from"
            continue
        print(f"\nWriting: {rec['paperTitle']}  ({basis})")
        try:
            d = write(paper, basis, examples, effort, usage)
            problems = mechanical_problems(d, paper)
            ok, found = (False, []) if problems else check(paper, basis, d, effort, usage)
            problems += found
            if problems:
                print("  first draft failed:\n   - " + "\n   - ".join(problems))
                d = write(paper, basis, examples, effort, usage, problems, d)
                problems = mechanical_problems(d, paper)
                ok, found = (False, []) if problems else check(paper, basis, d, effort, usage)
                problems += found
        except Refused as err:
            attempt["outcome"] = "unusable"
            attempt["why"] = f"declined: {err}"
            continue
        attempt["basis"] = basis
        if problems:
            print("  held:\n   - " + "\n   - ".join(problems))
            attempt["outcome"] = "held"
            attempt["problems"] = problems
            if not args.dry_run:
                file_issue(f"Automatic study held: {rec['paperTitle'][:90]}",
                           held_body(rec, cand, basis, d, problems))
            continue

        attempt["outcome"] = "published"
        index = max(e["index"] for e in entries) + 1
        published = {
            "index": index,
            "date": today.isoformat(),
            "title": d["title"].rstrip("."),
            "tag": d["tag"],
            "blurb": d["blurb"],
            "summary": d["summary"],
            "journal": rec["journal"],
            "authors": rec["authors"],
            "pubdate": rec["pubdate"],
            "pmid": rec.get("pmid") or "",
            "doi": rec.get("doi") or "",
            "url": (f"https://pubmed.ncbi.nlm.nih.gov/{rec['pmid']}/" if rec.get("pmid")
                    else f"https://doi.org/{rec['doi']}"),
            "instagram": "",
            "card": {"head": d["cardHead"].strip(), "accent": d["cardAccent"].strip()},
            "hashtags": [re.sub(r"[^a-z0-9_]", "", h.lower().lstrip("#"))
                         for h in d["hashtags"]][:15],
            # Voice alternates and the colour theme rotates by study number,
            # continuing the sequence the hand-made Reels used.
            "reel": {
                "blocks": [b.strip() for b in d["reelBlocks"]],
                "stat": {k: v for k, v in (
                    ("value", int(d["reelStat"]["value"]) if float(d["reelStat"]["value"]).is_integer()
                     else d["reelStat"]["value"]),
                    ("suffix", d["reelStat"]["suffix"]),
                    ("label", d["reelStat"]["label"].upper().strip()),
                    ("block", d["reelStat"]["block"])) if v != ""},
                "symbol": d["reelSymbol"],
                "voice": "Andrew" if index % 2 else "Ava",
                "theme": ["slate", "plum", "blue", "green", "orange"][index % 5],
            },
            "writtenBy": {"model": MODEL, "basis": basis, "checked": today.isoformat(),
                          "foundVia": cand["from"]},
        }
        print(f"  passed every check: {published['title']}")
        break

    record["costUSD"] = cost(usage)
    record["tokens"] = dict(usage)
    record["outcome"] = "published" if published else ("held" if any(
        a["outcome"] == "held" for a in record["attempts"]) else "nothing")
    # Flatten for already_seen(): one line per paper tried.
    lines = [dict(a, date=record["date"]) for a in record["attempts"]]
    if lines:
        lines[0]["costUSD"] = record["costUSD"]
    print(f"\nCost today: ${record['costUSD']:.2f} "
          f"({usage['in']:,} tokens in, {usage['out']:,} out). "
          f"Month so far: ${spent + record['costUSD']:.2f} of ${cfg['monthlyBudgetUSD']}.")

    if args.dry_run:
        if published:
            print("\n(dry run, not saved)\n" + json.dumps(published, ensure_ascii=False, indent=1))
        return
    save(LOG, log + lines, indent=1)
    if published:
        save(SOURCE, entries + [published], indent=1)
        print("Added to scripts/studies-source.json; build.py will publish it now.")
    elif not record["attempts"]:
        print("No suitable paper today.")


if __name__ == "__main__":
    main()
