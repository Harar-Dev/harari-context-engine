#!/usr/bin/env python3
"""Colab runner for the Latinization A/B: train, predict, chrF, archive.

Why a runner instead of a notebook: the A/B must differ in exactly one thing -
the Harari script on the source side - so both arms have to be produced by the
same command sequence. This script drives the existing ``train_lora.py`` and
``evaluate.py`` with the wide-LoRA recipe (LoRA on every linear layer), once per
arm, and archives the adapter plus predictions and the chrF report.

It needs a GPU and the ML stack, so it is not run here (the GPU is busy). The
``latin`` arm reads ``data/mt_sent_v2_lat`` (Harari latinized, translation side
untouched); ``fidel`` reads ``data/mt_sent_v2`` for the baseline.

Typical Colab use::

    python scripts/mt/train_runner_lat.py --arms latin fidel

    python scripts/mt/train_runner_lat.py --model google/mt5-small \
        --arms latin --epochs 5 --batch-size 8 --grad-accum 2
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

# Runs both from scripts/mt/ in the repo and flat on a Colab VM.
_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[2] if len(_HERE.parents) > 2 else Path.cwd()
DEFAULT_MODEL = "facebook/nllb-200-distilled-600M"
ARMS = {
    "latin": ROOT / "data" / "mt_sent_v2_lat",
    "fidel": ROOT / "data" / "mt_sent_v2",
}


def run(command: list[str], *, dry_run: bool) -> None:
    """Echo and run one step; a dry run only prints it."""
    print("+", " ".join(command), flush=True)
    if not dry_run:
        subprocess.run(command, check=True, cwd=ROOT)


def archive(
    *,
    tag: str,
    arm: str,
    adapter_dir: Path,
    predictions: Path,
    report: Path,
    archive_dir: Path,
    commands: list[list[str]],
) -> Path:
    """Bundle adapter, predictions, report and the commands that made them."""
    staging = archive_dir / f"{tag}-{arm}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    if adapter_dir.is_dir():
        shutil.copytree(adapter_dir, staging / "adapter")
    for path in (predictions, report):
        if path.is_file():
            shutil.copy2(path, staging / path.name)
    (staging / "run.json").write_text(
        json.dumps(
            {"tag": tag, "arm": arm, "commands": commands},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return Path(shutil.make_archive(str(staging), "zip", root_dir=staging))


def chrF_summary(report: Path) -> dict:
    """Overall and per-direction chrF from an evaluate.py report."""
    if not report.is_file():
        return {}
    data = json.loads(report.read_text(encoding="utf-8"))
    return {
        "overall": (data.get("overall") or {}).get("chrf"),
        "per_direction": {
            direction: (summary or {}).get("chrf")
            for direction, summary in (data.get("per_direction") or {}).items()
        },
        "sentences": data.get("sentences"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Latinization A/B runner (Colab)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="HF seq2seq model id")
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=sorted(ARMS),
        default=["latin"],
        help="latin = data/mt_sent_v2_lat, fidel = data/mt_sent_v2 baseline",
    )
    parser.add_argument("--data-dir", default=None,
                        help="override the latin arm's data directory")
    parser.add_argument("--tag", default="nllb-wide-lat", help="artifact name prefix")
    parser.add_argument("--output-root", default=str(ROOT / "models" / "mt_ab"))
    parser.add_argument("--results-dir", default=str(ROOT / "results" / "mt_ab"))
    parser.add_argument("--archive-dir", default=str(ROOT / "results" / "mt_ab"))
    parser.add_argument("--epochs", type=float, default=3.0)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=5e-4)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--max-source-length", type=int, default=128)
    parser.add_argument("--max-target-length", type=int, default=128)
    parser.add_argument("--num-beams", type=int, default=4)
    parser.add_argument("--split", default="eval")
    parser.add_argument("--no-archive", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    output_root = Path(args.output_root)
    results_dir = Path(args.results_dir)
    archive_dir = Path(args.archive_dir)
    for directory in (output_root, results_dir, archive_dir):
        if not args.dry_run:
            directory.mkdir(parents=True, exist_ok=True)

    summary: dict[str, dict] = {}
    for arm in args.arms:
        data_dir = Path(args.data_dir) if (args.data_dir and arm == "latin") else ARMS[arm]
        if not (data_dir / "train.src").is_file():
            raise SystemExit(f"{arm}: missing {data_dir / 'train.src'}")
        name = f"{args.tag}-{arm}"
        adapter_dir = output_root / name
        predictions = results_dir / f"{name}-predictions.txt"
        report = results_dir / f"{name}-eval.json"

        commands = [
            [
                sys.executable,
                str(ROOT / "scripts" / "mt" / "train_lora.py"),
                "--model", args.model,
                "--data-dir", str(data_dir),
                "--output-dir", str(adapter_dir),
                "--lora-all-linear",
                "--epochs", str(args.epochs),
                "--batch-size", str(args.batch_size),
                "--grad-accum", str(args.grad_accum),
                "--learning-rate", str(args.learning_rate),
                "--lora-r", str(args.lora_r),
                "--lora-alpha", str(args.lora_alpha),
                "--max-source-length", str(args.max_source_length),
                "--max-target-length", str(args.max_target_length),
            ],
            [
                sys.executable,
                str(ROOT / "scripts" / "mt" / "train_lora.py"),
                "--predict-only",
                "--model", args.model,
                "--adapter-dir", str(adapter_dir),
                "--data-dir", str(data_dir),
                "--split", args.split,
                "--predictions-out", str(predictions),
                "--batch-size", str(args.batch_size),
                "--num-beams", str(args.num_beams),
                "--max-source-length", str(args.max_source_length),
                "--max-target-length", str(args.max_target_length),
            ],
            [
                sys.executable,
                str(ROOT / "scripts" / "mt" / "evaluate.py"),
                "--predictions", str(predictions),
                "--data-dir", str(data_dir),
                "--split", args.split,
                "--out", str(report),
            ],
        ]
        for command in commands:
            run(command, dry_run=args.dry_run)

        if not args.no_archive and not args.dry_run:
            bundle = archive(
                tag=args.tag,
                arm=arm,
                adapter_dir=adapter_dir,
                predictions=predictions,
                report=report,
                archive_dir=archive_dir,
                commands=commands,
            )
            print(f"archived {bundle}", flush=True)
        summary[arm] = chrF_summary(report)

    print(json.dumps({"tag": args.tag, "model": args.model, "chrF": summary},
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
