# Cross-source agreement evaluation

Phase 7 groundwork: before senses from different sources can be merged, we
need to know whether they actually describe the same thing. This evaluation
pairs each non-Leslau entry with the Leslau entry for the same normalized
headword and records a verdict for every pair.

Artifacts:

- `results/cross_source_eval.jsonl` - one judged pair per line, with both
  glosses, the verdict and a one-line evidence string.
- `results/cross_source_eval.json` - per-source rates, verdict counts, the
  sample's pair ids (for reproducibility) and capped conflict examples.

## What is measured

For one pair, the question is: **do the two glosses express the same sense of
the same Harari headword?**

| Verdict | Meaning |
| --- | --- |
| `agree` | Same sense, even when worded differently ("funnel" vs "a tube for pouring"). |
| `partial` | Only some senses overlap, or one gloss is broader/narrower (hypernym/hyponym, e.g. "spiderweb" vs "web"). |
| `conflict` | Different senses with no overlap ("fate" vs "slave"). |
| `insufficient` | The gloss is missing, meta-text ("unknown noun example"), truncated beyond use, or in a language the judge cannot interpret confidently. |

Per source the summary reports:

- `agree_rate` = `agree / pairs` (strict same-sense agreement),
- `compatible_rate` = `(agree + partial) / pairs` (nothing contradictory),
- `conflict_rate` and `insufficient_rate`.

`compatible_rate` is the useful ranking for Phase 7: partial pairs may be
merged after review, conflicts never should be. Small `n` means the rate is
indicative, not precise.

## How pairs are chosen

1. Every dataset entry is classified as Leslau or non-Leslau. Leslau entries
   have no source label, an explicit Leslau label, or a page-extraction method
   (`vision` / `ocr+vision`) - many carry the raw dictionary line as their
   label. All other sources are imported and labelled.
2. A Leslau index maps every normalized spelling (headword, Ge'ez form,
   Arabic form) to its entries. Script variants are necessary because most
   non-Leslau sources store the Ethiopic headword while Leslau's main entry is
   Latin transliteration. `harari_ctx.normalize.normalize` strips diacritics
   and case so spelling variants collapse.
3. A non-Leslau entry is paired with every Leslau entry sharing a normalized
   form. One pair per (source entry, Leslau entry): matching through two
   spellings does not create two comparisons.
4. Candidates are sorted and then sampled with a seeded RNG. Sources take
   turns (round-robin) until the cap (400) is reached, so Gey Sinan's thousands
   of matches cannot crowd out the smaller sources. The seed, cap, candidate
   count and all selected pair ids are stored in the summary, so the sample is
   reproducible.

The 152 Leslau page extractions are also consulted as the independent
authority: when a pair's Leslau entry has a matching page extraction, the JSONL
carries `authority_id`, `authority_page` and `authority_gloss`. Matching is by
headword, not page number, because the merged dataset stores printed page
numbers while the extraction files are named by PDF page.

## Limits

- **A model judge, not a human gold standard.** The verdicts are this agent's
  semantic judgements, recorded verbatim. There is no inter-annotator
  agreement and no human adjudication of disagreements yet.
- Glosses are short and sometimes truncated, misspelled or machine-generated.
  `insufficient` is used instead of guessing when a gloss cannot be read.
- Headword matching is spelling-based after normalization. Homographs can
  pair an entry with the wrong Leslau sense, and a correct pair can be missed
  when the two sources spell the headword too differently. Pairing is a
  recall-oriented filter; the verdict, not the match, is the evaluation.
- The sample is capped at 400 and balanced by source, so it is not a
  proportional estimate of the whole dataset. Rates apply to the sampled
  pairs of each source, with the reported `n`.
- Leslau is treated as the reference. Where Leslau itself is incomplete or
  wrong, the verdict measures agreement with Leslau, not objective truth.
