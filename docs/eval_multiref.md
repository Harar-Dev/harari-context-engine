# Multi-reference re-scoring of the MT runs

## Why

The eval split has one reference per row, and many of those references are
compound or misspelled paraphrases ("Item,device,equioment", "Manustration").
The models predict one short gloss. Scoring that gloss against a single messy
reference understates the model for reasons that have nothing to do with
translation quality.

`results/clean_glosses.json` already splits each dictionary definition into
atomic references. This note describes a re-score of the **same predictions**
against those reference sets: no retraining, no new model, no changed output.

## Method

Implemented in `harari_ctx/eval_multiref.py` (stdlib; run with
`python3 -m harari_ctx.eval_multiref`).

1. Every eval row's reference (`data/mt/eval.tgt`) is normalized with
   `harari_ctx.normalize` and matched against the original definitions in
   `clean_glosses`.
2. A reference set is built from the original reference plus the atomic
   references of every matching definition. The original is always kept, so
   the source wording is never lost.
3. When one definition belongs to several entries, the set takes the **union**
   of their atomic references. There is no way to know which entry the row
   meant, and picking one would discard valid glosses.
4. Each prediction is scored with chrF against every reference in its set; the
   best-scoring reference wins for that sentence.
5. Corpus chrF aggregates the n-gram statistics of those per-sentence winners
   (`scripts/mt/chrf.py` is reused, not copied). Mean sentence chrF is the
   average of the winning sentence scores.
6. The saved single-reference reports (`results/mt_run1_eval.json`,
   `results/mt_run2_wide_eval.json`) are paired with the new numbers per
   direction and overall.

## Row coverage

Of the 642 eval rows:

| Reference set | Rows |
| --- | --- |
| no match (original only) | 27 |
| 1 reference | 537 |
| 2 references | 22 |
| 3 or more references | 56 |

So **78 rows got extra references** (mean set size 1.215, max 4). Most rows are
unchanged; the gain comes from a minority where the original gloss was split.

## Results

chrF (beta 2, character order 6), same predictions in both columns:

| Run | Direction | Single reference | Multi reference | Delta |
| --- | --- | ---: | ---: | ---: |
| mt_run1 | overall | 5.2423 | 5.5556 | +0.3133 |
| mt_run1 | har-am | 5.0182 | 5.2857 | +0.2675 |
| mt_run1 | har-en | 7.1308 | 7.9277 | +0.7969 |
| mt_run2_wide | overall | 7.5698 | 8.0566 | +0.4868 |
| mt_run2_wide | har-am | 7.5860 | 8.0025 | +0.4165 |
| mt_run2_wide | har-en | 7.5479 | 8.5878 | +1.0399 |

Mean sentence chrF, overall: mt_run1 8.9714 -> 9.6319; mt_run2_wide 13.4646 ->
14.2667.

The full comparison, including the reference-set distribution, is in
`results/mt_eval_multiref.json`.

## What the new number means

It means: given the atomic glosses already in the dictionary, the predictions
are closer to *some* acceptable gloss than the single-reference score showed.
The relative ordering of the two runs is unchanged (the wide-LoRA run is still
higher), and the gain is larger for har-en, where English targets match more
extra glosses.

## What it does not mean

- It is **not** evidence of a better model. The predictions are identical;
  only the scoring changed. A higher number is a fairer measurement, not an
  improvement.
- It is **optimistic by construction**. Taking the max over references can only
  raise a sentence's score, so both the corpus and mean sentence numbers are an
  upper bound over the reference set, not a held-out estimate.
- It is **not** a human judgment. The atomic references come from the same
  dictionary data and may themselves be incomplete or noisy; 27 rows had no
  match at all and keep their original single reference.
- It does **not** add invented references. Only `clean_glosses` atomic glosses
  plus the original reference are used.
