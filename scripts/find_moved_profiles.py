"""Find the current page of a professor whose profile link has died.

Universities move faculty pages (Rowan's whole directory moved in 2026) and
the old address 404s. This looks for the new one on the university's own
pages and only proposes it when it can prove it:

  1. Index pages to search: the program's own page (programs.json "url"),
     and each parent folder of the dead address -- ".../facultystaff/x.html"
     is usually listed from ".../facultystaff/" or above.
  2. In each, a link whose text or address carries this person's surname
     and first name (or initial).
  3. That link must load, and the page must name the person in full.

Nothing is written to professors.json. Proposals go to
scripts/moved-profiles.json for a person to read; `--apply` then writes the
accepted ones, and only those that still verify.

    python scripts/find_moved_profiles.py                 # look, propose
    python scripts/find_moved_profiles.py --apply         # write proposals
"""
import argparse
import datetime
import html as html_mod
import io
import json
import os
import re
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import deep_sweep as ds  # noqa: E402  -- same polite fetching, robots, pacing
import sweep  # noqa: E402

PROFS = os.path.join(SITE, "data", "professors.json")
PROGS = os.path.join(SITE, "data", "programs.json")
CACHE = os.path.join(HERE, "profile-urls.json")
OUT = os.path.join(HERE, "moved-profiles.json")
SKIP = re.compile(r"^(?:mailto|tel|javascript):|\.(?:pdf|docx?|jpe?g|png)(?:$|\?)|"
                  r"twitter|linkedin|facebook|instagram|youtube|scholar\.google|orcid", re.I)


def name_parts(name):
    words = [w.strip(".,") for w in name.split() if w.strip(".,")]
    words = [w for w in words if w.lower() not in ds.NAME_SUFFIX]
    return words[0], words[-1]


def fold(s):
    return re.sub(r"[^a-z]", "", s.lower())


def parents(url):
    p = urllib.parse.urlsplit(url)
    segs = [s for s in p.path.split("/") if s]
    out = []
    for i in range(len(segs) - 1, 0, -1):
        out.append(f"{p.scheme}://{p.netloc}/" + "/".join(segs[:i]) + "/")
    return out[:3]


def candidates(page_html, base, first, last):
    f, l = fold(first), fold(last)
    for href, text in ds.ANCHOR.findall(page_html):
        href = html_mod.unescape(href).strip()
        if SKIP.search(href):
            continue
        blob = fold(re.sub(r"<[^>]+>", " ", text)) + "|" + fold(href)
        if l in blob and (f in blob or (f[:1] and re.search(r"\b" + re.escape(first[0].lower()),
                                                          href.lower()))):
            yield urllib.parse.urljoin(base, href).split("#")[0]


def names_person(url, first, last):
    page, st = ds.get(url)
    if not page:
        return False, st
    text = fold(sweep.visible_text(page))
    return (fold(first) in text and fold(last) in text), st


def find(prof, program_url):
    first, last = name_parts(prof["name"])
    seen = set()
    for index in [program_url] + parents(prof["url"]):
        if not index or index in seen:
            continue
        seen.add(index)
        page, st = ds.get(index)
        if not page:
            continue
        for cand in dict.fromkeys(candidates(page, index, first, last)):
            if cand.rstrip("/") == prof["url"].rstrip("/"):
                continue
            ok, st2 = names_person(cand, first, last)
            if ok:
                return {"new": cand, "found_on": index, "kind": "own page"}
    # No page of their own, but the program's own faculty page names them in
    # full (Rowan lists everyone on one page): that listing is their profile.
    # Only the program page -- a parent folder naming them proves less.
    if program_url:
        page, st = ds.get(program_url)
        if page:
            text = sweep.visible_text(page)
            if re.search(r"\b" + re.escape(first) + r"\b[^.\n]{0,25}\b" + re.escape(last) + r"\b",
                         text):
                return {"new": program_url, "found_on": program_url, "kind": "program listing"}
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    data = json.load(io.open(PROFS, encoding="utf-8"))
    profs = data["professors"]
    by_id = {p["id"]: p for p in profs}

    if args.apply:
        props = json.load(io.open(OUT, encoding="utf-8"))["found"]
        n = 0
        for x in props:
            p = by_id.get(x["id"])
            if not p or p["url"] != x["old"]:
                continue
            ok, _ = names_person(x["new"], *name_parts(p["name"]))
            if not ok:
                print(f"  no longer verifies, skipped: {p['name']}")
                continue
            p["url"] = x["new"]
            p["checked"] = datetime.date.today().isoformat()
            n += 1
        # The file's own format -- one-space indent, Unix line ends -- so the
        # diff is the changed links and nothing else.
        with io.open(PROFS, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")
        print(f"updated {n} profile links in data/professors.json")
        return 0

    cache = json.load(io.open(CACHE, encoding="utf-8"))
    dead = set(cache.get("dead", []))
    dead |= {u for u, s in cache.get("urls", {}).items() if s in ("http-404", "http-410", 404, 410)}
    extra = os.environ.get("DEAD_FROM")       # a deep-sweep file: its 404/410s too
    if extra:
        d = json.load(io.open(extra, encoding="utf-8"))
        for prog in d["programs"]:
            for p in prog["people"]:
                if p["pages"] and p["pages"][0]["status"] in ("http-404", "http-410"):
                    dead.add(p["profile"])
    progs = {(p["school"], p["program"]): p.get("url") for p in
             json.load(io.open(PROGS, encoding="utf-8"))["programs"]}
    todo = [p for p in profs if p.get("url") in dead]
    print(f"{len(todo)} professors with a dead profile link")

    found, missing = [], []
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(find, p, progs.get((p["school"], p["program"]))): p for p in todo}
        for fut in cf.as_completed(futs):
            p = futs[fut]
            r = fut.result()
            if r:
                found.append({"id": p["id"], "name": p["name"], "school": p["school"],
                              "old": p["url"], **r})
                print(f"  found    {p['name']:<28} {r['new']}")
            else:
                missing.append({"id": p["id"], "name": p["name"], "school": p["school"],
                                "old": p["url"]})
    with io.open(OUT, "w", encoding="utf-8") as f:
        json.dump({"_readme": "Written by find_moved_profiles.py. Proposals only: each new "
                              "page was linked from the university's own pages and names the "
                              "person in full. Read, then run with --apply.",
                   "ran": datetime.date.today().isoformat(),
                   "found": sorted(found, key=lambda x: x["school"]),
                   "not_found": sorted(missing, key=lambda x: x["school"])},
                  f, indent=1, ensure_ascii=False)
    print(f"\n{len(found)} found, {len(missing)} not found -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
