# Flagcheck: a stricter checker for parallel pairs

`harari_ctx/flagcheck.py` checks **every** unique parallel pair in the
sources, not only the ones the old audit flagged, and compares its result with
the old flags and with the review in `results/pairs_review.json`.

A flag is a **suspicion, not a verdict**. Every rule below is a reason to look
at a pair; none of them proves the pair is wrong. The checker never edits a
source or the lexicon.

## Why

`external_sources/audit_parallels.py` flagged 604 rows (302 unique pairs) with
cheap heuristics. The review of those 302 pairs decided 286 `drop`, 16 `keep`,
0 `fix`:

- the `translation has no vowel` rule was wrong 15/15 times - `y` is a vowel in
  `dry`, `fly`, `myrrh`, and a mixed Ethiopic/Latin gloss always has vowels;
- `single-char Harari side` was wrong 1/1 time - `i` ("yes") is a real
  headword;
- `identical sides` (284) was technically true but the pairs are genuine
  shared forms (loans/cognates), not swapped fields; they are dropped because
  an identity pair carries no translation signal, not because the data is bad.

Because the audit only looked at rows it had flagged, the **clean pairs were
never checked**. This pass starts from the full pair set.

## What is checked

| | |
|---|---|
| Seed rows read | 155,580 |
| Seed rows that are pairs (`PARALLEL`/`WORD` with a `languagePair`) | 80,436 |
| Corpus rows (`harari_oromo_amharic.jsonl`) | 9,531 |
| Corpus glosses (Amharic + Oromo) | 19,457 |
| **Unique pairs after dedupe** | **30,331** |
| - Amharic target | 13,320 |
| - Oromo target | 10,358 |
| - English target | 6,653 |

A **parallel pair** here is a seed row of type `PARALLEL` or `WORD` with a
declared `languagePair`, plus every Amharic and Oromo gloss in
`corpus/harari_oromo_amharic.jsonl`. Copies are deduplicated on
`(target language, normalize(Harari), normalize(translation))`, so the same
pair repeated in `parallels.jsonl` and its per-source file counts once.

The `SENTENCE` files (`sentences`, `hararibooks`, `scanned_books`,
`short_forms`, `filtered`, and the sentence rows of `all.jsonl`) are a
different product - the sentence corpus built by `parallel.py` - and are not
checked. `archive_restore.jsonl` is monolingual Harari with an empty
translation; treating its rows as pairs would produce 159 empty-side flags that
were never pairs.

The lexicon is `dataset.slim.json` (31,756 entries, 19,131 distinct normalized
headwords). A Harari side is checked against headwords only, never against the
dictionary's glosses.

## The flags

Counts are unique pairs in the 30,331-pair universe; "new" means the old audit
did not flag the pair.

| Flag | Rule | Pairs | New |
|---|---|---:|---:|
| `empty_side` | Harari side or translation is blank | 0 | 0 |
| `placeholder_gloss` | the translation has no Unicode letter (`?`, `...`, `75)`) | 3 | 1 |
| `identical_sides` | the two sides are the same string | 296 | 12 |
| `identity_after_parenthetical` | same word after removing `(...)`, translation shorter | 3 | 3 |
| `translation_fragment` | normalized translation is a proper substring of the Harari side | 10 | 10 |
| `harari_not_attested` | neither a headword nor >=50% known headword tokens | 3 | 2 |
| `harari_garbled` | Harari side contains `@`, `¢` or a digit | 5 | 5 |
| `translation_markup` | translation contains `<`, `>` or `\|` | 3 | 3 |
| `unbalanced_parentheses` | an unmatched `(` or `)` on either side | 11 | 11 |
| `mixed_script_translation` | Amharic gloss with a 3+ letter Latin run outside parentheses | 4 | 4 |
| `translation_language_mismatch` | wrong script for the declared target | 0 | 0 |
| `implausible_length_ratio` | length ratio > 25 (longer) or Harari > 8x (shorter) | 4 | 4 |
| `no_vowel_latin_gloss` | pure Latin gloss, length > 2, no `aeiouy` | 0 | 0 |
| `single_char_harari` | one-character Harari side the lexicon does not attest | 0 | 0 |
| `language_tag_conflict` | the same content is tagged with two target languages | 2 | 2 |

## Thresholds and why

- **Attestation.** Exact match on the normalized headword first; then the OCR
  notation variants `?` = ʾ and `%` = ʿ (Latin-script sides only); then a
  phrase counts as attested when at least half of its tokens are headwords.
  Without the notation fallback, 12 perfectly good pairs (`ma?at` for
  `maʼat`, `a%a'ib` for `aʿa'ib`) would be flagged as unknown words - exactly
  the kind of false alarm the review complained about. `?` is only mapped in
  Latin text: in Ethiopic it is an ordinary question mark.
- **Garbled characters.** `+` and `?` are allowed because they are real
  notation (`afiy+noun`, `ma?at`). `@`, `¢` and digits are not part of any
  Harari orthography or transliteration. Some of them also occur in the
  lexicon itself, so the flag points at upstream OCR damage, not necessarily
  at a pairing error.
- **Placeholder.** "No letter at all" is the strict version of the old
  punctuation-only rule. A numeral-only gloss is included: a bare number can
  translate a numeral, but it cannot translate a word. This is a heuristic, so
  `75)` is an example, not a proof.
- **Identity.** Exact string equality. The parenthetical form requires the
  translation to be *shorter*: `ደብተር (ደፍጠር)` -> `ደብተር` adds no meaning, while
  `ሐላዋ` -> `ሐላዋ (sweet food)` does - the parenthetical is the definition.
- **Fragment.** After normalization the translation is a proper substring of
  the Harari side. This catches truncated glosses and glosses that pick one
  variant out of a multi-word headword. It can be legitimate (one synonym of a
  comma-separated headword), hence a suspicion.
- **Mixed script.** Only Amharic targets, and only a Latin run of 3+ letters
  outside parentheses. `ሙሉ (even number)` is a normal gloss; `haajanuuነ እንበለው`
  is Oromo text inside an Amharic gloss.
- **Language mismatch.** Script only, never language identification:
  Ethiopic-only for `har-en`/`har-om`, Latin-only for `har-am`. Harari and
  Amharic share the Ethiopic script, so this cannot tell them apart.
- **Length ratio.** Alphanumeric length. In this universe the 99th percentile
  is 12x and the 99.5th is 14.3x, so 25x is far in the tail; the shorter
  direction never exceeds 7.5x, so 8x is a truncation hypothesis that fires on
  nothing here. Long definitions for short headwords are normal, which is why
  this flag is low-confidence.
- **No vowel.** `aeiouy`, and only for pure-Latin glosses. This is the old rule
  with its bug fixed, and it fires on nothing in the current data.
- **Single character.** Only when the lexicon does not attest the character.
  `i`, `ኢ`, `ዋ`, `ዚ` and `ዪ` are real headwords and are not suspicious.

## Results

About 98.8% of the 30,331 pairs (29,975) carry no flag. The 296 identity pairs are the
largest group; they are duplicates to drop from a parallel corpus, not wrong
words. The rest are mostly formatting or truncation damage in the Oromo and
Amharic glosses.

### Comparison with the old audit

| | |
|---|---:|
| Old flagged pairs | 302 |
| Still flagged by this checker | 286 |
| Considered clean by this checker | 16 |
| - review verdict `keep` | 16 |
| New suspicious pairs the old checker missed | 54 |

The 16 old flags now considered clean are exactly the review's 16 keeps: the
15 no-vowel pairs and the 1 single-char pair. The 284 old `identical sides`
pairs and the 2 old `placeholder translation` pairs are still flagged. Those
two placeholders are also the old `har-en translation has no Latin` cases;
they are flagged as placeholders (`????????`), not as a language mismatch, and
the review drops both.

The 54 new pairs carry 57 flag instances (a pair can carry several):
11 unbalanced parentheses, 12 identical sides, 10 translation fragments,
5 garbled Harari sides, 4 mixed-script glosses, 4 extreme length ratios,
3 parenthetical identities, 3 markup glosses, 2 unattested Harari sides,
2 language-tag conflicts and 1 placeholder.

The 12 new identity pairs come from the corpus file, which the old audit never
read. The one cross-pair finding is `አቡራ` -> `karoora`, tagged `en` in the Gey
Sinan seed and `om` in the corpus; one of the two tags must be wrong.

### Examples

| Pair | Flag | Why |
|---|---|---|
| `ደብተር (ደፍጠር)` -> `ደብተር` | parenthetical identity | the gloss is only the headword without its variant |
| `መጥረግ , መማሻ` -> `መጥረግ` | fragment | the gloss covers one variant, not the whole headword |
| `ሴለን(` -> `Ballast,carpet` | unbalanced parentheses | an opening parenthesis with no close on the Harari side |
| `in¢igdy` -> `eyelash` | garbled Harari | `¢` is not a Harari character |
| `ነላ` -> `haajanuuነ እንበለው` | mixed script | Oromo text inside an Amharic gloss |
| `ጫት` -> `a plant with mild narcotic quality<< kat>>` | markup | `<<`/`>>` are not gloss text |
| `አቡራ` -> `karoora` | language tag conflict | the same content is tagged `en` and `om` |

## Limits

- A flag is a suspicion. No pair here was confirmed or rejected by a native
  speaker, and no model was used.
- The lexicon is a merged dictionary, not a native speaker. It contains many
  loans, so attestation does not prove a form is native Harari. It can also
  miss a valid inflected form, so `harari_not_attested` can be a false alarm.
- Oromo is not a gloss language in `dataset.slim.json`, so Oromo pairs can
  only be checked structurally (script, placeholders, parentheses, length),
  not by meaning.
- Identity is a statement about parallel use. The same records remain valid
  headword -> gloss entries for the lexicon.
- Long definitions are legitimate, so `implausible_length_ratio` is
  deliberately low-confidence.
- Script detection is not language identification; Harari and Amharic share
  the Ethiopic script.
- Counts are per unique pair (content), not per source row.

## Artifacts

- `harari_ctx/flagcheck.py` - the checker (stdlib, `__main__` in the module)
- `results/flagcheck_report.json` - per-flag counts, capped examples and the
  comparison numbers
- `tests/test_flagcheck.py` - 27 inline-fixture tests
- `docs/flagcheck.md` - this document

Reproduce:

```bash
python -m harari_ctx.flagcheck
python -m unittest tests.test_flagcheck
```
