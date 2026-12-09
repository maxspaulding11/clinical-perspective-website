# Deep sweep — open work

State as of 2026-12-08. `python scripts/deep_sweep.py --all` reads every
faculty page in the field (2,668) in about ten minutes; findings are written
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

## Where it stands

Three audits of the whole-field run, each fixed and re-run (93 test cases).
Faculty pages that name Fall 2027 now disagree with their program's published
list in 1 case of 118 (was 14 after the first run). That one is real:

- **Indiana, Ehren Newman** — the Clinical Science Faculty page says
  "Reviewing graduate applications for Fall 2027"; his own directory profile
  says "Not accepting graduate students for Fall 2027". Both live 2026-12-08.

Kentucky's Burris and Irvine's Schiffman turned out to be reader errors.
Rosalind Franklin's Rachael Ellison is "conflicting" because her page itself
says both (and has the typo "2027-20278"); leave it flagged for a person.

## Still open

- The final run predates one fix ("2026-2027 graduate application cycle" is
  this cycle; affects Ehrenreich-May only). Next run picks it up.
- 300 pages unreadable (timeouts, JS-only sites) and 34 blocked by
  robots.txt — not retried.
- "No page of their own": 219 faculty have a shared listing as their profile.
  Only their own entry is read now; 28 of those entries state a status.
- Decide what, if anything, of the field metrics goes on the site.

`python scripts/field_metrics.py` and `python scripts/cycle_metrics.py` for
the numbers.
