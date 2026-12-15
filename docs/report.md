# The Harari Context Engine: whole-corpus curation for an endangered language

Technical report of the harar.dev digitization pipeline. Every number below is
read from a named artifact in `results/`, `exports/` or `data/derived/`; where a
number is uncertain the artifact's own caveat is repeated.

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
cross-source agreement evaluation on a 400-pair sample, and a Ge'ez-to-Arabic
derivation holdout at 86.0% consonant-skeleton accuracy. Every result is
reported with its caveats: much of the work is model-judged or rests on small
gold sets, and Sections 6 and 8 say exactly where.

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

The page extractions and the merged dataset overlap; the graph stage merges edges
by `(source, target, type)` so a citation seen twice appears once with two
locators (`docs/etymology_graph.md`).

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
2. **Extract and mine**: pages, the text archive, parallel texts, community
   forms.
3. **Ask globally** with Savant: whole-book audit, whole-dataset
   reconciliation, sense adjudication.
4. **Verify** every model claim against the full inventory
   (`harari_ctx/verify.py`).
5. **Cluster and unify** senses, POS, scripts and headwords into
   `lexicon_v1.json`.
6. **Write back** to a derived dataset (`dataset_v2.json`) with invariants that
   must pass before anything is written.
7. **Project** into exports and an API.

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

### 5.4 Arabic derivation

Because the upstream Arabic map is truncated, the Ge'ez-to-Arabic table is
learned from the **8,854 Ge'ez+Arabic pairs** with an IBM model-1 style EM
alignment (8 iterations) (`results/arabic_derivation.json`,
`docs/arabic.md`). On a deterministic holdout (7,139 train / **1,715 test**):

| Direction | Exact | Consonant skeleton | CER |
| --- | ---: | ---: | ---: |
| Ge'ez → Arabic | **68.63%** | **86.01%** | 0.0945 |
| Latin → Arabic | 30.95% | 38.9% | 0.2847 |

High-confidence Ge'ez→Arabic predictions reach **90.58%** skeleton accuracy on
1,529 holdout entries, low-confidence ones only **48.39%** on 186. Of the 22,893
entries missing Arabic, **21,826 are mappable**, **18,243 at high confidence**
and 3,583 low (`results/arabic_derivation.json`).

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
Ge'ez 98 resolved / 1,011 flagged of 1,109; Arabic 108 / 1,180 of 1,288. POS:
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
| `exports/api/` | 196 chunks plus a read-only `serve.py` (`/lookup`, `/lexeme/<id>`) |

The dataset card records 18,725 lexemes with concordance (101,839 tokens over
94,506 lines), 10,026 lemma links attached to 3,144 lexemes, and POS status
15,227 single / 16 resolved / 145 flagged / 3,743 none
(`exports/dataset_card.md`).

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
| Latin → Arabic, skeleton | 1,774 | 38.9% (exact 30.95%) | `results/arabic_derivation.json` |
| Ge'ez script agreement | 8,850 | 66.79% | `results/script_alignment_v2.json` |
| Gey Sinan Ethiopic phrase generation | 30 | 1 exact (3.3%) | `results/gey_sinan_script_eval.json` |
| Gey Sinan Arabic phrase generation | 8 | 0 exact (0%) | `results/gey_sinan_script_eval.json` |

The Gey Sinan rates are **indicative only**: 30 and 8 phrases is a very small
gold set (one phrase is 3.3% of the Ethiopic rate), the Latin omits length marks
the TECkit map expects, and the Arabic map is incomplete upstream.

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
  cross-source evaluation (400 pairs), the global audit and the reconciliation
  are Savant judgements verified only where code could check them. The
  cross-source judge has no inter-annotator agreement.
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
  holdout), never an attestation. Latin→Arabic is much weaker (38.9%).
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
- **"8 sources" is a project-level description.** The exact per-source entry
  counts are not in this report because no artifact in the worktree records
  them; only the 189 source labels and the merged total are measured.

---

## 9. Future work

The plan still owes, from `GRANDPLAN.md` and `QUEUE.md`:

1. **Script-conflict adjudication (H2).** A worker was assigned to produce
   `results/script_conflict_adjudication.json`; it is listed as running in
   `STATE.json` and has no merged artifact here.
2. **Human gold sample.** 200 entries checked by hand (or against Leslau page
   text) to measure headword-canonicalization accuracy, duplicate-merge
   precision and morphology agreement (Phase 7, not done).
3. **Curator review of flags.** 145 POS conflicts, 1,011 Ge'ez and 1,180 Arabic
   script conflicts, and 5,404 suspicious lemma links await a human.
4. **Arabic mapping.** Improve on the truncated upstream map; the empirical
   table is a stopgap, and Latin→Arabic is still weak.
5. **Corpus integration.** Feed the review queue and exports into
   corpus.harar.dev; this is blocked on a go-ahead for the Harar project from
   Ash (`STATE.json`).
6. **Contest submission.** X post and entry form, blocked on Ash (credentials).
7. **Spectrogram round** on the mined `hararibooks` output once the mining
   lands.
8. **More parallel and community data**, since the corpus is lexicographic and
   example-based rather than narrative-aligned, and the community material is
   colloquial chat.

The project's own yardstick, recorded in `STATE.json`, is not the contest but
whether the Harari lexicon becomes "more correct, more complete, more usable".

---

## 10. Appendix: artifact index

Artifact → what it measures → headline number.

| Artifact | Measures | Headline |
| --- | --- | --- |
| `results/run_metadata.json` | whole-book audit run | 834,647 prompt tokens, 203.6 s |
| `results/global_audit.json` | whole-book findings | 30 dangling refs, 30 headword groups, 20 cognate mismatches |
| `results/reconcile_metadata.json` | whole-dataset run | 2,332,271 chars, 1,536,188 prompt tokens, 185.6 s |
| `results/dataset_reconcile.json` | cross-source reconciliation | 23 script conflicts, 24 duplicate/split clusters |
| `results/verification_report.json` | mechanical check of model claims | precision 0.6901 (49 verified / 71 decided of 129) |
| `results/script_alignment_v2.json` | Latin→Ge'ez agreement | 66.79% (5,911/8,850), up from 43.17% |
| `results/arabic_derivation.json` | Ge'ez→Arabic holdout | 86.01% skeleton, 68.63% exact (n=1,715) |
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
| `exports/dataset_card.md` | export products | 19,131 lexemes; 10,026 lemma links; 196 API chunks |
