# Deep sweep — runbook and open work

The deep sweep reads every faculty profile (and up to two lab sites) and
records what each professor says about taking doctoral students this cycle.
It ran for the first time for Fall 2027, in December 2026. This file is what
the next season needs to know.

Findings are written to `../Tracker Snapshots/deep/`, outside the repo,
because they quote university pages. That folder is in OneDrive, on the
user's PC. A counts-only copy of the Fall 2027 results is in the repo at
`data/archive/deep-sweep-fall-2027.json` — the baseline to compare Fall 2028
against.

## Next season, in order

This is the way the user chose to do it in December 2026. Keep to it.

**How unreadable pages are handled — the user's decision:**
- If the failure is on our side (cookies, certificates, PDFs, a dropped
  connection, a dead link in our data), fix it.
- If the university keeps automated readers out (403, bot check, sign-in,
  robots.txt), never work around it. Those professors go on a spreadsheet
  for the user to check by hand, most useful first.

1. **Not before mid-October.** Faculty update their pages after programs
   post lists (last cycle 72% of posting dates were in September). Running
   earlier mostly finds last year's sentences.
2. **The cycle comes from `data/programs.json`.** After the August rollover
   says Fall 2028, every year pattern follows on its own
   (`year_patterns()` in `deep_sweep.py`). No year is written into the
   reader; `--year` only overrides.
3. **Tests first:** `python scripts/test_deep_statements.py` must print
   "N of N correct". Every case is read twice — for its own cycle and with
   every year moved on by one — so a year hard-coded into a pattern fails
   here, not on 2,668 pages. Run without `-I`: `truststore` is a
   user-installed package and `python -I` hides it.
4. **Fix dead links BEFORE the big run**, so the run reads the right pages:
   `python scripts/check_profile_urls.py` (finds 404/410s), then
   `python scripts/find_moved_profiles.py`. Read
   `scripts/moved-profiles.json` and reject matches that only *mention* the
   person (a news item, a signature, a contact line, a mentor list); then
   `python scripts/find_moved_profiles.py --apply`. Commit, push.
5. **The no-list programs** (the part shown on the site):
   `python -u scripts/deep_sweep.py > "../Tracker Snapshots/deep/deep-run.log" 2>&1`,
   audit (step 7), then `python scripts/apply_deep.py --dry-run`, then
   without `--dry-run`, then build.
6. **The whole field, ONCE** (record only — never applied to the site):
   `python -u scripts/deep_sweep.py --all --workers 16 > "../Tracker Snapshots/deep/deep-all-run.log" 2>&1`.
   About ten minutes, in the background; the last few slow universities
   take longest. Saves every 25 people, so a stall loses little. See "Run
   the whole field ONCE a season" below for why.
7. **Audit:** `python scripts/field_metrics.py`, then
   `python scripts/audit_deep.py`. Read every line. Each wrong reading goes
   into `test_deep_statements.py` with its right answer; fix; check the fix
   with a `--program` trial on the affected programs (writes `trial-*.json`,
   touches nothing else). Do NOT re-run the whole field for each fix. If the
   fixes add up to needing one more full run, run it once and then
   `python scripts/carry_forward.py OLD.json NEW.json` to keep the earlier
   reading of any page that now refuses. In December 2026 three audit rounds
   moved list/page disagreements from 14 to 1. Counts are not trustworthy
   before this is done.
8. **Check any list/page conflict live** before calling it real: open both
   the program's page and the professor's page. (Fall 2027: only Indiana's
   Ehren Newman was real.)
9. **The numbers:** `field_metrics.py` and `cycle_metrics.py`; compare with
   `data/archive/deep-sweep-fall-2027.json`; then
   `python scripts/field_metrics.py --archive` writes this season's
   counts-only baseline into `data/archive/`. Commit it.
10. **The manual list for the user:** `python scripts/manual_check_list.py`
    writes `../Tracker Snapshots/deep/manual-check-<cycle>.csv` — every
    professor whose university keeps automated readers out, sorted
    "1 - only source" (no program list; the user's check is the only way to
    know) → "2 - not on program list" → "3 - already on program list" →
    "4 - cohort/closed program" (skip). Send it to the user. It has empty
    columns for Yes / No / Not stated, the exact words, and the date.
11. **Read the user's answers back** when they return the filled sheet. No
    importer exists yet (Fall 2027 was the first); write one then, rather
    than retyping. Their answers are record only unless they say otherwise.

## Run the whole field ONCE a season

On 9 December 2026, after four whole-field runs in two days, 62 faculty
pages that had loaded the day before answered 403 (Eastern Michigan,
American, Penn State, CUNY, Michigan, Denver…). Universities start refusing
a visitor that keeps coming back. Run `--all` once; use `--program` trials
for testing fixes. If a second run is unavoidable, keep the first run's
readings of pages that now refuse:
`python scripts/carry_forward.py OLD.json NEW.json` (marks them
`carried_from`).

## Pages that cannot be read, and why (Fall 2027)

Two different things, counted apart:

- **The university keeps automated readers out — never worked around** (no
  browser disguise, no solving bot checks). Verdict `blocked` or
  `robots-disallowed`: 403s (Chicago School 54, East Carolina 13, Buffalo
  11…), Amazon's bot challenge (all of PHSU), sign-in walls (Biola),
  block pages (Louisville), 429s (New School), robots.txt (UF Health 22).
  254 faculty; they go on the manual list.
- **Our side — fixed December 2026:** cookies are kept (Fordham redirected
  cookieless requests to a login page), certificates are checked by Windows
  via `truststore` (Wyoming's chain is incomplete; install with
  `python -m pip install --user truststore`, and note `python -I` hides
  user-installed packages), PDFs are read (Wright State), and a dropped
  connection or 5xx is retried once.
- **Dead links** (404/410): verdict `dead-profile`, 53 left after 25 were
  fixed.

## Traps already hit

- **Trial runs:** `--program` / `--limit` write `trial-*.json`, so they never
  replace a full run or become the "latest" one the other scripts read.
- **`apply_deep.py` ignores `deep-all-*.json`.** It used to pick it up,
  because that name sorts last — which would have put record-only findings
  on the site.
- **Shared listing pages:** 219 faculty have, as their "profile", a page
  listing many people. Only their own entry is read (from their name to the
  next person's). Without that, one status is credited to everyone.
- **Field labels are not answers.** "Accepting Students:" is a label; read
  what follows it, or nothing.
- **Another person's sentence.** "Dr Conley does not plan to accept…" on a
  colleague's page.
- **Regexes through a shell heredoc:** `\b` lands in the file as an
  invisible backspace (0x08) and silently disables the pattern. Use an
  editor. Check with
  `sum(open(f,'rb').read().count(bytes([c])) for c in (7,8,12)) == 0`.
- **A stale clone:** the daily build pushes to GitHub. `git fetch` before
  judging what is live.

## Fall 2027 results (final run 2026-12-09, 70 readings carried from 12-08)

2,668 faculty in 258 programs. 301 named Fall 2027 (195 accepting, 105 not,
1 conflicting); 99 said it with no year; 67 only described an earlier cycle;
1,890 said nothing. 254 are kept out by their university (manual list), 53
profile links are dead, 1 page failed to load. 119 programs had no list and
no faculty page saying anything. Of 131 listed faculty whose own page named
Fall 2027, 130 agreed with their program's list.

The one real disagreement, verified live on both pages: **Indiana, Ehren
Newman** — the Clinical Science Faculty page said "Reviewing graduate
applications for Fall 2027"; his own profile said "Not accepting graduate
students for Fall 2027". Worth checking again next season.
Rosalind Franklin's Rachael Ellison is "conflicting" because her own page
says both (with the typo "2027-20278").

## Still open

- The manual list (`manual-check-fall-2027.csv`): 75 professors whose
  program publishes no list, so their blocked page is the only source.
  Being checked by hand; nothing reads the results back in yet.
- 47 dead profile links with no new page found — moved somewhere the finder
  cannot see, or left the university. Nothing is assumed.
- Decide what, if anything, of the field metrics goes on the site.
