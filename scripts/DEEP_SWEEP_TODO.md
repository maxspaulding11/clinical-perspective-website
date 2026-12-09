# Deep sweep — open work

State as of 2026-12-08. `python scripts/deep_sweep.py --all` reads every
faculty page in the field (2,668) in about five minutes; findings are written
to `../Tracker Snapshots/deep/`, outside the repo, because they contain text
copied from university pages. Anyone without that folder can regenerate it by
re-running the sweep.

**Nothing from the `--all` run is on the site.** Only the earlier run over the
39 no-list programs is, via `apply_deep.py` (`facultyStatements`).

## Rule for every change to the reader

Every sentence that was ever read wrongly goes into
`scripts/test_deep_statements.py` with its right answer, and that file must
pass before any crawl. Then re-run, then read every kept statement again
before trusting a count. Each audit so far has found new errors.

Edit regexes with an editor, never through a shell heredoc: `\b` loses a
backslash on the way and lands in the file as an invisible backspace (0x08),
silently disabling the pattern. Check with
`sum(open(f,'rb').read().count(bytes([c])) for c in (7,8,12)) == 0`.

## Reader errors found in the first --all audit

1. Field labels read as answers: "Accepting Students: Not at this time" (URI,
   7 false disagreements); "Accepting Graduate Students Yes/No" (Pitt) — read
   the Yes/No; "Accepting students in <area>" (Virginia Tech); "Accepting RA's".
2. A statement about a different named person credited to this one (Loyola:
   "Dr Conley…" on a colleague's page; Rutgers Altman got Farris's line).
3. Generic list headers read as personal: "Faculty members who… are noted
   below" (Rowan), "all core faculty are" (Hofstra).
4. Navigation and menus: "Faculty Recruiting Graduate Students" (Colorado,
   Wisconsin, ~20 at Georgia State), UNT "Quicklinks", OSU, WSU,
   Purdue "Seeking Participants" (study recruitment).
5. Recruiting for another program is a no for clinical: Indiana Kennedy "(Not
   recruiting Clinical Area applicants)", Pitt Alvarez "Biological and Health
   program only".
6. Kent State Q&A: "Does Dr X plan to recruit … for Fall 2027?" followed by
   the answer — the "?" sits beyond the 40 characters checked.

## To verify by hand before reporting

Possible genuine conflicts between a program's list and its own professor's
page: Indiana's Ehren Newman, Kentucky's Jessica Burris, UC's Jason Schiffman.

## Then

`python scripts/field_metrics.py` and `python scripts/cycle_metrics.py` for
the numbers; decide what, if anything, goes on the site.
