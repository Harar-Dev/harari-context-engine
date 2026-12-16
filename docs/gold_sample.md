# Human gold sample review

The project owes a human gold sample: real human verdicts on a random but
representative set of lexicon entries. The owner reviews 200 entries in
`docs/gold_sample.html`, exports the verdicts as JSONL, and
`harari_ctx.gold_apply` validates them into `results/gold_sample.jsonl` plus a
summary. The page deliberately does **not** show the machine's cross-source
opinion (`results/cross_source_eval.json`), because the human verdict has to be
independent or it measures agreement with the model, not correctness.

## How the sample is drawn

`harari_ctx/build_gold_page.py` draws it deterministically:

- **Seed:** `20261216` (`SEED`), sample size **200** (`SAMPLE_SIZE`).
- **Source strata:** the five source labels that attest the most lexemes, plus
  `other`. Ranking is by number of lexemes attesting the label, descending,
  then by label. In this lexicon those are: Harari-Amharic dictionary
  (Yohannes33), Harari Ritma Academy, Gey Sinan, `vision`, Glosbe. A lexeme
  belongs to the highest-ranked source it attests; everything else is `other`.
- **Concordance strata:** `unattested` = 0 occurrences, `weakly_attested` =
  1-2, `attested` = 3+. Counts come from `results/concordance.jsonl`.
- **Allocation:** one card is guaranteed to every non-empty stratum, then the
  remaining cards follow stratum sizes by the largest-remainder method. With
  200 cards over 18 non-empty strata that is 18 guaranteed plus 182
  proportional.
- **Within a stratum:** `random.Random("SEED|source|bucket").sample(sorted(keys), n)`.
  Sorting makes the draw independent of JSON insertion order, and the per-stratum
  seed means adding a source cannot reshuffle the other strata.
- **Card order:** shuffled with `"SEED|order"`, so the page is not visually
  grouped by stratum.

The resulting strata (regenerate to reproduce):

| source | attested | weakly attested | unattested |
| --- | ---: | ---: | ---: |
| Gey Sinan Harari dictionary | 20 | 23 | 2 |
| Glosbe English-Harari dictionary | 4 | 6 | 1 |
| Harari Ritma Academy trilingual dictionary | 2 | 3 | 2 |
| Harari-Amharic dictionary (Yohannes33) | 59 | 41 | 2 |
| other (all remaining sources) | 6 | 11 | 2 |
| vision | 5 | 9 | 2 |
| **total** | **96** | **93** | **11** |

For reference, the whole lexicon splits into 9,577 attested, 9,148 weakly
attested and 406 unattested lexemes. The sample deliberately over-samples the
small strata and the unattested bucket so they are not lost.

Regenerate the page:

```bash
python3 -m harari_ctx.build_gold_page
# --lexicon, --concordance, --out, --seed and --size are optional overrides
```

## How to review

Open `docs/gold_sample.html` in a browser (`xdg-open docs/gold_sample.html`).
It is one self-contained file: inline CSS and JS, no network requests, no
external fonts, works offline from `file://`. Dark is the default; `Light`
switches and remembers the choice.

Each card shows the lexeme, its headwords, POS, every script form with its
attestation count, every unified sense with its exact source variants and the
sources of each variant, the concordance count and the source labels. Judge
whether the entry's senses are right for that word:

- **correct** - the senses are right.
- **partial** - some senses are right, some are wrong or missing.
- **incorrect** - the senses are wrong.

Optionally write a corrected gloss and a note. Nothing from the model is shown,
so the verdict is the reviewer's own.

| key | action |
| --- | --- |
| `j` / `ArrowDown` | next card |
| `k` / `ArrowUp` | previous card |
| `1` | correct |
| `2` | partial |
| `3` | incorrect |
| `g` | focus the corrected gloss |
| `n` | focus the note |
| `e` | export |

`Unreviewed only` hides cards that already have a verdict. The progress bar
counts verdicts. Work is stored in `localStorage` under `harari.goldReview.v1`,
so a reload or browser restart does not lose it; clearing site data for the
file does.

## Export and apply

Press `Export` (or `e`). The browser downloads
`gold_sample_verdicts_YYYY-MM-DD.jsonl`, one row per reviewed entry:

```json
{"lexeme":"asada","verdict":"correct","corrected_gloss":null,"note":null}
{"lexeme":"haf faya","verdict":"partial","corrected_gloss":"to break apart","note":"one sense off"}
```

Only reviewed entries are exported; blank optional fields become `null`.

Apply the export:

```bash
python3 -m harari_ctx.gold_apply --verdicts ~/Downloads/gold_sample_verdicts_2026-12-16.jsonl
```

Useful options:

```bash
# validate and report without writing
python3 -m harari_ctx.gold_apply --verdicts verdicts.jsonl --dry-run

# different input or output paths
python3 -m harari_ctx.gold_apply --verdicts verdicts.jsonl \
  --lexicon results/lexicon_v1.json \
  --concordance results/concordance.jsonl \
  --out results/gold_sample.jsonl \
  --summary results/gold_sample_summary.json
```

Every row is checked:

- `lexeme` must exist in the lexicon **and** be one of the deterministic 200
  sample entries (`--seed`/`--size` must match the page);
- `verdict` must be `correct`, `partial` or `incorrect`;
- `corrected_gloss` and `note` must be strings or `null` (blank becomes
  `null`).

Accepted rows are written to `results/gold_sample.jsonl` in sample order.
Rejected rows and duplicates are printed and dropped, never guessed at; a
duplicate keeps the last verdict. `results/gold_sample_summary.json` holds the
counts per verdict, per source and per concordance bucket. A lexeme can attest
several sources, so the per-source totals can exceed the number of verdicts.
Agreement with the machine is intentionally **not** computed here - this is
human data, and comparing it with `results/cross_source_eval.json` is a later,
separate step.

## Tests

```bash
python3 -m unittest tests.test_gold_apply -v
```
