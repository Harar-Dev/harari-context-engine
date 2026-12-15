# Review of the machine-flagged parallel pairs

`external_sources/audit_parallels.py` runs cheap heuristics over every
`seeds/parallels*.jsonl` row and writes the flagged rows to
`external_sources/audit/parallels_flags.jsonl`. A flag is a review candidate,
not a verdict: the audit knows nothing about the lexicon, the source context or
the language of the translation. This pass reviews every flagged pair against
the whole corpus and records a decision.

The review is a report only. Nothing in the harari project was modified.

## Result

| | |
|---|---|
| Flagged rows | **604** |
| Unique pairs | **302** |
| Verdict `keep` | **16** |
| Verdict `fix` | **0** |
| Verdict `drop` | **286** |
| Verdict `uncertain` | **0** |

Every unique pair appears exactly twice: once in the combined
`parallels.jsonl` and once in its per-source file (`parallels_trilingual`,
`parallels_stemmer`, `parallels_gey_sinan`, `parallels_glosbe`). The review is
per pair; the report keeps both positions.

## Counts per flag reason

Counts are unique pairs. A pair can carry two reasons (the two placeholder
pairs are also `har-en translation has no Latin`), so the reason counts sum to
more than 302. Raw row counts are in the JSON report.

| Reason | Pairs | keep | fix | drop | uncertain |
|---|---:|---:|---:|---:|---:|
| identical sides | 284 | 0 | 0 | 284 | 0 |
| translation has no vowel | 15 | 15 | 0 | 0 | 0 |
| placeholder translation | 2 | 0 | 0 | 2 | 0 |
| har-en translation has no Latin | 2 | 0 | 0 | 2 | 0 |
| single-char Harari side | 1 | 1 | 0 | 0 | 0 |

## Method

For each unique pair the review collects evidence, then applies the rules in
order of the strongest defect:

1. **Lexicon attestation.** The Harari side is looked up in
   `dataset.slim.json` with the project normalizer
   (`harari_ctx/normalize.py`); a phrase is scored by the share of its tokens
   that are headwords. The translation is looked up against the glosses the
   dictionary actually uses, and the token overlap with the attested entry's
   senses is measured.
2. **Language detection.** The script of each side is recorded, and an
   Ethiopic translation is compared with the Amharic word list
   (`amharic_fidel_lexicon.json`). This is word-list evidence, not a language
   classifier.
3. **Source context.** For the Ritma trilingual rows the `AM: ... | OM: ...`
   context is split, so an identity can be checked against the source's own
   two glosses.
4. **Position.** Every seed key is located by line in the seed files, so a
   decision can be checked at the exact source line.
5. **Counterpart search.** Every translation of the same Harari form in every
   parallel source is indexed. A `fix` is only allowed when a same-language,
   non-placeholder counterpart exists; the replacement is quoted from the
   source, never invented.

### Verdict rules

- **placeholder translation** - the translation is punctuation only. If a real
  same-language counterpart exists the pair is `fix`ed to it, otherwise it is
  `drop`ped. A placeholder is never accepted as its own replacement.
- **har-en translation has no Latin** - the English side is not English. Fix to
  an English counterpart if the sources have one, otherwise drop.
- **translation has no vowel** - the audit's `[aeiou]` regex misses `y`, and it
  only looks at Latin letters. A translation with `y` (dry, fly, cry, spy,
  myrrh, why) or with Ethiopic in it is kept; the flag is false.
- **single-char Harari side** - kept if the one character is an attested
  dictionary headword with a matching gloss, otherwise uncertain.
- **identical sides** - the two sides are the same string. The pair is dropped
  as an identity, because a parallel pair needs two distinct sides and
  `parallel.py` already removes identity pairs. This is not a claim that the
  words are wrong: all 284 are genuine shared forms, and the review records
  that fact.

## Examples

| Pair | Flag | Verdict | Why |
|---|---|---|---|
| `ሐልቲት` -> `ሐልቲት` | identical sides | drop | The source's own context is `AM: ሐልቲት | OM: haltiita`: a shared loanword, not a swapped field. No translation signal; already absent from `results/parallel_corpus.jsonl`. |
| `ከረቢ` -> `Myrrh` | no vowel | keep | `y` is a vowel; the dataset gives `myrrh` for `karabi`/`käräbi`/`ከረቢ`. |
| `ሐምበል` -> `ምንጣፍ; nአምጣ አስቲ` | no vowel | keep | The translation is Ethiopic with a Latin fragment; the Ethiopic syllables carry their vowels. |
| `i` -> `yes` | single-char | keep | `i` is a real headword with the gloss `yes` (Gey Sinan). |
| `የጪሂ` -> `????????` | placeholder + har-en no Latin | drop | No English counterpart anywhere in the sources; the Harari form also has no dataset headword. |
| `የዙሪ` -> `??????????` | placeholder + har-en no Latin | drop | No English counterpart. The form is not lost: `har-am` `የሚበትን` (p512) and `har-om` `kan facaasu` exist, but they cannot repair a `har-en` record. |

## Which flags were false

- **translation has no vowel: 15/15 false.** Every case is either an English
  gloss whose only vowel is `y`, or a mixed Ethiopic/Latin gloss. All 15 are
  attested in the lexicon with matching glosses.
- **single-char Harari side: 1/1 false.** `i` is a real headword.
- **identical sides: 284/284 are genuine identities.** The flag is technically
  true (the sides are identical) but it is not evidence of a wrong alignment:
  in 254 of 284 the context confirms the Amharic gloss repeats the headword
  while the Oromo gloss differs. The verdict is `drop` because identity pairs
  are not parallel pairs, not because the data is wrong.
- **placeholder translation: 2/2 true**, and the same two pairs are the only
  `har-en translation has no Latin` cases. Neither can be repaired from the
  sources.

## Limits

- No native speaker was consulted; the judgments rest on the dictionary and
  the sources, not on fluency.
- The merged lexicon contains many shared loans, so "attested in the Harari
  lexicon" does not prove a form is native Harari - only that the project's
  sources record it.
- The Amharic word list is incomplete for loans, so low Amharic coverage is
  weak evidence and is reported as such.
- Script detection is not language identification; Harari and Amharic share
  the Ethiopic script.
- The identity verdict is a statement about parallel use. The same records
  remain valid headword -> gloss entries for the lexicon.
- No model was used: every verdict is reproducible from the recorded evidence.

## Artifacts

- `harari_ctx/pairs_review.py` - the review (stdlib, `__main__` in the module)
- `results/pairs_review.json` - 302 reviewed pairs with the original record,
  positions, verdict, tags, evidence and proposed fix, plus the counts
- `tests/test_pairs_review.py` - 18 inline-fixture tests

Reproduce:

```bash
python -m harari_ctx.pairs_review
```
