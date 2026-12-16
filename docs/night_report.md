# Night report - 15/16 December 2026

One screen for the morning. Every number is from the artifact named beside it;
the technical detail is in `docs/report.md`.

## What ran

- A second, blind pass over the 400 cross-source pairs -
  `results/cross_source_eval_consolidated.json`
- Review of the 302 flagged parallel pairs - `results/pairs_review.json`
- A stricter checker over the full 30,331-pair universe -
  `results/flagcheck_report.json`
- Backup-page diff and dataset-gap reconciliation - `results/backup_diff.json`,
  `results/dataset_gaps.json`
- Live dictionary drift - `results/live_dictionary_drift.json`
- Page completeness over the 152 Leslau pages -
  `results/page_completeness.json`
- Re-extraction of the 18 suspicious pages - `results/repage_report.json`
- Printed-index gap classification - `results/index_gap.json`

## What merged

All nine artifacts above are committed in this worktree. They are reports and
proposals: none changed the dataset, `dataset_v2`, the exports, or the harari
project.

## Findings that matter

1. **The live dictionary and the local dataset are the same.** 31,756 entries
   on both sides, 0 headwords changed, 0 definitions changed
   (`results/live_dictionary_drift.json`). Nothing needs redeploying for
   content, and the handoff's 31,628 is stale.

2. **Cross-source verdicts are stable where it counts.** The two passes agree
   exactly on 351/400 (87.75%) and on compatible-versus-conflict on 377/385
   (97.92%) (`results/cross_source_eval_consolidated.json`). Quote the
   compatible rates; do not quote `agree` versus `partial` per source.

3. **The old parallel audit over-flagged.** Of 302 flagged pairs, 16 are kept
   and 286 dropped; the no-vowel rule was wrong 15/15 times
   (`results/pairs_review.json`). The new checker also finds 54 suspicious pairs
   the old one missed (`results/flagcheck_report.json`).

4. **Re-extraction mostly made pages worse.** Only 3 of 18 pages improved
   (55, 65, 107), 13 got worse and 2 stayed the same; index-matched rows fell
   from 345 to 284 and 139 old headwords were lost against 95 recovered
   (`results/repage_report.json`). Adopt the three improved pages only.

5. **Page completeness:** 18 of 152 pages are suspicious, 29 for review and
   105 clean (`results/page_completeness.json`).

6. **The index gap is mostly spelling.** 231 missing index headwords resolve to
   156 spelling variants, 10 index errors, 1 truly missing (`kāngi`, page 101)
   and 64 uncertain (`results/index_gap.json`).

7. **The backups hold nothing new.** 89 backup pages are strict subsets with 0
   backup-only entries (`results/backup_diff.json`). Of the 177 dataset gaps,
   12 absent headwords all merge under variants and 165 sense mismatches have
   0 contradictions; 12 alias fixes are proposed, 3 at high confidence
   (`results/dataset_gaps.json`).

## Still running

The scanned-books language check in the harari project: about 5,545 rows to go
at roughly 3 rows/min (`STATE.json`). No other night job is still open; the
index-gap worker has returned.

## Needs a decision

- Work the 1,035-item script review queue, or accept the 153 automatic
  decisions? (`results/script_conflict_final.json`)
- Answer the 8 corpus-integration questions, starting with which lexicon is
  canonical (the 19,131-entry export or the 23,293-cluster seed) -
  `docs/report.md` Section 9.1.
- Restore the 8,483 archived rows judged Harari/mixed, or leave them?
  (`STATE.json`)
- Adopt pages 55, 65 and 107 and leave the other 15?
- Apply the 286 pair drops and the 12 alias corrections?
- The 200-entry human gold sample is still owed.

The contest is done: the repo is public, and the X post and form were submitted
on 2026-12-15 (`SUBMISSION.md`, `STATE.json`).
