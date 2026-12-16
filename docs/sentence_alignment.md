# Sentence-level alignment of the bilingual books

`harari_ctx/sentalign.py` reads the whole text archive and recovers parallel
pairs that the line-based miner in `hararibooks` could not see.  The miner pairs
a Harari line with the line next to it; bilingual books do not work that way.
A translation can be a stanza of Amharic after a stanza of Harari, a column of a
phrasebook table, a parenthetical gloss, or a whole dictionary entry.

Nothing is translated by a model and nothing is guessed.  A pair is emitted only
when the source structure justifies it, and the justification is recorded in
the locator and confidence.  Blocks that look bilingual but cannot be justified
go to the `ambiguous` list of the report instead.

## Result

| | |
|---|---|
| Files read | 92 |
| Lines read | 539,952 |
| Bilingual sections recognised | 44,998 |
| Pairs emitted | **26,642** |
| English (`en`) | 426 |
| Amharic (`am`) | 15,735 |
| Oromo (`om`) | 10,481 |
| High confidence | 22,683 |
| Medium confidence | 3,952 |
| Low confidence | 7 |
| Ambiguous blocks (not paired) | 5,531 |
| Files with both a Harari and a target side | 43 |
| Files that turned out monolingual | 49 |

Artifacts: `results/sentence_pairs.jsonl` and
`results/sentence_report.json` (per file: lines, languages, sections by
strategy, pairs by language and confidence, ambiguous blocks, monolingual
flag).

Record shape:

```json
{"harari": "...", "parallel": "...", "lang": "en|am|om",
 "source_file": "text/Jv7msq.txt", "locator": "lines 1150-1157",
 "confidence": "high|medium|low"}
```

Reproduce:

```bash
python -m harari_ctx.sentalign --extra-root /home/hash/projects/harari/external_sources
```

PDFs without a text dump are extracted with `pdftotext` in memory; nothing is
written outside the repository.

## Method

Each source is split into lines that keep both a whitespace-collapsed `text`
(for language decisions) and the original `raw` spacing (for table columns).
Every line gets a script and a language guess.  Four alignment strategies then
run over the whole file.

### 1. Entry dictionary blocks (`entry_dictionary`)

Some books are dictionaries in which a Harari headword is followed by a gloss
block.  The head is a line ending in an Ethiopic part-of-speech tag, or a line
whose next non-blank line is the tag alone.  Everything Ethiopic in the block is
the Amharic gloss; everything Latin is the Oromo gloss.

The gate matters.  A Harari-only dictionary has the same headword shape, but
its definitions are Harari, so calling them Amharic would invent a translation.
A file is accepted as trilingual only when its Latin gloss column contains Oromo
function words, and as Harari-Amharic only when the Ethiopic glosses are
overwhelmingly classified as Amharic across the file.  Without that evidence no
entry pair is emitted.

Example (the Ritma Academy dictionary):

```
ሐለስ (ስ)                                      headword + POS
weellisoonni yeroo weellisan dhalaa ...        Oromo gloss
ዘፋኝ የሆኑ ወንዶች ሲዘፍኑ መሃከላቸው ...          Amharic gloss
```

- `ሐለስ` -> `ዘፋኝ የሆኑ ወንዶች ...` (`am`, high)
- `ሐለስ` -> `weellisoonni yeroo weellisan ...` (`om`, high)

Main contributors: `text/Jv7msq.txt` (8,203 `am`, 8,361 `om`),
`text/YVr241.txt` (3,847 `am`), `text/HarariDictionary-quraseh.txt`
(1,996 `am`, 2,120 `om`), `text/ECM__.txt` (1,657 `am`).

These are entry-level rather than sentence-level pairs.  They are included
because the output schema explicitly allows `om`, which the earlier parallel
corpus left out, and because the same block structure is what makes the
Harari-Amharic dictionaries usable at all.

### 2. Table columns (`table_columns`)

The spoken-Harari phrasebook lays out each row as Harari (Ethiopic), a Latin
reading, and English.  `pdftotext -layout` keeps the columns as runs of spaces.
Collapsing the line would merge them, which is exactly why `raw` is kept.  Two
layouts are handled:

- one line with exactly one English cell and at least one Harari cell;
- a Harari row followed by an English row with the same number of cells.

A cell counts as English only with real English function words; a bare Latin
reading such as `Akha eferkumekh` is rejected.  Wrapped English cells are
joined from the next line.

Example: `አማንተኺ?    Amantkhi?    How are you?`
-> `አማንተኺ?` / `How are you?` (`en`, high).  329 pairs come from this book.

### 3. Quoted and facing blocks (`quote_block`)

A run of Harari lines is compared with the nearest target-language run before
or after it.  Adjacency alone is not a justification, so the pair needs either

- a **shared anchor**: a content token kept in both languages (a proper name,
  a number, a loanword), or
- an explicit **translation cue** (`ትርጉሙ`, `ትርጉም`, `ማለት`, `translation`,
  `meaning`, `=`).

Two anchors with matching block shape are accepted at low confidence; a cue
raises the pair to medium, and a cue plus two anchors to high.  A Harari block
next to a target block with neither anchor nor cue is written to `ambiguous`,
never paired.

Example: a four-line Harari stanza about travelling to Egypt, Rome, London,
Germany and Berlin is followed by a four-line Amharic stanza.  The shared names
(`ሮማ`, `ለንደን`, `ጀርመን`, `በርሊን`, `ሀረር`) are the proof.

### 4. Inline glosses (`inline_gloss`)

A parenthetical gloss is paired with the text it glosses when the outer text is
quoted, a translation cue precedes the parenthesis, or the two sides are in
different scripts and the inner side is a real English phrase.  Grammar labels
(`(ግ)`), single words (`(Unique)`) and bare English labels are never pairs.  In
the other direction, a parenthetical Harari phrase inside an Amharic sentence is
a gloss by construction and is paired when it has at least two words.

## Validation against the existing pairs

The existing pair sets are read and deduplicated against:

| Existing file | Indexed pairs | Reproduced by sentalign |
|---|---|---|
| `results/parallel_corpus.jsonl` | 26,047 | 9,435 |
| `results/example_bank.jsonl` | 20,911 | 9,416 |
| `results/hararibooks_harari.jsonl` (adjacency pairs) | 433 | 1 |

The first two columns are the real sanity check: the entry aligner independently
rederives 9,436 of the existing lexical pairs, almost all from the Ritma
dictionary.  The near-zero overlap with the 433 adjacency pairs is expected and
is not a failure: those pairs are line neighbours, not translations.  Spot
checks show the translation shifted by one or two lines, or an unrelated next
line.  For example `ፊዝቤ ኢኸሻኽ ሚንሌ ኢኽሹሜኽ?` is paired with
`I like Yes, I like In deed I like it`, which is the translation of the
neighbouring row.  The table aligner recovers the correct same-row pairs
instead.

New pairs after deduplication: 426 English, 6,299 Amharic, 10,481 Oromo.

## What was recoverable

- **Dictionary entries** with an explicit headword and gloss columns:
  trilingual Harari-Oromo-Amharic and two-language Harari-Amharic.
- **Phrasebook table rows** where Harari and English are columns of the same
  line or of two consecutive lines.
- **Quoted blocks with anchors or cues**: Harari stanzas followed by their
  translation in the music book and the historical compilation, and a few
  Harari-English glossary lines in the history of Harar.
- **Inline glosses** that are marked as translations by quotes, cues or script.

## What was not recoverable

- **49 monolingual files**, including Harari-only books (`Y6iMBU.txt`,
  `Cfcand.txt`, `XIrxRe.txt`, `ECAwachach.txt`), English-only scholarship,
  Oromo-only books, Arabic-only books, and the Harari Quran commentary.
- **The Quran translation** (`quran-karim-harari-sinanbe-tarjamazo-bih.pdf.txt`):
  it is Arabic verse with a Harari translation.  Arabic is not one of the target
  languages (`en`, `am`, `om`), so no pair fits the schema.
- **German and Arabic translations** (Wagner, the Arabic chronicles): the
  translation language is outside the schema.
- **Custom-font and badly OCRed books** (`RffbYX.pdf.txt`, `harari-khadnat-bbz.txt`,
  `harari-wij-metfeqer-pk6.txt`, the meshiya dictionary columns): the Harari
  column is encoded in a private font or lost, so no reliable language decision
  is possible.
- **Unanchored quote blocks**: 5,531 blocks are listed as ambiguous.  Many are
  probably translations, but without an anchor or a cue the claim could not be
  justified, so they were not paired.
- **Scanned PDFs without a text layer**: `pdftotext` returns nothing and the
  archive has no dump.

## Limits

- Language identification inside the Ethiopic script is heuristic.  Harari and
  Amharic share the script and many roots, so the aligner uses exclusive
  lexicon hits, Harari morpheme endings, and Amharic marker words, and still
  makes mistakes.  That is why ambiguous blocks are kept separate.
- Anchors require tokens of at least three characters, so very short names are
  not recognised.
- Cue detection is literal.  A translation introduced by an unusual phrase is
  treated as unanchored.
- Table alignment depends on the column spacing of `pdftotext -layout`.  A
  source that lost its spacing cannot be aligned this way.
- Deduplication is exact after whitespace, case and punctuation folding.
  Cross-script duplicates (Latin transliteration versus Ethiopic) remain.
- Medium-confidence dictionary pairs are those whose gloss language is
  ambiguous at the entry level; the file-level evidence still supports the
  alignment, but the individual gloss may be a usage note rather than a clean
  translation.
