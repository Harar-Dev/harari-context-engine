#!/usr/bin/env python3
"""Score MT predictions with chrF, overall and per translation direction.

Why a separate script: the training notebook only needs to dump one prediction
per input line; scoring stays reproducible outside Colab and can be run on any
machine. References and direction labels come from the files written by
``prepare_data.py`` (``<split>.tgt`` and ``<split>.direction``).

Corpus scores aggregate n-gram counts across sentences before computing F
(see ``chrf.py``); the report also keeps the mean sentence score because the
two answer different questions ("how good is the system" vs "how good is a
typical sentence").
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

# The script normally lives at scripts/mt/evaluate.py inside the repo, but it
# also runs standalone on a Colab VM (flat /content). Fall back to the cwd so
# the default paths never crash the import.
_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[2] if len(_HERE.parents) > 2 else Path.cwd()
sys.path.insert(0, str(_HERE.parent))

from chrf import add_stats, chrf_score, chrf_stats  # noqa: E402

DEFAULT_DATA = ROOT / "data" / "mt"
DEFAULT_OUT = ROOT / "results" / "mt_chrf_report.json"


def read_lines(path: Path) -> list[str]:
    """Read a text file as lines, preserving empty lines as empty strings."""
    return path.read_text(encoding="utf-8").splitlines()


def evaluate(
    predictions: list[str],
    references: list[str],
    directions: list[str],
    beta: float,
    char_order: int,
    word_order: int,
) -> dict:
    """Aggregate chrF statistics and return the JSON-ready report body."""
    if len(predictions) != len(references):
        raise ValueError(
            f"prediction/reference count mismatch: {len(predictions)} vs {len(references)}"
        )
    if len(directions) != len(references):
        raise ValueError(
            f"direction/reference count mismatch: {len(directions)} vs {len(references)}"
        )

    overall_stats: list = []
    stats_by_direction: dict[str, list] = defaultdict(list)
    sentence_scores: dict[str, list[float]] = defaultdict(list)
    empty = 0

    for hyp, ref, direction in zip(predictions, references, directions):
        sentence_stats = chrf_stats(hyp, ref, char_order, word_order)
        overall_stats = add_stats(overall_stats, sentence_stats)
        stats_by_direction[direction] = add_stats(stats_by_direction[direction], sentence_stats)
        sentence_scores[direction].append(chrf_score(sentence_stats, beta))
        if not hyp.strip():
            empty += 1

    def _summary(stats: list, scores: list[float]) -> dict:
        return {
            "chrf": round(chrf_score(stats, beta), 4),
            "mean_sentence_chrf": round(sum(scores) / len(scores), 4) if scores else 0.0,
            "sentences": len(scores),
        }

    per_direction = {
        direction: _summary(stats_by_direction[direction], sentence_scores[direction])
        for direction in sorted(stats_by_direction)
    }
    all_scores = [score for scores in sentence_scores.values() for score in scores]
    return {
        "sentences": len(references),
        "beta": beta,
        "char_order": char_order,
        "word_order": word_order,
        "overall": _summary(overall_stats, all_scores),
        "per_direction": per_direction,
        "empty_predictions": empty,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="chrF report for MT predictions")
    parser.add_argument("--predictions", required=True,
                        help="one predicted translation per input line")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA),
                        help="directory with <split>.tgt and <split>.direction")
    parser.add_argument("--split", default="eval", help="reference split (default: eval)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="JSON report path")
    parser.add_argument("--beta", type=float, default=2.0)
    parser.add_argument("--char-order", type=int, default=6)
    parser.add_argument("--word-order", type=int, default=0,
                        help="word n-gram order for chrF++ (0 = plain chrF)")
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir)
    predictions = read_lines(Path(args.predictions))
    references = read_lines(data_dir / f"{args.split}.tgt")
    direction_path = data_dir / f"{args.split}.direction"
    if direction_path.exists():
        directions = read_lines(direction_path)
    else:
        directions = ["all"] * len(references)

    body = evaluate(
        predictions, references, directions,
        args.beta, args.char_order, args.word_order,
    )
    report = {
        "predictions": args.predictions,
        "references": str(data_dir / f"{args.split}.tgt"),
        **body,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"chrF overall: {report['overall']['chrf']}")
    for direction, summary in report["per_direction"].items():
        print(f"  {direction}: {summary['chrf']} ({summary['sentences']} sentences)")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
