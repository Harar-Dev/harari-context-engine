# Staged adoption build

Run of the real dictionary build on a throwaway copy of the engine, before
anything is applied to the harari project. Full numbers: `results/adoption_stage.json`.

## What was staged

- `.tmp/stage/` is an rsync of `/home/hash/projects/harari/dictionary-engine`
  with `node_modules`, `dist`, `.git` and `__pycache__` excluded. Nothing
  outside the worktree was written.
- The 3 reconciled pages from `data/adopt/pages/` replaced the engine's
  `data/raw/pages/page_055.json`, `page_065.json`, `page_107.json`, using the
  engine's own naming (`page_NNN.json`) and shape. Bundle metadata (`summary`,
  `dropped`, `index_rows`, `reconciled_from`, per-entry `origin`/`adoption`/
  `reconciliation`) was stripped exactly as `APPLY_PLAN.md` step 1 specifies.
- The baseline is a fresh build of the unmodified copy. Its headline metrics
  are identical to the committed `dataset.slim.json`, so the baseline is
  reproducible and not stale.

## What the build proved

Both builds completed with `dataset validation: OK`:

| metric | before | after pages |
| --- | --- | --- |
| unique entries | 31,756 | 31,745 |
| duplicate ids | 0 | 0 |
| duplicate sense groups across entries | 8,064 | 8,064 |
| repeated senses within an entry | 59 | 57 |
| printed-index covered forms | 2,917 / 3,141 (0.928685) | 2,918 / 3,141 (0.929004) |
| dataset lookup forms | 19,264 | 19,251 |
| `by_headword_normalized` keys | 18,972 | 18,961 |

Per page, against the printed index rows:

| page | raw entries | index rows | index-matched headwords |
| --- | --- | --- | --- |
| 55 | 27 -> 26 | 20 | 15 -> 16 |
| 65 | 16 -> 20 | 19 | 14 -> 15 |
| 107 | 28 -> 20 | 17 | 14 -> 15 |

These match the plan's expected page counts and matched-headword counts
exactly. The merged entry total moving down by 11 is not a page count: the
three pages went from 71 to 66 raw entries, and 6 more page pairs merged.

## Alias step

The build succeeded, kept duplicate ids at zero, and gained an index-covered
form, so the alias step was run. The plan's patch added all 12 alias records,
produced 17 `by_alias_normalized` keys and saw the 6 documented collisions;
`by_headword_normalized` stayed at 18,961 keys. Coverage with alias forms is
2,921 / 3,141 (0.929959), adding `guh`, `sabaha` and `taqlaqala`.

The plan's simulation predicted 2,920. The measured 2,921 is explained by
`simulate.py` not re-reading the reconciled pages: `bassas` comes from the page
replacement, not from an alias.

`dataset.json` validates against the schema. `scripts/validate.py` (which
checks the slim file) fails with `'build' is a required property`; the untouched
baseline slim file fails the same way, so this is pre-existing. The engine test
suite passes: 35 tests, OK.

## What remains for the real apply

- The alias index is a post-build patch by the plan's design; the next build
  overwrites it. If it should survive rebuilds it needs to become a build-time
  index (the integration test rebuild already dropped it once).
- The 286 parallel-pair drops were not exercised here: they live in the outer
  harari repo's seed files, outside the dictionary engine.
- The 10 review entries and 8 near-duplicate groups remain flagged, as the
  plan intends.
- The real apply still needs the harari project's own branch, base SHAs and
  rollback, per `APPLY_PLAN.md`.
