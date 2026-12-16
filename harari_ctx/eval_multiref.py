"""Multi-reference re-scoring of the MT runs (stdlib only).

WHY: the eval split carries one paraphrase per row (often a messy, compound
gloss) while the model predicts one short gloss. Scoring against that single
reference understates the model. ``results/clean_glosses.json`` already splits
each dictionary definition into atomic references, so the same predictions can
be scored against the whole reference set instead.

This is a re-score, not a new model: the predictions are unchanged. A higher
number is therefore a fairer measurement of the same output, never evidence
that the model improved.

Reference mapping rule
----------------------
Each eval row's reference (``eval.tgt``) is normalized with
``harari_ctx.normalize`` and looked up against the original definitions in
``clean_glosses``. When several entries share a definition, the reference set
takes the *union* of their atomic references; there is no way to tell which
entry a row meant, and dropping one entry's gloss would lose valid wording.
The original reference is always kept in the set as well, so the source
wording is never lost.

Sentence scoring
----------------
A sentence's score is the maximum chrF over its reference set. Corpus chrF is
computed from the n-gram statistics of those per-sentence winners (not by
averaging sentence scores), and the mean of the winning sentence scores is
reported next to it. Taking the max per sentence makes both numbers
optimistic: they are an upper bound over the references, not a held-out score.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from collections import Counter
from pathlib import Path

from harari_ctx.normalize import normalize

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GLOSSES = _ROOT / "results" / "clean_glosses.json"
DEFAULT_DATA = _ROOT / "data" / "mt"
DEFAULT_OUT = _ROOT / "results" / "mt_eval_multiref.json"
# The prediction dumps live in the training inbox; override with --run on
# another machine.
DEFAULT_RUNS = [
    {
        "name": "mt_run1",
        "predictions": "/home/hash/projects/contextmaxxing/inbox/mt_run1/results/mt_predictions.txt",
        "single_reference_eval": str(_ROOT / "results" / "mt_run1_eval.json"),
    },
    {
        "name": "mt_run2_wide",
        "predictions": "/home/hash/projects/contextmaxxing/inbox/mt_run2/results/mt_predictions_wide.txt",
        "single_reference_eval": str(_ROOT / "results" / "mt_run2_wide_eval.json"),
    },
]


def _load_chrf():
    """Load the existing chrF implementation instead of copying it.

    WHY: ``scripts/mt/chrf.py`` is the single implementation used by the
    training eval; a second copy would drift. Loading it by path avoids
    turning ``scripts`` into an importable package.
    """
    path = _ROOT / "scripts" / "mt" / "chrf.py"
    spec = importlib.util.spec_from_file_location("mt_chrf", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load chrF implementation from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CHRF = _load_chrf()


def read_lines(path: Path) -> list[str]:
    """Read a text file as lines, preserving empty lines as empty strings."""
    return Path(path).read_text(encoding="utf-8").splitlines()


def build_reference_index(entries: dict) -> dict[str, list[str]]:
    """Map a normalized definition to all its atomic references.

    WHY the union: one definition can belong to several entries with
    different sense splits; merging keeps every gloss that could apply.
    """
    index: dict[str, set[str]] = {}
    for entry in entries.values():
        for sense in entry.get("senses") or []:
            definition = (sense.get("definition") or "").strip()
            if not definition:
                continue
            references = sense.get("references") or []
            if not references:
                continue
            index.setdefault(normalize(definition), set()).update(references)
    # Sorted so the output (and tie-breaking) is deterministic.
    return {key: sorted(values) for key, values in index.items()}


def reference_set(reference: str, index: dict[str, list[str]]) -> list[str]:
    """Original reference plus every atomic reference for its definition.

    The original comes first and exact duplicates are dropped, but a
    differently spelled original is kept: losing the source wording would
    make the comparison against the saved single-reference score unfair.
    """
    result = [reference]
    for candidate in index.get(normalize(reference), []):
        if candidate not in result:
            result.append(candidate)
    return result


def best_stats(
    hypothesis: str,
    references: list[str],
    char_order: int = 6,
    word_order: int = 0,
    beta: float = 2.0,
) -> tuple[list, float]:
    """chrF statistics of the reference that scores best for this sentence.

    Ties keep the earlier reference (the original wording), so the choice is
    stable rather than dependent on set iteration order.
    """
    best = None
    best_score = -1.0
    for reference in references:
        stats = _CHRF.chrf_stats(hypothesis, reference, char_order, word_order)
        score = _CHRF.chrf_score(stats, beta)
        if score > best_score:
            best, best_score = stats, score
    if best is None:
        best = _CHRF.chrf_stats(hypothesis, "", char_order, word_order)
        best_score = _CHRF.chrf_score(best, beta)
    return best, best_score


def score_run(
    predictions: list[str],
    references: list[str],
    directions: list[str],
    index: dict[str, list[str]],
    char_order: int = 6,
    word_order: int = 0,
    beta: float = 2.0,
) -> dict:
    """Multi-reference chrF for one run, overall and per direction."""
    if not (len(predictions) == len(references) == len(directions)):
        raise ValueError(
            "prediction/reference/direction count mismatch: "
            f"{len(predictions)}/{len(references)}/{len(directions)}"
        )

    overall_stats: list = []
    stats_by_direction: dict[str, list] = {}
    scores_by_direction: dict[str, list[float]] = {}
    sizes: list[int] = []
    matched = 0

    for hypothesis, reference, direction in zip(predictions, references, directions):
        refs = reference_set(reference, index)
        sizes.append(len(refs))
        if normalize(reference) in index:
            matched += 1
        stats, score = best_stats(hypothesis, refs, char_order, word_order, beta)
        overall_stats = _CHRF.add_stats(overall_stats, stats)
        stats_by_direction[direction] = _CHRF.add_stats(
            stats_by_direction.get(direction, []), stats
        )
        scores_by_direction.setdefault(direction, []).append(score)

    def summary(stats: list, scores: list[float]) -> dict:
        return {
            "chrf": round(_CHRF.chrf_score(stats, beta), 4),
            "mean_sentence_chrf": round(sum(scores) / len(scores), 4) if scores else 0.0,
            "sentences": len(scores),
        }

    all_scores = [score for scores in scores_by_direction.values() for score in scores]
    per_direction = {
        direction: summary(stats_by_direction[direction], scores_by_direction[direction])
        for direction in sorted(stats_by_direction)
    }
    # No-match rows keep only the original reference (size 1). They are
    # reported separately so the four buckets add up to the row count.
    matched_sizes = [
        size for size, reference in zip(sizes, references)
        if normalize(reference) in index
    ]
    size_counts = Counter(matched_sizes)
    return {
        "overall": summary(overall_stats, all_scores),
        "per_direction": per_direction,
        "reference_sets": {
            "rows": len(references),
            "rows_with_extra_references": sum(1 for size in matched_sizes if size > 1),
            "rows_without_match": len(references) - matched,
            "size_distribution_of_matched_rows": {
                "1": size_counts.get(1, 0),
                "2": size_counts.get(2, 0),
                "3+": sum(count for size, count in size_counts.items() if size >= 3),
            },
            "mean_size": round(sum(sizes) / len(sizes), 4) if sizes else 0.0,
            "max_size": max(sizes) if sizes else 0,
        },
    }


def compare_run(run: dict, multi: dict) -> dict:
    """Pair the saved single-reference numbers with the new multi-reference ones."""
    single = json.loads(Path(run["single_reference_eval"]).read_text(encoding="utf-8"))
    single_summary = {
        "overall": single["overall"],
        "per_direction": single["per_direction"],
    }
    deltas = {
        "overall_chrf": round(
            multi["overall"]["chrf"] - single["overall"]["chrf"], 4
        ),
        "overall_mean_sentence_chrf": round(
            multi["overall"]["mean_sentence_chrf"]
            - single["overall"]["mean_sentence_chrf"],
            4,
        ),
        "per_direction_chrf": {
            direction: round(
                multi["per_direction"][direction]["chrf"]
                - single["per_direction"][direction]["chrf"],
                4,
            )
            for direction in sorted(single["per_direction"])
            if direction in multi["per_direction"]
        },
    }
    return {
        "predictions": run["predictions"],
        "single_reference_eval": run["single_reference_eval"],
        "single_reference": single_summary,
        "multi_reference": {
            "overall": multi["overall"],
            "per_direction": multi["per_direction"],
        },
        "delta": deltas,
    }


def evaluate(
    glosses_path: Path,
    data_dir: Path,
    split: str,
    runs: list[dict],
    char_order: int = 6,
    word_order: int = 0,
    beta: float = 2.0,
) -> dict:
    """Build the full comparison report for every run."""
    glosses = json.loads(Path(glosses_path).read_text(encoding="utf-8"))
    index = build_reference_index(glosses["entries"])
    data_dir = Path(data_dir)
    references = read_lines(data_dir / f"{split}.tgt")
    directions = read_lines(data_dir / f"{split}.direction")

    run_reports = {}
    reference_sets = None
    for run in runs:
        predictions = read_lines(Path(run["predictions"]))
        multi = score_run(
            predictions, references, directions, index,
            char_order, word_order, beta,
        )
        if reference_sets is None:
            reference_sets = multi["reference_sets"]
        run_reports[run["name"]] = compare_run(run, multi)

    return {
        "method": {
            "reference_mapping": (
                "eval.tgt rows are matched against clean_glosses definitions "
                "under harari_ctx.normalize"
            ),
            "shared_definition_rule": (
                "a definition shared by several entries takes the union of "
                "their atomic references"
            ),
            "original_reference_kept": True,
            "sentence_scoring": (
                "max chrF over the reference set; corpus chrF aggregates the "
                "statistics of those per-sentence winners"
            ),
            "caveat": (
                "optimistic re-score of the SAME predictions: the higher number "
                "is fairer, not evidence of a better model. No retraining."
            ),
        },
        "inputs": {
            "glosses": str(glosses_path),
            "references": str(data_dir / f"{split}.tgt"),
            "directions": str(data_dir / f"{split}.direction"),
        },
        "parameters": {
            "beta": beta,
            "char_order": char_order,
            "word_order": word_order,
        },
        "reference_sets": reference_sets,
        "runs": run_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Re-score MT predictions against multi-reference gloss sets"
    )
    parser.add_argument("--glosses", default=str(DEFAULT_GLOSSES))
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA))
    parser.add_argument("--split", default="eval")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--beta", type=float, default=2.0)
    parser.add_argument("--char-order", type=int, default=6)
    parser.add_argument("--word-order", type=int, default=0)
    args = parser.parse_args(argv)

    report = evaluate(
        Path(args.glosses), Path(args.data_dir), args.split, DEFAULT_RUNS,
        args.char_order, args.word_order, args.beta,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    for name, run in report["runs"].items():
        single = run["single_reference"]["overall"]["chrf"]
        multi = run["multi_reference"]["overall"]["chrf"]
        print(f"{name}: single-reference {single} -> multi-reference {multi}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
