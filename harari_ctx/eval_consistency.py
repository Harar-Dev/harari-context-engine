"""Measure how stable the cross-source agreement verdicts are.

Why: results/cross_source_eval.jsonl holds 400 Leslau-vs-source verdicts judged
by a single model pass. One pass can be wrong, especially on ``partial`` versus
``agree`` and on ``conflict``, so a second pass is judged from the same evidence
without seeing the first. The module keeps the stricter verdict where the two
passes disagree and marks that pair ``unstable`` instead of averaging the
disagreement away.

The re-judging itself is done by the reviewer, not by this code; the module owns
the independence mechanics (stashing pass 1 and writing an evidence-only view)
and the comparison/consolidation so both are reproducible.

Run it as::

    python -m harari_ctx.eval_consistency prepare
    python -m harari_ctx.eval_consistency compare
"""
from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT_PASS1 = "results/cross_source_eval.jsonl"
DEFAULT_PASS2 = "results/cross_source_eval_pass2.jsonl"
DEFAULT_OUT = "results/cross_source_eval_consolidated.json"
DEFAULT_STASH = ".tmp/cross_source_eval_pass1.jsonl"
DEFAULT_EVIDENCE = ".tmp/cross_source_evidence_only.jsonl"

VERDICTS = ("agree", "partial", "conflict", "insufficient")
COMPATIBLE = frozenset({"agree", "partial"})

# Strictness order used when the passes disagree. Conflict is the strictest
# because it is the only positive claim that the senses differ; insufficient
# outranks a bare agree/partial because one pass found nothing to compare.
# This is a documented total order, not a vote: with two passes there is no
# majority, so the cautious verdict wins.
STRICTNESS = {"agree": 0, "partial": 1, "insufficient": 2, "conflict": 3}

# Fields copied into the evidence-only view. Verdicts and the first pass's
# rationale are deliberately absent so the second pass is judged blind.
EVIDENCE_FIELDS = (
    "pair_id",
    "source",
    "source_headword",
    "source_gloss",
    "leslau_headword",
    "leslau_gloss",
    "matched_field",
    "matched_form",
    "authority_gloss",
    "authority_page",
    "leslau_page",
)


# ---------------------------------------------------------------------------
# Loading and the independence rule
# ---------------------------------------------------------------------------


def load_jsonl(path: str | Path) -> list[dict]:
    """Read a JSONL file, skipping blank lines.

    Why JSONL: passes are appended in batches, so a crash leaves whole records
    and never a half-written verdict.
    """
    records: list[dict] = []
    for line_no, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
    return records


def load_by_pair(path: str | Path) -> dict[str, dict]:
    """Index records by pair_id and reject duplicates.

    Why reject: a duplicated pair would silently change the denominator, and a
    stability rate computed over the wrong set is worse than no rate.
    """
    by_pair: dict[str, dict] = {}
    for record in load_jsonl(path):
        pair_id = record.get("pair_id")
        if not pair_id:
            raise ValueError(f"{path}: record without pair_id: {record!r}")
        if pair_id in by_pair:
            raise ValueError(f"{path}: duplicate pair_id {pair_id!r}")
        by_pair[pair_id] = record
    return by_pair


def evidence_view(records: list[dict]) -> list[dict]:
    """Strip verdicts and rationales so a second pass can be judged blind."""
    return [{field: record.get(field) for field in EVIDENCE_FIELDS} for record in records]


def prepare(
    pass1_path: str | Path = DEFAULT_PASS1,
    stash_path: str | Path = DEFAULT_STASH,
    evidence_path: str | Path = DEFAULT_EVIDENCE,
) -> dict:
    """Write the evidence-only view, then move pass 1 out of the way.

    Why this order: reading pass 1 is unavoidable to extract the evidence, but
    once the view exists the verdict file is stashed under .tmp/ so the reviewer
    cannot consult it while judging. The stash is restored before committing.
    """
    source = Path(pass1_path)
    records = load_jsonl(source)
    view = evidence_view(records)
    evidence = Path(evidence_path)
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in view),
        encoding="utf-8",
    )
    stash = Path(stash_path)
    stash.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(stash))
    return {
        "pairs": len(records),
        "evidence": str(evidence),
        "stashed": str(stash),
        "moved_from": str(source),
    }


# ---------------------------------------------------------------------------
# Consolidation
# ---------------------------------------------------------------------------


def verdict_class(verdict: str) -> str:
    """Collapse agree/partial into one compatible class; keep the rest.

    Why: the boundary that matters for trusting a source is whether it agrees
    with Leslau at all, not whether the overlap is exact.
    """
    if verdict in COMPATIBLE:
        return "compatible"
    if verdict in ("conflict", "insufficient"):
        return verdict
    raise ValueError(f"unknown verdict {verdict!r}")


def merge_verdicts(first: str, second: str) -> tuple[str, bool]:
    """Return (consolidated verdict, stable) for two passes.

    Why the strictness order: when the passes disagree there is no majority, so
    the cautious verdict is kept -- conflict over insufficient over partial over
    agree. ``stable`` is False for every disagreement, even if the stricter pick
    happens to equal one of them, so unstable pairs stay visible in the rates.
    """
    for verdict in (first, second):
        if verdict not in STRICTNESS:
            raise ValueError(f"unknown verdict {verdict!r}")
    if first == second:
        return first, True
    return max((first, second), key=lambda verdict: STRICTNESS[verdict]), False


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def _rate(numerator: int, denominator: int) -> float | None:
    """Rate rounded to four places, or None when there is nothing to divide."""
    return round(numerator / denominator, 4) if denominator else None


def _verdict_counts(verdicts: list[str]) -> dict[str, int]:
    counts = Counter(verdicts)
    return {verdict: counts.get(verdict, 0) for verdict in VERDICTS}


def _comparison_rates(verdicts: list[str]) -> dict:
    """Counts plus compatible/conflict rates over comparable pairs.

    Why exclude insufficient: it means no meaning could be compared, so putting
    it in the denominator would make a vague source look artificially stable.
    """
    counts = _verdict_counts(verdicts)
    comparable = len(verdicts) - counts["insufficient"]
    compatible = counts["agree"] + counts["partial"]
    return {
        "pairs": len(verdicts),
        "counts": counts,
        "comparable": comparable,
        "compatible": compatible,
        "compatible_rate": _rate(compatible, comparable),
        "conflict_rate": _rate(counts["conflict"], comparable),
        "insufficient_rate": _rate(counts["insufficient"], len(verdicts)),
    }


def _stability(pass1: list[str], pass2: list[str]) -> dict:
    """Exact, collapsed and compatible-vs-conflict agreement for one group."""
    exact = sum(a == b for a, b in zip(pass1, pass2))
    collapsed = sum(verdict_class(a) == verdict_class(b) for a, b in zip(pass1, pass2))
    both_comparable = [
        (a, b)
        for a, b in zip(pass1, pass2)
        if verdict_class(a) in ("compatible", "conflict")
        and verdict_class(b) in ("compatible", "conflict")
    ]
    boundary = sum(
        verdict_class(a) == verdict_class(b) for a, b in both_comparable
    )
    flips_by_verdict: dict[str, Counter] = defaultdict(Counter)
    for a, b in zip(pass1, pass2):
        if a != b:
            flips_by_verdict[a][b] += 1
    return {
        "compared": len(pass1),
        "exact": {
            "agree": exact,
            "compared": len(pass1),
            "flips": len(pass1) - exact,
            "rate": _rate(exact, len(pass1)),
        },
        "collapsed": {
            "agree": collapsed,
            "compared": len(pass1),
            "flips": len(pass1) - collapsed,
            "rate": _rate(collapsed, len(pass1)),
        },
        "compatible_vs_conflict": {
            "compared": len(both_comparable),
            "agree": boundary,
            "flips": len(both_comparable) - boundary,
            "rate": _rate(boundary, len(both_comparable)),
        },
        "flips_by_verdict": {
            verdict: dict(sorted(targets.items()))
            for verdict, targets in sorted(flips_by_verdict.items())
        },
    }


def compare(pass1: dict[str, dict], pass2: dict[str, dict]) -> dict:
    """Consolidate two passes and summarise stability overall and per source.

    Why per source: the four dictionaries have very different gloss quality, so
    one combined rate would hide a source whose verdicts are mostly noise.
    """
    shared = [pair_id for pair_id in pass1 if pair_id in pass2]
    missing = {
        "in_pass1_only": sorted(set(pass1) - set(pass2)),
        "in_pass2_only": sorted(set(pass2) - set(pass1)),
    }
    first = [pass1[pair_id]["verdict"] for pair_id in shared]
    second = [pass2[pair_id]["verdict"] for pair_id in shared]
    merged = [merge_verdicts(a, b) for a, b in zip(first, second)]
    consolidated = [verdict for verdict, _ in merged]
    stable = [is_stable for _, is_stable in merged]

    by_source: dict[str, dict] = {}
    sources = sorted({pass1[pair_id].get("source") or "" for pair_id in shared})
    for source in sources:
        ids = [pair_id for pair_id in shared if (pass1[pair_id].get("source") or "") == source]
        source_first = [pass1[pair_id]["verdict"] for pair_id in ids]
        source_second = [pass2[pair_id]["verdict"] for pair_id in ids]
        source_merged = [merge_verdicts(a, b) for a, b in zip(source_first, source_second)]
        source_consolidated = [verdict for verdict, _ in source_merged]
        by_source[source] = {
            "pass1": _comparison_rates(source_first),
            "pass2": _comparison_rates(source_second),
            "consolidated": _comparison_rates(source_consolidated),
            "stability": _stability(source_first, source_second),
            "unstable": sum(not is_stable for _, is_stable in source_merged),
        }

    flips = []
    for pair_id, (a, b) in zip(shared, zip(first, second)):
        if a == b:
            continue
        verdict, is_stable = merge_verdicts(a, b)
        record = pass1[pair_id]
        flips.append(
            {
                "pair_id": pair_id,
                "source": record.get("source"),
                "source_headword": record.get("source_headword"),
                "leslau_headword": record.get("leslau_headword"),
                "source_gloss": record.get("source_gloss"),
                "leslau_gloss": record.get("leslau_gloss"),
                "authority_gloss": record.get("authority_gloss"),
                "pass1": {"verdict": a, "evidence": record.get("evidence")},
                "pass2": {
                    "verdict": b,
                    "evidence": pass2[pair_id].get("evidence"),
                },
                "consolidated": {"verdict": verdict, "stable": is_stable},
            }
        )

    return {
        "pairs": len(shared),
        "missing": missing,
        "pass1": _comparison_rates(first),
        "pass2": _comparison_rates(second),
        "consolidated": _comparison_rates(consolidated),
        "stability": _stability(first, second),
        "labelled": {
            "stable": sum(stable),
            "unstable": sum(not value for value in stable),
        },
        "by_source": by_source,
        "flips": flips,
    }


def build_report(
    pass1: dict[str, dict],
    pass2: dict[str, dict],
    meta: dict | None = None,
) -> dict:
    """Assemble the consolidated artifact from two indexed passes."""
    return {"meta": meta or {}, **compare(pass1, pass2)}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _compare_command(args: argparse.Namespace) -> int:
    first = load_by_pair(args.pass1)
    second = load_by_pair(args.pass2)
    report = build_report(
        first,
        second,
        meta={"pass1": args.pass1, "pass2": args.pass2},
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    exact = report["stability"]["exact"]
    boundary = report["stability"]["compatible_vs_conflict"]
    print(
        f"pairs={report['pairs']} exact={exact['agree']}/{exact['compared']} "
        f"({exact['rate']}) compatible-vs-conflict={boundary['agree']}/"
        f"{boundary['compared']} ({boundary['rate']}) "
        f"unstable={report['labelled']['unstable']}"
    )
    for source, stats in report["by_source"].items():
        stability = stats["stability"]["exact"]
        consolidated = stats["consolidated"]
        print(
            f"  {source[:48]}: n={stability['compared']} "
            f"exact={stability['rate']} "
            f"compatible={consolidated['compatible_rate']} "
            f"conflict={consolidated['conflict_rate']}"
        )
    print(f"wrote {args.out}")
    return 0 if not (report["missing"]["in_pass1_only"] or report["missing"]["in_pass2_only"]) else 1


def _prepare_command(args: argparse.Namespace) -> int:
    summary = prepare(args.pass1, args.stash, args.evidence)
    print(
        f"wrote {summary['evidence']} ({summary['pairs']} pairs); "
        f"stashed {summary['moved_from']} -> {summary['stashed']}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Dispatch the two reproducible halves: blind preparation and comparison."""
    parser = argparse.ArgumentParser(
        prog="harari_ctx.eval_consistency",
        description="Second-pass stability check for cross-source verdicts.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    prepare_parser = commands.add_parser(
        "prepare", help="write an evidence-only view and stash pass 1"
    )
    prepare_parser.add_argument("--pass1", default=DEFAULT_PASS1)
    prepare_parser.add_argument("--stash", default=DEFAULT_STASH)
    prepare_parser.add_argument("--evidence", default=DEFAULT_EVIDENCE)
    prepare_parser.set_defaults(func=_prepare_command)

    compare_parser = commands.add_parser(
        "compare", help="consolidate two passes and write the report"
    )
    compare_parser.add_argument("--pass1", default=DEFAULT_STASH)
    compare_parser.add_argument("--pass2", default=DEFAULT_PASS2)
    compare_parser.add_argument("--out", default=DEFAULT_OUT)
    compare_parser.set_defaults(func=_compare_command)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
