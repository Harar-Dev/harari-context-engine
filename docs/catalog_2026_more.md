# Catalog 2026, second batch

The six items below are the second batch of 2026 acquisitions. The source PDFs
live in the private catalog
(`/home/hash/projects/harari/external_sources/catalog_2026_more/`); this public
repo only carries the summary report, the extraction/alignment code and its
tests. Full text dumps and alignments stay in the private project.

## What each item is

| Item | Pages | What it is |
| --- | ---: | --- |
| `harari_vocab_analysis_leslau.pdf` | 25 | Wolf Leslau, "An Analysis of the Harari Vocabulary" (Annales d'Ethiopie 3, 1959, pp. 275-298). English prose plus long lists of Harari forms with English glosses, grouped by etymological origin. |
| `asas_latin.pdf` | 61 | *Harari Asâs* primer, Latin transliteration. |
| `asas_sabi.pdf` | 60 | The same primer in Fidel (Ethiopic) script. |
| `salat_latin.pdf` | 79 | *Salât* prayer and ritual-law book, Latin transliteration, with Arabic quotations inline. |
| `salat_sabai.pdf` | 71 | The same prayer book in Fidel, also with Arabic quotations. |
| `tajwid_sabai.pdf` | 27 | *Tajwîd* (Quran recitation rules) in Fidel, with Arabic hadith quotations and Arabic letter tables. |

"Sabai" in the file names is the Fidel edition; "Latin"/"Sabai" pairs are the
same text printed twice, not different works.

## Extraction

Every PDF was dumped with `pdftotext -layout` to
`catalog_2026_more/text/<name>.txt`. All six have a real text layer, so nothing
in this batch is unextractable and no vision model was used.

| Item | Text layer | Scripts in dump | Languages |
| --- | --- | --- | --- |
| `harari_vocab_analysis_leslau` | yes | Latin | English, Harari forms |
| `asas_latin` | yes | Latin (a little Arabic) | Harari |
| `asas_sabi` | yes | Fidel (a little Latin/Arabic) | Harari |
| `salat_latin` | yes | Latin, Arabic | Harari, Arabic |
| `salat_sabai` | yes | Fidel, Arabic | Harari, Arabic |
| `tajwid_sabai` | yes | Fidel, Arabic (a little Latin) | Harari, Arabic |

Per-line script style is tagged with `harari_ctx.catalog.tag_line`
(`fidel`, `latin_plain`, `latin_academic`, `arabic`); the tally is stored in
the report under `line_tags`.

## Alignment

A pair is emitted only when the source supplies the correspondence itself.
`translit` means Harari in two scripts (Fidel and Latin); `en` means an English
gloss; `ar` means the Arabic source text.

| Item | Aligned pairs | Confidence |
| --- | --- | --- |
| `harari_vocab_analysis_leslau` | 2108 en | 1988 high, 120 medium |
| `asas_sabi` (with `asas_latin`) | 99 translit | 98 high, 1 medium |
| `salat_sabai` (with `salat_latin`) | 439 translit | 437 high, 2 medium |
| `tajwid_sabai` | 6 ar | 6 medium |
| **Total** | **2108 en, 538 translit, 6 ar** | **2523 high, 129 medium** |

Full alignments are in the private project at
`catalog_2026_more/aligned/<name>.jsonl` with the fields
`{harari, parallel, lang, locator, confidence}`. Cross-file twin alignments are
also written once as `asas_latin__asas_sabi.jsonl` and
`salat_latin__salat_sabai.jsonl`. The public summary (per-file counts, script
totals, line tags and five capped examples) is
`results/catalog_more_report.json`.

Cross-file pairs are counted under the Fidel file (`asas_sabi`,
`salat_sabai`) because the pair schema puts the Fidel side in `harari` and the
Latin side in `parallel`. Counting them under both files would double the
totals; the Latin file entry carries a note pointing to the shared JSONL.

### What was aligned and why

- **Primer and prayer book (Latin/Ethiopic twins).** The two editions are the
  same book. Three independent structural signals are used:
  1. the table of contents lists the same entries in the same order, so TOC
     entries are paired by index when both counts agree (49 for the primer,
     32 for the prayer book; the content-free "Bôôt" heading is dropped);
  2. the body uses the same numbered headings in the same order, so the span
     between anchor *k* and *k+1* is paired with the corresponding span in the
     other edition. The number sequences were checked to be identical
     (49/49 and 406/406), and the walk stops at the first disagreement;
  3. each candidate region pair is graded by target/source word ratio, because
     transliteration keeps the word count close. 0.5-2.0 is high, 0.25-4.0 is
     medium, anything wider is dropped.
  The introduction before the first numbered heading is a single medium pair.
- **Tajwid.** Arabic hadith quotations are followed by their Fidel
  translation. Only a quotation introduced by `qāla` whose Fidel continuation
  contains the Harari reporting formula (`bāyu`, `yemberbeyu`) is paired.
  Later Arabic letter tables interleave Arabic glyphs with Fidel descriptions;
  they are not translations and are left unaligned (they are still useful
  script-mapping material).
- **Leslau.** Only the explicit shape `Harari form «gloss»` is extracted.
  English prose words before the form are stripped (`the root qdr` becomes
  `qdr`), section headings such as `Harari-Geez-South Ethiopic` are removed,
  and malformed fragments with unbalanced brackets are rejected. Comparisons
  like "qdr is also found in Gurage" are *not* turned into pairs, and no
  paradigm is reconstructed. High confidence means the form carries a
  diacritic or sits at a list boundary; medium means it is plain ASCII in
  running prose.

### Known limits

- A wrapped TOC line loses its tail: one Fidel entry in `salat_sabai` is only
  the continuation `́ ያሾዛል ዱዋእ` of the "Salât Zabôradôsa" entry. The index
  pairing is still correct, but the example text is partial.
- The Leslau dump is OCR text with many broken forms (`mdlta` for `málta`).
  Extraction preserves what the page says rather than correcting it.
- Region pairs are complete spans, not sentence pairs, so they are best used
  as parallel documents, not as short MT sentence pairs.

## What each item is good for

- **Parallel MT data:** `salat_sabai`/`salat_latin` give 439 Fidel/Latin
  regions and `asas_sabi`/`asas_latin` give 99, all of the same Harari text in
  two scripts. `tajwid_sabai` adds 6 Arabic -> Harari hadith translations.
- **Script mapping and transliteration:** the TOC pairs (49 + 32) are clean
  short Fidel/Latin equivalents, and the region pairs give long running text in
  both scripts. The tajwid letter tables add Arabic letter material.
- **Reading corpus:** the twin editions are full Harari textbooks of grammar,
  vocabulary and law; the tajwid is a full Harari explanation of recitation.
- **Lexical material:** Leslau's 2108 `form «gloss»` pairs are a Harari/English
  glossary, with the surrounding prose kept as a reading corpus for etymology.
- **Arabic material:** `salat_*` and `tajwid_sabai` contain substantial Arabic
  quotations alongside the Harari text.

## Reproducing

```sh
PYTHONPATH=. python3 -m harari_ctx.catalog_more
python3 -m unittest tests.test_catalog_more
```

`harari_ctx/catalog_more.py` holds the batch logic on top of the reusable
helpers in `harari_ctx/catalog.py`; the tests use inline fixtures only.
