# Index gap: the headwords the index documents but the dataset lacks

`harari_ctx/index_gap.py` takes the printed headword index, diffs it against the
dictionary dataset, searches the whole book for every missing form, and
classifies each one. It writes `results/index_gap.json`. It never edits the
dataset: every row is a proposal with its evidence attached.

## Inputs

| Input | Used for |
|---|---|
| `headwords/headwords_index.txt` | the index headword list (page \| headword, 3,142 lines) |
| `dataset.slim.json` | 31,756 entries: headword, Ge'ez, POS, senses |
| `extracted/dictionary/page_*.json` | 152 page extractions (dictionary pages 25-175 and the index pages from 176) |
| `extracted/index/pages/page_17*.txt` | the Ge'ez/Arabic index, for Ge'ez script spellings |
| `harari_ctx/normalize.py`, `harari_ctx/translit.py` | the project folds |

The English-Harari index (`index_merged.json`, 5,481 rows) is **not** used as a
headword list. It contains English glosses with phrases and inflected forms
("moist, damp", "zaw bāya"), not dictionary headwords, so it would inflate the
gap with non-headwords. The Ge'ez script index *is* used, but only to attach a
Ge'ez spelling to a Latin headword (115 index headwords have one).

## Method

1. **Diff.** Each index headword is normalized with `harari_ctx.normalize` and
   compared with every normalized dataset headword. 3,142 index lines collapse
   to 3,020 distinct normalized headwords; 231 are missing.
2. **Book search.** All 152 page extractions are searched at once for each
   missing form:
   - as an entry headword, comparing `squash` keys (loose form without
     spaces, so `ad dalaha` matches `addalaha`); alternative spellings that
     Leslau writes in one headword ("irāz, ərāz") each count;
   - as a phrase in entry text (definitions, examples, etymology), compared
     token by token on a normalized token sequence. The quote is cut from the
     original tokens, so it is always the book's own words.
   Index pages (176+) are marked and never count as confirmation: the index
   repeating a headword is not independent evidence.
3. **Classify**, strongest evidence first:
   - `spelling_variant`: the dataset has the word under a squash-equal
     spelling, the same Ge'ez script, a spelling Leslau groups with it, or a
     form the book and the dataset agree on and that differs only by
     notation (same consonant skeleton, or ratio >= 0.90). The matching entry
     is named.
   - `truly_missing`: the book attests the form as an entry headword and no
     dataset entry is plausibly the same word. A quote and a proposed entry
     are mandatory; nothing is proposed without one.
   - `index_error`: the form occurs nowhere in the book, and either the
     dataset has a near-identical entry (the index reading is wrong) or
     nothing resembles it at all.
   - `uncertain`: something close exists but identity is not proven. The row
     keeps the best book and dataset candidates and any quote.

The folds are deliberately conservative. `normalize` keeps phonemic contrasts
(ḥ vs h is lost only because ḥ decomposes; ħ, ə and š-vs-s are kept apart), and
the module adds only documented notation merges: the apostrophe glyphs, the
`translit` scheme's x/ḫ/kh, č/ch/c, š/sh, ā/â, plus ħ -> ḥ, ı -> i, ŋ -> n.

## Counts

231 missing headwords, from `results/index_gap.json`:

| Verdict | Count |
|---|---|
| spelling_variant | 156 |
| truly_missing | 1 |
| index_error | 10 |
| uncertain | 64 |

Confidence: 70 high, 78 medium, 83 low. 115 of the 3,020 index headwords have
a Ge'ez spelling in the script index.

The previous handoff counted 240 missing after the re-read rounds. That count
was made with a different fold at 31,628 entries and its script is not in the
repo; this run recomputes from scratch with `normalize()`. The numbers are
comparable, not identical.

## Examples

`spelling_variant`

- `axxa'` -> `axxā` (high, squash): the same entry, apostrophe vs macron.
- `ərāz` -> `irāz` (medium, book alternative): the book headword is
  "irāz, ərāz".
- `(tä)qlāqäla` -> `taqlaqla` (medium, book+dataset): the book and dataset
  both have the form, the index wrote it differently.

`truly_missing`

- `kāŋgi`, index page 101. The book has the entry "kāngi an s-shaped hook of
  iron" (page 101), and no dataset entry is the same word; the closest is
  `kāŋi` at 0.89, noted in the row for review. Proposed entry: headword
  `kāngi`, page 101, definition "an s-shaped hook of iron".

`index_error`

- `ašyiyya` (medium): the form occurs nowhere in the book, but the dataset has
  `ashiyya` at 0.92, so the index reading is probably wrong.
- `bəksimat` (low): no trace in the book or the dataset; likely an OCR
  fragment of `bukṣumāt` (0.75), which is not close enough to claim.

`uncertain`

- `abāda`: the book and dataset both have `abadan` (0.91), but the edges
  differ (vowel vs n), so it is not claimed as a variant.
- `innāwa`: occurs in running text ("innāwa . . . be conjunction as a
  result...") but not as an entry headword, so no entry can be proposed.

## Limits

- **OCR noise on both sides.** The index was read by vision from a scan, and
  the page extractions are OCR+vision. A garbled index form and a garbled page
  form can look unrelated even when the underlying word is the same, which is
  what most `uncertain` rows are.
- **Extraction loss.** The page extractions dropped entries; an index headword
  that is real but absent from both the book text and the dataset cannot be
  quoted and therefore stays `uncertain` (or, if nothing resembles it,
  `index_error` with low confidence). `index_error` here means "no trace",
  not "the index is provably wrong".
- **Similarity is a heuristic.** Ratios and consonant skeletons are guards,
  not proofs; that is why every verdict carries a confidence and the
  candidates that produced it.
- **Ge'ez matching is exact on the script only.** The dataset's
  `headword_geez` is often a Latin transliteration, not script, so most entries
  cannot be matched this way; fuzzy script matches were rejected because they
  named unrelated entries.
- The 64 `uncertain` rows are the review queue. Each one has the closest
  candidates, and often a quote, so a human can decide faster than by
  re-reading the book.
