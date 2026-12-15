# Page completeness of the Leslau dictionary extraction

## Why

The Harari dictionary of Leslau 1963 was extracted page by page with a vision
model. A page that yielded no entries, implausibly few entries, or a last entry
cut in the middle of a gloss is likely a failed read. Nothing raises an error
in that case: the page's entries simply never reach the merged dataset. This
check looks at all 152 page files together, compares each page with its
neighbours and with the headword count the printed index gives for it, and
lists the pages that should be re-extracted.

No headword is invented anywhere in this report. A suspicious page is described
by its own numbers and by what the surrounding pages and the index suggest in
terms of *count*, never by guessing which entries are missing.

## Inputs

| Input | What it gives us |
| --- | --- |
| `extracted/dictionary/page_025.json` ... `page_176.json` | 152 page extractions, 3,391 entries total |
| `page_quality.json` | Earlier per-page comparison of the JSON headwords with the printed index (`index`, `json`, `matched`, `missing`, `extra`, `coverage`, `score`) |
| `dictionary-engine/data/processed/dataset.slim.json` | The merged 31,756-entry dataset, used to count what survived per page |
| `leslau-harari.pdf` | The scanned source; not read again (no vision, `pdftotext` gives almost nothing) |

The page files are not uniform: most are `{"entries": [...]}` without a page
key, a few carry `page`/`page_number`, and one is a bare list. The page number
is therefore taken from the filename, with the JSON keys only as a fallback.

## Method

Module: `harari_ctx/page_completeness.py` (stdlib only).
Report: `results/page_completeness.json`.

### Per page

- `entries`, `headwords` (entries with a non-empty headword), `unique_headwords`
  (folded with `harari_ctx.normalize.normalize`)
- `text_chars`: definitions, usage notes, example text/translations and
  etymology notes. The headword is excluded because it is counted separately.
- `empty_headwords`, `empty_senses` (an entry without a non-empty definition)
- `hyphen_headwords`, `longest_repeated_run` (consecutive entries with the same
  folded headword and gloss)

### Neighbour comparison

For each page, the median entry count and median text length of all pages
within 5 pages on either side, never including the page itself. At the edge of
the range the neighbourhood is one-sided, which is recorded as
`edge_of_range`.

### Flags and thresholds

| Flag | Rule | Severity |
| --- | --- | --- |
| `empty_page` | 0 entries | suspicious |
| `empty_headword` | an entry without a headword | suspicious |
| `empty_senses` | an entry without a non-empty definition | suspicious |
| `truncated_last_entry` | last definition ends mid-word or with a dangling connector (`the`, `or`, `be`, `on`, ...), has an unclosed bracket, has no definition, or a cut headword repeats an earlier one | suspicious |
| `below_index` | current headwords are at least 2 short of the printed index count; a one-entry gap counts only when the index comparison is current | suspicious |
| `headword_mismatch` | `page_quality` coverage < 0.7 and its JSON count still matches the current file | suspicious |
| `headword_mismatch_stale` | coverage < 0.7 but scored on a different JSON snapshot | review |
| `sparse_vs_neighbours` | entries < 0.6 x neighbour median and no index count accounts for it | review |
| `short_text` | text chars < 0.5 x neighbour median | review |
| `duplicate_last_entry` | last entry repeats the previous headword/gloss | review |
| `repeated_entry_run` | 3+ consecutive entries with the same headword and gloss | review |
| `index_explains_sparse` | low entry count, but the index lists no more headwords | info |
| `above_index` | 5+ more headwords than the index lists | info |
| `quality_stale` | `page_quality`'s JSON count differs from the current file by more than 2 | info |
| `hyphen_headword_run` | 2+ headwords ending in `-` (bound forms are common, runs are not) | info |
| `edge_of_range` | one-sided neighbourhood | info |

Status is `suspicious` if any hard flag is present, else `review` if any review
flag is present, else `ok`.

### Printed index and staleness

`page_quality.json` was produced by `score_pages.py` against
`headwords/headwords_index.txt`. Its `index` field is the number of headwords
the printed index lists for the page, and is used as the independent
expectation of how many entries the page should have.

Its `json`, `matched`, `missing` and `coverage` fields were computed on an
earlier extraction snapshot. In 43 of the 152 pages the JSON count it scored
differs from the current file by more than 2, so those figures are marked
`quality_stale` and are not allowed to turn a one-entry gap into a defect.
Where the counts still agree, the coverage is current enough to use.

### Dataset survival

Dataset entries are counted per page only for the methods used by the page
files (`vision`, `ocr+vision`): the merged dataset contains several
dictionaries and each numbers its own pages, so page 25 of another source is
not page 25 of Leslau. The count is informational - entries that disappear from
a page usually reappear merged into an entry on another page, not lost. All 29
headwords of page 33 and all 21 of page 43 are present somewhere in the
dataset, although only 2 and 1 are attributed to those pages.

## Findings

- 152 pages, 3,391 entries, median 22 entries per page (min 12, max 44).
- No page is empty, no entry lacks a headword, and no entry lacks a sense
  definition in the current files.
- 18 pages are suspicious, 29 are for review, 105 are clean.
- The neighbour comparison alone would have called pages 28, 121, 131 and 167
  sparse. The printed index lists exactly 12, 15, 12 and 14 headwords for
  them, which is exactly what was extracted, so these are pages with fewer but
  longer entries, not failed reads. This is the main reason the check combines
  neighbours with the index.
- 7 pages have a cut last entry: 26, 55, 74, 107, 110, 148, 174.
- 9 pages are at least 2 headwords short of the printed index: 65, 98, 108,
  118, 142, 146, 162, 168, 174.
- 4 pages have a normal count but a poor index match on a current snapshot:
  48, 108, 120, 143.
- 7 pages end with a repeated entry (same gloss, same or near-same headword):
  35, 37, 40, 56, 107, 148, 160.

### Suspicious pages

`entries / index` is the current headword count against the printed index count.

| Page | entries / index | Flags | Evidence and likely issue |
| --- | --- | --- | --- |
| 26 | 25 / 17 | truncated | Last gloss ends with `the` ("recite well the Koran or the"); the read stopped early. Also 8 more headwords than the index, so check for splits. |
| 48 | 26 / 26 | mismatch | Count matches the index but only 44% of index headwords were found; headwords likely misread. |
| 55 | 27 / 20 | truncated | Last gloss ends with `or` ("cooked or"). Old coverage 0.58, stale. |
| 65 | 16 / 19 | below index | 3 headwords short; neighbours have 22 entries. Likely missing entries. |
| 74 | 28 / 29 | truncated | Last gloss ends with `on` ("sewn on"). Old coverage 0.43, stale. |
| 98 | 17 / 19 | below index | 2 short; neighbours 22.5. |
| 107 | 28 / 17 | truncated, duplicate, repeated run | Three consecutive `läglāg bāya-` entries with the same gloss and cut headwords; only 5 of 17 index headwords matched the old snapshot. Over-read and misread, not simply short. |
| 108 | 22 / 24 | below index, mismatch | 2 short and 62% index coverage on a current snapshot. |
| 110 | 19 / 20 | truncated | Last gloss ends with `on` ("a person on"). |
| 118 | 24 / 26 | below index | 2 short. |
| 120 | 25 / 25 | mismatch | Count matches, 68% coverage: headwords probably misread. |
| 142 | 21 / 23 | below index | 2 short. |
| 143 | 29 / 28 | mismatch | Count is fine, 56% coverage: headwords probably misread. |
| 146 | 30 / 32 | below index | 2 short; old coverage 0.62, stale. |
| 148 | 23 / 23 | truncated, duplicate | Last two entries are the same gloss cut at `grow-`; the page read stopped in the last entry. |
| 162 | 15 / 19 | below index, short text | 4 short and the shortest text of the suspicious set (708 chars vs neighbour median 1,427); likely missing entries. |
| 168 | 23 / 26 | below index | 3 short. |
| 174 | 22 / 25 | truncated, below index | Last gloss ends with `be` ("a person who tries to be") and 3 headwords are short of the index. |

Pages that need re-extraction: **26, 48, 55, 65, 74, 98, 107, 108, 110, 118,
120, 142, 143, 146, 148, 162, 168, 174**.

The worst ones are 107 (repeated, cut entries), 148 (duplicated truncated last
entries), 162 (4 short of the index with very little text), 174 (cut last entry
and 3 short) and 65/168 (3 short each).

### Review pages

These are not proof of a failed read, but they are worth a second look:

- 30, 35, 37, 40, 49, 53, 63, 67, 71, 73, 75, 85, 87, 95, 97, 111, 117, 119,
  125, 132, 144, 150, 171, 173: `page_quality` coverage is low but was scored on
  a different snapshot; the current counts are equal to or above the index
  count, so the page is probably over-read or differently spelled rather than
  short. 49, 111 and 119 are the extreme cases (coverage 0.22, 0.13, 0.15 with
  33, 38 and 28 current entries) and deserve a re-check.
- 35, 37, 40, 56, 160: the last entry repeats the previous headword with an
  identical gloss.
- 81, 127: normal entry count but unusually short text; definitions may be cut.
- 176: last page of the range, 14 entries against a neighbour median of 29 and
  386 text chars against 1,916. There is no printed-index row for it (the index
  comparison stops at page 175), it is written in a different list format
  without part of speech, and it is the end of the book. This is likely the end
  of a section rather than a failed read, but it cannot be confirmed from the
  index, so it stays in review.

## Limitations

- `page_quality`'s matched/missing figures are stale for many pages; they are
  used as a hint, never as proof.
- The printed index counts headwords, and one index headword can cover several
  sub-entries (or a cross-reference), so a small gap is noise. That is why the
  shortfall threshold is 2 and a one-entry gap needs a current low coverage.
- Text length is not completeness: a page of short glosses is legitimate. It is
  only a secondary signal, never the sole reason for `suspicious`.
- The dataset-survival count is informational: the dataset merges entries, so a
  low count per page does not mean the content was lost.
- Nothing here was checked against the scan itself; the PDF was not read.

## Reproduce

```sh
python -m harari_ctx.page_completeness
python -m unittest tests.test_page_completeness
```

`HARARI_ROOT` overrides where the read-only inputs are looked up (default
`/home/hash/projects/harari`). The report is written to
`results/page_completeness.json`.
