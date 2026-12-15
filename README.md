# Harari Context Engine

> Curating a machine-readable lexicon for Harari, an endangered Semitic language of Harar, Ethiopia, with **whole-corpus long-context passes**: every question that needs the whole corpus gets the whole corpus.

The pipeline covers transcription, normalization, cross-source entity resolution, sense alignment, script canonicalization, morphological annotation, lemmatization and verification. The rule everywhere: the model proposes, deterministic code disposes, and nothing enters the data without evidence and provenance.

## Why long context

The sources are many and each is locally right but globally wrong: the same headword spelled three ways on three pages, cross-references pointing at entries that exist nowhere, a cognate citing `wəṭaʻa` while the entry is `wāṭaʔa`. No chunk contains the information needed to fix that - *"no entry exists anywhere"* requires having seen every entry. The constraint is global, so the context is too.

Two headline runs on `subq-savant-1.4` (SubQ API), each **one request**:

| run | input | prompt tokens | time |
|---|---|---|---|
| Leslau 1963 whole-book audit | 152 page extractions, 2,655,357 chars | **834,647** | 203.6 s |
| Whole-dataset reconciliation | 31,756 entries from 8 sources | **1,536,188** | 185.6 s |

The dictionary itself is not redistributed here (copyright); `data/sample_pages/` has two pages so the pipeline runs end to end.

## What it produced

The full story with every number is in [docs/report.md](docs/report.md); artifact-to-number mapping in its appendix, and [REPRODUCIBILITY.md](REPRODUCIBILITY.md) says which artifacts regenerate byte-identically (209 of 248 identical, 0 different).

- **Lexicon**: 31,756 entries -> 19,131 lexemes, 23,350 unified senses (9,367 cross-source clusters merged), 161 POS conflicts and 1,288 script conflicts surfaced rather than hidden.
- **Scripts**: Latin->Ge'ez agreement 43.2% -> 66.8% after canonicalization; Arabic learned from attestations (holdout 86.0% consonant skeleton) since the upstream Arabic map is truncated; 1,288 script conflicts adjudicated, 0 unresolved.
- **Phonology**: 34 consonants, 6 vowel qualities, gemination proven phonemic (79 minimal pairs).
- **Forms**: 146 evidenced affixes learned from running text (token coverage 57.2% -> 69.2%), 10,026 form->base links, 933 gloss-based links kept separate.
- **Text**: 27,483 parallel pairs, 22,248 unique examples, 25,251 Harari lines mined from the 438MB text archive, 18,725 lexemes attested in running text.
- **Cross-language**: 14,928 cognate/loan/translation links across Arabic, Ge'ez, Amharic, Tigrinya, Oromo; 150 attested grammar paradigm cells.
- **Verification**: 129 model claims checked mechanically (overall precision 0.69); cross-source agreement against Leslau measured per source (e.g. Harari-Amharic 93% compatible, Glosbe 81%, n=400).
- **Write-back**: `data/derived/dataset_v2.json` - every source entry id accounted for exactly once, 8 invariants checked.

## Data products

- `exports/lexicon.jsonl`, `exports/lexicon.jsonld` - the unified lexicon
- `exports/splits/{dev,eval}.jsonl` - deterministic split (17,193 / 1,937)
- `exports/api/` - per-letter chunks plus a stdlib `serve.py` (`/lookup?word=...`, `/lexeme/<id>`)
- `exports/dataset_card.md` - provenance, what is attested vs derived, limitations
- `proposals/corpus-integration/` - design-only proposal to plug this into corpus.harar.dev

## Layout

```
harari_ctx/
  context.py dataset.py      whole-corpus views
  tasks.py                   whole-book audit + whole-dataset reconcile
  adjudicate.py              sense verdicts over the full corpus
  script_adjudicate.py       script-conflict resolution (map first, model for the rest)
  scripts.py arabic.py       Latin<->Ge'ez<->Arabic mapping from evidence
  phonology.py translit.py   phoneme inventory, canonical transliteration
  lexicon.py unified.py      sense clustering, unified lexicon
  writeback.py exports.py    derived dataset v2, data products
  morph.py lemma.py lemma_seg.py segmentation.py
  parallel.py examples.py hararibooks.py concordance.py
  cognates.py graph.py refs.py
  verify.py evaluate.py pos.py community.py geysinan.py
docs/                        one document per component (+ report.md)
results/                     every artifact with its real numbers
tests/                       595 unit tests
```

Run anything as `python3 -m harari_ctx.<module>`; `SUBQ_API_KEY` comes from the environment (`exports/.env.example` shows the rest).

## Status and handoff

This project spans sessions: [STATE.json](STATE.json) is the ledger, [QUEUE.md](QUEUE.md) the worker roster, [GRANDPLAN.md](GRANDPLAN.md) the plan. A new session reads those three and continues.

## License

MIT for the code. The underlying dictionary data keeps the licenses of its sources (see the dataset card).
