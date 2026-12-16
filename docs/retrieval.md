# Lexical retrieval baseline for word-glossing

## WHY

The NLLB word-glosser scored chrF 5.24 (narrow) and 7.57 (wide), and
multi-reference re-scoring added only about 0.5. Before spending more GPU
time, measure the dumb-but-honest alternative: given a Harari form, look it
up in the 19k-lexeme lexicon and return ranked gloss candidates. If lookup
beats the neural model on the same rows, the model is the wrong tool for
word-level glossing.

## Method

`harari_ctx/retrieval.py` indexes every lexeme in `results/lexicon_v1.json`
under:

- normalized Latin forms (`normalize()`: diacritics stripped, case-folded),
- canonical transliterations (`to_canonical()`),
- normalized Ge'ez forms (`normalize_ethiopic()`) and Arabic forms
  (`normalize_arabic()`),
- the multi-reference gloss set: every sense's `canonical_gloss` plus its
  sense `variants`.

`lookup(form, k=5)` walks a fixed ladder and returns the first rung that has
a hit:

| rung | rule |
| --- | --- |
| 1 | exact normalized match on Latin headwords |
| 2 | canonical transliteration match |
| 3 | script-form match (Ge'ez or Arabic; parenthetical variants such as `ሱት (ሱኡት)` are expanded) |
| 4 | bounded edit distance, same script only: 0 edits for keys under 4 characters, 1 edit for 4-7, 2 edits for 8+ |

Inside a rung, candidates are ranked by sense count (descending), then by
lexeme key. The ranking never looks at the reference, so it cannot leak the
answer. `k` caps the candidate list; the same lexeme is never repeated.

### Hit rule

A candidate **hits** when its gloss-token set intersects the reference-set
token set. Both sides are normalized with `normalize_gloss` (case-fold,
strip diacritics, punctuation to spaces, drop English articles) and split on
whitespace; other scripts pass through unchanged. The reference set is the
eval target plus the atomic references for that definition from
`results/clean_glosses.json` (the union over entries sharing the definition,
the same rule used by the multi-reference MT re-score).

A row with no candidate is a **miss**, never a hit. Two sensitivity checks
are reported next to the primary number: `strict` (every reference token must
appear in the candidate) and `raw_reference` (only `eval.tgt`, no atomic
references). On this eval split all three agree.

## Results

642 eval rows (`data/mt/eval.src/tgt/direction`), k=5:

| slice | rows | coverage | top-1 | top-5 | retrieval chrF |
| --- | ---: | ---: | ---: | ---: | ---: |
| ALL | 642 | 1.000 | 0.981 | 1.000 | 74.68 |
| har-am | 583 | 1.000 | 0.981 | 1.000 | 75.55 |
| har-en | 59 | 1.000 | 0.983 | 1.000 | 68.75 |

Coverage is 1.000 only because the eval entries are in the lexicon. Before
the parenthetical-variant expansion, 638/642 rows match their Ge'ez form
exactly (0.9938); the remaining four spell alternatives in parentheses.

The 12 top-1 misses are homograph ranking: two lexemes share the Ge'ez form
and the ranking picked the wrong one (for example `ሐበሪ` has both `habari`
"blossom" and `ሐበሪ` "አበባ"). In every case the intended gloss is in the
top-5, which is why top-5 is 1.000 while top-1 is 0.981.

## Comparison with the NLLB runs

| system | metric | ALL | har-am | har-en |
| --- | --- | ---: | ---: | ---: |
| NLLB narrow | chrF | 5.24 | 5.02 | 7.13 |
| NLLB wide | chrF | 7.57 | 7.59 | 7.55 |
| retrieval | chrF | 74.68 | 75.55 | 68.75 |
| retrieval | top-1 hit | 0.981 | 0.981 | 0.983 |
| retrieval | top-5 hit | 1.000 | 1.000 | 1.000 |

chrF and hit rate are different metrics: chrF is a character n-gram F-score
against one reference string, hit rate is set overlap against a reference
set. The retrieval chrF row is included because it uses the **same chrF
implementation and the same single reference** as the MT runs, so those
numbers are directly comparable; the hit rates are what this baseline is
actually about.

## What this means for the MT roadmap

The honest reading is narrow:

- **For word-level glossing of a form the lexicon covers, lookup wins by a
  wide margin.** The neural word-glosser is the wrong tool there: it is
  slower, needs a GPU, and scores two orders of magnitude worse on chrF than
  a dictionary lookup.
- **Retrieval cannot generalize.** It has no answer for an unseen form
  (coverage is 0 by construction), it cannot use sentence context, and it
  cannot disambiguate a homograph beyond an attestation-count heuristic. The
  MT model is only justified for those cases: OOV forms, morphology the
  lexicon does not list, and context-dependent sense selection.
- **Recommendation:** drop the neural model as a standalone word-glosser and
  ship retrieval for covered words. If MT is kept, reposition it as
  full-sentence translation with retrieval as a terminology fallback (or the
  other way round: retrieval first, neural only on a coverage miss), not as
  a competitor on single-word glossing.

The high retrieval numbers are an upper bound, not a held-out estimate: the
eval rows come from the same dictionary that built the lexicon. They prove
that lookup is better where both have the answer, not that lookup solves
translation.

## Limits

- Eval and lexicon overlap, so the scores measure lookup, not generalization.
- The hit rule is lenient (one shared token counts); the strict and raw
  variants are reported and agree here, but that is a property of this split,
  not a guarantee.
- Homograph ranking is a heuristic (sense count); top-1 leaves 12 rows to be
  recovered by top-5.
- The edit-distance rung is bounded and same-script only; it is meant for
  spelling variation, not for morphological analysis.
- Only the English/Amharic glosses present in the lexicon can be returned.
  No gloss is invented.

## Reproduce

```
python -m harari_ctx.retrieval
python -m unittest tests.test_retrieval -v
```

Writes `results/retrieval_eval.json`.
