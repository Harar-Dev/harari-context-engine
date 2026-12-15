# Harari Context Engine

> Curating a machine-readable lexicon for an endangered language by putting the **whole corpus in one request** to [SubQ Savant](https://subq.ai/).

The pipeline does lexicographic data curation: transcription, normalization, cross-source entity resolution, sense alignment, morphological annotation and verification - each stage a *global* question over the entire corpus, answered in a single long-context request instead of per-chunk heuristics.

## The problem

Wolf Leslau's *Etymological Dictionary of Harari* (1963) is the foundational record of Harari, a Semitic language spoken in Harar, Ethiopia. It is a dense reference book where **every entry cites other entries**: etymological cross-references, root clusters spread across hundreds of pages, and cognates in Arabic, Ge'ez, Amharic and Tigrinya.

Per-page extraction (OCR + LLM) gets you entries, but it produces a book that is *locally* right and *globally* wrong:

- the same headword is spelled three different ways on three different pages
- cross-references point at headwords that don't exist anywhere in the book
- a cognate cites "wəṭaʻa" while the actual entry is "wāṭaʔa"

No chunk of the book contains the information needed to fix that. **The constraint is global, so the context has to be too.**

## What this does

```
152 page extractions (JSON)
        │
        ▼
one context string  ──►  SubQ Savant  ──►  global audit
(~2.7 MB of text)         (one request)      dangling refs / spelling
                                            variants / cognate mismatches
```

- `harari_ctx/context.py` assembles every page into a single context
- `harari_ctx/tasks.py` runs the global audit in **one** Savant request
- `harari_ctx/normalize.py` diacritic-aware matching used to verify findings
- results land in `results/`

## Real run

| | |
|---|---|
| Model | `subq-savant-1.4` via the SubQ API |
| Input | 152 page extractions, 2,655,357 chars |
| **Prompt tokens** | **834,647** (834,560 served from cache on the rerun) |
| Output tokens | 14,835 (incl. 13,441 reasoning) |
| Wall time | 203.6 s |
| Findings | 30 dangling cross-references, 30 inconsistent headword groups, 20 cognate mismatches (all capped at 30/30/20) |

Output: `results/global_audit.json`. Metadata: `results/run_metadata.json`.

Example findings:

- `abāṭ` (page 25) is referenced but no entry `abāṭ` exists anywhere in the book
- `ko'ot` / `kōʾot` / `koʔot` used as spellings of the same word on pages 98, 104 and 112
- cognate `wəṭaʻa` (pointing at `wāṭaʔa`), `igi` (pointing at `iġi`)

## Whole-dataset reconciliation (all sources)

The merged multi-source dataset - 31,756 entries from Leslau 1963, Glosbe, the Harari-Amharic dictionary, the Ritma Academy trilingual dictionary, Gey Sinan, corpus-attested entries - fits in **one** context as a compact line view (`H:` headword, `G:` Ge'ez, `A:` Arabic, `P:` POS, `D:` glosses, `S:` source):

| | |
|---|---|
| Entries | 31,756 (30,688 with Ge'ez, 8,863 with Arabic) |
| Compact view | 2,332,271 chars |
| **Prompt tokens** | **1,536,188** |
| Wall time | 185.6 s |

One request returned a cross-source report (`results/dataset_reconcile.json`):

- **cross-script conflicts**: the same lexeme spelled differently across Latin / Ge'ez / Arabic, e.g. `ko'ot / kōʾot / koʔot`, `ḥači` vs `hači`
- **duplicate or split entries** with a verdict per cluster (duplicate / different sense / homograph)
- **morphology inventory**: gender marking (`absuma` -> `absumit`), plural patterns (`-āč`), honorific register (`aḫāḫu` polite, `abba` for elders), verb forms (perfect / imperfect / jussive / imperative / converb)
- **data-quality report**: which sources are worst and what to fix first

This is the birds-eye pass: no chunk of the corpus knows that `ሚ` and `miy` are the same word, but the whole corpus does.

## Why a short-context model + RAG can't do this

Every finding above is a statement about the **whole book at once**:

- *"no entry exists anywhere"* requires having seen **every** entry to say *anywhere*
- *"these three spellings are the same word"* requires comparing pages that share no local overlap
- *"this cognate points at that headword but misspells it"* requires resolving a reference against the full headword inventory

Chunked extraction with retrieval can re-read a page; it cannot decide a global question. This is the definition of a task that needs the book in one context.

## Run it

```bash
pip install -r requirements.txt   # nothing but the stdlib, actually
export SUBQ_API_KEY=...
python -m harari_ctx audit --pages data/sample_pages --out results/
```

The full run needs the complete page extraction set (the dictionary itself is not redistributed here for copyright reasons; `data/sample_pages/` contains a couple of pages so the pipeline runs end to end).

## Part of a bigger pipeline

This audit is one stage of the harar.dev digitization project:

- **per-page extraction** (vision OCR of Leslau's pages) - deliberately local and short-context: each page is read on its own
- **global stages** - reconciliation, headword arbitration, cross-reference repair - where the whole book has to be in view. *This repo is that layer.*
- **dictionary engine** - modular JSON edition: 3,007 entries, Ge'ez / Arabic / IPA adapters, plugin system, search
- **corpus platform** - community submissions with peer review, provenance and points, at [corpus.harar.dev](https://corpus.harar.dev)

The split is the point: extraction is a map over pages, reconciliation is a fold over the book. A short-context model can do the first; only a long-context model can do the second.

## License

MIT
