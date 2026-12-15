# Parallel-text alignment

The master Harari parallel corpus is built deterministically from the
read-only sources under `external_sources/` plus the merged
`dataset.slim.json`. Nothing is translated by a model: a Harari line is paired
with a gloss only when the source itself marks it as the translation.

## Result

| | |
|---|---|
| Total pairs | **27,483** |
| English (`en`) | **14,183** |
| Amharic (`am`) | **13,300** |
| High confidence | 12,029 |
| Medium confidence | 15,454 |
| Aligned sources | 3 |
| Unalignable sources | 47 |

Artifacts: `results/parallel_corpus.jsonl` (one JSON record per pair) and
`results/parallel_report.json` (per-source, per-language, unalignable list).

Record shape:

```json
{"harari": "...", "parallel": "...", "lang": "en|am",
 "source": "file", "locator": "line range or page", "confidence": "high|medium|low"}
```

Reproduce:

```bash
python -m harari_ctx parallel --out results
```

## Method

1. **Script and structure detection.** Each file was classified by which
   scripts it contains (Ethiopic, Arabic, Latin) and whether Ethiopic and Latin
   lines actually alternate. Alternation alone is not enough: in `HIBIRI` and
   `nibarot` the Latin lines are *transliterations* of the Ethiopic lines, not
   translations, so they were rejected.
2. **Deterministic alignment.** Only sources with an explicit entry or field
   structure were aligned (see below). For `quraseh`, an entry is a Harari
   headword ending in an Ethiopic part-of-speech tag, followed by an Oromo
   line and an Amharic gloss. The Oromo line is used as a structural signal,
   not exported (the schema allows only `en`/`am`).
3. **Deduplication.** Pairs are deduplicated on
   `(harari, parallel, lang)` after whitespace/case/punctuation folding,
   keeping the highest-confidence copy. Diacritics are preserved.
4. **Identity pairs removed.** A gloss identical to its headword (mostly shared
   loanwords such as `ሐኪም` -> `ሐኪም`) carries no alignment information and was
   dropped. This removed 306 pairs.
5. **No guessing.** Other files were read but not forced into pairs; they are
   listed as unalignable with a reason.

## Aligned sources

### `text/HarariDictionary-quraseh.txt` - Harari-Oromo-Amharic dictionary

The Ritma Academy dictionary is a sequence of entry blocks:

```
ሐለስ (ስ)                       <- Harari headword + POS
 weellisoonni yeroo ...         <- Oromo gloss
 ዘፋኝ የሆኑ ወንዶች ...             <- Amharic gloss
```

A candidate headword is accepted only if the next content line is
Latin-dominant, which rejects an Amharic gloss that happens to end in
parentheses (one such line at 23,164 was rejected). Page headers, the
`ሉሕ / fuula / ገፅ` page lines and the novaPDF footer are skipped, so entries may
span pages. Everything Ethiopic after the headword is joined into the Amharic
gloss.

- kept: **9,525** Amharic pairs
- dropped: 261 identity pairs, 1 trailing number/name table (`ቮሊዩም`), 2 entries
  whose Oromo line is not script-separated (the Amharic gloss was still kept)

### `corpus/harari_oromo_amharic.jsonl` - Harari-Oromo-Amharic phrase list

9,531 JSONL records, each with `harari`, `pos_tag`, `oromo[]`, `amharic[]`,
`page`. Every Amharic gloss in the `amharic` list is an explicit translation of
the `harari` field, so each gloss becomes one record with locator `page N`.

- extracted: 9,233 Amharic pairs (9,499 before identity removal)
- dropped: 266 identity pairs
- after cross-source dedup: **895** kept (8,338 already present from `quraseh`)

### `dataset.slim.json` - merged dictionary

31,756 entries from Leslau, Glosbe, Gey Sinan, the Harari-Amharic dictionary,
the Ritma trilingual dictionary, vision extraction and corpus attestation.
Two kinds of explicit structure were used:

- **headword -> sense gloss** (confidence `medium`). The language is taken from
  the source family: the Harari-Amharic and trilingual sources are Amharic when
  the definition is Ethiopic, all other sources are English (Leslau's English
  entries may cite Ethiopic cognates, so script alone is not reliable).
- **example `text` -> `translation`** (confidence `high`), 1,705 English pairs.

- extracted: 12,637 Amharic + 14,183 English pairs
- dropped: 418 identity pairs, 8 examples without a translation
- after cross-source dedup: **14,183 en** and **2,880 am** kept
  (9,757 Amharic pairs already present from `quraseh`/`jsonl`)

## Unalignable sources

These were inventoried and read, but contain no pair that can be justified by
line position or explicit translation structure.

| Source | Script(s) | Why it is unalignable |
|---|---|---|
| `corpus/fath_madinat_harar_english.txt` | Latin | English translation of an Arabic chronicle; no Harari source text in the file. |
| `ia/fath_madinat_harar_djvu.txt` | Latin | Duplicate of the above. |
| `corpus/wagner_harari_texte.txt` | Latin | Harari text with a German translation; German is not a target language. |
| `ia/rosettaproject_har_vertxt-1_djvu.txt` | Latin | Duplicate of Wagner's Harari text (German translation). |
| `corpus/wagner_harari_texte_detail.txt` | Latin | German introduction to Wagner's texts; no Harari-English/Amharic pairs. |
| `ia/rosettaproject_har_detail-2_djvu.txt` | Latin | Duplicate of the German introduction. |
| `ia/rosettaproject_har_references-1_djvu.txt` | Latin | German bibliography; no parallel text. |
| `corpus/leslau_verb_in_harari.txt` | Latin | English monograph; examples embedded in prose, degraded OCR, no line-delimited translations. |
| `ia/verbinhararisout00lesl_djvu.txt` | Latin | Duplicate of Leslau's verb monograph. |
| `text/rose-harari_language.txt` | Latin | English article; Harari paradigms embedded in prose with glosses, plus OCR noise. |
| `text/Gleanings-in-Harari-Grammar-I-Leslau.txt` | Latin | English article; examples embedded in running prose with glosses. |
| `text/BreakdownHarariGrammerEH.txt` | Ethiopic/Latin | English grammar; Harari examples scattered through the text in Ethiopic and custom-font encodings. |
| `text/HarariphonologyExecutiveSummary.txt` | Ethiopic/Latin | English executive summary with a Harari title; no parallel text. |
| `text/3anmaw.txt` | Latin | English public-health article; not a Harari text. |
| `text/DELWANBARAEH.txt` | Latin | English historical article; not parallel. |
| `text/GidirMagala.txt` | Latin | English social-science article; not parallel. |
| `text/Khatchewernonchewer.txt` | Latin | English research article; not parallel. |
| `text/Harari-Sausage-and-Harari-Sweet-Ahmed.txt` | Latin | English ethnographic article with Harari loanwords; no translated Harari text. |
| `text/Two-Harari-Songs-Mohammed.txt` | Latin | English translations of two Harari songs; the Harari originals are absent. |
| `text/masaliq.txt` | Arabic | Arabic-only historical text; no Harari side. |
| `text/QMuday3eh.txt`, `text/QMuday5eh.txt` | Latin | Placeholder text ("Everything Harar" repeated). |
| `text/geygarwm.txt` | Latin | Placeholder text ("EVERYTHINGHARAR" repeated). |
| `text/ECAwachach.txt` | Ethiopic/Latin | Harari book; no parallel translation. |
| `text/ECBHararisong.txt` | Ethiopic/Latin | Amharic biography with occasional Harari song quotations; no aligned translation. |
| `text/ECBMISHIA2.txt` | Ethiopic/Latin | Monolingual Harari dictionary; definitions/examples in Harari. |
| `text/ECeleewaleeme.txt` | Ethiopic | Harari book; no parallel translation. |
| `text/ECM__.txt` | Ethiopic/Latin | Harari book with Amharic sections; interleaved without pair structure. |
| `text/MEDEBEL.txt` | Ethiopic/Latin | Amharic compilation of Harari historical texts; passages and editorial matter interleaved without a deterministic pair structure. |
| `text/Mitology-1.txt` | Ethiopic/Latin | Amharic book on Harari mythology; Harari words quoted only. |
| `text/sophomore_harari_Ali_and_Amir_805928391.txt` | Ethiopic/Latin | Harari grammar textbook written in Harari; English only as isolated terminology. |
| `text/Shahan-amat-25-hilqee-1-Final-April-23-201011.txt` | Ethiopic/Arabic/Latin | Harari periodical; inline terminology glosses only. |
| `text/dil-Shahan-amat-3-hilqee-1-June-2009-Final-Release-final-080620091.txt` | Ethiopic/Arabic/Latin | Harari periodical; inline glosses only. |
| `text/dil-Shahan-amat2-hilqee-1-Geez-Final-Code-21012008-Part-2.txt` | Ethiopic/Latin | Harari periodical; inline glosses only. |
| `text/dil-Shahan-amat2-hilqee-2-Geez-BW-RV-05.txt` | Ethiopic/Latin | Harari periodical; inline glosses only. |
| `text/dil_Shahan_amat1_hilqee_1_Geez.txt` | Ethiopic/Latin | Harari periodical; inline glosses only. |
| `text/HIBIRI_WA_GIBERY.txt` | Ethiopic/Latin | Harari riddles; Latin lines are transliterations, not translations. |
| `text/nibarot_mininta_with_Latin.txt` | Ethiopic/Latin | Harari proverbs with Latin transliteration; no translation. |
| `corpus/hararibooks_lines.json` | Ethiopic/Latin | Harari dictionary entries with Harari definitions; no English/Amharic glosses. |
| `corpus/harari_sentences.tsv` | Ethiopic/Arabic/Latin | Harari-only sentences (`source`, `sentence`, `ethiopic_ratio`); no translations. |
| `corpus/harari_sentences_all.tsv` | Ethiopic/Arabic/Latin | Harari-only sentences (`source`, `sentence`); no translations. |
| `corpus/harari_lexicon_sentences.tsv` | Ethiopic/Arabic/Latin | Harari-only sentences (`source`, `sentence`, `share`); no translations. |
| `corpus/harari_short_forms.jsonl` | Ethiopic/Arabic/Latin | Harari-only short forms; the gloss field is empty. |
| `corpus/harari_short_forms_snap.jsonl` | Ethiopic/Arabic/Latin | Harari-only short forms with snap metadata; the gloss field is empty. |
| `corpus/harari_fidel_lexicon.json` | Ethiopic | Word-frequency lexicon, not parallel text. |
| `corpus/harari_latin_lexicon.json` | Latin | Word-frequency list, not parallel text. |
| `corpus/amharic_fidel_lexicon.json` | Ethiopic | Amharic word list used for language detection, not parallel text. |

Several sources exist twice (`fath`, Wagner's text and introduction, Leslau's
verb book) under `corpus/` and `ia/`. They are listed both times for a complete
inventory, but none contributed pairs, so nothing is double-counted.

## Known gaps

- **No running-text parallel translations.** The supplied sources contain
  dictionaries, grammars and monolingual books; the corpus is therefore
  lexicographic and example-based rather than sentence-aligned narrative.
- **English comes only from `dataset.slim.json`.** No Harari-English parallel
  text was found.
- **Oromo is present but out of scope.** `quraseh` and
  `harari_oromo_amharic.jsonl` also contain Oromo translations; the requested
  schema allows only `en`/`am`, so they were used as structural signals and not
  exported.
- **German and Arabic translations were not used.**
- **Cross-script duplicates may remain.** Deduplication is exact after
  whitespace/case folding; a Latin-transliterated headword and its Ethiopic
  form are not merged because no script mapping was applied in this stage.
- **Some `dataset.slim.json` glosses are usage notes or fragments**, not clean
  translations (confidence `medium`). They are reproduced verbatim, never
  normalized into invented translations.
- **No page locators for `quraseh`.** Records use the source line number;
  `dataset.slim.json` and the JSONL use entry ids / page numbers.
