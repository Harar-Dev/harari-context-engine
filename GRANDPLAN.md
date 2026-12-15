# GRANDPLAN - Harari Context Engine, one week

Goal: turn the whole-corpus adjudication layer from a demo into a maintained
curation pipeline that materially advances harar.dev, whether or not anything
wins a prize. Every step is verifiable; nothing is "done" until it ran for real
and its output is committed.

## Operating rules for every work session

1. Read `STATE.json` first. Never redo a finished step.
2. Do exactly one step per session (or finish the one in progress), end to end.
3. Real runs only: if a step claims a number, the number comes from a saved
   artifact in `results/`. No invented output.
4. Update `STATE.json` (done / next / notes) and commit before stopping.
5. If a step needs Ash (X post, form, credentials, a decision about Harar
   data), put it in `BLOCKED.md` and move to the next independent step.

## Phase 0 - ship the entry (today)

- [ ] Repo public on GitHub (axialhash/harari-context-engine)
- [ ] X post with repo link, demo, @subquadratic, #BuiltWithSavant #contest (Ash only)
- [ ] Entry form submitted with post + repo links (Ash only)
- [ ] Screenshot of corpus.harar.dev + run stats saved under docs/

Acceptance: SUBMISSION.md checklist fully ticked.

## Phase 1 - deterministic verification layer

The model proposes; code disposes. Every finding from a Savant pass gets
checked mechanically before it counts.

- [ ] `harari_ctx/verify.py`: for each dangling ref, check the target against
      the full headword inventory (normalized); for each spelling cluster,
      check normalized equality; for each cognate mismatch, check that the
      headword exists and differs only by normalization.
- [ ] Re-run verification over `results/global_audit.json` and
      `results/dataset_reconcile.json`; report precision (verified / claimed).
- [ ] Findings become records: `{claim, verified, evidence, source_pass}`.

Acceptance: a `results/verification_report.json` with per-finding verdicts and
an overall precision number, plus tests for the normalizer.

## Phase 2 - cross-script canonicalization

- [ ] Build a Latin <-> Ge'ez <-> Arabic mapping from
      `external_sources/github/enabling_har-latn2ethi.map`,
      `enabling_har-latn2arab.map`, `corpus/harari_fidel_lexicon.json`,
      `corpus/amharic_fidel_lexicon.json`.
- [ ] Apply to the dataset: how many entries have consistent script triples,
      how many disagree with the mapping, how many are missing scripts.
- [ ] Output a `script_alignment.json` with per-entry verdicts.

Acceptance: coverage + conflict stats from real data; disagreements listed
with provenance.

## Phase 3 - morphology annotation

- [ ] Structured morph fields per entry (`gender`, `number`, `register`,
      `tam`) with evidence text and confidence - not free-form examples.
- [ ] Run in POS batches over the whole dataset, one long-context request per
      batch, always with the full inventory of already-annotated forms in
      context so the annotation stays globally consistent.
- [ ] Spot-check a random sample; report agreement.

Acceptance: annotated dataset version + agreement estimate.

## Phase 4 - sense merge and unified lexicon

- [ ] Cluster cross-source senses by normalized gloss; adjudicate only the
      ambiguous clusters with Savant.
- [ ] Produce a unified sense inventory per lexeme with provenance and
      confidence.

Acceptance: `lexicon.v1.json` + stats (lexemes, senses, merged, kept split).

## Phase 5 - homograph split + duplicate merge (write-back)

- [ ] Apply adjudicated verdicts with deterministic guards; never overwrite
      the dictionary-engine dataset - write a new version.
- [ ] Diff report: entries merged, split, relabeled.

Acceptance: a new dataset version + human-readable diff.

## Phase 6 - exports and integrations

- [ ] Dataset card + splits (dev/eval) with provenance.
- [ ] Export formats: JSON-LD lexicon, CSV, API endpoint.
- [ ] Feed flagged records into the corpus.harar.dev review queue.

Acceptance: exports generated and validated against the engine schema.

## Phase 7 - evaluation harness

- [ ] Gold sample: 200 entries checked by hand (Ash) or against Leslau page text.
- [ ] Measure: headword canonicalization accuracy, duplicate-merge precision,
      morphology agreement.

Acceptance: `eval/report.json` with numbers we can quote honestly.

## Phase 8 - writeup

- [ ] Technical report (paper-style) with the long-context argument, method,
      results, limitations, and the harar.dev pipeline context.
- [ ] Publish under docs/ and link from the README.

Acceptance: report exists, numbers traceable to artifacts.

## Cadence

- Work sessions run on a cron schedule (every 3 hours by default), each one
  taking the next step from `STATE.json`.
- Ash can stop the loop any time by removing the cron job.
- Daily summary goes to the ledger (`STATE.json` history), not chat spam.
