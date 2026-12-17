#!/usr/bin/env python3
"""LoRA fine-tuning for a Harari MT baseline on a free Colab GPU.

Why LoRA: a full fine-tune of even a 300M-600M seq2seq model needs far more
memory than a free T4 (16 GB) offers. LoRA freezes the base weights and trains
small low-rank matrices on the attention projections, which fits in 16 GB with
fp16 and keeps the adapter tiny (a few MB to download).

Why seq2seq: mT5-small and NLLB-200 are encoder-decoder models, the standard
shape for translation. The default is ``google/mt5-small`` because it is small,
multilingual and does not need language codes; ``facebook/nllb-200-distilled-600M``
is supported as an alternative with NLLB language tokens.

This script needs a GPU and the ML stack (torch, transformers, datasets, peft,
accelerate, sentencepiece). It is intentionally not run in CI; only its syntax
and its data/eval helpers are exercised locally.

Typical Colab use::

    python scripts/mt/train_lora.py \
        --model google/mt5-small \
        --data-dir data/mt \
        --output-dir models/mt5-small-harari-lora \
        --epochs 5 --batch-size 8 --grad-accum 2

Then generate eval predictions and score them::

    python scripts/mt/train_lora.py --predict-only \
        --adapter-dir models/mt5-small-harari-lora \
        --data-dir data/mt --split eval \
        --predictions-out results/mt_predictions.txt
    python scripts/mt/evaluate.py \
        --predictions results/mt_predictions.txt --data-dir data/mt
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from chrf import add_stats, chrf_score, chrf_stats  # noqa: E402

DEFAULT_MODEL = "google/mt5-small"
# mT5 has no language codes, so a short text prefix tells it the target language.
LANG_PREFIX = {"har-en": "en", "har-am": "am", "har-om": "om"}
# NLLB language codes. Harari itself is not in NLLB, so the source uses the
# closest supported language (Amharic, also Semitic and Ethiopic-script) as a
# surrogate. That is a compromise, not a claim that Harari is Amharic.
NLLB_SOURCE = "amh_Ethi"
NLLB_TARGET = {"har-en": "eng_Latn", "har-am": "amh_Ethi", "har-om": "gaz_Latn"}


def is_nllb(model_name: str) -> bool:
    return "nllb" in model_name.lower()


def read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def load_split(data_dir: Path, split: str, directions: set[str] | None = None):
    """Read the src/tgt/direction triple written by prepare_data.py.

    Rows keep their file order so predictions line up with the eval references.
    """
    sources = read_lines(data_dir / f"{split}.src")
    targets = read_lines(data_dir / f"{split}.tgt")
    direction_path = data_dir / f"{split}.direction"
    directions_list = read_lines(direction_path) if direction_path.exists() else ["all"] * len(sources)
    if not (len(sources) == len(targets) == len(directions_list)):
        raise SystemExit(f"{split}: src/tgt/direction line counts differ")
    rows = [
        (src, tgt, direction)
        for src, tgt, direction in zip(sources, targets, directions_list)
        if directions is None or direction in directions
    ]
    if not rows:
        raise SystemExit(f"{split}: no rows left after filtering directions")
    return rows


def format_source(text: str, direction: str, lang_prefix: bool) -> str:
    """Add the target-language hint used by mT5 (NLLB uses language tokens)."""
    if not lang_prefix:
        return text
    tag = LANG_PREFIX.get(direction)
    return f"{tag}: {text}" if tag else text


def encode_example(tokenizer, source: str, target: str, direction: str, args) -> dict:
    """Tokenize one pair into model inputs plus labels."""
    src_text = source if is_nllb(args.model) else format_source(source, direction, args.lang_prefix)
    model_inputs = tokenizer(
        src_text,
        max_length=args.max_source_length,
        truncation=True,
    )
    label_ids = tokenizer(
        text_target=target,
        max_length=args.max_target_length,
        truncation=True,
    )["input_ids"]
    if is_nllb(args.model):
        # NLLB's decoder starts with a target-language token.
        code = NLLB_TARGET.get(direction)
        if code:
            label_ids = [tokenizer.convert_tokens_to_ids(code)] + label_ids
    model_inputs["labels"] = label_ids
    return model_inputs


class ParallelDataset:
    """Minimal map-style dataset (duck-typed, so no torch import is needed here)."""

    def __init__(self, rows, tokenizer, args):
        self.rows = rows
        self.tokenizer = tokenizer
        self.args = args

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> dict:
        source, target, direction = self.rows[index]
        return encode_example(self.tokenizer, source, target, direction, self.args)


def lora_target_modules(model_name: str) -> list[str]:
    """Attention projections to adapt.

    T5 names them q/v; NLLB (BART-style) names them q_proj/v_proj. Adapting
    only query/value keeps the adapter small and is the usual LoRA baseline.
    """
    if is_nllb(model_name):
        return ["q_proj", "v_proj"]
    return ["q", "v"]


def _target_modules(model, args) -> list[str]:
    """All linear layers when asked - a new language needs more room than q/v.

    Keeps lm_head out: it maps to the shared vocabulary and adapting it would
    fight the tokenizer.
    """
    if not args.lora_all_linear:
        return lora_target_modules(args.model)
    import torch

    names = {
        name.split(".")[-1]
        for name, mod in model.named_modules()
        if isinstance(mod, torch.nn.Linear) and "lm_head" not in name
    }
    return sorted(names)


def build_training_arguments(cls, kwargs: dict):
    """Support both the old ``evaluation_strategy`` and new ``eval_strategy``.

    Transformers 5 also dropped fields that older versions accepted (e.g.
    ``warmup_ratio``), so anything the installed version does not accept is
    dropped with a warning instead of crashing the run on a Colab VM we do
    not control.
    """
    params = inspect.signature(cls.__init__).parameters
    if "eval_strategy" in params:
        kwargs["eval_strategy"] = "epoch"
    elif "evaluation_strategy" in params:
        kwargs["evaluation_strategy"] = "epoch"
    has_var_kw = any(p.kind == p.VAR_KEYWORD for p in params.values())
    if not has_var_kw:
        for key in sorted(k for k in kwargs if k not in params):
            print(f"[train] dropping unsupported TrainingArguments field: {key}")
            kwargs.pop(key)
    return cls(**kwargs)


def build_trainer_kwargs(trainer_cls, kwargs: dict, tokenizer) -> dict:
    """Transformers renamed ``tokenizer`` to ``processing_class``; support both."""
    params = inspect.signature(trainer_cls.__init__).parameters
    if "processing_class" in params:
        kwargs["processing_class"] = tokenizer
    else:
        kwargs["tokenizer"] = tokenizer
    return kwargs


def train(args) -> None:
    import torch
    from peft import LoraConfig, TaskType, get_peft_model
    from transformers import (
        AutoModelForSeq2SeqLM,
        AutoTokenizer,
        DataCollatorForSeq2Seq,
        Seq2SeqTrainer,
        Seq2SeqTrainingArguments,
    )

    directions = set(args.direction) if args.direction else None
    train_rows = load_split(Path(args.data_dir), "train", directions)
    dev_rows = load_split(Path(args.data_dir), "dev", directions)
    print(f"train rows: {len(train_rows)}, dev rows: {len(dev_rows)}")

    tokenizer_kwargs = {}
    if is_nllb(args.model):
        tokenizer_kwargs["src_lang"] = args.source_lang
    tokenizer = AutoTokenizer.from_pretrained(args.model, **tokenizer_kwargs)
    model = AutoModelForSeq2SeqLM.from_pretrained(args.model)

    lora_config = LoraConfig(
        task_type=TaskType.SEQ_2_SEQ_LM,
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=args.lora_dropout,
        target_modules=_target_modules(model, args),
        bias="none",
    )
    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()
    model.config.use_cache = False

    if args.gradient_checkpointing:
        model.gradient_checkpointing_enable()
        # LoRA + checkpointing needs inputs to require grad, or the adapter
        # receives no gradient.
        model.enable_input_require_grads()

    def compute_metrics(eval_pred) -> dict:
        predictions, labels = eval_pred
        if isinstance(predictions, tuple):
            predictions = predictions[0]
        decoded_predictions = tokenizer.batch_decode(predictions, skip_special_tokens=True)
        labels = labels.copy()
        labels[labels == -100] = tokenizer.pad_token_id
        decoded_labels = tokenizer.batch_decode(labels, skip_special_tokens=True)
        stats: list = []
        for hyp, ref in zip(decoded_predictions, decoded_labels):
            stats = add_stats(stats, chrf_stats(hyp, ref, args.char_order, args.word_order))
        return {"chrf": round(chrf_score(stats, args.beta), 4)}

    training_args = build_training_arguments(
        Seq2SeqTrainingArguments,
        {
            "output_dir": args.output_dir,
            "per_device_train_batch_size": args.batch_size,
            "per_device_eval_batch_size": args.batch_size,
            "gradient_accumulation_steps": args.grad_accum,
            "learning_rate": args.learning_rate,
            "num_train_epochs": args.epochs,
            "warmup_ratio": 0.05,
            "weight_decay": 0.01,
            "logging_steps": 50,
            "save_total_limit": 2,
            "predict_with_generate": True,
            "generation_max_length": args.max_target_length,
            "fp16": args.fp16 and torch.cuda.is_available(),
            "report_to": "none",
            "seed": args.seed,
        },
    )

    trainer = Seq2SeqTrainer(
        **build_trainer_kwargs(
            Seq2SeqTrainer,
            {
                "model": model,
                "args": training_args,
                "train_dataset": ParallelDataset(train_rows, tokenizer, args),
                "eval_dataset": ParallelDataset(dev_rows, tokenizer, args),
                "data_collator": DataCollatorForSeq2Seq(tokenizer, model=model, padding=True),
                "compute_metrics": compute_metrics,
            },
            tokenizer,
        )
    )
    # Resume from the last checkpoint if a previous run on the same output dir
    # died (a Colab VM can be reclaimed mid-run). Without this every restart
    # throws the trained steps away.
    resume = any(Path(args.output_dir).glob("checkpoint-*"))
    if resume:
        print(f"[train] resuming from the last checkpoint in {args.output_dir}")
    trainer.train(resume_from_checkpoint=resume or None)
    trainer.save_model(args.output_dir)
    tokenizer.save_pretrained(args.output_dir)

    meta = {
        "base_model": args.model,
        "adapter_type": "lora",
        "lora": {
            "r": args.lora_r,
            "alpha": args.lora_alpha,
            "dropout": args.lora_dropout,
            "target_modules": lora_target_modules(args.model),
        },
        "directions": sorted(directions) if directions else "all",
        "lang_prefix": args.lang_prefix and not is_nllb(args.model),
        "train_rows": len(train_rows),
        "dev_rows": len(dev_rows),
        "epochs": args.epochs,
        "batch_size": args.batch_size,
        "grad_accum": args.grad_accum,
        "learning_rate": args.learning_rate,
        "max_source_length": args.max_source_length,
        "max_target_length": args.max_target_length,
    }
    (Path(args.output_dir) / "training_meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"saved adapter and tokenizer to {args.output_dir}")


def predict(args) -> None:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    adapter_dir = Path(args.adapter_dir)
    meta_path = adapter_dir / "training_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    base_model = args.model or meta.get("base_model")
    if not base_model:
        raise SystemExit(
            "predict needs --model or base_model in training_meta.json: "
            "loading an adapter into the wrong base model fails confusingly"
        )

    tokenizer_kwargs = {}
    if is_nllb(base_model):
        tokenizer_kwargs["src_lang"] = args.source_lang
    tokenizer = AutoTokenizer.from_pretrained(adapter_dir, **tokenizer_kwargs)
    model = AutoModelForSeq2SeqLM.from_pretrained(base_model)
    model = PeftModel.from_pretrained(model, adapter_dir)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device)
    model.eval()

    rows = load_split(Path(args.data_dir), args.split, None)
    predictions = [""] * len(rows)
    # Group by direction so NLLB can force the right target-language token.
    by_direction: dict[str, list[int]] = {}
    for index, (_, _, direction) in enumerate(rows):
        by_direction.setdefault(direction, []).append(index)

    for direction, indices in by_direction.items():
        forced_bos = None
        if is_nllb(base_model):
            code = NLLB_TARGET.get(direction)
            if code:
                forced_bos = tokenizer.convert_tokens_to_ids(code)
        for start in range(0, len(indices), args.batch_size):
            batch_indices = indices[start:start + args.batch_size]
            texts = [
                rows[i][0] if is_nllb(base_model)
                else format_source(rows[i][0], direction, args.lang_prefix)
                for i in batch_indices
            ]
            inputs = tokenizer(
                texts,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=args.max_source_length,
            ).to(device)
            with torch.no_grad():
                generated = model.generate(
                    **inputs,
                    max_new_tokens=args.max_target_length,
                    num_beams=args.num_beams,
                    forced_bos_token_id=forced_bos,
                )
            decoded = tokenizer.batch_decode(generated, skip_special_tokens=True)
            for i, text in zip(batch_indices, decoded):
                predictions[i] = " ".join(text.split())

    out = Path(args.predictions_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(predictions) + "\n", encoding="utf-8")
    print(f"wrote {len(predictions)} predictions to {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LoRA seq2seq training for Harari MT")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help=f"HF model id (default: {DEFAULT_MODEL})")
    parser.add_argument("--data-dir", default="data/mt")
    parser.add_argument("--output-dir", default="models/harari-mt-lora")
    parser.add_argument("--direction", action="append",
                        help="restrict to a direction, repeatable (default: all)")
    parser.add_argument("--epochs", type=float, default=5.0)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--grad-accum", type=int, default=2)
    parser.add_argument("--learning-rate", type=float, default=1e-3,
                        help="LoRA tolerates a higher LR than full fine-tuning")
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-all-linear", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--lora-dropout", type=float, default=0.05)
    parser.add_argument("--max-source-length", type=int, default=128)
    parser.add_argument("--max-target-length", type=int, default=128)
    parser.add_argument("--beta", type=float, default=2.0)
    parser.add_argument("--char-order", type=int, default=6)
    parser.add_argument("--word-order", type=int, default=0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--fp16", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--gradient-checkpointing", action=argparse.BooleanOptionalAction,
                        default=False)
    parser.add_argument("--lang-prefix", action=argparse.BooleanOptionalAction, default=True,
                        help="prepend the target language for mT5")
    parser.add_argument("--source-lang", default=NLLB_SOURCE,
                        help="NLLB source language code (surrogate for Harari)")
    parser.add_argument("--predict-only", action="store_true")
    parser.add_argument("--adapter-dir", default=None)
    parser.add_argument("--split", default="eval")
    parser.add_argument("--predictions-out", default="results/mt_predictions.txt")
    parser.add_argument("--num-beams", type=int, default=4)
    args = parser.parse_args(argv)

    if args.predict_only:
        if not args.adapter_dir:
            parser.error("--predict-only needs --adapter-dir")
        predict(args)
    else:
        train(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
