# Catalog 2026 acquisitions

The six items below were acquired for the Harari Context Engine in 2026. The
source files live in the private catalog
(`/home/hash/projects/harari/external_sources/catalog_2026/`); the public
repo only carries the summary report, the extraction/alignment code and its
tests.

## Extraction

Text dumps were written to the private project under
`catalog_2026/text/<name>.txt` with `pdftotext -layout` (PDFs) or the
main-content HTML parser (the web excerpt). No vision model was used.

| Item | Pages | Text layer | Scripts in dump | Languages |
| --- | ---: | --- | --- | --- |
| `riddles_hibiri_wa_gibery.pdf` | 79 | yes | Fidel, Latin | Harari (Fidel + Latin transliteration) |
| `harfi_kitab.pdf` | 119 | yes | Latin, Fidel, Arabic | Harari primer |
| `2010_literature_of_harar.pdf` | 36 | yes | Latin, Arabic | Harari, Arabic, English, Italian |
| `history_of_harar_and_harari.pdf` | 435 | yes | Latin | English, Harari song |
| `garad_wagner_1998_excerpt.pdf` | 11 | **no** | Latin (cover only) | Harari/German intended |
| `hamzazafer_old_harari.html` | 1 | n/a | Latin, Arabic | Harari (Arabic script), English |

`garad_wagner_1998_excerpt.pdf` is an image-only bookseller reading sample:
`pdftotext` returns only the cover blurb (about 1 KB over 11 pages). It is
reported as unextractable rather than guessed at, and its alignment file is
empty. The remaining five items have usable text layers.

## Alignment

Pairs are emitted only where the source's own layout is the evidence: a Fidel
line directly above its Latin line, a Harari stanza followed by its English
translation, an anchored multi-part prayer, or a two-column table. Each pair
carries a locator and a confidence grade. `translit` means same-language
script conversion; ISO codes mean translation into that language.

| Item | Aligned pairs | Confidence |
| --- | --- | --- |
| `riddles_hibiri_wa_gibery` | 572 translit | 523 high, 49 medium |
| `harfi_kitab` | 0 | - |
| `2010_literature_of_harar` | 13 en | 8 high, 5 medium |
| `history_of_harar_and_harari` | 5 en | 5 high |
| `garad_wagner_1998_excerpt` | 0 | - |
| `hamzazafer_old_harari` | 2 translit + 2 en | 4 high |
| **Total** | **574 translit, 20 en** | **540 high, 54 medium** |

Full alignments are in the private project at
`catalog_2026/aligned/<name>.jsonl` with the fields
`{harari, parallel, lang, locator, confidence}`. The public summary
(per-file counts, script totals and five capped examples) is
`results/catalog_report.json`.

### What was aligned and why

- **Riddles.** The book prints each riddle in Fidel and immediately below it
  the Latin transliteration. Runs of Fidel lines are paired with the Latin run
  that follows. A numbered item starts a new riddle, and a Latin line carrying
  more than one Fidel character is not accepted as a transliteration, which
  keeps citations and mixed headings out.
- **Literature of Harar.** The Masnoy stanza has six transliterated lines and
  six English lines, so they are paired one-to-one. The Song of the Four
  Caliphs has two Harari lines and two English sentences, paired 2:2. The
  Kitab al-Fara'id repeats a four-part "God said" structure in both the Harari
  transcription and the English translation; the four groups are paired on
  that anchor structure (medium confidence, because the pairing is
  group-level, not line-level). The colophon is paired as one Latin/English
  block.
- **History of Harar and Hararis.** The song "Aye Fatuma Liji" is a two-column
  Harari/English table. Rows are paired, with wrapped English continuations
  joined back onto their row.
- **hamzazafer HTML.** The excerpt stacks Arabic-script Harari, Latin
  transliteration and English translation. Arabic/Latin is paired as
  transliteration and Latin/English as translation, line for line.
- **Harfi Kitab.** No pairs. The primer is organised as three separate script
  sections (Latin p.1-38, Fidel p.39-111, Arabic p.112+), not as interleaved
  parallel lines. Its alphabet chart does map Latin letter rows to Fidel
  syllables, so it is useful for script mapping even without sentence pairs.

## What the material is good for

- **Parallel MT data:** the Masnoy, the Song of the Four Caliphs, the Kitab
  al-Fara'id groups, the history song and the web excerpt give 20 honest
  Harari/English pairs; the riddle book gives 572 Harari Fidel/Latin pairs.
- **Script mapping and transliteration:** the 572 riddle pairs plus the Harfi
  Kitab alphabet chart cover Fidel-to-Latin; the web excerpt and the Arabic
  primer section cover Arabic-script Harari.
- **Monolingual prose:** the History of Harar and Hararis (about 680 KB of
  English prose) and the Harari Fidel prose in the riddle book are the largest
  running-text sources.
- **Lexical material:** the later sections of the riddle book are Latin-only
  word lists, and the Harfi Kitab has graded vocabulary after each letter.

## Reproducing

```sh
PYTHONPATH=. python3 scripts/catalog_2026.py
python3 -m unittest tests.test_catalog
```

`harari_ctx/catalog.py` holds the reusable helpers (script tagging, PDF/HTML
extraction, adjacency and table alignment, report summaries); the tests use
inline fixtures only.
