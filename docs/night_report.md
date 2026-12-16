# Night report - 15/16 December 2026

One screen for the morning. Every number is from the artifact named beside it;
the technical detail is in `docs/report.md`. Refreshed 2026-12-16.

## What merged

- **Translation:** the whole-context core `harari_ctx/translate.py` and the
  LibreTranslate fork in `apps/translate/` (`results/translate_eval.json`,
  `docs/translate.md`, `docs/translate_app.md`).
- **MT and retrieval:** narrow and wide LoRA plus multi-reference re-scoring
  (`results/mt_run1_eval.json`, `results/mt_run2_wide_eval.json`,
  `results/mt_eval_multiref.json`), and the lexicon retrieval baseline
  (`results/retrieval_eval.json`).
- **Data:** gloss cleaning (`results/clean_glosses.json`,
  `results/gloss_typos.json`), sentence alignment (`results/sentence_pairs.jsonl`,
  `results/sentence_report.json`), and sentence splits with language/script tags
  (`data/mt_sent/manifest.json`, `results/sent_tags_report.json`,
  `results/sent_tags_report_v2.json`).
- **Materials and adoption:** catalog 2026 and the inventory
  (`results/catalog_report.json`, `docs/catalog_2026.md`,
  `docs/material_inventory.md`), the staged adoption build
  (`results/adoption_stage.json`), and two-pass cross-source consistency
  (`results/cross_source_eval_consolidated.json`).

The earlier night wave (pair review and stricter checker, backup/dataset-gap
reconciliation, live drift, page completeness, re-extraction, index-gap
classification) is unchanged; see `docs/report.md` Sections 5.23-5.27.

## Findings that matter

1. **For covered words, lookup beats the neural glosser.** Retrieval gets top-1
   98.1%, top-5 100% and chrF 74.68 on 642 rows, against NLLB's 5.24 narrow and
   7.57 wide (`results/retrieval_eval.json`). This is an upper bound: the eval
   rows are in the lexicon. Ship retrieval for covered forms; keep MT for OOV
   and context-dependent cases.

2. **MT improved but is still weak.** Wide LoRA lifted chrF from 5.24 to 7.57;
   multi-reference re-scoring of the same predictions gives 8.06
   (`results/mt_run1_eval.json`, `results/mt_run2_wide_eval.json`,
   `results/mt_eval_multiref.json`). `har-en` is only 59 eval rows, so small
   differences are noise.

3. **The sentence data is now real.** 26,642 structurally aligned pairs become
   9,124 leak-free rows (8,202 train / 462 dev / 460 eval; 6,614 har-am,
   346 har-en, 2,164 har-om) with 0 cross-split duplicates
   (`data/mt_sent/manifest.json`).

4. **The translation engine is honest about its limits.** It assembles lexicon,
   parallel-example and grammar evidence, enforces strict JSON, and derives
   confidence from evidence, not the model. The committed eval is an offline
   stub (20 rows, round-trip mean 0.7084, headword hit 0.8) because no API key is
   available; the app has 39 fork tests OK but is not deployed
   (`results/translate_eval.json`, `docs/translate.md`, `docs/translate_app.md`).

5. **Glosses were cleaned, not rewritten.** 32,823 definitions yield 38,043
   atomic references (21,514 distinct), with 255 suspected typo tokens and
   20,951 non-English references flagged for review
   (`results/clean_glosses.json`, `results/gloss_typos.json`).

6. **The 2026 catalog adds sentence material.** Five usable items give 574
   transliteration and 20 English pairs (540 high, 54 medium); the Garad-Wagner
   excerpt is image-only (`results/catalog_report.json`, `docs/catalog_2026.md`).

7. **The adoption was applied, not deployed.** The harari project was rebuilt
   with pages 55/65/107, 12 aliases and 572 pair positions removed: 31,745
   entries, 0 duplicate ids, index coverage 0.929959, 35 engine tests OK
   (`results/adoption_stage.json`, `STATE.json`).

8. **Earlier night wave still stands.** The live dictionary matches the local
   dataset (31,756 entries, 0 changed), the two cross-source passes agree on
   351/400 (87.75%) and on compatible-vs-conflict 377/385 (97.92%), and
   re-extraction improved only 3 of 18 pages
   (`results/live_dictionary_drift.json`,
   `results/cross_source_eval_consolidated.json`, `results/repage_report.json`).

## Still running

The scanned-books language check in the harari project: about 4,700 rows to go
at roughly 3 rows/min (`STATE.json`). No other night job is open.

## Needs a decision

- Work the 1,035-item script review queue, or accept the 153 automatic
  decisions? A review tool exists (`docs/script_review.html`,
  `results/script_conflict_final.json`).
- Answer the 8 corpus-integration questions, starting with which lexicon is
  canonical (the 19,131-entry export or the 23,293-cluster seed) -
  `docs/report.md` Section 9.1.
- Restore the 8,483 archived rows judged Harari/mixed, or leave them?
  (`STATE.json`)
- Push and deploy the adopted harari changes when ready? (`STATE.json`)
- Review the 64 uncertain index-gap rows? (`results/index_gap.json`)
- Ingest the friends' teaching chat into the harari project? (`STATE.json`)
- Acquire the missing catalog items, starting with Cerulli, Garad-Wagner and
  the school books? (`docs/material_inventory.md`)
- The 200-entry human gold sample is still owed.

The contest is done: the repo is public, and the X post and form were submitted
on 2026-12-15 (`SUBMISSION.md`, `STATE.json`).
