"""Apply the exported human verdicts for the 200-entry gold sample.

WHY: docs/gold_sample.html is a browser file, so its export is free-form JSONL
that cannot be trusted blindly. This module is the gate between that file and
results/gold_sample.jsonl: it re-checks every row against the real lexicon and
against the deterministic sample (the lexeme exists AND was actually sampled),
the verdict is one of the three allowed values, and the optional fields are
strings or null. Bad rows are reported and dropped, never guessed at.

WHY no agreement number: these are human verdicts. Comparing them with
results/cross_source_eval.json is a later, separate analysis; computing it here
would quietly mix human data with model data. The summary therefore only counts
the human verdicts by verdict, source and concordance bucket.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from .build_gold_page import (
    DEFAULT_CONCORDANCE,
    DEFAULT_LEXICON,
    SEED,
    SAMPLE_SIZE,
    concordance_bucket,
    draw_sample,
    load_concordance_counts,
)

VERDICTS = ("correct", "partial", "incorrect")
DEFAULT_OUT = "results/gold_sample.jsonl"
DEFAULT_SUMMARY = "results/gold_sample_summary.json"


def load_verdicts(path: str | Path) -> tuple[list[dict], list[dict]]:
    """Read a verdict JSONL export, keeping line numbers for the report.

    WHY not fail on the first bad line: an export can contain one malformed row
    after hours of review, and the other rows should still be applied.
    """
    verdicts: list[dict] = []
    errors: list[dict] = []
    text = Path(path).read_text(encoding="utf-8")
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append({"line": lineno, "reason": f"invalid JSON: {exc.msg}", "raw": line.strip()[:200]})
            continue
        if not isinstance(row, dict):
            errors.append({"line": lineno, "reason": "verdict is not a JSON object", "raw": line.strip()[:200]})
            continue
        row = dict(row)
        row["line"] = lineno
        verdicts.append(row)
    return verdicts, errors


def _optional_text(value) -> tuple[str | None, str | None]:
    """Normalize an optional field to a stripped string or None.

    Returns ``(value, error)``. Empty text is stored as null so the exported
    JSONL and the applied artifact agree on what "left blank" means.
    """
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, "must be a string or null"
    value = value.strip()
    return (value or None), None


def apply_verdicts(
    decisions: list[dict],
    lexemes: dict,
    sample: list[str] | None = None,
    concordance: dict[str, int] | None = None,
    now: str | None = None,
) -> tuple[list[dict], dict]:
    """Validate the human verdicts and build the applied rows plus summary.

    ``sample`` is the deterministic 200-lexeme draw; when given, a verdict for a
    lexeme outside it is rejected even if the lexeme exists in the lexicon, so
    the gold set cannot silently grow. ``concordance`` is the lexeme ->
    occurrence map used only for the per-bucket summary.
    """
    allowed = set(sample) if sample is not None else set(lexemes)
    concordance = concordance or {}
    accepted: dict[str, dict] = {}
    order: list[str] = []
    rejected: list[dict] = []
    duplicates: list[dict] = []
    stamp = now or datetime.now(timezone.utc).isoformat()

    for decision in decisions:
        line = decision.get("line")
        lexeme = decision.get("lexeme")
        if not isinstance(lexeme, str) or not lexeme.strip():
            rejected.append({"line": line, "reason": "missing or empty lexeme", "decision": decision})
            continue
        lexeme = lexeme.strip()
        if lexeme not in lexemes:
            rejected.append({"line": line, "lexeme": lexeme, "reason": "unknown lexeme in the lexicon", "decision": decision})
            continue
        if lexeme not in allowed:
            rejected.append({"line": line, "lexeme": lexeme, "reason": "lexeme is not in the gold sample", "decision": decision})
            continue
        verdict = decision.get("verdict")
        if verdict not in VERDICTS:
            rejected.append(
                {"line": line, "lexeme": lexeme, "reason": f"verdict {verdict!r} is not one of {VERDICTS}", "decision": decision}
            )
            continue
        corrected, error = _optional_text(decision.get("corrected_gloss"))
        if error:
            rejected.append({"line": line, "lexeme": lexeme, "reason": f"corrected_gloss {error}", "decision": decision})
            continue
        note, error = _optional_text(decision.get("note"))
        if error:
            rejected.append({"line": line, "lexeme": lexeme, "reason": f"note {error}", "decision": decision})
            continue

        if lexeme in accepted:
            duplicates.append({"line": line, "previous_line": accepted[lexeme]["line"], "lexeme": lexeme})
        else:
            order.append(lexeme)
        accepted[lexeme] = {
            "lexeme": lexeme,
            "verdict": verdict,
            "corrected_gloss": corrected,
            "note": note,
            "line": line,
            "reviewed_at": stamp,
        }

    # Sample order when available, otherwise the order of the first verdict.
    if sample is not None:
        sample_index = {lexeme: index for index, lexeme in enumerate(sample)}
        order = sorted(order, key=lambda lexeme: sample_index.get(lexeme, len(sample_index)))
    records = [{key: accepted[lexeme][key] for key in ("lexeme", "verdict", "corrected_gloss", "note")} for lexeme in order]

    by_verdict = {verdict: 0 for verdict in VERDICTS}
    by_source: dict[str, dict] = {}
    by_bucket: dict[str, dict] = {}
    for record in records:
        verdict = record["verdict"]
        by_verdict[verdict] += 1
        for source in set((lexemes.get(record["lexeme"]) or {}).get("sources") or []):
            bucket = by_source.setdefault(source, {**{v: 0 for v in VERDICTS}, "total": 0})
            bucket[verdict] += 1
            bucket["total"] += 1
        name = concordance_bucket(concordance.get(record["lexeme"], 0))
        bucket = by_bucket.setdefault(name, {**{v: 0 for v in VERDICTS}, "total": 0})
        bucket[verdict] += 1
        bucket["total"] += 1

    summary = {
        "generated_by": "harari_ctx.gold_apply",
        "generated_at": stamp,
        "sample_size": len(sample) if sample is not None else None,
        "applied": len(records),
        "by_verdict": by_verdict,
        # A lexeme can attest several sources, so these totals can exceed the
        # number of applied verdicts; that is stated in docs/gold_sample.md.
        "by_source": dict(sorted(by_source.items(), key=lambda kv: (-kv[1]["total"], kv[0]))),
        "by_concordance_bucket": {name: by_bucket[name] for name in ("attested", "weakly_attested", "unattested") if name in by_bucket},
    }
    report = {
        "summary": summary,
        "rejected": rejected,
        "duplicates": duplicates,
    }
    return records, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.gold_apply")
    parser.add_argument("--verdicts", required=True, help="JSONL exported by docs/gold_sample.html")
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON, help="lexicon_v1.json")
    parser.add_argument("--concordance", default=DEFAULT_CONCORDANCE, help="concordance.jsonl")
    parser.add_argument("--out", default=DEFAULT_OUT, help="applied verdicts JSONL")
    parser.add_argument("--summary", default=DEFAULT_SUMMARY, help="summary JSON")
    parser.add_argument("--seed", type=int, default=SEED, help="sampling seed (must match the page)")
    parser.add_argument("--size", type=int, default=SAMPLE_SIZE, help="sample size (must match the page)")
    parser.add_argument("--dry-run", action="store_true", help="validate and report without writing")
    args = parser.parse_args(argv)

    lexicon_doc = json.loads(Path(args.lexicon).read_text(encoding="utf-8"))
    lexemes = lexicon_doc.get("lexemes") or {}
    concordance = load_concordance_counts(args.concordance)
    sample = [row["lexeme"] for row in draw_sample(lexemes, concordance, seed=args.seed, size=args.size)]

    decisions, parse_errors = load_verdicts(args.verdicts)
    records, report = apply_verdicts(decisions, lexemes, sample=sample, concordance=concordance)

    rejected = report["rejected"] + [
        {"line": error["line"], "reason": error["reason"], "decision": {"raw": error.get("raw")}}
        for error in parse_errors
    ]
    summary = report["summary"]
    print(
        f"rows={len(decisions) + len(parse_errors)} applied={len(records)} "
        f"rejected={len(rejected)} duplicates={len(report['duplicates'])}"
    )
    print("by verdict:", " ".join(f"{key}={value}" for key, value in summary["by_verdict"].items()))
    print("by concordance bucket:", " ".join(
        f"{key}={value['total']}" for key, value in summary["by_concordance_bucket"].items()
    ))
    for row in rejected:
        print(f"  REJECTED line {row['line']}: {row['reason']}")
    for row in report["duplicates"]:
        print(f"  duplicate line {row['line']}: {row['lexeme']} also on line {row['previous_line']}")

    if args.dry_run:
        print("dry run: nothing written")
        return 0
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    summary_out = Path(args.summary)
    summary_out.parent.mkdir(parents=True, exist_ok=True)
    summary_out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out} and {summary_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
