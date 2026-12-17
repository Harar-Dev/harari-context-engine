# Sentence-level MT splits, v2

`data/mt_sent_v2/` is the sentence-level MT split rebuilt from the **master
parallel corpus**, `results/master_parallel.jsonl` (36,604 unique pairs; see
`docs/master_parallel.md`). It supersedes `data/mt_sent/` for training, which
was built from the older, partial `results/sentence_pairs_tagged_v2.jsonl`
(26,642 rows) before the catalog alignments, dictionary parallels and example
bank were folded in.

`data/mt_sent/` is left untouched so v1 and v2 can be compared. The comparison
is written to `results/mt_sent_v2_report.json`.

## Why v2

The master file is the deduplicated union of every parallel source, with
provenance on each survivor. v1's source only saw the structural sentence
aligner, so it could not contain catalog alignments, example-bank sentences or
the dictionary parallels. Rebuilding on the master file means:

* the MT data covers every parallel source the project has, not one of them;
* each row carries an `origin` and the full `origins` list, so a row can be
  traced back to its book, line or entry;
* duplicates are already collapsed across sources before splitting, and the
  split's own leak check is still run afterwards;
* the rules and seed are the same as v1, so the change in the data is the
  source, not a silently different splitter.

## Builder

`scripts/mt/prepare_sent_data_v2.py` imports the v1 rules from
`scripts/mt/prepare_sent_data.py`: `filter_confidence`, `filter_length`,
`dedupe_rows`, `drop_containment`, `assign_splits` and `leak_check`. The only
new semantic filter is the language filter.

Run:

```bash
python3 scripts/mt/prepare_sent_data_v2.py
python3 -m unittest tests.test_prepare_sent_data_v2 -v
```

Options: `--input`, `--out`, `--old-out`, `--report`, `--min-tokens`,
`--max-tokens`, `--seed`.

## Rules

| step | rule |
|---|---|
| origin | drop a row with neither `origin` nor `origins` (none in this build) |
| language | keep `en`, `am`, `om`, `de`; drop `other`, `unknown`, `ar` |
| confidence | keep `high` and `medium`; `low` is dropped, never upgraded |
| length | 2-40 whitespace tokens on **each** side |
| dedupe | normalized `(harari, parallel)`; keep the best-confidence copy |
| containment | drop a pair whose normalized Harari side is a contiguous token subsequence of a longer kept pair |
| group | normalized first 5 Harari tokens |
| split | 90/5/5 by group, seed **1729**, groups ordered by `sha256("<seed>\0<group>")` |

Why the language filter: a parallel pair is an MT pair only when the other side
is a translation. `other` covers the 1,030 rows whose parallel side is Harari or
a Harari transliteration (`har`/`translit` labels) - useful parallel material,
but not a translation target. `unknown` has no established target language and
`ar` (6 rows) is outside the MT target set. Nothing is relabelled to make a row
pass.

Matching normalization is unchanged: `harari_ctx.normalize.normalize(
to_canonical(text))` for Harari and `normalize(text)` for the translation. The
files contain only cleaned display text (NFC, no zero-width/control noise,
collapsed whitespace), never the matching key. `harari_norm` from the master row
is deliberately recomputed rather than trusted.

## Pipeline

| step | rows | har-am | har-en | har-om | dropped |
|---|---:|---:|---:|---:|---|
| input | 36,604 | 15,912 | 11,062 | 8,594 | - |
| origin | 36,604 | 15,912 | 11,062 | 8,594 | 0 no origin |
| language | 35,568 | 15,912 | 11,062 | 8,594 | 1,030 `other`, 6 `ar` |
| confidence | 35,561 | 15,907 | 11,060 | 8,594 | 7 low |
| length 2-40 | 12,746 | 7,324 | 3,266 | 2,156 | 22,798 too short, 17 too long |
| dedupe | 12,746 | 7,324 | 3,266 | 2,156 | 0 duplicate pairs |
| containment | **12,717** | **7,314** | **3,264** | **2,139** | 29 contained Harari sides |

Input language counts are the master labels; the `other`/`ar` columns are not
shown in the per-step language breakdown above because they are dropped at the
language step.

## Per split

| split | rows | groups | har-am | har-en | har-om | high | medium | fidel | Latin academic | Latin plain | mixed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| train | 11,435 | 7,684 | 6,589 | 2,919 | 1,927 | 6,445 | 4,990 | 9,083 | 1,326 | 978 | 48 |
| dev | 641 | 427 | 365 | 175 | 101 | 333 | 308 | 488 | 94 | 55 | 4 |
| eval | 641 | 427 | 360 | 170 | 111 | 365 | 276 | 507 | 70 | 62 | 2 |
| **total** | **12,717** | **8,538** | **7,314** | **3,264** | **2,139** | **7,143** | **5,574** | **10,078** | **1,490** | **1,095** | **54** |

`har-de` is implemented and tested but has zero rows in this build: the master
corpus has no German translation pairs. Script columns use the master
`script_style` tag; `by_source_script` in the manifest also records the script
computed from the Harari text (Ethiopic 10,078, Latin 2,585, mixed 54).

## Comparison with v1

From `results/mt_sent_v2_report.json`:

| split | v1 rows | v2 rows | new pairs | shared pairs | old pairs no longer in this split |
|---|---:|---:|---:|---:|---:|
| train | 8,202 | 11,435 | 3,376 | 8,059 | 148 |
| dev | 462 | 641 | 200 | 441 | 21 |
| eval | 460 | 641 | 191 | 450 | 17 |
| **total** | **9,124** | **12,717** | **3,767** | **8,950** | **174** |

"New" means the normalized `(Harari, translation)` pair was not in any v1 split
file. The per-split "old pairs no longer in this split" counts include rows that
merely moved to another split, so they do not sum to the 174 unique old pairs
absent from v2.

New rows by primary origin (3,767 total):

| origin family | new rows |
|---|---:|
| `parallel_corpus` | 2,312 |
| `example_bank` | 887 |
| `hararibooks` | 429 |
| `catalog` | 139 |

Exact catalog contributions: Leslau vocabulary analysis 122, literature of
Harar 10, history of Harar 5, Hamza Zafer old Harari 2. `sentence_pairs`
contributes 0 new rows because that is what v1 was built from.

Language distribution, before -> after: `am` 6,614 -> 7,314; `en` 346 ->
3,264; `om` 2,164 -> 2,139. English grows the most because the master file
includes the example bank and parallel corpus English translations that v1's
source never had. Oromo loses 25 net rows: some old Oromo pairs did not survive
the master dedupe/containment, while new Oromo material was small.

Why 174 old pairs are absent from v2, even though the master is a superset of
sources:

* 167 pairs are not present in the master file as the same `(Harari,
  translation)` key. Master dedupe keeps the richest record per normalized pair
  and master containment is language-scoped, so a v1 pair can be merged into a
  different translation text or dropped as contained.
* 7 pairs exist in the master but are dropped by v2's token-level containment,
  because their Harari side is a contiguous token subsequence of a longer kept
  pair.

No v1 row is deleted from disk. v1 remains for comparison.

## Leak check

The manifest's `leak_check` proves that no normalized duplicate straddles two
splits, in three views:

| view | cross-split duplicates |
|---|---:|
| normalized `(harari, parallel)` pairs | 0 |
| normalized Harari side alone | 0 |
| group keys | 0 |

`passed: true` (v1 was also 0/0/0). Group-aware splitting means a sentence and
its near-duplicates sharing the first five normalized Harari tokens land on the
same side.

## Files

```
data/mt_sent_v2/
  train.src train.tgt train.direction
  dev.src   dev.tgt   dev.direction
  eval.src  eval.tgt  eval.direction
  manifest.json
results/mt_sent_v2_report.json
```

`src` is Harari, `tgt` the translation, `direction` is `har-en`, `har-am`,
`har-om` or `har-de`, one line per row in all three files. The format matches
`data/mt/` and `data/mt_sent/`, so the existing trainer/evaluator can read it by
pointing at the new directory.

`manifest.json` records the source, language filter, pipeline counts, per-split
language/direction/confidence/script-style/source-script/origin counts, origin
provenance counts, file line counts and sha256 hashes, group targets and the
leak check. The report adds the v1/v2 row comparison and the new-row origin
attribution.

## Limits

* **Language labels are evidence, not gold.** They come from the master build
  (source label first, classifier only when a label is missing); v2 filters
  them as-is. A mislabelled `other` row is excluded rather than guessed at, and
  a mislabelled translation row could still enter.
* **Script mix is larger than v1.** 2,585 rows (20.3%) have a Latin Harari side
  and 54 are mixed, mostly from Latin-script catalog/example sources. Report
  per-script scores or transliterate before training; do not let a script
  shortcut look like translation quality.
* **Medium-confidence rows are included as-is.** 5,574 of 12,717 rows are
  medium and have not been human-verified.
* **The group key is a heuristic.** The leak check proves exact normalized
  duplicates are disjoint, not that two paraphrases of the same source are.
* **Not every row is hand-checked prose.** Multi-token dictionary entries with
  long glosses can pass the length filter; the split is sentence-level in
  shape, not hand-annotated.
* **Directions are not stratified.** Groups are split globally, so a direction
  with few groups can be unevenly represented in dev/eval; the per-split counts
  above show the actual result.
