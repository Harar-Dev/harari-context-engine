# Translation core (translate.harar.dev engine)

`harari_ctx/translate.py` is the engine behind the Harari translation demo.  It
is **not a trained MT system**.  There is no Harari translation model in this
repo, and pretending otherwise would be the easiest way to invent Harari.  The
engine instead does whole-context reasoning over evidence that already exists:

- the unified lexicon (`exports/lexicon.jsonl`, 19,131 lexemes),
- the parallel corpus (`results/parallel_corpus.jsonl`, 27,483 pairs),
- the attested grammar reference (`results/grammar_reference.json`).

Every request assembles a small, deterministic evidence packet for one input,
asks the model for a strict JSON answer, validates that answer, and then checks
it with a round trip.  The published confidence is computed from the evidence,
not copied from the model.

## Directions

| direction | input | output | notes |
|---|---|---|---|
| `en-har` | English | Harari | gloss matching is used for term lookup |
| `am-har` | Amharic | Harari | same, with Amharic glosses where the lexicon has them |
| `har-en` | Harari | English | Harari spellings are matched, not glosses |

`har-am` exists only as the round-trip leg of `am-har`; there is no public
Amharic-output mode.  `script` is a preference (`geez`, `latin` or `arabic`),
not a hard constraint: all three are attested scripts for Harari.

## Context assembly

`assemble_context(text, direction, resources)` builds four things:

1. **Term lookup.**  The input is tokenized with `normalize()` plus apostrophe
   folding.  Every token is matched against indexed lexeme spellings (headword,
   `headwords`, every script form and attested variant, plus individual tokens
   of multiword headwords).  For `en-har` / `am-har` the token is also matched
   against normalized gloss tokens, because an English word cannot meet a
   Harari lexeme through spelling alone.  Exact gloss matches rank before loose
   ones.  At most 40 lexemes are kept, ranked by how many input tokens they
   explain.
2. **Nearest parallel examples.**  Pairs are ranked by Jaccard overlap between
   the input and the side written in the input language:
   - `en-har` / `am-har`: the pair's non-Harari side, restricted to that
     language;
   - `har-en`: the pair's Harari side, restricted to pairs with an English
     other side.

   The top 12 with non-zero overlap are included.  Pairs with no shared token
   are not padded into the prompt.
3. **Grammar slice.**  The pronoun table, up to 48 attested verb-paradigm
   cells, and the `-it / -t` feminine-noun note, all from
   `grammar_reference.json` (never invented).
4. **Coverage.**  The share of content tokens that the lexicon actually
   covers, recorded as `evidence.term_coverage`.

The prompt restates the rules (use only the evidence, never invent a form, an
honest gap beats a guess), shows the evidence, gives the exact JSON shape, and
ends with the input.  The model is asked for:

```json
{"translation": "...", "script": "geez|latin|arabic",
 "back_translation": "...", "confidence": "high|medium|low",
 "alternatives": ["..."], "notes": "...",
 "matched_terms": [{"term": "...", "lexeme_id": "...", "gloss": "..."}]}
```

## Validation, retry, and "nothing"

`validate_reply` enforces the contract: all seven fields present, `translation`
a string, `script` in the allowed set, `confidence` in `high|medium|low`,
`alternatives` a list of strings capped at 3, `matched_terms` a list of objects
with `term` / `lexeme_id` / `gloss`.  A code fence around the JSON is tolerated;
anything else invalid triggers **one** repair request that repeats the error and
the previous reply.

If both replies are invalid, the result is an explicit empty answer
(`translation: ""`, `confidence: "low"`, an `engine error after retry` note).
The engine never fills the gap with a guess.  An empty input never calls the
model at all.

## Round trip and confidence

After a non-empty translation, the engine translates the output back in the
reverse direction (same resources, second request) and records:

- `roundtrip_text` - the back-translation;
- `roundtrip` - chrF-like character n-gram F-score (n = 1..3, beta = 2)
  between the back-translation and the original input.

The round trip is reported, not enforced: a bad back-translation does not
rewrite the forward answer.

`confidence` is derived from three evidence values:

| evidence | meaning |
|---|---|
| `term_coverage` | share of content input tokens covered by the lexicon |
| `roundtrip` | character n-gram similarity of the back-translation |
| `best_example_score` | best Jaccard overlap with a parallel pair |

- **high**: (`term_coverage >= 0.6` or `best_example_score >= 0.7`) **and**
  `roundtrip >= 0.55`
- **medium**: `term_coverage >= 0.3` or `best_example_score >= 0.4` or
  `roundtrip >= 0.4`
- **low**: everything else, and always low when there is no translation.

The model's own label is kept as `model_confidence` for inspection, but it
never becomes the published `confidence`.

## Suggestion ledger

`record_suggestion(input_text, direction, engine_output, suggestion, action)`
appends one JSON line to `results/translate_suggestions.jsonl`:

```json
{"ts": "...", "input": "...", "direction": "en-har",
 "engine": {...}, "suggestion": "...", "action": "correct|suggest|decline"}
```

The ledger is append-only: a human correction is evidence about the engine and
must never overwrite what the engine produced.

## Evaluation

`--eval N` (or `python -m harari_ctx.translate eval --n N`) samples N held-out
parallel pairs and runs them through the engine.

- **Seed**: `EVAL_SEED = 13`.
- **Sampling**: eligible pairs are sorted by
  `(source, locator, harari, parallel)`, then
  `random.Random(13).sample` picks positions in that sorted list.  The same
  corpus and seed always give the same rows.
- **Eligibility**: direction `en-har` or `am-har` (the reference must be
  Harari), pair `lang` matching the source language, both sides non-empty, and
  the non-Harari side in the expected script (Latin for English, Ethiopic for
  Amharic) because the corpus language labels drift.
- **Held out means held out**: each sampled pair is excluded from its own
  example pool for both the forward and the round-trip request.

Reported metrics:

- `roundtrip` mean / median (chrF-like similarity);
- `reference_lexicon_coverage` mean / median (share of reference Harari
  tokens attested in the lexicon);
- `headword_hit_rate` (share of rows where a lexeme attested in the reference
  also appears in the engine's `matched_terms`).

The artifact is `results/translate_eval.json`.

### Current committed numbers

The committed artifact is a **dry run with the offline nearest-example stub**
(`offline_complete`), because this environment has no `SUBQ_API_KEY`.  It
exercises the whole pipeline but measures retrieval quality, not the model:

| metric | value |
|---|---|
| n | 20 |
| roundtrip mean / median | 0.7084 / 0.8791 |
| reference lexicon coverage mean / median | 1.0 / 1.0 |
| headword hit rate | 0.8 |

Rerun with a key for real model numbers:

```sh
SUBQ_API_KEY=... python3 -m harari_ctx.translate eval --n 20
```

## CLI

```sh
python3 -m harari_ctx.translate translate "cold water" --direction en-har
python3 -m harari_ctx.translate translate --eval 20        # writes the eval artifact
python3 -m harari_ctx.translate eval --n 20 --offline      # stub dry run
python3 -m harari_ctx.translate suggest --input "cold water" --direction en-har \
    --engine '{"translation":"ውሃ"}' --suggestion "ውሃ ቀዝሕ" --action correct
```

`harari_ctx/cli.py` is intentionally untouched; this module owns its own CLI.

## Limits

- It is in-context reasoning, not a trained MT system: quality depends on the
  model, the evidence retrieved, and the length of the input.
- The gloss index is a heuristic.  Common gloss words have many candidates;
  exact-gloss ranking helps but does not make lookup perfect.
- The lexicon is a dictionary, not a grammar of running text.  Morphology is
  covered only by the attested paradigm slice.
- The round trip measures consistency, not correctness: a confidently wrong
  translation can round-trip well.
- `confidence` is a documented evidence heuristic, not a calibrated
  probability.
- The parallel corpus contains lexicographic glosses and example phrases, not
  a balanced modern corpus; evaluation numbers describe that corpus.
- No Amharic output direction is exposed, and Arabic-script output is only a
  script preference.
