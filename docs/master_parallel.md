# Master parallel corpus

`harari_ctx/master_parallel.py` builds one deduplicated, provenance-tagged
dataset from every parallel source the project has. It is stdlib-only and runs
with:

```sh
python -m harari_ctx.master_parallel
```

Outputs:

* `results/master_parallel.jsonl` - one JSON object per unique pair.
* `results/master_parallel_report.json` - counts, dropped-record accounting,
  overlap matrix and capped examples.

The catalog alignments are read from the external, read-only
`external_sources` tree. Only their aligned pairs enter this repository; the raw
book text stays outside it.

## Schema

Each line of `master_parallel.jsonl` has exactly these fields:

| field | meaning |
|---|---|
| `harari` | Harari side as the source wrote it (whitespace cleaned). |
| `parallel` | Translation/transliteration side as the source wrote it. |
| `lang` | Target language: `en`, `am`, `om`, `de`, `ar`, `other` or `unknown`. |
| `origin` | Input file that supplied the surviving record (the primary origin). |
| `locator` | Line/page/entry locator, including the upstream file when the input has one. |
| `confidence` | Alignment confidence: `high`, `medium` or `low`. |
| `script_style` | Harari script style: `fidel`, `latin_plain`, `latin_academic`, `arabic` or `mixed`. |
| `harari_norm` | Matching key: canonical transliteration + diacritic/case folding. Not a display form. |
| `origins` | Every provenance entry that produced this pair. |

An `origins` entry is:

```json
{"origin": "...", "locator": "...", "confidence": "high",
 "lang_label": "am", "lang_source": "source_label:am",
 "upstream": "text/...", "kind": "parallel_pair"}
```

`upstream` and `kind` are optional. `lang_source` says which cue set the
language tag: `source_label:<label>` or `classifier:<lang>(<confidence>)`. When
a source label and the classifier disagree, the label wins and the entry reads
`source_label:en; classifier:am(0.8)`.

## Source mapping

| input | Harari side | parallel side | own language label | confidence |
|---|---|---|---|---|
| `results/parallel_corpus.jsonl` | `harari` | `parallel` | `lang` | row `confidence` |
| `results/sentence_pairs.jsonl` | `harari` | `parallel` | `lang` | row `confidence` |
| `results/example_bank.jsonl` | `text` | `translation` | `translation_lang` | best provenance confidence |
| `results/hararibooks_harari.jsonl` | `text` | `paired_translation` | `translation_lang` | `medium` (source gives none) |
| `catalog_2026*/aligned/*.jsonl` | `harari` | `parallel` | `lang` | row `confidence` |

A row with no paired/translated side is skipped, never guessed. Labels are
normalized (`eng` -> `en`, `amh` -> `am`, `oro` -> `om`, ...). `har` and
`translit` map to `other`: they are Harari or a Harari transliteration, not a
translation language. A missing or `unknown` label is filled by
`harari_ctx.langtag`; in this build every input row had a usable label, so no
tag came from the classifier (0 records). The classifier still ran on every
row, and 23,280 surviving provenance entries record a label/classifier
disagreement rather than hiding it.

## Dedupe rules

1. **Exact.** Normalize `(harari, parallel)` and group. The surviving record is
   the richest one (most `origins` entries, then best confidence); all
   provenance from the group is merged onto it and the confidence is the best
   in the group. Language disagreements inside a group are reported (7 groups
   in this build).
2. **Containment.** Among the exact survivors, a Harari side that is a strict
   substring of a longer kept Harari side **with the same translation
   language** is dropped. Longest first, so the host is always longer. Equal
   lengths never contain each other.

Every dropped record is counted. The top-level identity is:

```
unique_pairs + exact_merged_away + containment_dropped == mapped_records
```

## Counts (this build)

| measure | count |
|---|---:|
| input rows read | 105,408 |
| mapped records | 80,580 |
| skipped rows | 24,828 |
| exact duplicates merged | 34,399 |
| after exact dedupe | 46,181 |
| containment drops | 9,577 |
| **unique pairs** | **36,604** |
| provenance entries on survivors | 66,819 |

Skipped rows: 24,818 hararibooks rows without `paired_translation`, 8
example-bank rows without a translation, and 2 rows whose Harari or parallel
side was empty after normalization (punctuation only).

Unique pairs by language:

| lang | pairs |
|---|---:|
| `am` | 15,912 |
| `en` | 11,062 |
| `om` | 8,594 |
| `other` | 1,030 |
| `ar` | 6 |
| `de` | 0 |
| `unknown` | 0 |

By script style: `fidel` 28,154; `latin_plain` 4,343; `latin_academic` 3,952;
`mixed` 153; `arabic` 2.

By confidence: `high` 22,586; `medium` 14,011; `low` 7.

Per-origin counts (kept by primary origin / provenance contributions):

| origin | kept | provenance |
|---|---:|---:|
| `results/parallel_corpus.jsonl` | 15,319 | 20,176 |
| `results/sentence_pairs.jsonl` | 14,899 | 22,125 |
| `results/example_bank.jsonl` | 3,537 | 21,159 |
| `catalog_2026_more/aligned/harari_vocab_analysis_leslau.jsonl` | 1,364 | 1,408 |
| `catalog_2026/aligned/riddles_hibiri_wa_gibery.jsonl` | 569 | 569 |
| `results/hararibooks_harari.jsonl` | 429 | 430 |
| `catalog_2026_more/aligned/salat_latin__salat_sabai.jsonl` | 406 | 409 |
| `catalog_2026_more/aligned/asas_latin__asas_sabi.jsonl` | 53 | 53 |
| `catalog_2026/aligned/2010_literature_of_harar.jsonl` | 13 | 13 |
| `catalog_2026_more/aligned/tajwid_sabai.jsonl` | 6 | 6 |
| `catalog_2026/aligned/history_of_harar_and_harari.jsonl` | 5 | 5 |
| `catalog_2026/aligned/hamzazafer_old_harari.jsonl` | 4 | 4 |
| `catalog_2026_more/aligned/asas_sabi.jsonl` | 0 | 53 |
| `catalog_2026_more/aligned/salat_sabai.jsonl` | 0 | 409 |

The two zero rows are duplicates of their `__`-suffixed twins: all their records
merged into the twin, but their provenance is still on the survivors.

## Biggest overlaps

Shared exact normalized pairs between source pairs:

| shared | sources |
|---:|---|
| 20,866 | `example_bank` <-> `parallel_corpus` |
| 9,435 | `parallel_corpus` <-> `sentence_pairs` |
| 9,416 | `example_bank` <-> `sentence_pairs` |
| 658 | `harari_vocab_analysis_leslau` <-> `parallel_corpus` |
| 630 | `harari_vocab_analysis_leslau` <-> `example_bank` |
| 436 | `salat_latin__salat_sabai` <-> `salat_sabai` |
| 95 | `asas_latin__asas_sabi` <-> `asas_sabi` |

The full matrix is in the report.

## Limits

* Translation languages are partly heuristic. A source label wins when it has
  one; otherwise `langtag` fills the tag and `lang_source` records which cue
  fired. The labels are evidence, not gold.
* `translit` pairs (1,030 survivors under `other`) are Harari
  transliterations, not translations. They are kept because they are parallel
  material, but they are not a translation target language.
* Containment can drop a legitimate short pair. A real fragment that happens
  to be a strict substring of a longer pair in the same language is removed;
  this build dropped 9,577 such records. It compares normalized text literally,
  not token boundaries, so a short word inside a longer word also counts.
* `harari_norm` is a matching key, not a display spelling: diacritics and case
  are folded. Always show `harari`.
* `hararibooks` pairs have no alignment confidence in the source, so they are
  `medium`; a line pair can still be a page-number or table-of-contents
  mismatch.
* Exact dedupe ignores the language label. Seven groups had conflicting labels;
  the survivor keeps the richest record's label and the conflict is listed in
  the report.
* Per-origin "kept" counts partition survivors by primary origin, while
  "provenance" counts every origin on every survivor. They answer different
  questions and do not sum to the same total.
