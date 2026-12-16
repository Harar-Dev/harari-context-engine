# Sentence-level MT splits

`data/mt_sent/` is the sentence-level replacement for the dictionary-word split
in `data/mt/`. It is built from `results/sentence_pairs.jsonl` (26,642
structurally aligned pairs; see `docs/sentence_alignment.md`) by
`scripts/mt/prepare_sent_data.py`.

The split is **leak-free by construction at the group level**: a sentence and
every near-duplicate sharing its first five normalized Harari tokens go to the
same side of train/dev/eval. The manifest's leak check confirms zero
cross-split normalized duplicates.

## Rules

| step | rule |
|---|---|
| confidence | keep `high` and `medium`; `low` is dropped, never upgraded |
| length | 2-40 whitespace tokens on **each** side (configurable) |
| dedupe | normalized `(harari, parallel)`; keep the best-confidence copy |
| containment | drop a pair whose normalized Harari side is a contiguous token subsequence of a longer kept pair |
| group | normalized first 5 Harari tokens |
| split | 90/5/5 by group, seed **1729**, groups ordered by `sha256("<seed>\0<group>")` |

Matching normalization is `harari_ctx.normalize.normalize(to_canonical(text))`
for Harari (so Latin spelling variants such as `x`/`kh`/`ḫ` and `ch`/`c` compare
equal) and `normalize(text)` for the translation. The text written to the files
is only cleaned (NFC, no zero-width/control noise, collapsed whitespace) - the
matching form is never emitted.

The 2-token floor is what makes this a sentence split: 15,286 of the
high+medium rows have a one-token Harari side, i.e. a dictionary headword and
its gloss. A one-word Harari form can be a full sentence (the language is
agglutinative), so `--min-tokens 1` is available; with 1-40 the length step
keeps 26,617 rows instead of 9,240, but most of them are the word-level data
this split exists to replace.

## Counts

Every number below is also in `data/mt_sent/manifest.json`.

Survival per step (rows; language is the translation side):

| step | rows | har-am | har-en | har-om | dropped |
|---|---:|---:|---:|---:|---|
| input | 26,642 | 15,735 | 426 | 10,481 | - |
| confidence | 26,635 | 15,730 | 424 | 10,481 | 7 low |
| length 2-40 | 9,240 | 6,689 | 346 | 2,205 | 17,381 too short, 14 too long |
| dedupe | 9,240 | 6,689 | 346 | 2,205 | 0 duplicate pairs |
| containment | **9,124** | 6,614 | 346 | 2,164 | 116 contained Harari sides |

Per split:

| split | rows | groups | har-am | har-en | har-om | high | medium | Ethiopic Harari | Latin | mixed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| train | 8,202 | 5,416 | 5,942 | 312 | 1,948 | 5,519 | 2,683 | 8,096 | 75 | 31 |
| dev | 462 | 301 | 344 | 14 | 104 | 290 | 172 | 457 | 5 | 0 |
| eval | 460 | 301 | 328 | 20 | 112 | 308 | 152 | 454 | 4 | 2 |
| **total** | **9,124** | **6,018** | **6,614** | **346** | **2,164** | **6,117** | **3,007** | **9,007** | **84** | **33** |

Script distribution over the kept rows: 98.7% Ethiopic Harari, 0.9% Latin
transliteration, 0.4% mixed.

Leak check (`manifest.json` -> `leak_check`):

| view | cross-split duplicates |
|---|---:|
| normalized `(harari, parallel)` pairs | 0 |
| normalized Harari side alone | 0 |
| group keys | 0 |

`passed: true`.

## Files

```
data/mt_sent/
  train.src train.tgt train.direction
  dev.src   dev.tgt   dev.direction
  eval.src  eval.tgt  eval.direction
  manifest.json
```

`src` is Harari, `tgt` the translation, `direction` is `har-en`, `har-am` or
`har-om`, one line per row in all three files. The format matches `data/mt/`,
so the existing trainer/evaluator can read it by pointing at the new directory.
`manifest.json` records the pipeline counts, per-split language/direction/
confidence/script counts, file line counts and sha256 hashes, the group split
targets and the leak check.

Regenerate and test (deterministic: same input and seed give the same bytes):

```bash
python3 scripts/mt/prepare_sent_data.py
python3 -m unittest tests.test_prepare_sent_data -v
```

Options: `--input`, `--out`, `--min-tokens`, `--max-tokens`, `--seed`.

## What it is good for

- **Sentence-level MT training.** NLLB/mT5 fine-tuning now sees real clauses
  and sentences instead of headword -> gloss lookups, which was the stated
  reason the translator plateaued.
- **Honest dev/eval.** Group-aware splitting means a paraphrase cannot appear
  in train and again in eval, so a chrF gain is less likely to be memorization.
- **Per-direction scoring.** The `.direction` sidecar lets one pooled model be
  scored separately for `har-am`, `har-om` and `har-en`.
- **Auditing coverage.** The manifest shows exactly how much of the aligned
  corpus survives each rule and which language loses what.

## Limits (read before trusting a score)

- **`har-en` is tiny.** 346 rows in total, 14 dev and 20 eval. English scores
  are noise; do not tune on them.
- **Script mix.** 84 Latin-script and 33 mixed-script Harari rows remain, mostly
  in train. Dev/eval are almost entirely Ethiopic, so a model can learn a
  script shortcut that does not transfer. Report per-script scores or
  transliterate before training.
- **The group key is a heuristic.** It prevents leaks for near-duplicates that
  share a five-token prefix, and the leak check proves exact normalized
  duplicates are disjoint - not that two paraphrases of the same source are.
- **Medium-confidence pairs are included as-is.** They are not upgraded and
  have not been human-verified; 3,007 of the 9,124 rows are medium.
- **Not all rows are running text.** Multi-token dictionary entries with long
  glosses pass the length filter; the split is sentence-level in shape, not
  hand-checked natural prose.
- **No Oromo/Amharic stratification.** Groups are split globally, so a
  direction with few groups can be unevenly represented in dev/eval. The
  per-split direction counts above show the actual result.
