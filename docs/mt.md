# Harari MT baseline: plan and honest limits

A small fine-tuned multilingual model on a free Colab GPU gives us a cheap,
always-available translation baseline next to the whole-context Savant engine.
The engine is smart but pays a long-context request per call; the baseline is
dumb but fast, offline and nearly free. They answer different needs.

This kit contains the data prep, a chrF implementation, an evaluation script,
a LoRA training script and a Colab notebook.

## Data

Source (read-only): `/home/hash/projects/harari/external_sources/splits/`
with `train.jsonl`, `dev.jsonl`, `eval.jsonl`, `rejected.jsonl` and
`report.json`. Each row is a pair with `harariText`, `translation`,
`languagePair`, provenance fields and a tier.

`scripts/mt/prepare_data.py` keeps Harari-to-X directions, with Harari always
the source. The default is `har-en,har-am`; `har-om` is available with
`--directions har-en,har-am,har-om`. Counts from the real splits:

| split | rows | har-am | har-en |
|---|---:|---:|---:|
| train | 17,508 | 10,981 | 6,527 |
| dev | 650 | 597 | 53 |
| eval | 642 | 583 | 59 |
| total | 18,800 | 12,161 | 6,639 |

The 9,521 `har-om` rows are dropped by default. The full splits report says
train 26,115 / dev 1,126 / eval 1,080 with 0 cross-split leaks, so the
read-only splits are already leak-free; this script only filters and cleans.

Normalisation is intentionally light: NFC, remove zero-width/control noise,
collapse whitespace. `harari_ctx.normalize.normalize` exists for headword
*matching*: it strips diacritics and casefolds, which would destroy information
a translation model needs. It is used only to drop pairs whose two sides are
identical after matching.

Output (`data/mt/`):

```
train.src train.tgt train.direction
dev.src   dev.tgt   dev.direction
eval.src  eval.tgt  eval.direction
manifest.json
```

The `.direction` sidecar keeps the combined files usable for multilingual
training and per-direction scoring without putting a language token in the
text itself. `manifest.json` records counts per direction, source-script
counts, file hashes and what was dropped. The script is deterministic: same
input, same bytes.

A `results/parallel_corpus.jsonl` fallback exists for when the splits are
absent. It has no leak-free split, so everything goes to train and dev/eval
stay empty. That is enough to train, not to evaluate honestly.

## Model choice

**Default: `google/mt5-small` (about 300M parameters).** It is multilingual,
uses no language codes (a short `en:` / `am:` prefix is added to the source),
fits a T4 with LoRA, and trains in a reasonable time. mT5 was trained on
Amharic, so Ethiopic script is represented in its vocabulary.

**Alternative: `facebook/nllb-200-distilled-600M`.** A stronger multilingual
MT model, but Harari is not one of its languages. The script uses Amharic
(`amh_Ethi`) as the source surrogate and the real target code (`eng_Latn`,
`amh_Ethi`) for the decoder. That is a compromise, not a claim that Harari is
Amharic. It is larger and needs a smaller batch.

Neither model has meaningful Harari coverage. This is fine-tuning, not
zero-shot translation.

## LoRA settings

Defaults for mT5-small:

| setting | value | why |
|---|---|---|
| LoRA rank | 16 | enough capacity for a small parallel set without overfitting |
| LoRA alpha | 32 | standard 2x rank scaling |
| LoRA dropout | 0.05 | light regularisation on tiny data |
| target modules | `q`, `v` | usual LoRA baseline; keeps the adapter small |
| learning rate | 1e-3 | LoRA tolerates a much higher LR than full fine-tuning |
| batch | 8 x 2 accumulation | effective 16, fits 16 GB with fp16 |
| epochs | 5 | watch dev chrF; stop when it stops improving |
| max lengths | 128 / 128 | dictionary glosses are short; check truncation if you raise them |

For NLLB-600M use `--batch-size 4 --grad-accum 4 --learning-rate 5e-4` and
fewer epochs. LoRA still fits because only `q_proj`/`v_proj` are trained.

The adapter plus tokenizer is saved to `--output-dir`, together with
`training_meta.json` (base model, LoRA config, row counts). The base weights
are not saved, so keep the model id.

## Expected quality

Low to moderate. Treat any number as a measurement to replace, not a promise.
Ballpark before running: chrF in the 20-40 range for `har-am`, probably lower
and noisier for `har-en` because it has half the data and a script mix. A
reference copy scores 100; unrelated text scores near 0.

Why the ceiling is low:

- Most pairs are dictionary glosses, often one Harari word against an Amharic
  definition with several senses separated by semicolons. The model learns
  lexicon lookup more than sentence translation.
- 6,527 `har-en` training pairs is very little for a multilingual model.
- Harari orthography varies across sources, and the eval sets are small.

The baseline is still useful: it is an instant first draft, a sanity check for
the engine, and a floor that any better system should beat.

## How it complements the in-context engine

- **Baseline**: fast, cheap, offline translation for bulk or interactive drafts.
- **Engine**: whole-corpus context, sense disambiguation, terminology and long
  documents. It is the right tool when the question needs the whole lexicon.
- **Together**: use the baseline for a first pass and the engine for
  post-editing, terminology checks or hard passages. A rising chrF floor also
  makes engine regressions visible.

## What would make this fail

- **Tiny data.** 12k `har-am` and 6.6k `har-en` pairs, many of them single
  words. The model can memorise the training lexicon and still fail on unseen
  sentences. Dev chrF may rise while eval chrF stays flat.
- **Oromo vs Amharic confusion.** Both directions share the Harari source
  side but have different targets and scripts. A mixed model can emit the
  wrong language. Mitigation: the language prefix, or train one direction per
  run with `--direction har-en`.
- **Script mismatch.** Harari appears in Ethiopic script and in Latin
  transliteration (the Gey Sinan source). In train, `har-en` has 4,622
  Latin-script and 1,905 Ethiopic-script Harari rows; dev and eval `har-en` are
  entirely Ethiopic. A model can learn a script shortcut that does not
  transfer. Mitigation: transliterate to one script, or stratify and report
  per script.
- **Overfitting on 6.5k `har-en` pairs.** Eval `har-en` is only 59 sentences
  and dev is 53. A few points of chrF are noise. Do not tune on eval; use dev,
  and treat single-run differences under a few points as inconclusive.
- **Gloss artefacts.** Targets contain dictionary conventions (semicolons,
  parentheticals, multiple senses) that are not natural translation. The model
  may copy them.
- **Metric limits.** chrF is a single-reference string metric. It rewards
  character overlap, not meaning, and short segments are noisy. Per-direction
  corpus scores are more stable than sentence scores.
- **Tokenizer and truncation.** Ethiopic text can tokenise into many pieces.
  Long definitions may be cut at 128 tokens. Check the truncated fraction if
  scores look strange.
- **Free Colab.** Quota, disconnects and a 16 GB T4 mean no serious
  hyperparameter search. One run is one sample.

## Status and what is untested

Tested locally: `prepare_data.py` on the real splits, the chrF unit tests,
`evaluate.py` with perfect and degraded predictions, `py_compile` on every
script, and the notebook's JSON validity.

**Not tested: actual GPU training, generation, the NLLB path, and the notebook
end to end.** There is no GPU in this environment. The notebook is marked
untested-on-GPU and should be run once on Colab before anyone trusts its
numbers.
