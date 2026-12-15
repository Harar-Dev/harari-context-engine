# lexicon_v1.json schema

`results/lexicon_v1.json` is the unified Harari lexicon: one record per
normalized headword, merged from the 31,756 entries of the merged dictionary
dataset. It is produced by `harari_ctx.unified` and this document is the
contract for its fields.

Regenerate with:

```sh
python3 -m harari_ctx.unified
# reads  /home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json
#        results/sense_adjudication.json
# writes results/lexicon_v1.json
```

## Top level

| field | meaning |
|---|---|
| `schema_version` | `"lexicon.v1"` |
| `generated_by` | `"harari_ctx.unified"` |
| `dataset` | path of the merged dataset that was read |
| `adjudication_source` | path of the Savant verdict artifact that was applied |
| `gloss_normalization` | the normalization steps used to compare glosses |
| `canonical_gloss_rule` | the election rule for the canonical wording, in words |
| `script_conflict_rule`, `pos_conflict_rule` | the flag definitions, in words |
| `stat_definitions` | one-line meaning of every key in `stats` |
| `problems` | verdicts that matched no cluster (empty when the artifacts agree) |
| `stats` | corpus-wide counts, see below |
| `lexemes` | object: normalized headword -> lexeme record |

## Lexeme record

Keyed by `harari_ctx.normalize(headword)`: diacritics stripped, modifier
letters removed, parentheses turned into spaces, casefolded. This is the same
key the sense clustering and the adjudication used, so verdicts attach to the
right lexeme. It does not transliterate between scripts.

| field | meaning |
|---|---|
| `headwords` | every raw headword spelling that normalized to this key |
| `entry_ids` | dataset entry ids folded into this lexeme |
| `sources` | source labels of those entries (`label`, else `method`) |
| `pos` | every distinct POS tag, entry-level and sense-level, casefolded |
| `pos_conflict` | `len(pos) > 1` |
| `script_conflict` | more than one canonical Ge'ez form or more than one canonical Arabic form |
| `scripts.latin` | attested Latin-script forms |
| `scripts.geez` | attested Ge'ez-script forms |
| `scripts.arabic` | attested Arabic-script forms |
| `senses` | unified senses, ordered by member count desc, then canonical gloss |

## Script form group

Each entry of `scripts.<script>`:

| field | meaning |
|---|---|
| `form` | canonical form: only the letters of that script, NFC, whitespace collapsed |
| `count` | number of entries attesting it |
| `attested` | raw spellings that canonicalized to `form` |
| `sources` | source labels attesting it |
| `entry_ids` | entry ids attesting it |

Canonicalization keeps Ethiopic syllables U+1200-U+135A, or Arabic letters
(no combining marks, no tatweel). Bracketed material is dropped and
comma/slash alternatives keep the first variant, matching the
`script_alignment_v2` canonicalization. A field with no letter of its target
script (for example a Latin vowel written in a Ge'ez field) is dropped and
counted in `stats.script_forms_dropped` rather than guessed at.

A headword already written in Ethiopic or Arabic script is filed under that
script, not under `latin` - most of the merged dataset's headwords are. Latin
spellings that differ only in diacritics are variants, not a conflict.

## Unified sense

| field | meaning |
|---|---|
| `sense_id` | `s1`, `s2`, ... within the lexeme |
| `canonical_gloss` | elected wording, see below |
| `normalized_gloss` | the cluster key (`normalize_gloss`) |
| `member_count` | number of sense records folded in |
| `sources` | source labels of those records |
| `entry_ids` | entry ids of those records |
| `variants` | every exact wording, see below |
| `adjudication` | present only when a verdict was applied: `{cluster_id, verdict, evidence}` |

### Variant

| field | meaning |
|---|---|
| `gloss` | exact wording as written in the dataset (stripped) |
| `count` | how many sense records use it |
| `sources` | source labels that use it |
| `entry_ids` | entry ids that use it |

### Canonical gloss rule

1. most frequent exact wording;
2. tie: the wording attested by the most distinct sources;
3. tie: the shortest wording (inside one normalized cluster the only
   differences are noise such as articles or punctuation, so shorter is
   cleaner);
4. tie: plain string order.

### Clustering and verdicts

Senses are clustered by exact `(lexeme, normalize_gloss(definition))`.
`normalize_gloss` drops case, diacritics, punctuation and the articles
`the/a/an`, and nothing else, so the clustering stays conservative.

`sense_adjudication.json` verdicts are applied per cluster:

- `MERGE` - the cluster stays one sense; the verdict and its evidence are
  recorded on the sense.
- `KEEP` - the cluster stays one sense because the corpus could not decide.
- `SPLIT` - the cluster is broken up by raw wording (light punctuation/case
  cleanup only), because inside a normalized-equal cluster that is the only
  evidence of different senses.

In the v1 artifact all 25 adjudicated clusters are `MERGE`, so the sense count
equals the cluster count.

## Stats

Every number is computed from the inputs of the run, never estimated.

| key | meaning |
|---|---|
| `entries` | entry records loaded (31,756) |
| `lexemes` | distinct normalized headwords (19,131) |
| `unified_senses` | senses after merging (23,350) |
| `sense_records` | usable sense definitions before merging (32,828) |
| `sense_records_skipped` | definitions that normalize to nothing (2) |
| `normalized_clusters` | `(lexeme, normalized gloss)` clusters (23,350) |
| `clusters_merged` | final senses that folded more than one record (9,367) |
| `sense_records_merged` | records absorbed by merging (9,478) |
| `adjudicated_clusters` | verdicts that matched a cluster (25) |
| `adjudicated_merges` / `_splits` / `_keeps` | matched verdicts per kind (25 / 0 / 0) |
| `adjudication_unmatched` | verdicts that matched no cluster (0) |
| `entries_without_senses` | entries that contributed no usable sense (2) |
| `entries_with_empty_sense_list` | entries whose senses list is literally empty (0) |
| `entries_without_headword` | entries whose headword normalizes to nothing (0) |
| `distinct_source_labels` | distinct source labels (189) |
| `lexemes_with_pos_conflict` | lexemes with more than one POS tag (161) |
| `lexemes_with_script_conflict` | lexemes with a Ge'ez or Arabic form conflict (1,288) |
| `lexemes_with_geez_conflict` | lexemes with more than one canonical Ge'ez form (1,109) |
| `lexemes_with_arabic_conflict` | lexemes with more than one canonical Arabic form (1,288) |
| `script_forms_dropped` | script field values with no letter of their script (`geez` 18, `arabic` 3) |
| `top_conflicts` | 25 largest POS conflicts and 25 largest script conflicts |

Numbers in parentheses are the v1 values. `lexemes` is one higher than
`sense_clusters.json`'s `distinct_lexemes` because the lexicon also keeps
lexemes whose entries have no usable sense (here `-zo`), while the clustering
report counts only lexemes with sense records.

## Limitations

- Keying is by normalized headword only; a Latin spelling and a Ge'ez
  spelling of the same word are different lexemes. Cross-script alignment is
  a separate artifact (`script_alignment_v2.json`).
- Only exact normalized-gloss equality is merged; near-synonyms stay apart
  unless a Savant verdict says otherwise.
- 96 Leslau entries carry a prose string in `source.label`; the label is kept
  as-is in provenance rather than silently rewritten.
- The artifact is large (about 42 MB pretty-printed) because every variant
  keeps its entry ids and sources.
