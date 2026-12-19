# Lexicon v2: notation-only merges and POS elections

`results/lexicon_v2.json` is a cleaned copy of the v2 derived dataset. It is
built from `data/derived/dataset_v2.json` and never edits it or
`results/lexicon_v1.json`. `results/lexicon_v2_diff.json` records every change
and every refusal.

```sh
python3 -m harari_ctx.lexicon_v2
# reads  data/derived/dataset_v2.json
#        results/lexicon_v1.json
#        results/dedupe_v2.json
#        results/gloss_typos.json
#        results/pos_normalization.json
# writes results/lexicon_v2.json
#        results/lexicon_v2_diff.json

python3 -m unittest discover tests
```

## Rules

### 1. Which near-duplicates are merged

A `dedupe_v2` proposal is applied only when **all** of these hold:

1. the dedupe verdict is `true_duplicate` - a `homograph`, `variant` or
   `uncertain` verdict is never merged;
2. the join is notation-only: every join cause is `E1:apostrophe` or
   `E3:hyphen`; there is no phonemic veto and no recorded phonemic conflict;
3. no member pair differs in vowel length while
   `phonology.VOWEL_LENGTH["phonemic"]` is true (it is), and no join needs the
   gemination fold while `phonology.GEMINATION["phonemic"]` is true (it is);
4. the members' POS sets agree or one is a subset of the other. An absent POS
   is the empty set, which is a subset of everything. Two disjoint non-empty
   sets (suffix vs particle) block the merge.

### 2. Survivor election

Among the members of an applied proposal, the survivor is elected by:

1. most entries;
2. most sources;
3. shortest headword;
4. string order.

The criterion that decided is stored as `survivor_reason` on the merge. The
consumed lexeme keys are listed in the survivor's `merge.merged_from` and each
has a top-level record in `merged` with `merged_into`.

### 3. POS election

For every lexeme the full attested class set is the union of the dataset `pos`
field and every tag in `pos_candidates`. A primary class is elected by:

1. most entries attesting the class (one vote per entry per distinct tag);
2. the documented `harari_ctx.pos.TAXONOMY` order (lexical classes first,
   function classes next, structural labels last);
3. string order.

Every other class stays in `pos_alternates`. A tie is still elected so
downstream code has one value, but `pos_basis` is `taxonomy_tie`, not
`entry_majority`. The input `pos_normalization.json` reports the same split:
17 conflicts with a source majority and 144 ties.

### 4. Gloss typos

The 255 flags in `gloss_typos.json` are **not applied**. Each becomes a
proposal with the original token, the suggestion, the context strings, the
entry ids, and the affected lexemes and glosses. A token can be a real word, an
abbreviation or a source-language form, so a human decides.

## Counts

| measure | v1 / input | v2 | note |
|---|---:|---:|---|
| lexemes | 19,131 | 19,109 | 22 ids folded into 21 survivors |
| entries | 31,756 | 31,756 | unchanged; every entry id appears once |
| senses | 23,350 | 23,334 | 16 duplicate senses collapsed by the merges |
| dedupe proposals | 30 | 21 applied | 9 refused |
| POS conflicts | 161 | 161 | every class kept; one primary elected |
| POS alternates | 167 | 167 | nothing discarded |
| typo flags | 255 | 255 proposals | none rewritten |

The POS conflict count is unchanged because a merge moves the tags onto the
survivor; it does not remove a conflict.

## Merges applied (21)

| cluster | survivor | merged in |
|---|---|---|
| c0301 | `aǧā'ib` | `aǧāʾib` |
| c0441 | `alla usuʾ` | `alla usu'` |
| c0514 | `alxasa` | `alxasa-` |
| c1129 | `ba'id` | `baʾid` |
| c1177.0.0 | `ba'ara` | `baʾara` |
| c1665 | `dandqa` | `dandqa-` |
| c3527 | `kafata` | `kafata-` |
| c3730 | `kullu-` | `kullu` |
| c3748 | `kuruʾ` | `kuru'` |
| c3874 | `-le` | `—le` |
| c4509 | `moʾmin` | `mo’min` |
| c4528 | `muʾaxxar` | `mu’axxar` |
| c4529 | `muʾazzin` | `mu’azzin` |
| c4568 | `murkakka'` | `murkakka’` |
| c4764 | `-ow` | `—ow` |
| c4793 | `qada` | `-qada` |
| c5019 | `qini` | `qini'` |
| c5331 | `sa'adu axbiya` | `saʾadu axbiya` |
| c5332 | `sa'adu bula'` | `saʾadu bulaʾ` |
| c6436 | `usuʼ` | `usu'`, `usu’` |
| c6894 | `(zi)bāb bāb` | `(zi-)bāb bāb` |

## What was NOT applied, and why

### 9 true-duplicate proposals refused

| cluster | headwords | reason |
|---|---|---|
| c2148 | `fidaʾ` / `fidā'` | vowel length differs; length is phonemic |
| c3848 | `lā'u` / `laʾu` | vowel length differs; length is phonemic |
| c3849 | `lā'u īr` / `lāʾu ir` | vowel length differs; length is phonemic |
| c3950 | `-m` / `m` | POS conflict: suffix vs particle |
| c4540 | `mukafa'a` / `mukāfaʾa` | vowel length differs; length is phonemic |
| c4653 | `na'im` / `nāʾīm` | vowel length differs; length is phonemic |
| c5126.0 | `qura` / `qurā'` | vowel length differs; length is phonemic |
| c6438 | `usuʾ wāldi` / `usu' wäldi` | vowel length differs; length is phonemic |
| c6660 | `xā'in` / `xaʾin` | vowel length differs; length is phonemic |

Dedupe licensed the length cases because the Ge'ez forms agree. That is good
evidence, but `phonology.VOWEL_LENGTH` still treats length as phonemic, so the
safe v2 refuses them and leaves the decision to a curator.

### Never merged at all

- 110 `homograph` and 161 `variant` top-level clusters (117 / 169 including
  nested nodes): different senses or a listed phonemic contrast.
- 16 `uncertain` top-level clusters (20 nested): the evidence is missing.
- Glosses were not rewritten, POS classes were not deleted, and no cross-script
  alignment was performed.

## Invariants

The build checks, and the artifact records:

- `lexemes` and `merged` are disjoint and together cover exactly the 19,131 v1
  keys - every id appears exactly once;
- every `merged` record has `merged_into` pointing at a v2 lexeme, and that
  lexeme lists it in `merge.merged_from`;
- every POS class of a consumed record survives on its survivor;
- every one of the 31,756 entry ids appears in exactly one v2 lexeme;
- `len(lexemes) + len(merged) == len(v1 keys)`.

`results/lexicon_v2.json` has `invariants.ok: true` with no problems.
