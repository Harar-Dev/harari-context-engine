# Write-back: lexicon v1 -> derived dataset v2

Phase 5 of `GRANDPLAN.md`: turn `results/lexicon_v1.json` into a new derived
dataset without touching the original dictionary-engine dataset, and record
exactly what changed.

```sh
python3 -m harari_ctx.writeback
# reads   results/lexicon_v1.json
#         /home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json (read-only)
#         results/arabic_derivation.json
# writes  data/derived/dataset_v2.json
#         results/writeback_diff.json
```

The source dataset is only ever read. `run()` writes exactly the two output
paths it is given, and the test suite hashes the source file before and after
a run to prove it.

Why the write-back reads the original dataset at all: `lexicon_v1.json`
aggregates headwords, sources and POS per lexeme, so which *spelling* a source
attested is not recoverable from it. The original entries are indexed by id
(headword, source label, POS tags) and never written back.

## Output documents

### data/derived/dataset_v2.json

| field | meaning |
|---|---|
| `schema_version` | `"dataset.v2"` |
| `derived_from` | paths of the lexicon, the source dataset and the Arabic derivation |
| `rules` | the election rules below, in one line each |
| `stats` | corpus-wide counts (lexemes, entries, senses, script forms, POS status) |
| `lexemes` | list of lexeme records, sorted by the v1 normalized key |

Lexeme record:

| field | meaning |
|---|---|
| `lexeme` | the v1 key (`harari_ctx.normalize(headword)`), unchanged |
| `headword` | elected canonical spelling |
| `headword_canonical` | `harari_ctx.translit.to_canonical(headword)` |
| `headwords` | every raw spelling of the lexeme's entries |
| `headword_attestation` | ranked candidates: `headword`, `entries`, `sources`, `elected` |
| `entry_count`, `entries` | one row per source entry: `id`, `headword`, `source` |
| `sources` | source labels of the lexeme |
| `pos`, `pos_status`, `pos_candidates` | elected POS (or `null`), `single`/`resolved`/`flagged`/`none`, vote counts |
| `script_conflict` | more than one canonical Ge'ez or Arabic form |
| `scripts` | per script (`latin`, `geez`, `arabic`) a list of form records |
| `senses` | the unified senses of v1, unchanged (variants, entry ids and adjudication included) |

Form record:

- attested: `form`, `status: "attested"`, `count`, `attested` (raw spellings),
  `sources`, `entry_ids`, `elected` (exactly one per script).
- derived: `form`, `status: "derived"`, `confidence: "high"`,
  `method: "arabic_derivation"`, `from_geez` (the Ge'ez form(s) it was
  computed from), `min_share`, `min_support` (the weakest evidence used).

### results/writeback_diff.json

`definitions` gives one line per summary key, `summary` the numbers,
`entry_accounting` the (capped) dropped/split/duplicated ids, `examples`
capped excerpts (25 per kind), `invariants` the check results, and
`arabic_derivation_check` the fidelity check described below.

## Rules

### 1. Canonical headword

Candidates are the raw headword spellings of the lexeme's entries, with the
sources and entries that attest each one. The election is lexicographic:

1. **most distinct sources** attest it (breadth beats repetition);
2. **best source priority** among those sources;
3. **most entries** attest it;
4. **canonical transliteration** (`harari_ctx.translit`): a spelling that is
   already canonical wins, then the canonical form, then the raw string.

The source priority is a documented curation policy, *not* a measured
reliability, and it only matters when (1) ties:

| rank | source |
|---|---|
| 0 | Leslau 1963 (any label containing "Leslau") |
| 1 | Harari Ritma Academy trilingual dictionary |
| 2 | Harari-Amharic dictionary (Yohannes33 stemmer) |
| 3 | Gey Sinan Harari dictionary |
| 4 | Glosbe community dictionary |
| 5 | Corpus-attested |
| 6 | machine-derived (`vision`, `ocr+vision`) |
| 7 | anything else (unknown / unlabeled) |

In the v1 data 1,838 lexemes have more than one spelling. The election differs
from the naive "most entries" plurality for **396** of them; the diff's
`headwords_changed` examples name the criterion that decided each.

### 2. Senses

The v1 unified senses are carried as they are: canonical gloss, normalized
gloss, member count, sources, entry ids, every exact variant with its own
provenance, and the adjudication verdict where one was applied. The write-back
adds no sense and removes none (23,350 in, 23,350 out).

### 3. Script forms

Attested forms come from v1's script groups and keep their raw spellings,
sources and entry ids. One form per script is `elected` (most attestations,
then most sources, then string order) and every form is kept.

A **script conflict** is more than one canonical Ge'ez form or more than one
Arabic form - the same definition v1 uses; Latin spellings that differ only in
diacritics are variants, not conflicts. A conflict is **resolved** only when
the elected form has a strict majority of the attestations (an entry may attest
more than one form, which can only make a majority harder), and **flagged**
otherwise. Either way the flag stays set and all forms stay in the record.

**Derived Arabic** is attached only when the lexeme has no attested Arabic at
all, and only from the saved Ge'ez->Arabic tables in
`results/arabic_derivation.json` (a mater lectionis is written only when its
vowel order predicts it with probability >= 0.9). A proposal is attached only
at **high** confidence: every letter attested, weakest share >= 0.85 and
weakest support >= 5 - the artifact's own bucket rule. Medium and low
proposals are counted in the diff and discarded. The derivation's honest
quality number is the artifact's holdout: 86.0% consonant-skeleton accuracy
(68.6% exact) on held-out entries.

### 4. POS conflicts

Each entry votes once per distinct tag it carries, entry-level and
sense-level (the same tags v1's `pos` list aggregates - the vote set matches
v1 for all 19,131 lexemes, recorded as `stats.pos_set_mismatches = 0`). A tag
is elected only on a **strict majority of all tag votes**; otherwise `pos` is
`null` and the conflict is flagged with the counts. One entry carrying two
tags is a conflict, not a majority.

### 5. Entry accounting

Every original entry id must land in exactly one derived lexeme. `entries` in
each lexeme is the provenance row for that; the diff reports
`entries_dropped` (id in no lexeme), `entries_split` (id in more than one
lexeme) and `entries_duplicated` (id repeated).

There is no homograph split in this version: v1's clustering applied no
`SPLIT` verdict, and splitting a lexeme on POS or script disagreement alone
would invent word boundaries the data does not show. The POS and script
conflicts are flagged for a curator instead, and `entries_split` is 0 because
nothing was split - not because the check is skipped.

## Invariants

`check_invariants()` is run before anything is written; `run()` raises instead
of writing if any check fails. On the current data all pass:

| check | result |
|---|---|
| `entry_ids_covered` | 0 missing, 0 unknown of 31,756 source ids |
| `entry_ids_unique` | 0 ids appear more than once |
| `entry_count_matches_entries` | 0 lexemes disagree with their entries list |
| `sense_entry_ids_belong_to_lexeme` | 0 senses reference an id outside their lexeme |
| `counts_reconcile` | stats entries = accounted = 31,756; lexemes 19,131 = 19,131 |
| `headword_elected_from_lexeme` | 0 lexemes without a headword among their spellings |
| `pos_elected_from_candidates` | 0 lexemes elect a POS they do not list |
| `script_forms_unique_per_script` | 0 duplicated forms |

The Arabic tables are additionally validated against the artifact itself:
re-applying the saved tables to every entry missing Arabic reproduces its
coverage counts exactly (21,826 mappable / 18,243 high / 3,583 low). That
check is saved as `arabic_derivation_check` with `match: true`.

## Current diff (from results/writeback_diff.json)

| metric | value |
|---|---|
| lexemes in / out | 19,131 / 19,131 |
| lexemes merged (more than one entry) | 11,464 |
| entries folded | 12,625 |
| headwords changed vs plurality | 396 of 1,838 multi-headword lexemes |
| script forms attested (latin / Ge'ez / Arabic) | 9,357 / 19,548 / 7,955 |
| Arabic forms added at high confidence | 9,884 (one per lexeme, 9,884 lexemes) |
| Arabic proposals rejected (medium / low) | 0 / 1,914 |
| POS conflicts resolved / flagged | 16 / 145 of 161 |
| Ge'ez script conflicts resolved / flagged | 98 / 1,011 of 1,109 |
| Arabic script conflicts resolved / flagged | 108 / 1,180 of 1,288 |
| entries dropped / split / duplicated | 0 / 0 / 0 |

## Limitations

- Headwords are keyed by normalized spelling; a Latin and a Ge'ez spelling of
  one word remain different lexemes, exactly as in v1.
- The source priority is a policy. It only breaks ties, but another curator
  could order the sources differently.
- Derived Arabic forms are proposals from an empirical table, not attestations;
  high confidence measures the table's support, not ground truth.
- A POS majority is a vote over entries, not a grammatical analysis; flagged
  conflicts (145) need a human decision.
- The artifact is large (60 MB pretty-printed) because every sense variant,
  script spelling and entry keeps its provenance.
