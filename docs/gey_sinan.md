# Gey Sinan integration

## Provenance

- Repository: https://github.com/rmzi/gey-sinan (public, MIT)
- Material shared by Ash: the dictionary and phrase CSVs at the repo root
- Cloned for inspection into `.tmp/gey-sinan` (not committed, ignored by git)
- Copied into this repo, byte for byte:
  - `data/external/gey_sinan_dictionary.csv` (from `harari-dictionary.csv`, 4,629 rows,
    columns `harari_latin, english, category, notes`)
  - `data/external/gey_sinan_phrases.csv` (from `phrases.csv`, 30 phrase rows in 4 sections,
    columns `id, harari_latin, harari_ethiopic, harari_arabic, english, category, word_ids, notes`)

The merged dataset (`dataset.slim.json`, 31,756 entries) already contains 4,492 entries
whose source label is "Gey Sinan Harari dictionary (rmzi/gey-sinan, GitHub)".

## What runs

`python3 -m harari_ctx.geysinan` (or `python3 harari_ctx/geysinan.py`) writes:

- `data/external/gey_sinan_missing.jsonl` - CSV headwords the dataset does not have,
  as `{headword, english, category}` records behind one `_header` provenance record.
- `results/gey_sinan_script_eval.json` - the real numbers from the diff and the gold test.

`harari_ctx/scripts.py` is imported unchanged: the mapping is built with
`build_mapping()` from `data/script_maps/har-latn2ethi.map` and
`data/script_maps/har-latn2arab.map`, and comparison uses its
`normalize_ethiopic()` / `normalize_arabic()`.

## Dictionary diff

Headwords are compared with `harari_ctx.normalize.normalize()`. The "dataset-only"
direction is restricted to entries sourced from Gey Sinan, because every other dataset
entry comes from a different source and could never appear in this CSV.

| measure | count |
|---|---|
| CSV rows | 4,629 |
| unique CSV headwords (normalized) | 4,622 |
| dataset entries with a headword | 31,756 |
| unique dataset headwords (normalized) | 19,131 |
| CSV headwords missing from the dataset (strict) | 54 |
| ... of those with a loose (alphanumeric-only) dataset counterpart | 53 |
| ... of those with no counterpart at all | 1 (`inigdy` / `in¢igdy`) |
| Gey-Sinan-sourced dataset headwords not in the CSV | 48 |

The strict diff is dominated by transliteration convention: the CSV writes glottal
stops as ASCII punctuation (`?`, `'`, `%`, `@`) while the dataset uses ʾ / ʿ. That is
why the JSONL header records both counts and why the loose key exists. The one truly
absent word is `inigdy` ("eyelash"); its nearest dataset spelling is `in¢igdy`, which
the loose key does not merge because of the `¢`.

## Script gold test

For every phrase with a Latin source and a reference spelling, the Latin is run through
the TECkit mapping and compared with the reference:

- **exact**: produced string equals reference after whitespace collapse
- **normalized**: equal after `normalize_ethiopic` / `normalize_arabic`
- **fully mapped**: every alphabetic Latin letter had a rule (partial output is still
  tested, so an incomplete map cannot shrink the denominator)

| script | phrases with reference | fully mapped | exact | normalized |
|---|---|---|---|---|
| Ethiopic | 30 | 30 | 1 (3.3%) | 1 (3.3%) |
| Arabic | 8 | 0 | 0 (0%) | 0 (0%) |

Only `hangur or al` (phr-23) maps exactly to `ሐንጉር ኦር አል`.

## Limits

- 30 Ethiopic and 8 Arabic phrases is a very small gold set: one phrase is 3.3% of the
  Ethiopic rate, so these numbers are indicative, not a benchmark.
- The phrase Latin omits the length marks the TECkit map is written for: the map has
  `â` but no `aa`, so `salaam` becomes `ሰለአም` instead of `ሰላም`. Part of the Ethiopic
  mismatch is that convention gap, not a wrong rule.
- The map also reads a written `e` as the 4th order long vowel (`ze` -> ዜ), while the
  phrases use the 6th order (`ዘ`). That is a systematic convention difference between
  the map and the phrase spelling.
- The Arabic TECkit map is incomplete upstream (it has no single-letter rules), so no
  Arabic phrase can be fully converted; the 0% Arabic rate measures map coverage, not
  phrase spelling.
- Phrase-level spelling may differ from the dictionary's conventions; the gold test says
  nothing about dictionary headword quality.
