# QUEUE - worker roster and assignments

AX is the project manager. Workers are LLMs with different capabilities;
each task is self-contained, verified on completion, and merged by AX.

## Running now

Nothing. The last worker (`report2`) merged at `817003c`; the whole suite is green (630 tests).

## Done

All deliverables are merged (see `git log --oneline` and [docs/report.md](docs/report.md), which indexes every artifact and its number). Highlights:

- lexicon: 31,756 entries -> 19,131 lexemes, 23,350 unified senses, exports + splits + API
- scripts: Ge'ez agreement 43.2% -> 66.8%; Arabic learned from data (skeleton 86.0%, Latin->Arabic 81.7%); 1,288 conflicts adjudicated (153 auto, 1,035 human review)
- text: 27,483 parallel pairs, 22,248 examples, 25,251 mined Harari lines, coverage 57.2% -> 69.2%
- phonology (34 consonants, gemination phonemic), grammar reference (150 cells), cognates (14,928)
- derived dataset v2 with 8 invariants; reproducibility audit (209 identical / 0 different)

## Waiting on Ash (decisions, not work)

1. Which lexicon is canonical for corpus.harar.dev: the existing 23,293-cluster seed or this 19,131 export? (plus the other 7 questions in `proposals/corpus-integration/DESIGN.md`)
2. Should the 1,035-item script review queue be worked (a human review page exists: `docs/script_review.md`)?
3. The 200-entry human gold sample is still owed - it needs a human.
4. Contextmaxxing submission: X post + form, or drop it (repo is public either way).
5. Ingest the friends' teaching chat into the harari project? (raw text kept privately at `~/projects/contextmaxxing/inbox/`)

## Rules

- Workers write only their own files; AX reviews, verifies and commits.
- No fabricated output: every number comes from a saved artifact.
- One task per worker at a time; the next task is assigned when it returns.
- Handoff: `STATE.json` is the ledger; any new session continues from it.

Logs: `/home/hash/.hermes/cache/scratch/oc-*.log`. Worktrees: `git worktree list`.
