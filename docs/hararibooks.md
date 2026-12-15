# hararibooks archive mining

`python -m harari_ctx.hararibooks` inventories the hararibooks archive,
separates Harari from the other languages on every line, and writes a capped
Harari JSONL with provenance.  It is stdlib-only and never uses vision: a PDF
is read with `pdftotext` only when it already has a text layer.

## What the archive contains

Input: `/home/hash/projects/harari/external_sources/hararibooks/` (438 MB,
read-only).

- `files/` - 66 downloaded documents, all PDFs (some without a `.pdf`
  extension, and three `.part` files).  They are books, dictionaries,
  grammars, histories, Quran translations, proverb collections and
  ethnographic studies about Harar and the Harari.
- `text/` - 35 pre-existing text dumps, named `<id>.txt` or `<name>.pdf.txt`.
  They cover 35 of the 66 documents; the other 31 had no dump.
- `drive_ids.json` - download metadata (URLs / Google Drive ids), not text.

Of the 31 documents without a dump, `pdftotext` found a usable text layer in
9 more (`1tljkK.pdf`, `4ZAVH4.pdf`, `gpGaGX.pdf`,
`harar-jugal-historical-quality-to-treasure-uqo.pdf`,
`history-of-harar-and-the-hararis-msn.pdf`,
`spoken-harari-in-conversation-uzv.pdf`, `sqprxN.pdf`, `xkF2jP.pdf`,
`zEBcY2.pdf`).  That makes 44 text sources.  The other 22 documents are
scanned/image-only PDFs or corrupt files; they are listed in the report under
`not_text_extractable` and are not guessed at.  `LX26V9.pdf`,
`experience-harar-lau.part` and `fathlul-rahman-z9d.part` are corrupt
(`pdftotext`: "Couldn't find trailer dictionary").

Content is genuinely multilingual: Harari books and dictionaries (mostly in
Ethiopic script, some Latin transliteration), Amharic histories and
translations, Oromo books (`seenaa-hararii-fi-harar`, `aadaa-oromoo`),
Arabic (`ktab-shrf-alaaalmyn`), and English academic works.

## Running it

```
python -m harari_ctx.hararibooks
python -m harari_ctx.hararibooks --no-extract   # use existing dumps only
python -m harari_ctx.hararibooks --limit-files 5 # quick inventory
```

Outputs:

- `results/hararibooks_harari.jsonl` - capped at 50,000 records:
  `{"text", "lang": "har", "source_file", "line", "paired_translation",
  "translation_lang"}`.
- `results/hararibooks_report.json` - inventory, per-language line counts,
  per-file stats, confidence split, pairs, duplicates and problem files.

## Detection rules

**Script first.**  Count letters per script and take the dominant one; ties
go Ethiopic, then Arabic, then Latin.  A line with fewer than two letters, a
dot leader (`......`), or more digits than letters is layout noise (`none`),
not a language.

**Ethiopic -> Harari or Amharic.**  Both languages share the fidel, so the
decision uses the Harari and Amharic fidel lexicons:

- each word found only in the Harari lexicon votes Harari, each word only in
  the Amharic lexicon votes Amharic, shared words vote for neither;
- a known stem found after stripping an agglutinative suffix also counts;
- a few unambiguous marker words (`ሀረሪ`, `ነው`, `ግን`, ...) and strong endings
  (`-ዞ`, `-ቤ`, `-ንታ`, `-ዛል` vs `-ነው`, `-ናት`, `-ቸው`) add a bonus;
- at least two lexical/morphological votes and a 70/30 margin are required,
  otherwise the line is `eth_uncertain` with low confidence.

**Latin -> English, Oromo, Harari transliteration or other.**  English
function words, Oromo markers and Harari orthography (circumflex long vowels,
apostrophe, `-zâl` words) are counted; two votes and a 60% share decide,
otherwise `lat_other` (low confidence).  Latin Harari is the weakest of the
three, because its lexicon contains English glosses too.

**Arabic script -> Arabic.**  This is a deliberate blunt rule; Harari written
in Arabic script would end up in the Arabic bucket.

**Document prior.**  If a document has at least 50 decided lines and a 2:1
margin, uncertain lines with only prior-language evidence are promoted to
medium confidence.  In an Amharic-prior document a weak Harari-looking line
is demoted unless it has >=4 lexical votes or a Harari neighbour within two
lines (a real Harari quotation comes in runs; an isolated place-name hit does
not).  Bilingual dictionaries get no prior and keep their isolated headwords.

**Confidence.**  `high` = at least four votes; `medium` = at least two votes
or a document prior; `low` = uncertain.  Low-confidence lines are counted in
the report but never written to the JSONL, so nothing is forced into a label.

**Pairing.**  For each Harari line, look at the next physical line, then the
previous one, on the same page.  A neighbour qualifies when it is Amharic,
English, Oromo, Arabic or other Latin with medium/high confidence, contains
real prose (not a verse or page number) and has a word count within a 5:1
ratio.  Each Harari line gets at most one pair.  This is a heuristic: in a
prose book an adjacent paragraph may not be a translation.

**Dedupe and cap.**  Duplicates are removed by `harari_ctx.normalize` for
Ethiopic/Arabic and by casefold only for Latin Harari, because macrons and
dots are phonemic in the Latin transliteration.  When more than 50,000
records exist, the most confident records are kept and then restored to
source order.

## Results of the current run

- 44 text sources, 346,297 lines read.
- Language split over all lines: Harari 33,926; Amharic 21,000; English
  48,711; Oromo 4,158; Arabic 5,885; other Latin 65,823; Ethiopic uncertain
  52,746; no language 114,048.
- Harari candidates: 33,926 (6,857 high, 27,069 medium, 0 low).
- 25,251 unique records written (8,675 duplicates removed, none dropped by
  the cap).
- 433 Harari lines paired with an adjacent translation.

The largest Harari sources are `text/Y6iMBU.txt` (5,438 lines),
`text/4M9j5n.txt` (3,943), `text/nGlvuL.txt` (3,097), `text/Jv7msq.txt`
(3,086), `text/YVr241.txt` (2,651), `files/4ZAVH4.pdf` (2,628),
`files/zEBcY2.pdf` (2,262), `text/rFnlRi.txt` (2,048) and
`files/spoken-harari-in-conversation-uzv.pdf` (1,328, 268 pairs).

## Limits

- The heuristics are noisy.  Harari and Amharic share the Ethiopic script and
  many roots and loanwords, so some Amharic lines are labelled Harari (mostly
  in Amharic books that quote Harari names) and some Harari lines are
  labelled Amharic or uncertain.  The confidence split and the document prior
  reduce, but do not remove, this.
- 22 documents could not be mined because they are scanned images or corrupt.
  Recovering them would need OCR or vision, which this task deliberately does
  not use.
- The two `islam-of-yesterday` files are identical copies; dedupe keeps one.
- Latin Harari detection is much weaker than Ethiopic detection; the Quran
  translation in Latin script is mostly medium confidence.
- Pairs are adjacency-based, not alignment-based; they are useful hints, not
  a verified parallel corpus.
- Only the capped Harari records are stored in the repo, never the raw archive
  text.
