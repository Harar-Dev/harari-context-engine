# QUEUE - worker roster and assignments

AX is the project manager. Workers are LLMs with different capabilities;
each task is self-contained, verified on completion, and merged by AX.

## Running now

| worker | runs on | task | output | status |
|---|---|---|---|---|
| subagent D | SubQ API (hermes subagent) | sense adjudication of ambiguous clusters | `results/sense_adjudication.json` | running |
| subagent E | SubQ API (hermes subagent) | cross-script repair: complete Arabic map + field canonicalization | `results/script_alignment_v2.json` | running |
| opencode:eval | OpenCode free Savant, 4.2M ctx, #high | cross-source agreement evaluation | `results/cross_source_eval.json`, `harari_ctx/evaluate.py` | running (worktree `eval`) |
| opencode:geysinan | OpenCode free Savant, 4.2M ctx, #high | Gey Sinan CSV diff + tri-script gold test | `results/gey_sinan_script_eval.json`, `harari_ctx/geysinan.py` | running (worktree `geysinan`) |
| opencode:community | OpenCode free Savant, 4.2M ctx, #high | extract + cross-check the shared teaching session | `results/community_forms.json`, `harari_ctx/community.py` | running (worktree `community`) |
| opencode:morph2 | OpenCode free Savant, 4.2M ctx, #high | morphology annotation: nouns/adjectives/pronouns slice | `results/morph_annotations.jsonl` (extended) | running (worktree `morph2`) |
| opencode:morph | OpenCode free Savant, 4.2M ctx, #high | resumable morphology annotation pass | `results/morph_annotations.jsonl`, `results/morph_report.json` | running (worktree `morph`) |

## Done

| worker | deliverable | merged |
|---|---|---|
| opencode:grammar | `docs/grammar_reference.md`, `results/grammar_reference.json` (150 attested cells, 91 high / 46 med / 13 low) | yes (39bf27a) |
| opencode:parallel | `results/parallel_corpus.jsonl` (27,483 pairs: 14,183 en, 13,300 am), `harari_ctx/parallel.py` | yes (25f0e3c) |
| subagent A | `harari_ctx/verify.py`, `results/verification_report.json` (129 claims, overall precision 0.69) | yes (8665149) |
| subagent B | `harari_ctx/scripts.py`, `results/script_alignment.json` (1,417 Latin keys; Ge'ez agree 43.2% of comparable) | yes (8665149) |
| subagent C | `harari_ctx/lexicon.py`, `results/sense_clusters.json` (19,130 lexemes, 25 clusters need adjudication) | yes (8665149) |

Logs: `/home/hash/.hermes/cache/scratch/oc-grammar.log`, `oc-parallel.log`.
Worktrees: `git worktree list`.

## Intake (new material, 2026-12-15)

| material | what it is | value | next step |
|---|---|---|---|
| Gemini chat "Learning Harari Together" (38k chars, friends of Ash teaching Harari) | pronouns with honorific (`akhakhu` = respect to elders), full past paradigm of `meleta` 'to go', negations `al-...-m`, future `ti-...`, ~40 colloquial phrases | real spoken data, unverified spelling | extract structured forms, cross-check against `results/grammar_reference.json`, then propose private ingestion into the harari project (raw text saved at `~/projects/contextmaxxing/inbox/gemini-harari-chat-2026-12-15.txt`, not in this public repo) |
| github.com/rmzi/gey-sinan | Harari learning app: `harari-dictionary.csv` 4,629 rows, `phrases.csv` 39 tri-script phrases, docs | 182 CSV headwords are not in our dataset (48 dataset-only); phrases carry Latin + Ethiopic + Arabic + English = gold triples for script canonicalization | queue a re-ingest diff + feed the tri-script phrases into the script-alignment evaluation |

## Queue (next)

1. Morphology annotation pass (structured per-entry fields, POS batches, whole inventory in context)
2. Sense adjudication of ambiguous clusters (Savant, whole-corpus context)
3. Homograph split / duplicate merge write-back as a new dataset version
4. Exports: dataset card, splits, JSON-LD, corpus review queue
5. Eval harness with a gold sample
6. Writeup

## Rules

- Workers write only their own files; AX reviews and commits.
- No fabricated output: every number comes from a saved artifact.
- One task per worker at a time; next task is assigned when it returns.
