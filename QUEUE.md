# QUEUE - worker roster and assignments

AX is the project manager. Workers are LLMs with different capabilities;
each task is self-contained, verified on completion, and merged by AX.

## Running now

| worker | runs on | task | output |
|---|---|---|---|
| subagent H1 | SubQ API (hermes subagent) | write-back layer: lexicon v1 -> derived dataset v2 with invariants | `data/derived/dataset_v2.json`, `results/writeback_diff.json` |
| subagent H2 | SubQ API (hermes subagent) | script-conflict adjudication (map first, Savant for ambiguous) | `results/script_conflict_adjudication.json` |
| opencode:hararibooks | OpenCode free Savant, 4.2M ctx, #high | mine the 438MB text archive for Harari lines | `results/hararibooks_harari.jsonl` |

## Done (merged)

| deliverable | numbers | commit |
|---|---|---|
| grammar reference | 150 attested cells (91 high / 46 med / 13 low) | 39bf27a |
| parallel alignment | 27,483 pairs (14,183 en, 13,300 am) | 25f0e3c |
| verification layer | 129 model claims checked, precision 0.69 | 8665149 |
| cross-script maps | 1,417 Latin keys; Ge'ez agree 43.2% | 8665149 |
| sense clustering | 19,130 lexemes, 23,350 clusters, 25 ambiguous | 8665149 |
| sense adjudication | 25/25 clusters decided (all MERGE), 1.54M tokens | 27f83a4 |
| cross-script repair | Ge'ez agree 43.2% -> 66.8%; upstream Arabic map confirmed truncated | 27f83a4 |
| morphology (verbs) | 5,533 entries, sparse by design | 250fe48 |
| transliteration scheme | 21,159 raw -> 21,105 canonical headwords | 262a79a |
| cognate linking | 14,928 links (2,629 cognate, 1,010 loanword, 11,283 translation) | c19af67 |
| Gey Sinan gold test | Ethiopic generation 1/30 exact; 54 missing headwords; 1 truly new word | 71b2d19 |
| cross-source eval | 400 pairs vs Leslau: Harari-Amharic 93% compatible, Gey Sinan 81%, Glosbe 81% | 2784eb7 |
| morphology (nouns/adj) | +10,575 entries, 16,108 total annotated | e7a0464 |
| etymology graph | 40,982 nodes, 27,087 edges, 867 dangling targets | 148f3e8 |
| dangling refs | 94 resolved, 766 absent, 7 ambiguous | 2612ddb |
| community intake | 88 attested forms (16 agree / 71 new / 1 conflict), 14 model-inferred kept apart | 005f9fa |
| phonology | 34 consonants, 6 vowels, gemination phonemic (79 minimal pairs) | ff6f40e |
| lemmatization | 933 form -> base links; -t/-it/-ac rules rejected with counter-examples | 883da7d |
| example bank | 29,196 raw -> 22,248 unique examples, 18,899 lexemes matched | f69f0ae |
| POS taxonomy | 58 labels, 3 unmapped, 161 conflicts (17 resolved, 144 flagged) | 7ca14c1 |
| Arabic derivation | holdout 68.6% exact / 86.0% skeleton; 18,243 high-confidence proposals | d7d3b97 |
| unified lexicon v1 | 31,756 entries -> 19,131 lexemes, 23,350 senses, 9,367 merges | d7d3b97 |

## Queue (next)

1. Exports pack: dataset card, splits, JSON-LD, API export (after write-back lands)
2. Corpus integration: feed the review queue and exports into corpus.harar.dev (needs Ash's go - it is a Harar project)
3. Submission for the Contextmaxxing contest: X post + entry form (Ash only; repo is public)
4. Final report: paper-style writeup of the whole pipeline
5. Spectrogram round on `hararibooks` output once mining lands

## Rules

- Workers write only their own files; AX reviews, verifies and commits.
- No fabricated output: every number comes from a saved artifact.
- One task per worker at a time; the next task is assigned when it returns.
- Handoff: `STATE.json` is the ledger; any new session continues from it.

Logs: `/home/hash/.hermes/cache/scratch/oc-*.log`. Worktrees: `git worktree list`.
