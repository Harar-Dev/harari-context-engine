# Resolving dangling references

`harari_ctx.graph` never drops a reference it cannot match: the miss becomes a
`dangling` node holding the raw OCR string. `harari_ctx.refs` reads those 867
nodes together with the entries and pages that cite them, proposes headword
candidates from the full 21,159-headword inventory, and records a decision.

Run it with:

```sh
python3 -m harari_ctx.refs        # writes results/dangling_resolution.json
python3 -m unittest tests.test_refs
```

## Method

1. **Load.** Every dangling node is paired with the owning entry, page, edge
   type (`cross_reference` or `derived_form`) and reference type from the edge
   provenance. The inventory is the distinct headword list of
   `dataset.slim.json`; nothing outside it can ever be chosen.
2. **Surface variants.** Parentheses are optional material (`(a)bōʾara` and
   `a-bōʾara` are the same spelling), a trailing page locator (`above`,
   `below`) and dangling hyphens/apostrophes are not part of the word. No
   letter is rewritten at this step.
3. **Candidates.** First exact matches on the canonical transliteration
   (`translit.to_canonical`, which preserves the contrasts the Ge'ez script
   keeps), then matches under `normalize()` (the graph's looser key), then
   bounded Levenshtein matches on the canonical form with the same first
   letter and a similar length. Every candidate records its score, edit
   distance and the *kind* of each difference: vowel, notation, gemination,
   laryngeal or a plain consonant substitution.
4. **Decision.** A citation or page number is classified before matching so a
   stray word inside it cannot be promoted. Exact matches resolve with high
   confidence. A candidate that differs by a plain consonant is not a
   spelling variant and is never accepted. Gemination- or laryngeal-only
   matches are accepted only with a warning in the evidence and low
   confidence. If two acceptable candidates are within 0.03 of each other the
   target is `ambiguous`.

## What the decisions mean

| decision | meaning |
| --- | --- |
| `resolved` | A real headword is named, with confidence `high`, `medium` or `low` and the reason in `evidence`. |
| `absent` | No plausible headword. `likely` says what the string probably is: an external source citation, a page number, a prose fragment, a derived/inflected form (with its owner), a compound/sub-entry, or OCR noise. |
| `ambiguous` | Several headwords fit equally well; they are listed in `candidates` instead of guessing one. |

Every target record contains `raw`, `normalized`, the referencing entries
(`references`), `decision`, `headword`, `candidates`, `evidence`,
`confidence` and `likely`. The report also carries counts by decision.

## Current counts

From the checked-in graph and dataset:

- 867 distinct dangling targets
- 94 `resolved` (42 high, 34 medium, 18 low)
- 766 `absent`
- 7 `ambiguous`

The most common causes of a dangling reference are:

1. **Derived or inflected forms** (477) - a form listed under an entry is not a
   headword of its own, e.g. `abäqa` under `bäqa`.
2. **OCR noise or unrecognised forms** (240) - fragments that match no
   headword closely enough, e.g. `frfr`, `bdévah Ga`.
3. **External source citations** (22) - `Cerulli 249`, `Leslau 563`,
   `Cohen, Études 314`.
4. **Compounds/sub-entries** (13) - only a component is a headword.
5. **Prose fragments** (9) and **page numbers/locators** (3) - `relative
   imperfect + istā qēssi`, `p. 4`, `below`.

## Limits

- Matching is spelling-based. It does not know Harari morphology, so a derived
  form is reported as absent with its owner rather than silently redirected to
  the base headword (which would create a self-loop and claim the form is a
  headword).
- `normalize()` folds phonemic contrasts (ḥ/h, ṣ/s, ṭ/t, č/c, š/s, vowel
  diacritics). Matches that depend on it are marked `folded` and their
  confidence is lowered, never presented as exact.
- Gemination and laryngeal differences are accepted only when explicitly
  reported; they are contrastive in Harari and remain a warning, not proof.
- The inventory is the merged dataset's headwords. A real word missing from
  that inventory is necessarily `absent`.
- No external bibliography is consulted: a citation is classified as a
  citation, not looked up.
