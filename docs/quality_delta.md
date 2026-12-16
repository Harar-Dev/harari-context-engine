# Quality delta: the whole-dataset question before and after the pipeline

`harari_ctx.quality_delta` asks Savant the same reconcile question three times
over two datasets and compares the answers:

| run | input | where it is saved |
|---|---|---|
| original | `results/dataset_reconcile.json`, produced earlier from `dataset.slim.json` (31,756 entries) | already in the repo |
| control | the same prompt on the current `dataset.slim.json` view | `results/quality_delta_control_run.json` |
| v2 | the same prompt on the `dataset_v2.json` view | `results/quality_delta_v2_run.json` |

The comparison is `results/quality_delta.json`; the code is
`harari_ctx/quality_delta.py` and the tests are `tests/test_quality_delta.py`.

Why a control: the model does not answer deterministically. Running the same
question twice on (nearly) the same data measures how much "new" and "gone"
is just the model being reworded, before any of it can be credited to the
pipeline.

## Method

- The prompt is imported from `harari_ctx.tasks` (`dataset_reconcile.md`); it
  was not edited between runs.
- One request per view, `max_tokens=24000`, model `subq-savant-1.4`, no
  retries or sampling knobs. Each reply and its usage are saved raw.
- Replies are parsed with the existing `_extract_json`. A reply that does not
  parse is recorded as invalid rather than turned into findings.
- The control request stalled once and hit the client's 1800 s socket
  timeout; it was retried (`--only control --timeout 3600`) and succeeded in
  129.5 s. The v2 request succeeded first time in 192.0 s. On the successful
  control, 1,535,744 of 1,535,811 prompt tokens were served from cache, so
  the shared original prefix is cheap to re-ask, as expected.

## The v2 adapter

`dataset_v2.json` is a list of merged lexemes, so one v2 line is one lexeme,
not one source entry. Each field maps to the original compact line as follows:

| view field | v2 field | mapping |
|---|---|---|
| `H` | `headword` | the elected spelling; `headword_canonical` is not used because the original H was never normalized |
| `G` | `scripts.geez` | the elected attested form |
| `A` | `scripts.arabic` | the elected attested form; if none is attested, the first high-confidence derived form (derived forms carry no `elected` flag) |
| `P` | `pos` | omitted when a POS conflict left it `null`, as the original omitted a missing POS |
| `D` | `senses[].canonical_gloss` | first 3, joined by ` | ` (the original cap and separator) |
| `S` | `sources` | every source label joined by ` | `; the original had one source per line and truncating would make merged sources indistinguishable |

The view shows the elected form per script. v2 keeps every script variant and
a `script_conflict` flag, but the compact format has one G and one A, so
non-elected spellings are not visible to the model. That limits what this
measurement can see: a conflict that only exists between non-elected forms is
invisible in both the v2 line and this delta.

## Input drift

The original reconcile and the write-back ran on 31,756 entries. The current
`dataset.slim.json` has **31,745**. Comparing its ids with v2's entry
provenance: 31,735 shared, 21 only in v2, 10 only in the current original.
The file is rebuilt by hand, so it changed after v2 was derived.

The control is therefore on 99.97% the same data, not byte-identical: its
prompt is 1,535,811 tokens against the saved run's 1,536,188 (377 fewer).
That drift is one more source of difference between original and control,
but it is far too small to explain the item churn below.

## Counts

Prompt tokens: original 1,536,188, control 1,535,811, v2 1,391,674. All three
replies were valid JSON.

| section | original | control | v2 | noise (control vs original): same/new/gone | delta (v2 vs control): same/new/gone |
|---|---|---|---|---|---|
| cross_script_conflicts | 23 | 12 | 7 | 0 / 12 / 23 | 0 / 7 / 12 |
| duplicate_or_split_entries | 24 | 25 | 13 | 5 / 20 / 19 | 0 / 13 / 25 |
| morphology | 38 | 32 | 31 | 4 / 28 / 34 | 3 / 28 / 29 |
| data_quality | 12 | 10 | 10 | 0 / 10 / 12 | 0 / 10 / 10 |

`morphology` and `data_quality` counts are flattened items (rules, forms,
examples, source complaints, fixes). Matching is exact after diacritic and
case folding: a paraphrase counts as one gone and one new, which is why the
noise columns are so large.

## The honest read

**The model's noise is bigger than most of the signal.** Re-running the same
question on the same data repeats almost nothing verbatim: 0 of 23
cross-script findings, 5 of 24 duplicate findings, 4 of 38 morphology items,
0 of 12 data-quality items. Any story based on an item appearing or
disappearing is unsupported unless it survives that churn.

**Cross-script conflicts: no demonstrated improvement.** The count falls
23 -> 12 -> 7, but the control alone falls from 23 to 12 (a drop of 11) while
v2 only falls 5 further. The apparent gain is smaller than the model's own
swing on unchanged data. v2 still shows script disagreements, now mostly
inside a single elected line (Latin vs Ge'ez vs Arabic not representing the
same consonants, or one script being a fragment).

**Duplicate or split entries: the one change larger than noise, still
partial.** The count is 24 -> 25 -> 13. The control did not drop at all, while
v2 halved it. That is the only count change that clearly exceeds the control's
variation. But no duplicate item matched verbatim between control and v2, and
v2 still reports 13 clusters such as `addünya`/`addinya`,
`harbānño`/`harbaniio`/`harbāño`, `qurān`/`qur'an`/`quran`. The pipeline merged
lexemes by normalized spelling; variants that differ in vowels or apostrophes
survive as separate lexemes. So duplicates were reduced, not removed, and the
evidence is a count, not the same items being resolved.

**Morphology: no measurable change.** 38 -> 32 -> 31, with only 3 items shared
between control and v2. The model describes roughly the same morphology each
time in different words. Nothing here can be attributed to the pipeline.

**Data quality: no change.** 12 -> 10 -> 10, with zero shared items. The Ge'ez
coverage text still says the same thing in all three runs: coverage is
uneven, many entries have no Ge'ez or only a fragment, and vision/OCR and the
Leslau index are the worst sources. The pipeline did not fix that class of
problem, and this question cannot show that it did.

## Conclusion

On this whole-dataset question, the pipeline's only visible effect beyond the
model's noise is a reduction in reported duplicate/split entries (roughly
half), and even that is a count-level result while the remaining duplicates
are still real. Cross-script conflicts, morphology and data quality show no
improvement that survives the control. The model's run-to-run variation is
large enough that a single before/after pass cannot support a stronger claim;
a repeat of each run would be needed to bound the noise properly.
