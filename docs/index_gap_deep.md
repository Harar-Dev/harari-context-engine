# Index gap, deep pass: the 64 uncertain headwords

`harari_ctx/index_gap_deep.py` takes the 64 rows that
`harari_ctx/index_gap.py` left `uncertain` and examines them again with every
evidence layer the project now has. It writes `results/index_gap_v2.json`. It
never edits the dataset.

## Inputs

| Input | Used for |
|---|---|
| `results/index_gap.json` | the 64 uncertain rows and the pages the index cites |
| `dataset.slim.json` | headwords, Ge'ez fields, senses, cross-references |
| `extracted/dictionary/page_*.json` | page text, entry headwords, cross-references |
| `extracted/index/pages/page_1*.txt` | Ge'ez spellings printed in the index |
| `harari_ctx/normalize.py` | the project normalizer |
| `harari_ctx/translit.py` | canonical transliteration (notation only, phonemes kept) |
| `harari_ctx/scripts.py` | Latin-to-Ge'ez mapping and Ge'ez normalization |
| `harari_ctx/phonology.py` | IPA of the index form and each candidate, recorded as evidence |

The Latin-to-Ge'ez conversion uses the TECkit maps in
`external_sources/github/`. If they are absent the module still runs, only
without the Ge'ez layer.

## Method

For each headword the module gathers:

1. **Normalized and canonical matches** in the dataset. Canonical applies
   `to_canonical` first, so `x`/`ḫ`/`kh`, `š`/`sh`, apostrophe glyphs and
   `ā`/`â` compare, while `ḥ`/`h`, `s`/`š`, `t`/`ṭ` and gemination stay apart.
2. **Ge'ez matches.** The index form is converted to Ge'ez and compared
   exactly (after `normalize_ethiopic`) with the Ge'ez field of every dataset
   entry, with Ge'ez runs in the page text, and with the Ge'ez index forms. A
   conversion with an unconverted letter is marked `ok: false` and is not
   trusted for an exact match.
3. **Levenshtein distance** to every dataset entry and every book headword,
   with similarity, and with the *folds* needed to make the pair equal:
   `notation` (ð/đ/þ/ҳ/ɣ), `vowel` (length, schwa; `a` and `i` are not the
   same), `gemination`, `laryngeal`, or `consonant` (no fold explains it).
4. **Page-text occurrences**: exact phrase hits, plus fuzzy token windows
   (ratio >= 0.85) when no exact hit exists. Index pages (176+) are never
   counted.
5. **Book cross-references** whose target is the form or its Ge'ez.

The decision order is: exact normalized/canonical match, exact Ge'ez match,
book headword with no dataset counterpart (`truly_missing`, quote mandatory),
compound truncation, an explicit book statement ("also ...", "variant: ...",
"fem. ..."), optional affix notation (`(a)qälälä`), a notation/vowel fold, a
gemination/laryngeal fold (always low), a same-page consonant misread
(`index_error`, low), text-only attestation (`still_uncertain`), and finally no
trace at all (`index_error`).

### Honesty rules

- A match that needs gemination, a laryngeal or a schwa is still reported but
  is capped at **low** confidence and the fold is written in the row.
- `truly_missing` is only emitted with a quoted book line and a proposed entry.
- `index_error` at low confidence means "the form occurs nowhere and the cited
  page has a plausible misread", not "the index is proven wrong".
- A consonant substitution (`p`/`f`, `q`/`k`, `g`/`q`, `ṭ`/`ṛ`, ...) is never
  treated as a spelling variant.

## Counts

From `results/index_gap_v2.json`:

| Decision | Count |
|---|---|
| spelling_variant | 32 |
| index_error | 9 |
| still_uncertain | 23 |
| truly_missing | 0 |
| **total** | **64** |

Confidence: 2 high, 25 medium, 37 low.

Comparison with the first pass: all 64 were `uncertain` in v1. **41 changed**
(32 variants and 9 index errors); 23 are still uncertain. The overall v1
counts (231 missing: 156 variants, 10 index errors, 1 truly missing, 64
uncertain) are unchanged; this pass only reclassifies the uncertain block.

## Examples

`spelling_variant`, high

- `baṣṣās` -> `bassās`: the dataset has the same headword after
  normalization (`ṣ` decomposes to `s`).
- `—be` -> `-be`: the em dash is punctuation; the converted Ge'ez `ቤ` equals
  the entry's Ge'ez.

`spelling_variant`, medium

- `bäräð` -> `bäräd`: `ð` is a printed glyph for `d`; both are on page 53.
- `mäđābāya` -> `madabaya`: notation plus vowel length.
- `kut(it)` -> `kut(i)`: the book itself says "also spelled kut(it)".
- `ṭäbṭäb` -> `ṭäbṭäb bāya`: the index lists the first word of a compound.

`spelling_variant`, low (fold reported)

- `atṭūb` -> `atūb`: gemination.
- `ḥariir` -> `harir`: laryngeal plus vowel length.
- `mähzāy` -> `məḥzāy`: vowel plus laryngeal.
- `ṭubbuqo` -> `ṭubbuqqo`: gemination.

`index_error`

- `fisso (for fit-zo)` (medium): the index row is an inline explanation, not a
  headword.
- `mätpeqär` -> `mätfeqār` (low): the form occurs nowhere, the cited page has
  `mätfeqār` at distance 1, so the index reading is probably a misread `p`/`f`.
- `quṭa äša` -> `quṛa äša` (low): same page, one consonant `ṭ`/`ṛ`.

`still_uncertain`

- `rägmi`: the cited page has `räsmi`, but `g`/`s` is a real consonant
  difference, not notation.
- `finčān`: the cited page has `fiŋgān`, but `č`/`g` is not a fold and the
  ratio (0.83) is below the index-error bar.
- `yikùta`: occurs in running text (`yīkuta`), and `yikūṭ` differs in the final
  vowel/consonant, so no entry can be named.
- `wäläbāb`: the text has `wäläba`, but the extra `b` is not gemination.

## What remains genuinely unknown

The 23 uncertain rows are not laziness: each is missing a piece of evidence
that this dataset cannot supply.

- **No index image.** `abāda`, `gäubi`, `rgäg`, `waɣ`, `säläþä` have no exact
  trace; the closest forms differ by a real consonant. Only the printed page
  can say whether the index glyph is a misread.
- **`þ` and `ɣ` are not defined by any project map.** `säläþä` and `waɣ` could
  be notation for `ṭ`/`g`, but nothing in the repo proves it, so they stay
  uncertain rather than guessed.
- **Text-only forms.** `'aläś`, `digāl`, `fäḷqām āṣa`, `fit hēša`, `mäšsäča`,
  `qärrna`, `wäläbāb`, `yikùta` occur inside entries but never as a headword.
  A variant verdict would need an entry attestation or a book statement.
- **Gemination plus a vowel change.** `dinäčča` / `dinničča` needs two folds and
  two edits; that is a coincidence risk, so it is not claimed.

No row in this block qualifies as `truly_missing`: every form that the book
does attest as a headword already has a dataset counterpart under a fold, and
the rest have no quotable entry line.
