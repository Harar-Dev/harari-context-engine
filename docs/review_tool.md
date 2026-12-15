# Script conflict review tool

The script-conflict queue contains the 1,035 `(lexeme, script)` items that the
deterministic evidence could not settle: 250 Ge'ez and 785 Arabic. This tool
lets the project owner decide them quickly, then feeds the decisions back into
the pipeline as `results/script_conflict_resolved.json`.

## Open the page

Open `docs/script_review.html` directly in a browser - double-click it, or:

```bash
xdg-open docs/script_review.html
```

The page is one self-contained file: inline CSS and JS, no network requests,
no external fonts, and it works offline from `file://`. Dark mode is the
default; the `Light` button switches and remembers the choice. Layout is
mobile-first.

## Work the queue

Each card shows one item:

- the lexeme, its headwords, part of speech and glosses;
- every candidate form with its attestation count, score and score
  components, plus the dictionary sources that attest it;
- the pass-1 and pass-2 model evidence;
- the margin over the runner-up and, when relevant, the fixed Ge'ez form used
  for Arabic derivation.

Pick a candidate, or choose `Keep unclear` when the evidence is genuinely
insufficient. An optional reviewer note is saved with the decision.

| key | action |
| --- | --- |
| `j` / `ArrowDown` | next item |
| `k` / `ArrowUp` | previous item |
| `1` - `4` | pick candidate 1-4 |
| `u` or `0` | keep unclear |
| `n` | focus the note field |
| `e` | export decisions |

Filters switch between all items, Ge'ez only and Arabic only; `Unreviewed only`
hides what is already decided. The progress bar counts decisions per script.

Decisions are stored in `localStorage` under `harari.scriptReview.v1`, so a
reload, a closed tab or a browser restart does not lose work. Clearing site
data for the file does.

## Export

Press `Export` (or `e`). The browser downloads a JSONL file named
`script_review_decisions_YYYY-MM-DD.jsonl`, one row per reviewed item:

```json
{"lexeme":"abala","script":"arabic","form":"ابلا","reviewer_note":""}
{"lexeme":"abo","script":"geez","form":null,"reviewer_note":"sources disagree"}
```

Only reviewed items are exported. `form: null` means "kept unclear": the item
is recorded as reviewed but is deliberately not resolved.

## Apply the export

`harari_ctx/review_apply.py` validates every row and merges the accepted ones
into `results/script_conflict_resolved.json`:

```bash
python3 -m harari_ctx.review_apply --decisions ~/Downloads/script_review_decisions_2026-12-15.jsonl
```

Useful options:

```bash
# validate and report without writing
python3 -m harari_ctx.review_apply --decisions decisions.jsonl --dry-run

# different base or output artifact
python3 -m harari_ctx.review_apply --decisions decisions.jsonl \
  --final results/script_conflict_final.json \
  --out results/script_conflict_resolved.json
```

Every row is checked against the real artifact:

- the lexeme/script pair must exist;
- `script` must be `geez` or `arabic`;
- `form` must be one of that item's own candidates (or `null` for unclear).

Applied records get `method: "human"`, `confidence: "reviewed"`, the chosen
form, the reviewer note and `previous_method`. A `null` form is a reviewed
"keep unclear": the record keeps its method, but gets `review_status:
"kept_unclear"` and the note, so the reason is not lost. Rows that fail
validation, and malformed JSON lines, are reported on stdout and dropped -
never guessed at. Untouched records keep their existing `map` / `scored` /
`agreed` / `review` method, and the top-level method counts are recomputed for
the resolved artifact. Re-running with a new export merges on top of the same
base artifact, so a later decision replaces an earlier one for the same item.

## Regenerate the page

After new adjudications, rebuild the page from the artifacts:

```bash
python3 -m harari_ctx.build_review_page
```

Defaults: `results/script_conflict_final.json`, `results/script_items.json`,
`results/lexicon_v1.json` in, `docs/script_review.html` out. The generator
embeds only records with `method = review`; it invents no candidates.

## Tests

```bash
python3 -m unittest tests.test_review_apply -v
```
