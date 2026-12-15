# Cross-source verdict consistency

## Why

`results/cross_source_eval.jsonl` holds 400 Leslau-vs-source verdicts
(`agree`, `partial`, `conflict`, `insufficient`) produced by a single model
pass. The per-source rates in that file are only quotable if the verdicts are
stable. This check re-judges every pair a second time from the same evidence and
reports how often the two passes disagree.

## Method

1. `prepare` writes an evidence-only view of the 400 pairs (headwords, glosses,
   matched field, authority gloss, pages) and then moves the pass-1 file to
   `.tmp/`. Verdicts and pass-1 rationales are not in the view.
2. The reviewer judges all 400 pairs from that view, in corpus order, and writes
   `results/cross_source_eval_pass2.jsonl`. Pass 1 is not reopened until pass 2
   is on disk.
3. `compare` reads both passes, consolidates each pair and writes
   `results/cross_source_eval_consolidated.json`.

Reproduce:

```bash
python -m harari_ctx.eval_consistency prepare
# judge .tmp/cross_source_evidence_only.jsonl, write the pass-2 JSONL
python -m harari_ctx.eval_consistency compare
python -m unittest tests.test_eval_consistency
```

### Independence rule

Pass 2 must not see pass 1. The pass-1 file is stashed under `.tmp/` (git
ignored) before judging, and the evidence view deliberately drops the `verdict`
and pass-1 `evidence` fields. The stash is restored before committing so the
original artifact is not lost.

Disclosed caveat: five rows were briefly previewed during setup, before the
stash step. The other 395 were judged blind, and no pass-1 verdict was consulted
while judging. This is recorded rather than hidden.

### Consolidation rule

When the passes disagree there is no majority, so the stricter verdict is kept:

```
conflict > insufficient > partial > agree
```

`conflict` is strictest because it is the only positive claim that the senses
differ. `insufficient` outranks a bare `agree`/`partial` because one pass found
no meaning to compare. Every disagreement is marked `unstable`, even when the
stricter pick equals one of the two verdicts, so unstable pairs stay visible.

## Results

Overall, 400 pairs:

| view | agree | partial | conflict | insufficient | compatible rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| pass 1 | 284 | 58 | 46 | 12 | 0.8814 |
| pass 2 | 275 | 76 | 43 | 6 | 0.8909 |
| consolidated | 260 | 77 | 49 | 14 | 0.8731 |

Stability:

- exact agreement: **351 / 400 = 87.75%** (49 flips)
- collapsed to `{compatible, conflict, insufficient}`: 380 / 400 = 95.00%
- compatible-vs-conflict boundary (pairs where both passes are comparable):
  **377 / 385 = 97.92%** (8 boundary flips, 15 pairs excluded because one pass
  said `insufficient`)

Transition counts for the 49 flips:

| pass 1 -> pass 2 | count |
| --- | ---: |
| agree -> partial | 22 |
| partial -> agree | 7 |
| insufficient -> agree | 7 |
| conflict -> partial | 4 |
| partial -> conflict | 3 |
| agree -> insufficient | 2 |
| insufficient -> partial | 2 |
| conflict -> insufficient | 1 |
| conflict -> agree | 1 |

29 of 49 flips (59%) are the `agree`/`partial` boundary, which confirms that it
is the noisiest distinction. Nine flips involve `conflict` on one side.

### Per source

`exact` is the two-pass verdict agreement; `compatible`/`conflict` are rates
from the consolidated verdicts over comparable pairs (insufficient excluded).

| source | n | exact | compatible | conflict | insufficient |
| --- | ---: | ---: | ---: | ---: | ---: |
| Corpus-attested (machine gloss) | 9 | 0.8889 | 0.4444 | 0.5556 | 0.0000 |
| Gey Sinan (GitHub) | 101 | 0.9604 | 0.8200 | 0.1800 | 0.0099 |
| Glosbe (community) | 89 | 0.8539 | 0.8046 | 0.1954 | 0.0225 |
| Ritma Academy trilingual | 101 | 0.8416 | 0.9175 | 0.0825 | 0.0396 |
| Harari-Amharic (Yohannes33) | 100 | 0.8500 | 0.9892 | 0.0108 | 0.0700 |

The two largest dictionaries have the lowest exact stability: Ritma Academy
0.8416 and Yohannes33 0.8500. They fail in different ways. Ritma churns mostly
on `agree`/`partial`, so its compatible rate moves. Yohannes33 has **zero**
compatible-vs-conflict boundary flips (93/93) but 15 exact flips, mostly
`agree`/`partial` and `insufficient`/`agree`: its high/low verdict is stable, its
exact label is not. Gey Sinan is the most stable (0.9604 exact, 99/100 on the
boundary). The 9-pair corpus-attested source is too small to quote a rate from.

## What this means for the per-source rates

- Quote the compatible-vs-conflict rates before the exact verdicts. At that
  boundary the passes agree 97.92% of the time, so "does this source agree with
  Leslau" is a fairly stable question.
- Do not quote `agree` vs `partial` per source. One in eight verdicts changes
  exactly, and most of that is this boundary; a single pass is not reliable
  there.
- The consolidated compatible rate (0.8731) is lower than either pass (0.8814,
  0.8909) because disagreements are pushed toward the stricter verdict. That
  drop is the cost of not averaging noise away, not a regression.
- `insufficient` is unstable too: 7 pairs moved from `insufficient` to `agree`,
  mostly repeated-headword entries where the Amharic gloss is itself a valid
  meaning. Treat the `insufficient` bucket as fuzzy.
- This measures consistency, not correctness. Both passes are the same kind of
  single model judge, so shared blind spots never appear as flips. 87.75% exact
  agreement is an upper bound on single-pass reliability, not a gold-standard
  accuracy.
