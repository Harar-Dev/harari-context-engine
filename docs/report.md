# The Harari Context Engine: whole-corpus curation for an endangered language

Technical report of the harar.dev digitization pipeline. Every number below is
read from a named artifact in `results/`, `exports/`, `data/` or the project
ledger `STATE.json`; where a number is uncertain the artifact's own caveat is
repeated. Last refreshed 2026-12-16, after the translation, MT, sentence-data
and catalog wave.

---

## 1. Abstract

Harari is an endangered Semitic language of Ethiopia whose written record is a
set of many inconsistent, multi-script sources rather than one authoritative
dictionary. This report describes the Harari Context Engine, a curation
pipeline that puts the whole corpus into a single long-context request to SubQ
Savant and uses deterministic code to dispose of what the model proposes.
Starting from 31,756 merged entries across eight source families it produces a
19,131-lexeme unified lexicon, a derived dataset v2 and a set of usable exports
(JSONL, JSON-LD, reproducible splits and a read-only API). Measured components
include a whole-book audit of 152 page extractions at 834,647 prompt tokens, a
page-completeness check that marks 18 of 152 pages suspicious, a two-pass
cross-source agreement evaluation on a 400-pair sample (87.75% exact verdict
agreement, 97.92% at the compatible-vs-conflict boundary), a Ge'ez-to-Arabic
derivation holdout at 86.0% consonant-skeleton accuracy, and the adjudication of
all 1,288 script-conflict lexemes, consolidated into 153 automatic decisions and
a 1,035-item human review queue. A 248-artifact reproducibility audit finds 209
byte-identical regenerations and 0 different. A later wave adds a whole-context
translation engine behind a LibreTranslate fork, a fine-tuned MT baseline
(chrF 5.24, 7.57 with a wide LoRA, 8.06 multi-reference) beside a lexicon
retrieval baseline that reaches top-1 98.1% and top-5 100% on covered words,
gloss cleaning into 38,043 atomic references, 26,642 sentence-aligned pairs
split leak-free into 9,124 MT rows with language and script tags, and the 2026
catalog acquisitions (574 transliteration and 20 English pairs). Every result
is reported with its caveats: much of the work is model-judged or rests on
small gold sets, and Sections 6 and 8 say exactly where.

---

## 2. The problem

Harari (ISO 639-3 `har`) is spoken in and around Harar, Ethiopia. Its
foundational written record is Wolf Leslau's *Etymological Dictionary of Harari*
(1963), a dense reference book in which every entry cites other entries:
etymological cross-references, root clusters spread across hundreds of pages,
and cognates in Arabic, Ge'ez, Amharic, Tigrinya and Oromo.

Per-page extraction (OCR plus a vision model) recovers entries, but it produces
a book that is *locally* right and *globally* wrong:

- the same headword is spelled three ways on three pages;
- a cross-reference points at a headword that exists nowhere in the book;
- a cognate cites `wəṭaʻa` while the actual entry is `wāṭaʔa`;
- the same word is written in Latin, Ge'ez and Arabic script, and the three do
  not agree.

The defect is structural: no chunk of the book contains the information needed
to fix any of these. Deciding "this target exists *anywhere*" or "these three
spellings are one word" requires the whole inventory at once. The project's
answer is to make the context global and then to verify the model's global
claims mechanically.

---

## 3. Data

The merged dictionary dataset is the spine: **31,756 entries**, which normalize
to **19,131 lexemes**. Of those entries **30,688 carry a Ge'ez field** and
**8,863 an Arabic field**, so many words are attested in up to three scripts
(`README.md`, `results/arabic_derivation.json`). The entries carry **189
distinct source labels** (`results/lexicon_v1.json`). The project describes the
merged material as coming from **eight source families** (`README.md`); the
families named across the documentation are Leslau 1963, the Harari Ritma
Academy trilingual dictionary, the Harari-Amharic dictionary
(Yohannes33 stemmer), Gey Sinan, Glosbe, corpus-attested text, and
vision/OCR page extraction.

Alongside the merged dataset:

| Material | Where it lives | Count |
| --- | --- | --- |
| Page extractions of Leslau's dictionary | `data/sample_pages/`, upstream `extracted/dictionary/` | **152 pages**, **2,655,357 chars** (`results/run_metadata.json`) |
| Text archive (`hararibooks`) | upstream archive, read-only | 438 MB, 66 documents, **44 text sources**, **346,297 lines read** (`results/hararibooks_report.json`) |
| Parallel texts | `results/parallel_corpus.jsonl` | **27,483 pairs** (14,183 English, 13,300 Amharic) from 3 aligned sources (`results/parallel_report.json`) |
| Gey Sinan dictionary CSV | `data/external/gey_sinan_dictionary.csv` | **4,629 rows**, 4,622 unique headwords (`results/gey_sinan_script_eval.json`) |
| Community material | extracted from a shared teaching chat | **88 attested forms** plus 14 model-inferred kept apart (`results/community_forms_report.json`) |
| Grammar sources | Leslau 1965, Ali Naji 2012, Rose | **150 attested cells** (91 high, 46 medium, 13 low) (`docs/grammar_reference.md`, `results/grammar_reference.json`) |
| Sentence-level parallel pairs | `results/sentence_pairs.jsonl` | **26,642 pairs** (15,735 Amharic, 10,481 Oromo, 426 English) from 92 files and 539,952 lines (`results/sentence_report.json`) |
| Catalog 2026 acquisitions | private catalog, summary `results/catalog_report.json` | 6 items, **903,157 chars**, **574 transliteration + 20 English pairs** (540 high, 54 medium) (`docs/catalog_2026.md`) |

The page extractions and the merged dataset overlap; the graph stage merges edges
by `(source, target, type)` so a citation seen twice appears once with two
locators (`docs/etymology_graph.md`).

The sentence pairs come from a second pass over the text archive that recovers
structure the line miner could not see: entry-dictionary blocks, phrasebook
table columns, quote blocks with an anchor or a translation cue, and inline
glosses. Deduplicated against the existing pair sets, it reproduces 9,436
lexical pairs and adds 426 English, 6,299 Amharic and 10,481 Oromo pairs
(`results/sentence_report.json`, `docs/sentence_alignment.md`).

Two dataset snapshots coexist. `results/lexicon_v1.json` reports 31,756
entries, while the `dataset.slim.json` read by the gloss cleaner has 31,745
(`docs/gloss_cleaning.md`). The difference is the staged adoption of three
reconciled pages, described in Section 5.36.

Corpus housekeeping: in corpus.harar.dev, 3,026 seed rows and 1,502 live
database rows of Amharic/English material were archived, not deleted
(`STATE.json`).

---

## 4. Method

The method has two axes that are always used together.

### 4.1 Whole-corpus long-context passes

Every global question is answered in one request over the entire material.
Three passes are recorded with measured sizes:

| Pass | Input | Context | Prompt tokens | Wall time | Artifact |
| --- | --- | --- | ---: | ---: | --- |
| Whole-book audit | 152 page extractions | 2,655,357 chars | **834,647** | 203.6 s | `results/run_metadata.json` |
| Whole-dataset reconciliation | 31,756 entries, compact line view | 2,332,271 chars | **1,536,188** | 185.6 s | `results/reconcile_metadata.json` |
| Sense adjudication | 31,756 entries + 25 ambiguous clusters | 2,342,855 chars | **1,539,100** | - | `results/sense_adjudication.json` |

All three ran on `subq-savant-1.4`. In the audit run 834,560 of the 834,647
prompt tokens were served from cache and 13,441 of the 14,835 completion tokens
were reasoning (`results/run_metadata.json`). The deployment used has a 4.2M-token
context (`QUEUE.md`), so the whole corpus fits with room to spare.

**Why the questions cannot be chunked.** The argument is in
`docs/why-long-context.md`: the dictionary is a graph disguised as a book. An
entry's etymology names other entries hundreds of pages away; the same root
reappears under different headwords with different diacritics; a cognate must be
aligned against the full headword inventory to stay consistent. Every question
is of the form "does this target exist *anywhere*", "are these the same word",
"is this cognate pointing at that headword". A per-page model with retrieval can
answer "what does this page say", but no single chunk contains the answer to a
global question. Putting the whole book in one request turns the global
question into a lookup over a context that contains the whole graph. The
whole-dataset pass is the same argument at the next scale: no chunk knows that
`ሚ` and `miy` are the same word, but the whole corpus does (`README.md`).

### 4.2 Parallel workers, with code disposing of what the model proposes

Long-context requests are the expensive, judgement-heavy part; the rest of the
pipeline is deterministic code that checks, joins and counts. `GRANDPLAN.md`
states the rule as "the model proposes; code disposes": every finding from a
Savant pass is checked mechanically before it counts. The work is split across
parallel workers (LLM agents on different material) coordinated through a
ledger, `QUEUE.md` and `STATE.json`; each worker writes only its own files and a
project manager merges them.

The pipeline as it now stands:

1. **Normalize** spelling (`harari_ctx/normalize.py`) and transliteration
   (`harari_ctx/translit.py`).
2. **Extract and mine**: pages, the text archive, sentence alignment of the
   bilingual books, parallel texts, community forms, and the 2026 catalog.
3. **Ask globally** with Savant: whole-book audit, whole-dataset
   reconciliation, sense adjudication.
4. **Verify** every model claim against the full inventory
   (`harari_ctx/verify.py`).
5. **Cluster and unify** senses, POS, scripts and headwords into
   `lexicon_v1.json`, then adjudicate the script conflicts (deterministic maps
   first, a long-context worker for the rest) and consolidate the two passes
   into a human review queue.
6. **Write back** to a derived dataset (`dataset_v2.json`) with invariants that
   must pass before anything is written.
7. **Project** into exports and an API.
8. **Translate** with the whole-context engine (`harari_ctx/translate.py`) and
   expose it through the LibreTranslate fork in `apps/translate/`.

---

## 5. Components and results

Each subsection gives the headline numbers and the artifact they come from.

### 5.1 Whole-book audit and reconciliation

The audit of 152 page extractions returned **30 dangling cross-references, 30
inconsistent headword groups and 20 cognate mismatches**, all at the requested
caps (`results/global_audit.json`, caps recorded in `README.md`). Examples:
`abāṭ` (page 25) is referenced but no entry exists; `ko'ot` / `kōʾot` / `koʔot`
are three spellings of one word on pages 98, 104, 112; the cognate `wəṭaʻa`
points at `wāṭaʔa`. The whole-dataset reconciliation returned 23 cross-script
conflicts, 24 duplicate-or-split clusters, a morphology inventory (gender,
plural, honorific register, tense/aspect) and a data-quality report naming the
worst sources (`results/dataset_reconcile.json`).

### 5.2 Verification

Of **129 model claims**, code verified **49**, rejected **22** and could not
decide **58**; overall precision is **0.6901** (`results/verification_report.json`).
Per claim type, precision (verified / decided):

| Claim type | Verified | Rejected | Undecided | Total | Precision |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dangling references | 23 | 7 | 0 | 30 | **0.7667** |
| Inconsistent headwords | 10 | 1 | 19 | 30 | **0.9091** |
| Cognate mismatches | 5 | 2 | 13 | 20 | **0.7143** |
| Cross-script conflicts | 4 | 12 | 7 | 23 | **0.25** |
| Duplicate/split entries | 7 | 0 | 17 | 24 | **1.0** |
| Morphology / data quality | 0 | 0 | 2 | 2 | - |

The cross-script precision is the weak one: most of those model claims did not
survive a mechanical check.

### 5.3 Script alignment

The mapping is built from the two TECkit maps plus the Harari and Amharic fidel
lexicons: **1,417 Latin keys**, 995 with Ge'ez, 521 with Arabic, 99 with both
(`results/script_alignment_v2.json`). After repair, **8,850** entries were
comparable in Ge'ez and **5,911 agreed (66.79%)**, up from **4,317 of 8,832
(43.17%)** in the baseline; the delta is **+23.62 points**
(`results/script_alignment_v2.json`). Arabic remains unmapped: the upstream
Arabic TECkit map has **0 single-letter rules** (595 rules parsed, 521 usable),
so only 10 entries are fully mappable and **0 of 9** comparable entries agree.

Conflict adjudication followed the alignment (`results/script_conflict_adjudication.json`).
All **1,288 conflict lexemes** are covered (**1,288 Arabic and 1,109 Ge'ez
conflict slots**, 6,440 candidates per script). Before the long-context request,
**429 Arabic and 780 Ge'ez slots were pre-resolved deterministically** (a TECkit
map match, an Arabic consonant-skeleton match from the derivation table, or the
only attested form), so **1,188 items were asked** (329 Ge'ez, 859 Arabic); the
worker answered all of them and **0 remain unresolved**. One canonical form per
script is recorded for every lexeme: the Ge'ez form was decided by the
deterministic `map` method for **959** and by the worker for **329**, the Arabic
form by `map` for **429** and by the worker for **859** (model recorded as
`opencode-worker`, 168,448 prompt chars).

A second, independent pass over the same 1,188 items tests the first
(`results/script_adjudication_crosscheck.json`): the passes agree on **541 of
1,188 (45.5%)** - **199 of 329 (60.5%)** for Ge'ez and **342 of 859 (39.8%)**
for Arabic - leaving **647 flips**. Independence is enforced by file order, not
sandboxing, and both passes come from the same model family, so this measures
consistency, not truth (`docs/script_crosscheck.md`).

The passes were then consolidated by a fixed evidence score (TECkit map 6.0,
derivation 4.0, fidel exact 2.0 / substring 1.0, attestation count 0.5, each
pass vote 1.0; a form is final only at a margin of at least 3.0 over the
runner-up) (`results/script_conflict_final.json`, `docs/script_review.md`).
That auto-decides **153 items** - **72 by map**, **74 by score**, **7 by pass
agreement** - and sends **1,035 to human review** (Ge'ez: 72 map, 7 agreed, 250
review; Arabic: 74 scored, 785 review). Nothing is dropped: every candidate,
count, score and both model evidences are in the review document.

### 5.4 Arabic derivation

Because the upstream Arabic map is truncated, the Ge'ez-to-Arabic table is
learned from the **8,854 Ge'ez+Arabic pairs** with an IBM model-1 style EM
alignment (8 iterations) (`results/arabic_derivation.json`,
`docs/arabic.md`). On a deterministic holdout (7,139 train / **1,715 test**):

| Direction | Exact | Consonant skeleton | CER |
| --- | ---: | ---: | ---: |
| Ge'ez → Arabic | **68.63%** | **86.01%** | 0.0945 |
| Latin → Arabic, before | 30.95% | 38.9% | 0.2847 |
| Latin → Arabic, v2 | **68.55%** | **81.68%** | **0.1246** |

The second pass (`results/arabic_derivation_v2.json`) leaves Ge'ez unchanged and
lets a Latin vowel write nothing. On the 1,774-pair Latin holdout that moves
exact match from 30.95% to **68.55%**, consonant skeleton from 38.9% to
**81.68%** and CER from 0.2847 to **0.1246**. The reason is that short vowels are
mostly unwritten in real Arabic-script Harari: on the train pairs short
e/i/o/u are written less than 1% of the time (short a 85.2%), while long vowels
are written 98.7-100% (`docs/arabic.md`).

High-confidence Ge'ez→Arabic predictions reach **90.58%** skeleton accuracy on
1,529 holdout entries, low-confidence ones only **48.39%** on 186. Of the 22,893
entries missing Arabic, **21,826 are mappable**, **18,243 at high confidence**
and 3,583 low (`results/arabic_derivation.json`,
`results/arabic_derivation_v2.json`).

### 5.5 Transliteration

`to_canonical` unifies notation only. Over 31,756 headwords: **21,159 distinct
raw** forms collapse to **21,105 canonical** forms (**54 collapsed**); the Latin
subset goes 9,357 → 9,305 (52 collapsed) and the non-Latin subset 11,802 →
11,800 (2) (`results/translit_collapse.json`). 52 canonical buckets hold more
than one raw form, and **15 are flagged suspicious** because the merged forms
carry different Ge'ez spellings - all from the one lossy `c -> č` merge
(`results/translit_collapse.json`, `docs/translit.md`). The scheme deliberately
keeps h/ḥ, s/š, t/ṭ, k/q and short/long vowels apart, because the Ge'ez script
distinguishes them (e.g. ḥ aligns to ሐ in 357 of 357 cases).

### 5.6 Phonology

The inventory has **34 consonant phonemes** (25 high, 3 medium, 6 low
confidence) and **6 vowels** (`results/phonology.json`). Gemination is
phonemic: **79 minimal pairs**, and 46 of 46 same-source pairs that differ only
by a doubled consonant also have different Ge'ez fields. Vowel length is
phonemic in the sources that mark it: **242 length-only pairs** (a soft count,
since many entries omit the macron) and 3,136 fidel length marks. The dataset
uses 33 Ethiopic consonant rows and the inventory covers all 33.

### 5.7 Morphology annotation

**16,108 entries** were annotated, with **167 fields** filled
(`results/morph_report.json`). Because the annotation is evidence-gated, it is
sparse by design: 23 high, 116 medium and **15,969 low**-confidence records;
gender is marked on 109 entries, number on 41, register on 13, tense/aspect on
4. Evidence came from form suffixes (62), the grammar reference (49), related
entries (21), gloss labels (17), gloss subjects (16) and usage notes (2). A
further 15,648 entries remain pending, almost all with no POS.

### 5.8 Lemma links

The curated lemmatizer emitted **933 links** (`other` 808, `causative` 74,
`passive` 19, `variant` 16, `feminine` 8, `plural` 5, `verbal_noun` 3; 107 high,
826 medium) with **13 ambiguous** decisions (`results/lemma_report.json`). The
`-t` suffix was excluded from decisions after counter-examples such as `ḥarat`
"four" → `hara` "go"; `-it` and `-āč` are accepted only with confirming
evidence (`docs/lemmatization.md`).

### 5.9 Segmentation

Running-text token coverage rises from **57.2% to 69.2%** (**+25,381 tokens**,
+11.98 points / +25,159 on `hararibooks_harari` alone) by splitting unmatched
tokens into base plus affixes (`results/token_segmentation.json`). **9,556 token
types** were segmented, and **93.12%** of segmented occurrences have a base that
also occurs independently. Of **13,957 observed affix surfaces**, **146 were
admitted** (68 high, 78 medium), 143 usable as rules; 13,811 are listed but never
used. 111 token types (447 occurrences) have ambiguous boundaries.

### 5.10 Lemmatization from segmentation

The segmentation splits became **9,093 new lemma links** over **24,226 tokens**
(3,502 high, 5,591 medium), merged with the 933 curated links to **10,026**
(`results/lemma_seg_report.json`). By relation: `other` 3,943, `possessive`
3,101, `negative` 782, `plural` 519, `converb` 436, `relative` 312, `case` 0.
**463 token types** (1,155 tokens) stayed ambiguous and got no link; there were
**0 conflicts** with existing links, and 5,404 links are flagged suspicious
mostly for affix homography.

### 5.11 Concordance

Of the 19,131 lexicon lexemes, **18,725 are attested** in running text and 406
are not; there are 52 hapax legomena (`results/concordance_report.json`). Over
**211,849 tokens**, **121,123 matched** (57.17%), 87,200 unmatched and 3,526
ambiguous. By source: example bank 97.23%, parallel corpus 97.76%, text archive
38.72%. Match levels: 101,621 exact, 73 canonical, 145 lemma.

### 5.12 Sense clustering, adjudication and the unified lexicon

The 31,754 entries with usable senses yield **32,828 sense records** that form
**23,350 clusters** over **19,130 lexemes**; 13,983 clusters are singletons and
9,309 are multi-source, with **25 needing adjudication**
(`results/sense_clusters.json`). Savant adjudicated all 25 and returned
**MERGE 25 / SPLIT 0 / KEEP 0** at 1,539,100 prompt tokens
(`results/sense_adjudication.json`). The resulting `lexicon_v1.json` has
**19,131 lexemes**, **23,350 unified senses**, **9,367 merged clusters** absorbing
9,478 records, and **189 distinct source labels**
(`results/lexicon_v1.json`). It reports **161 POS conflicts**, **1,288
script-conflict lexemes** (1,109 Ge'ez, 1,288 Arabic), and 21 script field values
dropped because they contain no letter of their script.

### 5.13 Part-of-speech taxonomy

A closed taxonomy of **15 classes** maps **58 raw labels** (49 observed, 9
documented) with **3 unmapped** (`food`, `interrogative`, `onom.`) and 14
multi-class labels (`results/pos_normalization.json`). Of 19,131 lexemes,
**15,388 have at least one POS**. There are **161 multi-POS lexemes before and
after** the mapping (0 collapsed, 0 introduced), of which **17 are resolved by a
source majority** and **144 are priority ties** flagged for a human; 167
secondary classes are kept.

### 5.14 Cognate links, etymology graph and dangling references

Cognate linking produced **14,928 links** over 18,972 lexemes: **2,629
cognate, 1,010 loanword, 11,283 translation-equivalent**, 6 rejected
(`results/cognate_report.json`). **9,353 lexemes (49.3%)** have any link and
**2,010 (10.6%)** have an etymological link. The graph has **40,982 nodes and
27,087 edges** with **867 dangling targets** (`results/etymology_graph.json`,
`QUEUE.md`). Resolving those 867: **94 resolved** (42 high, 34 medium, 18 low),
**766 absent**, **7 ambiguous** (`results/dangling_resolution.json`). The main
causes are derived/inflected forms (477), OCR noise (240) and external citations
(22).

### 5.15 Write-back to dataset v2

`dataset_v2.json` carries all **19,131 lexemes** from all **31,756 entries**
with **23,350 senses**, none added or lost (`data/derived/dataset_v2.json`,
`results/writeback_diff.json`). All eight invariants pass: 0 entries dropped,
split or duplicated. **11,464 lexemes** fold more than one entry (12,625 entries
folded). Headword election changed the spelling versus the naive plurality for
**396 of 1,838** multi-headword lexemes. Script forms: 9,357 Latin, 19,548
Ge'ez, 7,955 Arabic attested, plus **9,884 derived Arabic forms at high
confidence** (1,914 low proposals rejected, 0 medium). Script conflicts:
Ge'ez 98 resolved / 1,011 flagged of 1,109; Arabic 108 / 1,180 of 1,288 (these
are the write-back flags; Section 5.3 adjudicates the same slots downstream). POS:
16 resolved / 145 flagged of 161. The Arabic coverage check reproduces the
derivation artifact exactly (21,826 mappable / 18,243 high / 3,583 low;
`match: true`).

### 5.16 Parallel corpus and example bank

Parallel alignment produced **27,483 pairs** (14,183 English, 13,300 Amharic;
12,029 high, 15,454 medium confidence) from 3 aligned sources; 47 sources were
read but were unalignable (`results/parallel_report.json`). The example bank
deduplicated **29,196 raw examples** to **22,248 unique** ones, matched
**18,899 distinct lexemes**, and kept 22,240 records with a translation and 502
with a literal translation (`results/example_report.json`).

### 5.17 Text-archive mining

From the 438 MB archive, **44 text sources** yielded **346,297 lines**
(`results/hararibooks_report.json`). The language split is Harari 33,926,
Amharic 21,000, English 48,711, Oromo 4,158, Arabic 5,885, other Latin 65,823,
Ethiopic-uncertain 52,746 and no-language 114,048. Harari candidates were
6,857 high and 27,069 medium; after deduplication **25,251 records** were
written, with **433 adjacent-translation pairs**, and 0 dropped by the 50,000
cap. 22 documents could not be mined (scanned images or corrupt files).

### 5.18 Community forms

The shared teaching chat yielded **88 attested forms** (9 pronouns, 34 verb
forms, 45 phrases; 48 high, 40 medium) and **14 model-inferred** forms kept
separately (`results/community_forms_report.json`). Cross-checked against the
grammar reference and dataset, **16 agree, 71 are new and 1 conflicts**
(`leta` "he went" vs `lēṭa` "leave, walk"). All nine pronouns agree.

### 5.19 Gey Sinan integration

The Gey Sinan CSV has **4,629 rows / 4,622 unique headwords**
(`results/gey_sinan_script_eval.json`). **54** headwords are missing from the
dataset in the strict diff, **53** of them with a loose counterpart, leaving
**1** truly absent word (`inigdy` "eyelash", nearest `in¢igdy`); 48 dataset
headwords are not in the CSV. In the phrase gold test, Ethiopic generation was
**fully mapped 30/30** but **exact 1/30 (3.3%)**, and Arabic **0/8** fully
mapped and 0 exact - a small gold set and a convention gap, not a benchmark.

### 5.20 Grammar reference

The compiled reference has **150 attested cells** (91 high, 46 medium, 13 low)
across pronouns, verb paradigms, noun gender/plural and honorifics
(`docs/grammar_reference.md`, `results/grammar_reference.json`). It includes
four complete 8-cell imperfect paradigms, the only complete perfect paradigm
(the past copula `nara`), and notes that only third-person perfect forms of
ordinary verbs are attested. Two image-only grammars were not used because no
vision model was applied to text.

### 5.21 Exports and API

The exports project the pipeline artifacts into consumer formats
(`exports/`, `docs/exports.md`):

| Product | Content |
| --- | --- |
| `exports/lexicon.jsonl` | **19,131** records, one per lexeme |
| `exports/lexicon.jsonld` | the same records as a JSON-LD graph |
| `exports/splits/dev.jsonl`, `eval.jsonl` | **17,193 / 1,937** manifest ids (hash-based ~90/10) |
| `exports/dataset_card.md` | provenance, counts, caveats, license note |
| `exports/api/` | 196 chunks plus `index.json` and a read-only `serve.py` (`/lookup`, `/lexeme/<id>`); 198 files |

The dataset card records 18,725 lexemes with concordance (101,839 tokens over
94,506 lines), 10,026 lemma links attached to 3,144 lexemes, and POS status
15,227 single / 16 resolved / 145 flagged / 3,743 none
(`exports/dataset_card.md`).

### 5.22 Reproducibility audit

`REPRODUCIBILITY.md` re-runs every offline generator on a copy of the repository
at commit `988fcb9` and compares by sha256. Of **248 artifacts**, **209 are
identical**, **35 are not reproducible offline**, **4 have no generator**, and
**0 differ** (0 same-modulo-timestamp) (`results/reproducibility.json`). The 35
need the SubQ API, network, or data outside the repo (the merged dataset, Leslau
page extractions, external sources, the teaching chat), so they are records of
a run rather than computed output; the 4 no-generator files include
`results/grammar_reference.json` and `results/script_alignment_v2.json`. At the
audited commit only 6 of the 44 files in `results/` regenerate from the repo
alone, while the whole `exports/` pack (203 files) does. That audit was taken at
`988fcb9` and predates the night wave and every artifact added since (Sections
5.23-5.36).

### 5.23 Page completeness and re-extraction

Across the 152 Leslau page extractions (3,391 entries, median 22 entries per
page), **18 pages are suspicious, 29 are for review and 105 are clean**
(`results/page_completeness.json`). The hard flags are 7 truncated last entries,
9 pages at least 2 headwords below the printed index and 4 headword mismatches;
7 pages end with a repeated entry. No page is empty and no entry lacks a
headword or a sense.

The 18 suspicious pages were then re-extracted: **69 vision jobs** (4
half-column crops for 17 pages, a full page for 143) (`docs/repage.md`). The
result was mostly negative: **3 pages improved (55, 65, 107), 13 got worse and 2
stayed the same**; index-matched rows fell from **345 to 284**, **139 old
headwords** have no counterpart in the new extraction against **95 recovered**,
and the net entry change is **-42** (`results/repage_report.json`). The crops
lose headwords at the top/bottom seams and lump several headwords into one
entry, so a count closer to the index is not a cleaner page. Only pages 55, 65
and 107 were worth adopting (they later were; Section 5.36); 118 and 142 are
neutral.

### 5.24 Index gap

The printed index has 3,142 lines, which collapse to **3,020 distinct
normalized headwords**; **231 are missing** from the dataset
(`results/index_gap.json`). Whole-book search classifies them as **156 spelling
variants, 10 index errors, 1 truly missing and 64 uncertain** (70 high, 78
medium, 83 low confidence). The single truly missing word is `kāngi`, page 101,
"an s-shaped hook of iron"; the closest dataset entry is `kāŋi` at 0.89, and a
proposed entry is recorded. The 64 uncertain rows are the review queue: each
keeps its best book and dataset candidates, and most look like OCR noise on one
or both sides. Nothing in the dataset was edited.

### 5.25 Backup diff and dataset gaps

The 89 pre-missing backup pages hold **1,953 entries** against **2,108** in the
current extractions. Every backup entry still exists in the current page
(**in_backup_only 0**), and 155 occurrences were added after the backup was
taken, so the backups are strict subsets and can restore nothing
(`results/backup_diff.json`, `docs/backup_diff.md`).

The 177 records that do not line up one-to-one with the dataset were then
reconciled against the whole 31,756-entry book: **12 absent headwords**, all
`merged_under_variant`, and **165 sense mismatches**, classified **117
superset, 47 reword (notation only), 1 subset and 0 contradictions**
(`results/dataset_gaps.json`, `docs/dataset_gaps.md`). Every absent headword
resolves to an existing entry, so nothing was lost; **12 `add_alias`
corrections are proposed (3 high, 9 medium confidence)** and were later applied
in the harari project (Section 5.36), not to this repo's dataset.
Two records deserve a human look: `mäčča` has its senses duplicated under
`(ta)mäčča` and `mēča`, and `wəy` "hot" was appended to the homonym `wāy`
"woe!, misery".

### 5.26 Live dictionary drift

The live payload at `dictionary.harar.dev` was fetched on 2026-12-15 and diffed
by id against the local dataset: **31,756 entries on both sides, 31,756 shared
ids, 0 only live, 0 only local, 0 headwords changed and 0 definitions changed**
(`results/live_dictionary_drift.json`). The files are not byte-identical
(different sha256, the same 13,775,097 bytes) only because JSON object key order
inside `indexes` differs; parsed content is equal (`docs/live_drift.md`). The
handoff figure of 31,628 entries is not reproducible from any current artifact
and is most likely a stale count. Nothing needs redeploying for entry content.

### 5.27 Parallel-pair review and flagcheck

The old audit flagged **604 rows = 302 unique pairs**. The review kept **16**,
dropped **286**, and proposed **0 fixes** and **0 uncertain** verdicts
(`results/pairs_review.json`). All **15 no-vowel flags were false** (`y` is a
vowel, or the gloss mixes Ethiopic with Latin) and the **1 single-char flag was
false** (`i` "yes" is a real headword). The **284 identical-sides** pairs are
genuine shared forms (loans or cognates), but they are dropped because an
identity pair carries no translation signal.

The stricter checker then examined the full pair universe: **155,580 seed rows**,
**80,436 pair rows**, **9,531 corpus rows** and **30,331 unique pairs** (13,320
Amharic, 10,358 Oromo, 6,653 English targets) (`results/flagcheck_report.json`).
It still flags 286 of the old 302, agrees that the other 16 are clean, and finds
**54 new suspicious pairs** the old audit missed: 12 identical sides, 11
unbalanced parentheses, 10 translation fragments, 5 garbled Harari sides, 4
mixed-script glosses, 4 extreme length ratios, 3 parenthetical identities, 3
markup glosses, 2 unattested Harari sides, 2 language-tag conflicts and 1
placeholder. A flag is a suspicion, not a verdict; no native speaker was
consulted and no model was used.

### 5.28 Translation core

`harari_ctx/translate.py` is the engine behind the Harari translation demo. It
is **not a trained MT system**: it does whole-context reasoning over the
unified lexicon (19,131 lexemes), the parallel corpus (27,483 pairs) and the
attested grammar reference (150 cells) (`docs/translate.md`). Directions are
`en-har`, `am-har` and `har-en`; `har-am` exists only as the round-trip leg of
`am-har`. Each request assembles a deterministic evidence packet - at most 40
matched lexemes, the top 12 nearest parallel examples by Jaccard overlap (never
padded with zero-overlap pairs), a grammar slice (pronoun table, up to 48
attested verb cells, the `-it / -t` feminine note) and a term-coverage figure -
then asks for a strict seven-field JSON answer. The reply is validated; one
repair request is allowed, and if both replies are invalid the engine returns an
explicit empty answer rather than a guess. A non-empty answer is translated back
for a round-trip chrF-like score, which is reported but not enforced. Published
confidence is computed from evidence (term coverage, round-trip, best example
score), not copied from the model; the model's own label is kept separately as
`model_confidence` (`docs/translate.md`).

The committed evaluation is `results/translate_eval.json`: an **offline stub
dry run** with `n = 20` `en-har` rows, because this environment has no
`SUBQ_API_KEY`. It exercises the pipeline but measures retrieval, not the
model:

| Metric | Value |
| --- | ---: |
| Rows run / with a translation / errors | 20 / 17 / 0 |
| Round-trip mean / median | 0.7084 / 0.8791 |
| Reference lexicon coverage mean / median | 1.0 / 1.0 |
| Headword hit rate | 0.8 |
| Confidence (high / medium / low) | 14 / 3 / 3 |

### 5.29 Translation app

`apps/translate/` is a fork of LibreTranslate at commit
`9ea7a9939fc60d329465ca49f7870123f0cc57d0` (2026-12-14, AGPL-3.0), vendored
under `apps/translate/upstream/` with no file edited. The Harari layer lives
outside `upstream/` in `apps/translate/harar_web/`: `backend.py` maps the
`en/am/har` codes to the engine directions and reshapes its result,
`feedback.py` validates `correct` / `suggest` / `decline` and appends to the
suggestion ledger, `service.py` holds HTTP-agnostic handlers for `/translate`,
`/feedback`, the LibreTranslate-compatible `/suggest` alias and language
discovery, `server.py` is a thin Flask adapter, and `web/` is the Harar UI
(`docs/translate_app.md`). The upstream Argos runtime is not used; the
LibreTranslate API contract is kept (`translatedText`, `alternatives`,
`detectedLanguage`) with a `harar` object carrying engine evidence.

The fork suite has **39 tests OK** (8 route tests skipped when Flask is absent;
all 39 pass with Flask present), and the engine suite is green (`STATE.json`
records 796 unit tests at the merged state). The app is **not publicly
deployed**: it needs a CI runner registration token, a tunnel route for
`translate.harar.dev`, `SUBQ_API_KEY` in a secret store, and a writable
persistent path for the feedback ledger (`docs/translate_app.md`).

### 5.30 MT baseline

`scripts/mt/` prepares Harari-to-X data from the leak-free upstream splits
(Harari always the source), with `har-en` and `har-am` by default. Counts:
train 17,508 (10,981 `har-am`, 6,527 `har-en`), dev 650, eval 642, total 18,800
(12,161 `har-am`, 6,639 `har-en`); the 9,521 `har-om` rows are dropped by
default (`docs/mt.md`). The default model is `google/mt5-small` with LoRA
(rank 16, alpha 32, `q`/`v`, learning rate 1e-3); `facebook/nllb-200-distilled-600M`
is the larger alternative, using Amharic as the source surrogate because Harari
is not an NLLB language. Neither model has meaningful Harari coverage: this is
fine-tuning, not zero-shot translation.

ChrF on the 642 eval rows (single reference, character order 6, beta 2):

| Run | ALL | har-am (583) | har-en (59) | Artifact |
| --- | ---: | ---: | ---: | --- |
| Narrow LoRA | **5.2423** | 5.0182 | 7.1308 | `results/mt_run1_eval.json` |
| Wide LoRA | **7.5698** | 7.5860 | 7.5479 | `results/mt_run2_wide_eval.json` |
| Wide LoRA, multi-reference | **8.0566** | - | - | `results/mt_eval_multiref.json` |
| Narrow LoRA, multi-reference | 5.5556 | - | - | `results/mt_eval_multiref.json` |

The multi-reference numbers re-score the **same predictions** against a reference
set (mean size 1.215; 78 rows gained extra references and 27 had no match). The
artifact's own caveat applies: the higher number is fairer, not evidence of a
better model, and nothing was retrained. The harness targets a free Colab T4;
no GPU is available in this environment, so the notebook is untested end to end
(`docs/mt.md`).

### 5.31 Retrieval baseline

`harari_ctx/retrieval.py` indexes all 19,131 lexemes under normalized Latin
(7,334 keys), canonical transliteration (9,305), Ge'ez (18,436) and Arabic
(6,986) forms, plus every sense gloss and variant. Lookup walks a fixed ladder -
exact Latin, canonical, script form, then bounded same-script edit distance -
and ranks candidates by sense count, never by the reference. On the same 642
eval rows at k=5 (`results/retrieval_eval.json`):

| Slice | Rows | Coverage | Top-1 | Top-5 | Retrieval chrF |
| --- | ---: | ---: | ---: | ---: | ---: |
| ALL | 642 | 1.000 | **0.9813** | **1.000** | **74.6824** |
| har-am | 583 | 1.000 | 0.9811 | 1.000 | 75.5474 |
| har-en | 59 | 1.000 | 0.9831 | 1.000 | 68.7531 |

The 12 top-1 misses are homograph ranking errors, and every intended gloss is in
the top-5. Coverage is 1.000 only because the eval entries are in the lexicon;
before parenthetical-variant expansion, 638 of 642 rows match their Ge'ez form
exactly (0.9938). The artifact is explicit that this is an upper bound for
covered words, not generalization: an unseen form returns no candidate, so OOV
coverage is 0 by construction. On these rows retrieval scores two orders of
magnitude above the neural word-glosser (chrF 74.68 against 5.24 / 7.57), which
is why the recommendation is to ship retrieval for covered words and keep MT
only for OOV forms, morphology the lexicon lacks, and context-dependent sense
selection (`docs/retrieval.md`).

### 5.32 Gloss cleaning

`harari_ctx/gloss_clean` proposes atomic references for the English glosses and
never rewrites the source dataset. It read **31,745 entries** and **32,823
definitions**, producing **38,043 atomic references** (**21,514 distinct**
normalized) (`results/clean_glosses.json`, `results/gloss_typos.json`):

| Count | Value |
| --- | ---: |
| Definitions with more than one reference | 3,622 |
| Entries with more than one reference | 3,550 |
| References flagged non-English | 20,951 (20,944 non-Latin script, 7 Latin only) |
| Entries flagged non-English | 19,465 |
| Parenthetical-only references / entries | 52 / 52 |
| Suspected typo tokens (definitions / entries) | 255 (238 / 238) |
| Definitions with no reference left | 15 |
| Separator or placeholder fragments dropped | 465 |
| Duplicate references dropped inside a definition | 2 |

Splitting is on comma, semicolon, slash and enumerating `or`, with parentheses
protected. Typo flags require rarity, no known-word explanation, and a close
same-initial neighbour. No English word list is installed here, so the known
dictionary is corpus-only and recall is limited; a flag is a suspicion, not a
correction (`docs/gloss_cleaning.md`).

### 5.33 Sentence alignment

`harari_ctx/sentalign` reads the whole text archive and recovers parallel pairs
the line miner cannot see. Over **92 files and 539,952 lines** it recognised
**44,998 bilingual sections** and emitted **26,642 pairs**: 15,735 Amharic,
10,481 Oromo and 426 English; 22,683 high, 3,952 medium and 7 low confidence.
It left **5,531 ambiguous blocks** unpaired, found 43 files with both sides and
49 monolingual files (`results/sentence_pairs.jsonl`,
`results/sentence_report.json`). Four strategies justify each pair: entry
dictionary blocks, phrasebook table columns, quote blocks with a shared anchor
or an explicit translation cue, and inline glosses (`docs/sentence_alignment.md`).
Deduplicated against existing sets, it reproduces 9,436 pairs (all Amharic,
mostly the Ritma dictionary) and contributes 426 English, 6,299 Amharic and
10,481 Oromo new pairs. Nothing is translated by a model and nothing is guessed;
the near-zero overlap with the 433 adjacency-based pairs is expected, because
those are line neighbours rather than translations.

### 5.34 Sentence splits and language/script tags

`data/mt_sent/` is the sentence-level replacement for the dictionary-word split
in `data/mt/` (`docs/sentence_splits.md`). From the 26,642 pairs: 7 low-confidence
rows dropped; the 2-40 token length rule keeps 9,240 (17,381 too short, 14 too
long); deduplication drops 0; containment drops 116 Harari sides that are
subsequences of longer kept pairs. The result is **9,124 rows in 6,018 groups**:

| Split | Rows | Groups | har-am | har-en | har-om | High | Medium |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| train | 8,202 | 5,416 | 5,942 | 312 | 1,948 | 5,519 | 2,683 |
| dev | 462 | 301 | 344 | 14 | 104 | 290 | 172 |
| eval | 460 | 301 | 328 | 20 | 112 | 308 | 152 |
| **total** | **9,124** | **6,018** | **6,614** | **346** | **2,164** | **6,117** | **3,007** |

The split is grouped by the first five normalized Harari tokens, 90/5/5 with
seed 1729. The manifest's leak check reports **0 cross-split duplicates** for
pairs, Harari sides and group keys (`passed: true`). Scripts are 9,007 Ethiopic
Harari, 84 Latin and 33 mixed.

`harari_ctx/langtag.py` then tags every pair (`docs/sent_tags.md`). Pass 1 over
all 26,642 rows gives target language `am` 15,468, `om` 3,193, `en` 342,
`other` 299 and `unknown` 7,340; Harari script style is 26,492 fidel,
101 latin_plain, 2 latin_academic and 47 mixed. The v2 lexicon pass re-tags
**only** the 7,340 unknown rows: **7,208 resolved** (7,199 Oromo, 8 other,
1 English) and **132 remain** (75 with no lexicon token, 57 with no margin).
The final distribution is `am` 15,468, `om` 10,392, `en` 343, `other` 307,
`unknown` 132 (`results/sent_tags_report_v2.json`). Calibrated against pass-1
labels, the v2 rule agrees on 0.784 of rows overall and 0.955 when it fires;
agreement is only 0.033 for pass 1's `other`, because its marker proxy over-calls
Amharic as Harari. Tags are heuristics, not gold. Tagging changes no split
membership: the split files keep identical SHA-256 hashes and the leak check
still passes.

### 5.35 Catalog 2026 acquisitions and material inventory

Six items were acquired in 2026; the source files stay in the private catalog and the public repo carries the summary `results/catalog_report.json`
(`docs/catalog_2026.md`). Text extraction used `pdftotext -layout` or an HTML
parser, with no vision model. The dumps total **903,157 chars / 23,095 lines**
(fidel 25,230, latin 521,244, arabic 11,007). Alignment produced **574
transliteration and 20 English pairs** (540 high, 54 medium):

| Item | Pages | Aligned pairs |
| --- | ---: | --- |
| `riddles_hibiri_wa_gibery.pdf` | 79 | 572 transliteration (523 high, 49 medium) |
| `harfi_kitab.pdf` | 119 | 0 (three separate script sections, not interleaved) |
| `2010_literature_of_harar.pdf` | 36 | 13 English (8 high, 5 medium) |
| `history_of_harar_and_harari.pdf` | 435 | 5 English (5 high) |
| `garad_wagner_1998_excerpt.pdf` | 11 | 0 (image-only, about 1 KB of cover text) |
| `hamzazafer_old_harari.html` | 1 | 2 transliteration + 2 English (4 high) |

The companion inventory, checked 2026-12-16 by filename, records 8 catalog items
already held and 10 still missing (`docs/material_inventory.md`). The most
valuable missing items are Cerulli 1936, Garad & Wagner 1998 and the school books
for parallel text, the school books and riddles for monolingual prose, and the
Harfi Kitab and riddles for script triples. Matching is heuristic - "held"
means a file with that title/author is present, not that its text was extracted -
and the pasted catalog lost its URLs, so acquisition needs the original
document or an exact-title search.

### 5.36 Staged adoption build

Before anything was applied to the harari project, the real dictionary build was
run on a throwaway copy with the three reconciled pages, then with the alias
patch (`results/adoption_stage.json`, `docs/adoption_stage.md`):

| Metric | Baseline | After pages | After aliases |
| --- | ---: | ---: | ---: |
| Unique entries | 31,756 | 31,745 | 31,745 |
| Duplicate ids | 0 | 0 | 0 |
| Printed-index covered forms | 2,917 / 3,141 (0.928685) | 2,918 / 3,141 (0.929004) | **2,921 / 3,141 (0.929959)** |
| Dataset lookup forms | 19,264 | 19,251 | - |
| `by_headword_normalized` keys | 18,972 | 18,961 | 18,961 |

Per page, index-matched headwords rose 15 to 16 on page 55, 14 to 15 on page 65
and 14 to 15 on page 107. The alias patch added all 12 records (17
`by_alias_normalized` keys, 6 documented collisions) and coverage gained `guh`,
`sabaha` and `taqlaqala`. The build then really was applied in the harari
project: three pages, 12 aliases and 572 parallel-pair positions, rebuilt at
31,745 entries with 0 duplicate ids, index coverage 0.929959 and 35 engine tests
OK (`STATE.json`). It is **not pushed and not deployed**, and the alias index is
still a post-build data patch that the next build overwrites
(`docs/adoption_stage.md`).

---

## 6. Evaluation

All evaluation here is what the workers actually measured, with their own
caveats.

### 6.1 Cross-source agreement

From 3,443 candidate pairs (seed 1963, cap 400), 400 pairs of a non-Leslau entry
and the Leslau entry for the same normalized headword were judged
(`results/cross_source_eval.json`). Verdicts: **agree 284, partial 58, conflict
46, insufficient 12**. Per source:

| Source | Pairs | Agree rate | Compatible rate | Conflict rate |
| --- | ---: | ---: | ---: | ---: |
| Harari-Amharic dictionary | 100 | 0.80 | **0.93** | 0.01 |
| Ritma Academy trilingual | 101 | 0.7822 | **0.8911** | 0.0792 |
| Gey Sinan | 101 | 0.7525 | **0.8119** | 0.1782 |
| Glosbe | 89 | 0.5393 | **0.809** | 0.1685 |
| Corpus-attested | 9 | 0.1111 | 0.5556 | 0.4444 |

The same 400 pairs were judged a second time from an evidence-only view
(`results/cross_source_eval_consolidated.json`, `docs/eval_consistency.md`).
The two passes agree exactly on **351 of 400 (87.75%)**, agree on
compatible-versus-conflict for **377 of 385 (97.92%)** comparable pairs, and
agree when collapsed to compatible/conflict/insufficient for **380 of 400
(95.00%)**. The consolidated verdicts are **260 agree, 77 partial, 49 conflict,
14 insufficient**, with a compatible rate of **0.8731** - lower than either pass
(0.8814, 0.8909) because disagreements are pushed to the stricter verdict. Per
source, exact stability is 0.9604 Gey Sinan, 0.8539 Glosbe, 0.8416 Ritma,
0.8500 Harari-Amharic and 0.8889 corpus-attested (9 pairs, too small to quote).
The agree/partial boundary is the noisy one: 29 of the 49 flips (59%) are there,
so per-source `agree` versus `partial` should not be quoted. Five rows were
briefly previewed during setup; the other 395 were judged blind.

Caveat, recorded by the worker: this is a **model judge, not a human gold
standard**, with no inter-annotator agreement; headword pairing is
spelling-based after normalization; the sample is capped and balanced, not
proportional; and Leslau is the reference, so the verdict measures agreement
with Leslau, not objective truth (`docs/evaluation.md`).

### 6.2 Verification precision

Overall **0.6901** over 129 claims, from 49 verified, 22 rejected and 58
undecided (`results/verification_report.json`).
Because 58 claims were undecided, the number is precision over decided claims,
and the cross-script figure (0.25) is the honest low point.

### 6.3 Holdout and gold accuracies

| Test | n | Result | Artifact |
| --- | ---: | --- | --- |
| Ge'ez → Arabic, skeleton | 1,715 | **86.01%** (exact 68.63%) | `results/arabic_derivation.json` |
| Ge'ez → Arabic, high-confidence subset | 1,529 | 90.58% skeleton | `results/arabic_derivation.json` |
| Ge'ez → Arabic, low-confidence subset | 186 | 48.39% skeleton | `results/arabic_derivation.json` |
| Latin → Arabic, skeleton | 1,774 | **81.68%** (exact 68.55%; before 38.9% / 30.95%) | `results/arabic_derivation_v2.json` |
| Ge'ez script agreement | 8,850 | 66.79% | `results/script_alignment_v2.json` |
| Gey Sinan Ethiopic phrase generation | 30 | 1 exact (3.3%) | `results/gey_sinan_script_eval.json` |
| Gey Sinan Arabic phrase generation | 8 | 0 exact (0%) | `results/gey_sinan_script_eval.json` |

The Gey Sinan rates are **indicative only**: 30 and 8 phrases is a very small
gold set (one phrase is 3.3% of the Ethiopic rate), the Latin omits length marks
the TECkit map expects, and the Arabic map is incomplete upstream.

### 6.4 MT, retrieval and the translation engine

| Test | n | Result | Artifact |
| --- | ---: | --- | --- |
| MT, narrow LoRA, chrF | 642 | **5.2423** (har-am 5.0182, har-en 7.1308) | `results/mt_run1_eval.json` |
| MT, wide LoRA, chrF | 642 | **7.5698** (har-am 7.5860, har-en 7.5479) | `results/mt_run2_wide_eval.json` |
| MT, wide LoRA, multi-reference chrF | 642 | **8.0566** (same predictions; optimistic re-score) | `results/mt_eval_multiref.json` |
| Retrieval, top-1 / top-5 hit | 642 | **0.9813 / 1.000** on covered words | `results/retrieval_eval.json` |
| Retrieval, chrF | 642 | **74.6824** | `results/retrieval_eval.json` |
| Translation engine, offline stub | 20 | round-trip mean 0.7084, headword hit 0.8 | `results/translate_eval.json` |

None of these is a human judgement. ChrF is a single-reference string metric and
the MT eval is small (`har-en` is 59 rows), so a few points are noise; the
retrieval score is an upper bound because the eval rows are in the lexicon; and
the translation-engine number is from a stub, not the model.

### 6.5 Sentence-split integrity

The sentence split is the one new data product with a mechanical check: its
group-aware 90/5/5 assignment reports **0 cross-split normalized duplicates** for
pairs, Harari sides and group keys, with `passed: true`
(`data/mt_sent/manifest.json`). That proves exact normalized duplicates are
disjoint; it does not prove two paraphrases of one source are. Tagging leaves
membership unchanged (identical file hashes), so the tag distributions are
descriptive, not a re-split (`docs/sent_tags.md`).

### 6.1-bis What the evaluation does not cover

There is no human gold sample yet. `GRANDPLAN.md` Phase 7 asks for 200 entries
checked by hand, and that has not been done. No headword-canonicalization
accuracy, duplicate-merge precision or morphology-agreement number against
human labels exists, and this report does not invent one.

---

## 7. Data products

What exists today and how to use it:

- **`results/lexicon_v1.json`** - the unified lexicon, one record per
  normalized headword, with senses, variants, scripts, POS and provenance
  (schema in `docs/lexicon_schema.md`). This is the authoritative linguistic
  artifact.
- **`data/derived/dataset_v2.json`** - the write-back edition: same lexemes with
  elected headwords, elected POS (or a flag), script forms and high-confidence
  derived Arabic. Every source entry id is accounted for
  (`results/writeback_diff.json`).
- **`exports/`** - the consumer projection: `lexicon.jsonl`, `lexicon.jsonld`,
  `splits/{dev,eval}.jsonl`, `dataset_card.md`, and `api/` with `index.json`,
  per-letter chunks and `serve.py`. Regenerate with
  `python3 -m harari_ctx.exports`; serve with
  `python3 exports/api/serve.py --port 8000` (`docs/exports.md`).
- **`data/mt_sent/`** - the sentence-level MT split (9,124 rows: train/dev/eval
  `src`, `tgt`, `direction` and `manifest.json` with per-split tags, hashes and
  the leak check). It replaces `data/mt/` for sentence training
  (`docs/sentence_splits.md`).
- **`apps/translate/` and `harari_ctx/translate.py`** - the whole-context
  translation engine and its LibreTranslate fork (routes `/translate`,
  `/feedback`, `/suggest`, `/health`), with the Harar UI. Not deployed
  (`docs/translate.md`, `docs/translate_app.md`).
- **`results/sentence_pairs.jsonl`** - 26,642 sentence-aligned Harari pairs,
  and **`results/clean_glosses.json`** - 38,043 atomic gloss references with
  review flags, plus `results/gloss_typos.json`.
- **`results/retrieval_eval.json`** - the lexicon retrieval baseline that should
  ship for covered words; **`results/catalog_report.json`** - the catalog 2026
  summary (the source texts stay private).
- **`proposals/corpus-integration/`** - a design-only proposal to add the
  lexicon and its review queue to corpus.harar.dev: a Prisma schema patch,
  migration SQL, a stdlib importer and tests. Nothing was applied; the 8 open
  questions are in Section 9.1 (`proposals/corpus-integration/DESIGN.md`).
- **`REPRODUCIBILITY.md`** - the artifact audit in Section 5.22, with the
  machine-readable form in `results/reproducibility.json`.
- **Supporting corpora** - `results/parallel_corpus.jsonl` (27,483 pairs),
  `results/example_bank.jsonl` (22,248 examples), `results/hararibooks_harari.jsonl`
  (25,251 mined lines), `results/concordance.jsonl` (18,725 attested lexemes).
- **Graph and links** - `results/etymology_graph.json`,
  `results/cognate_links.jsonl`, `results/dangling_resolution.json`.

Exports are projections: `dataset_v2.json` wins if an export disagrees.
Upstream dictionaries and corpora keep their own licenses even though the code
is MIT.

---

## 8. Limitations

This is a machine-built resource with real gaps. The honest list:

- **Model-judged where humans were absent.** Sense adjudication (25/25), the
  cross-source evaluation (400 pairs), the global audit, the reconciliation and
  the script-conflict passes (1,188 items) are model judgements verified only
  where code could check them. The cross-source judge and the script passes
  have no inter-annotator agreement.
- **Small gold sets.** The Gey Sinan script test has 30 Ethiopic and 8 Arabic
  phrases; the corpus-attested agreement row has n=9. These are indicative
  only.
- **Moderate verification precision.** Overall 0.6901, and cross-script claims
  verified at only 0.25. 58 of 129 claims were undecidable.
- **Heuristics throughout.** Segmentation uses longest-base-first; affix
  inventory tiers measure productivity, not meaning; language detection in the
  archive is a vote; adjacency-based parallel pairs are hints, not alignment.
- **OCR noise is inherited.** Page extractions contain fused words, wrong
  characters and missing diacritics; the pipeline preserves them and marks
  confidence rather than repairing them.
- **The Arabic map is incomplete.** The upstream TECkit map has 0 single-letter
  rules; derived Arabic is a proposal from an empirical table (86.01% skeleton
  holdout), never an attestation. Latin→Arabic improved from 38.9% to 81.68%
  skeleton in v2 but is still a proposal; short vowels are mostly unwritten, so
  exact match is limited by vowel letters.
- **Scripts are adjudicated, not verified.** The two passes agree on only 45.5%
  of 1,188 items (Arabic 39.8%), both come from the same model family, and the
  consolidated `high` label only means both passes chose a form. 1,035 items
  still need a human, and the decisions are not yet folded into `dataset_v2` or
  the exports.
- **Reproducibility is partial.** 35 of 248 artifacts need the SubQ API,
  network or data outside the repo, so they are records of a run rather than
  computed output; at the audited commit only 6 of the 44 `results/` files
  regenerate from the repo alone. The audit predates the night wave and every
  artifact added after it (Sections 5.23-5.36).
- **Re-extraction is judged against the index, not the scan.** The repage check
  compares counts and index coverage, and only 3 of 18 pages improved
  (`results/repage_report.json`); a page can score better while losing real
  headwords at a crop seam.
- **Index-gap verdicts are heuristic.** 64 of the 231 missing index headwords
  are uncertain, because OCR noise on both the index and the page can make one
  word look like two (`results/index_gap.json`).
- **Pair flags are suspicions.** The parallel-pair review and flagcheck use
  dictionary attestation, script and string rules, not a native speaker
  (`results/pairs_review.json`, `results/flagcheck_report.json`).
- **Live drift is a snapshot.** It compares the live payload with the local file
  on 2026-12-15; it says nothing about later deployments
  (`results/live_dictionary_drift.json`).
- **Script keying is lossy.** Lexemes are keyed by normalized spelling, so a
  Latin and a Ge'ez spelling of one word remain different lexemes; the Ge'ez
  fidel are homographic and short forms are shared by many lexemes.
- **Under-merging is deliberate.** Length, ä and the epenthetic vowel are not
  merged, so some true duplicates stay apart; the one lossy merge (`c -> č`)
  produces 15 suspicious collapses.
- **Sparse morphology.** 15,969 of 16,108 annotated entries are low
  confidence, and 15,648 entries are still pending.
- **POS is voted, not analysed.** 144 of 161 conflicts are ties resolved by
  taxonomy order, not by a majority.
- **No homograph split.** `dataset_v2` keeps `entries_split = 0`: conflicts are
  flagged for a curator instead of inventing word boundaries.
- **The split is random by id**, not stratified, and is suitable for smoke
  evaluation, not as a linguistic benchmark.
- **MT is weak and barely sampled.** ChrF is 5.24 narrow and 7.57 wide on 642
  rows, with only 59 `har-en` rows; the multi-reference 8.06 is an optimistic
  re-score of the same predictions. The notebook has not been run end to end on
  a GPU here (`docs/mt.md`).
- **Retrieval is an upper bound, not generalization.** The eval rows come from
  the dictionary that built the lexicon, so coverage is 1.0 by construction;
  unseen forms get no candidate. The hit rule is lenient (one shared token), and
  homograph ranking is a sense-count heuristic (`docs/retrieval.md`).
- **The translation engine is in-context reasoning, not a trained MT system.**
  Its committed evaluation is an offline stub with 20 rows and no API key, so it
  measures retrieval quality, not model output. Round-trip similarity measures
  consistency, not correctness, and confidence is a documented heuristic
  (`docs/translate.md`).
- **Sentence alignment is structural and heuristic.** Language identification
  inside the Ethiopic script confuses Harari and Amharic, cue detection is
  literal, table alignment needs preserved column spacing, and 3,007 of the
  9,124 split rows are medium-confidence, not human-verified
  (`docs/sentence_alignment.md`, `docs/sentence_splits.md`).
- **Language tags are heuristics, not gold.** The v2 lexicon pass agrees with
  pass 1 on 0.784 of rows overall; agreement for pass 1's `other` label is
  0.033, and 132 rows stay `unknown` (`docs/sent_tags.md`).
- **Gloss cleaning is a proposal.** It never rewrites the dataset, no English
  word list is installed here (typo recall is limited to corpus words), and
  non-English detection is script-based; all 255 typo flags and 20,951
  non-English references need review (`docs/gloss_cleaning.md`).
- **Catalog pairs are few and the matching is by filename.** Only 20 English
  pairs came from the 2026 catalog, one of six items is image-only, and the
  material inventory's "held" means a matching file exists, not that its text was
  extracted (`docs/catalog_2026.md`, `docs/material_inventory.md`).
- **Adoption is not deployment.** The harari project was rebuilt at 31,745
  entries but the changes are not pushed or deployed, and the alias index is a
  post-build patch (`STATE.json`, `docs/adoption_stage.md`).
- **"8 sources" is a project-level description.** The exact per-source entry
  counts are not in this report because no artifact in the worktree records
  them; only the 189 source labels and the merged total are measured.

---

## 9. Open questions and decisions needed

Refreshed from `STATE.json` (updated 2026-12-16T04:35Z). These are unresolved
decisions for the project owner, not numbers this report can settle.

### 9.1 Corpus integration (8 questions)

`proposals/corpus-integration/DESIGN.md` is design only: no database writes and
no changes to the corpus repository. A dry run over `exports/lexicon.jsonl`
shapes 19,131 lexemes, 23,350 senses, 36,860 attested and 9,884 derived forms,
and would open 145 POS plus 1,288 script review tasks. The corpus repo already
carries a different seed lexicon (23,293 clusters from 31,387 entries), and its
Amharic/English housekeeping is separate: 3,026 seed rows and 1,502 live
database rows were archived, not deleted (`STATE.json`). The 8 questions, as
recorded:

1. **Which lexicon is canonical?** Replace that seed with the 19,131 unified
   export, or keep both with different roles?
2. **Should reviews of lexeme flags earn points?** The design reuses
   `REVIEW_GIVEN` and adds `PointEvent.lexemeReviewTaskId`; if the ledger must
   stay untouched, reviewers get no points and the column is dropped.
3. **Who may review?** Contribution review has a tier gate; script conflicts
   may need a linguist role rather than a points tier.
4. **Enrich POS payloads from `dataset_v2.json`?** The export drops
   `pos_candidates`, so a reviewer sees only "no majority".
5. **Public or authenticated lookup?** `/api/lexemes` is proposed public at
   600/hour; link and review endpoints are authenticated.
6. **Child-row pruning on re-import?** v1 is upsert-only; is a `--prune` or a
   "retire batch" operation needed before the next export?
7. **Contribution → lexeme matching policy.** Exact/normalized matching is
   deterministic; fuzzy matching needs a threshold and a review budget (the
   proposed default queues everything at or below 0.8).
8. **Pre-annotate script tasks?** The proposal was written when
   `results/script_conflict_adjudication.json` was absent from that checkout, so
   no adjudicated decision is imported. It has since landed (Section 5.3);
   should script tasks start pre-annotated?

### 9.2 Script review queue

The consolidation leaves **1,035 of 1,188** script-conflict items for a human
(`docs/script_review.md`), each with candidates, counts, scores and both model
evidences; a review tool exists (`docs/script_review.html` plus
`harari_ctx/review_apply.py`, `STATE.json`). A `review` decision is a success of
the evidence rule - the pipeline does not force a guess - but those forms are not
canonical until someone decides. The adjudicated forms are not yet consumed by
the write-back or export modules, so `dataset_v2.json` and `exports/` still carry
the pre-adjudication script forms and conflict flags.

### 9.3 Contest submission (done)

The Contextmaxxing entry is done and is not an open question: `SUBMISSION.md`
records the public repo (github.com/axialhash/harari-context-engine), the X post
published from Ash's account on 2026-12-15, and the entry form submitted the
same day; `STATE.json` lists it under `done_recently`. The project's priority
note still says the contest is optional and must not steer engineering
decisions.

### 9.4 Human gold sample

The 200-entry hand check from Phase 7 is still owed. Without it there is no
headword-canonicalization accuracy, duplicate-merge precision or
morphology-agreement number against human labels (Section 6.1-bis, Section 8).

### 9.5 Archive restore

`STATE.json` records an archive restore in the harari project as blocked on
Ash: **8,483 archived rows** were judged Harari or mixed, and whether to restore
them is the owner's call. The scanned-books language check that informs this is
still running (about 4,700 rows to go at roughly 3 rows/min, `STATE.json`).

### 9.6 Adoption, deployment and review follow-ups

The night-wave proposals were adopted in the harari project: three reconciled
pages (55, 65, 107), 12 alias records and 572 parallel-pair positions, rebuilt
at **31,745 entries** with 0 duplicate ids, index coverage **0.929959** and 35
engine tests OK (`results/adoption_stage.json`, `STATE.json`). They are **not
pushed and not deployed**. Still open: push/deploy the adopted changes; review
the **64 uncertain index-gap rows** (`results/index_gap.json`); ingest the
friends' teaching chat into the harari project; and work or accept the script
queue (Section 9.2).

### 9.7 Material acquisitions

The inventory lists 10 catalog items still missing (`docs/material_inventory.md`).
The highest-value are Cerulli 1936, Garad & Wagner 1998 and the school books for
parallel text, and the riddle collection and Harfi Kitab for script triples.
Acquisition is blocked by a catalog that lost its URLs and by unresolved rights;
anything acquired stays in the private harari project, with only derived
analysis in the public repo.

## 10. Future work

The plan still owes, from `STATE.json`, `QUEUE.md` and `GRANDPLAN.md`:

1. **Push and deploy the adopted changes.** The harari project rebuild is done
   locally; deployment is not (`STATE.json`).
2. **Script review write-back.** 1,035 items are in the human queue; a curator
   must work them (or accept the 153 automatic decisions), and a later
   write-back should carry the result into `dataset_v2` and the exports.
3. **Human gold sample.** 200 entries checked by hand (or against Leslau page
   text) to measure headword-canonicalization accuracy, duplicate-merge
   precision and morphology agreement (Phase 7, not done).
4. **Curator review of flags.** 145 POS conflicts, the 1,035 script items, 5,404
   suspicious lemma links, 255 gloss typo flags and the 20,951 non-English gloss
   references await a human.
5. **Corpus integration.** The design is written; applying it needs Ash's
   go-ahead for the Harar project and answers to the 8 questions in Section 9.1.
6. **Sentence-level MT.** Train and evaluate on `data/mt_sent/` (9,124 leak-free
   rows) rather than the dictionary-word split; keep retrieval as the shipped
   word-glosser for covered forms and use the neural model only for OOV or
   context-dependent cases (`docs/retrieval.md`, `docs/sentence_splits.md`).
7. **Deploy the translation app.** `translate.harar.dev` needs a CI runner token,
   a tunnel route, `SUBQ_API_KEY` and a persistent ledger path
   (`docs/translate_app.md`).
8. **Material acquisitions.** Acquire and process the missing catalog items,
   starting with the parallel-text sources (Section 9.7).
9. **Arabic mapping.** Improve on the truncated upstream map; the empirical
   table is a stopgap, and Latin→Arabic is 81.68% skeleton after v2 but still a
   proposal.
10. **Index-gap review.** 64 missing index headwords are uncertain; each has
    candidates and often a book quote, so a human can decide them faster than by
    re-reading the book (`results/index_gap.json`).

The project's own yardstick, recorded in `STATE.json`, is not the contest but
whether the Harari lexicon becomes "more correct, more complete, more usable".

---

## 11. Appendix: artifact index

Artifact → what it measures → headline number.

| Artifact | Measures | Headline |
| --- | --- | --- |
| `results/run_metadata.json` | whole-book audit run | 834,647 prompt tokens, 203.6 s |
| `results/global_audit.json` | whole-book findings | 30 dangling refs, 30 headword groups, 20 cognate mismatches |
| `results/reconcile_metadata.json` | whole-dataset run | 2,332,271 chars, 1,536,188 prompt tokens, 185.6 s |
| `results/dataset_reconcile.json` | cross-source reconciliation | 23 script conflicts, 24 duplicate/split clusters |
| `results/verification_report.json` | mechanical check of model claims | precision 0.6901 (49 verified / 71 decided of 129) |
| `results/script_alignment_v2.json` | Latin→Ge'ez agreement | 66.79% (5,911/8,850), up from 43.17% |
| `results/script_conflict_adjudication.json` | script-conflict pass 1 | 1,288 lexemes, 1,188 asked, 0 unresolved |
| `results/script_adjudication_crosscheck.json` | independent second pass | 45.5% agreement (Ge'ez 60.5%, Arabic 39.8%) |
| `results/script_conflict_final.json` | deterministic consolidation | 153 auto-decided, 1,035 sent to review |
| `results/arabic_derivation.json` | Ge'ez→Arabic holdout | 86.01% skeleton, 68.63% exact (n=1,715) |
| `results/arabic_derivation_v2.json` | Latin→Arabic holdout | 81.68% skeleton / 68.55% exact / CER 0.1246 (n=1,774), from 38.9 / 30.95 / 0.2847 |
| `results/translit_collapse.json` | canonicalization | 21,159 raw → 21,105 canonical (54 collapsed) |
| `results/phonology.json` | phoneme inventory | 34 consonants, 6 vowels, 79 gemination pairs |
| `results/morph_report.json` | morphology annotation | 16,108 entries, 167 fields |
| `results/lemma_report.json` | curated lemma links | 933 links (107 high) |
| `results/token_segmentation.json` | affix segmentation | coverage 57.2% → 69.2%, 146 admitted affixes |
| `results/lemma_seg_report.json` | lemma links from segmentation | 9,093 new links, 10,026 merged |
| `results/concordance_report.json` | running-text attestation | 18,725 / 19,131 lexemes attested, 57.17% token coverage |
| `results/sense_clusters.json` | sense clustering | 23,350 clusters, 25 needing adjudication |
| `results/sense_adjudication.json` | Savant sense verdicts | 25 MERGE / 0 SPLIT / 0 KEEP |
| `results/lexicon_v1.json` | unified lexicon | 19,131 lexemes, 23,350 senses, 9,367 merges |
| `results/pos_normalization.json` | POS taxonomy | 58 labels, 161 conflicts (17 resolved, 144 flagged) |
| `results/cognate_report.json` | cognate linking | 14,928 links, 2,010 lexemes with etymology |
| `results/etymology_graph.json` | reference graph | 40,982 nodes, 27,087 edges, 867 dangling |
| `results/dangling_resolution.json` | dangling reference repair | 94 resolved, 766 absent, 7 ambiguous |
| `results/writeback_diff.json` | lexicon v1 → dataset v2 | 19,131 lexemes, 0 dropped/split/duplicated |
| `data/derived/dataset_v2.json` | derived dataset | 9,884 derived Arabic forms, 8 invariants pass |
| `results/parallel_report.json` | parallel alignment | 27,483 pairs (14,183 en / 13,300 am) |
| `results/example_report.json` | example bank | 22,248 unique examples, 18,899 lexemes matched |
| `results/hararibooks_report.json` | archive mining | 346,297 lines, 25,251 Harari records, 433 pairs |
| `results/community_forms_report.json` | community intake | 88 attested, 16 agree / 71 new / 1 conflict |
| `results/gey_sinan_script_eval.json` | Gey Sinan diff and gold test | 54 missing headwords; Ethiopic exact 1/30 |
| `results/cross_source_eval.json` | cross-source agreement | 400 pairs: 284 agree, 58 partial, 46 conflict |
| `results/cross_source_eval_consolidated.json` | two-pass verdict stability | 87.75% exact (351/400), 97.92% compatible-vs-conflict (377/385) |
| `results/page_completeness.json` | page extraction completeness | 152 pages: 18 suspicious, 29 review, 105 ok |
| `results/repage_report.json` | re-extraction of the 18 suspicious pages | 3 improved, 13 worse, 2 same; adopt 55, 65, 107 |
| `results/index_gap.json` | printed index vs dataset | 231 missing: 156 variants, 10 errors, 1 truly missing, 64 uncertain |
| `results/backup_diff.json` | backup pages vs current extractions | 89 pages; 1,953 backup entries all in current; 0 backup-only |
| `results/dataset_gaps.json` | absent headwords and sense mismatches | 12 variants; 165 mismatches, 0 contradictions; 12 alias proposals |
| `results/live_dictionary_drift.json` | live vs local dataset | 31,756 entries, 0 drift |
| `results/pairs_review.json` | flagged parallel-pair review | 302 pairs: 16 keep, 286 drop, 0 fix |
| `results/flagcheck_report.json` | stricter pair checker | 30,331 pairs; 54 new suspicious pairs |
| `results/translate_eval.json` | translation engine, offline stub | n=20; round-trip 0.7084 mean; headword hit 0.8 |
| `results/mt_run1_eval.json` | MT narrow LoRA | chrF 5.2423 (har-am 5.0182, har-en 7.1308), n=642 |
| `results/mt_run2_wide_eval.json` | MT wide LoRA | chrF 7.5698 (har-am 7.5860, har-en 7.5479), n=642 |
| `results/mt_eval_multiref.json` | MT multi-reference re-score | wide 8.0566 (+0.4868), narrow 5.5556 (+0.3133) |
| `results/retrieval_eval.json` | lexicon retrieval baseline | top-1 0.9813, top-5 1.000, chrF 74.6824, n=642 |
| `results/clean_glosses.json` | atomic gloss references | 38,043 references, 21,514 distinct, 31,745 entries |
| `results/gloss_typos.json` | gloss typo flags | 255 flagged tokens in 238 definitions |
| `results/sentence_pairs.jsonl` | sentence alignment | 26,642 pairs (15,735 am, 10,481 om, 426 en) |
| `results/sentence_report.json` | sentence alignment detail | 92 files, 539,952 lines, 5,531 ambiguous blocks |
| `data/mt_sent/manifest.json` | sentence MT splits | 9,124 rows / 6,018 groups; leak check passed |
| `results/sent_tags_report.json` | pass-1 language/script tags | 26,642 rows; 7,340 unknown, 26,492 fidel |
| `results/sent_tags_report_v2.json` | lexicon-pass re-tagging | 7,208 resolved, 132 unknown; split unchanged |
| `results/catalog_report.json` | catalog 2026 summary | 903,157 chars; 574 translit + 20 en pairs |
| `results/adoption_stage.json` | staged adoption build | 31,745 entries; index coverage 0.929959 with aliases |
| `exports/dataset_card.md` | export products | 19,131 lexemes; 10,026 lemma links; 196 API chunks |
| `results/reproducibility.json` | artifact audit | 248 artifacts: 209 identical, 35 not reproducible offline, 4 no generator, 0 different |
| `proposals/corpus-integration/DESIGN.md` | corpus.harar.dev integration | design only; 8 open questions |
