# Exports: from pipeline artifacts to data products

The pipeline writes complete but pipeline-shaped JSON. This stage projects
those artifacts into things a consumer can actually use: a line-oriented
lexicon, a linked-data graph, a reproducible split, a dataset card and a small
read-only query API. It adds no linguistic claims - every field is copied from
an input artifact, and provenance is kept at every level it was kept upstream.

Code: `harari_ctx/exports.py`. Tests: `tests/test_exports.py`.

```sh
# from the repository root
python3 -m harari_ctx.exports
# optional
python3 -m harari_ctx.exports --out /tmp/exports --eval-percent 10

# serve the generated API
python3 exports/api/serve.py --port 8000
```

`harari_ctx/cli.py` is deliberately untouched: the exports are a separate
module with its own `__main__`.

## Inputs

| artifact | used for |
|---|---|
| `data/derived/dataset_v2.json` | the record: headword, POS, script forms, unified senses |
| `results/concordance.jsonl` | per-lexeme corpus counts (`count`, `lines`, source tally, match mode) |
| `results/lemma_links_v2.jsonl` | lemma children, grouped by `base_id` |

The other artifacts named in the task (`results/lexicon_v1.json`,
`results/pos_normalization.json`, `results/phonology.json`,
`results/grammar_reference.json`) are upstream of these three. They are cited
in the dataset card but not re-read, because `dataset_v2.json` already carries
their output and reading two copies risks disagreeing with itself.

## Output layout

```
exports/
  lexicon.jsonl        one compact record per lexeme (19,131)
  lexicon.jsonld       JSON-LD graph of the same records
  splits/
    dev.jsonl          manifest: {"id": ...} per lexeme
    eval.jsonl         manifest: {"id": ...} per lexeme
  dataset_card.md      provenance, counts, caveats, license note
  api/
    index.json         chunk index + endpoint documentation
    <letter>.json      per-first-letter chunks
    u<codepoint>.json  chunks for non-ASCII first characters
    serve.py           stdlib http.server, read-only
```

## Lexicon record schema (`lexicon.jsonl`)

One JSON object per line, sorted by `id`.

| field | meaning |
|---|---|
| `id` | the v1 normalized key (`harari_ctx.normalize(headword)`); unique |
| `headword` | canonical transliteration (`headword_canonical`) |
| `headword_elected` | the raw spelling the write-back elected |
| `headwords` | every raw spelling folded into this lexeme |
| `entry_count` | number of source entries folded in |
| `sources` | source labels of those entries, verbatim |
| `pos` | elected part of speech, or `null` when no tag had a strict majority |
| `pos_status` | `single` / `resolved` / `flagged` / `none` |
| `script_conflict` | the upstream Ge'ez/Arabic conflict flag |
| `scripts` | `latin` / `geez` / `arabic`, each a list of form records |
| `senses` | unified senses, see below |
| `concordance` | `{count, lines, sources, match}` or `null` |
| `lemma_children` | links whose `base_id` is this lexeme |

### Script form

Attested (`status: "attested"`): `form`, `count`, `attested` (raw spellings),
`sources`, `entry_ids`, `elected`. Derived (`status: "derived"`): `form`,
`confidence`, `method`, `from_geez`, `min_share`, `min_support`. The two shapes
never mix, and a derived form never replaces an attestation.

### Sense

`sense_id`, `gloss` (`canonical_gloss`), `normalized_gloss`, `member_count`,
`sources`, `entry_ids`, `variants` (`gloss`, `count`, `sources`, `entry_ids`),
and `adjudication` (`cluster_id`, `verdict`, `evidence`) when a Savant verdict
was applied.

### Lemma child

`form` (a headword or affix surface), `relation`, `confidence`, `evidence`,
plus `entry_id` for entry rows or `token_count` for affix rows.

Nothing is dropped silently: the only upstream field not copied is the
concordance `examples` list, which stays in `results/concordance.jsonl` because
it is bulk text, not provenance.

## JSON-LD (`lexicon.jsonld`)

A single `{"@context": ..., "@graph": [...]}` document.

- The context is in `JSONLD_CONTEXT` in `harari_ctx/exports.py`. `@vocab` is
  `https://schema.org/`; project terms live under `https://harar.dev/ns/`.
- Every graph node is an `Entry` with `@id` (`har:lexeme/<percent-encoded id>`),
  `identifier`, `name`, `inLanguage` (`har`), `partOfSpeech`, `posStatus`,
  `scriptConflict`, `scriptForm`, `sense`, and optional `alternateName`,
  `concordance`, `lemmaChild`.
- Every sense is a `Sense` with `@id` (`<entry>#<sense_id>`), `identifier`,
  `name`, `normalizedGloss`, `memberCount`, `source`, `entryId`, `variant` and
  optional `adjudication`.
- Script forms are `ScriptForm`, variants `SenseVariant`, lemma children
  `LemmaChild`, concordance rows `Concordance`.

The context uses schema.org terms where they exist (`name`, `identifier`,
`alternateName`, `inLanguage`, `citation`) and `har:` terms otherwise.

## Split

Only lexemes with at least one sense are split (19,130 of 19,131; the one
lexeme without senses stays out). The rule is a hash of the id, so it is
stable when the data grows and independent of file order:

```
eval if int(sha256(lexeme_id).hexdigest()[:8], 16) % 100 < 10
else dev
```

Current sizes: dev 17,193, eval 1,937 (about 90/10). The files are manifests
(`{"id": ...}`), joined to `lexicon.jsonl` by `id`. This is a random-by-id
split, not stratified: it does not balance POS, script or source, and a lemma
and its child can land on different sides. It is suitable for smoke
evaluation, not as a linguistic benchmark.

## API

`exports/api/index.json` lists every chunk:

```json
{"schema_version": "exports.v1", "lexemes": 19131,
 "chunk_key": "first character of the lexeme id",
 "normalization": "...", "endpoints": {...},
 "chunks": [{"letter": "a", "file": "a.json", "count": 123}, ...]}
```

Chunk naming: an ASCII alphanumeric first character keeps its name
(`a.json`); anything else becomes `u<codepoint>.json` (`u1200.json` for `ሀ`,
`u0027.json` for `'`). Each chunk is `{"letter", "count", "lexemes"}`.

`serve.py` (stdlib `http.server`, generated from a constant in the module so a
rebuild never loses it) loads all chunks once and answers:

- `GET /lookup?word=<spelling>` - normalizes the query with
  `harari_ctx.normalize.normalize` and matches against the id, all headword
  spellings and all script forms. Returns
  `{"word", "normalized", "count", "results"}`; a spelling shared by several
  lexemes returns all of them.
- `GET /lexeme/<id>` - one record, or a 404 JSON error.
- `GET /` - the endpoint list.

The server is read-only and in-memory; it is a lookup surface for a UI or a
notebook, not a production service.

## Honesty notes

- Exports are projections. `dataset_v2.json` remains the authoritative record;
  if an export and the source disagree, the source wins.
- Attested and derived script forms are always distinguishable by `status`.
- Headwords, POS, sense groupings and lemma relations are machine-derived;
  glosses and script spellings inside them are source-attested.
- `pos: null` means the sources disagreed and no majority existed; it is not
  "no part of speech".
- Derived Arabic is a proposal from an empirical table (86.0% consonant
  accuracy on holdout), not an attestation.
- The split is random by id, not a curated benchmark.

## License

The code is MIT (`LICENSE`). Upstream dictionaries and corpora keep their own
licenses; check them before redistributing the derived data.
