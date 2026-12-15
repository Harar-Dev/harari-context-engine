"""Apply the exported human review decisions to the script-conflict queue.

Why: docs/script_review.html lets the owner decide the 1,035 conflicts that
deterministic evidence could not settle, and exports those decisions as JSONL.
This module is the trusted gate between that free-form browser file and the
final artifact: it re-checks every row against the real records (the lexeme
exists, the script is one of the two known scripts, the form is one of that
item's own candidates) before writing results/script_conflict_resolved.json.
A decision that fails validation is reported and dropped, never guessed at.

The module has its own ``__main__`` on purpose; harari_ctx/cli.py is left
untouched so the review flow can be run and tested independently.
"""
from __future__ import annotations

import argparse
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = ("geez", "arabic")
DEFAULT_FINAL = "results/script_conflict_final.json"
DEFAULT_OUT = "results/script_conflict_resolved.json"


def load_decisions(path: str | Path) -> tuple[list[dict], list[dict]]:
    """Read a decisions JSONL file, keeping line numbers for the report.

    Why not fail on the first bad line: an export can contain one malformed row
    after hours of review work, and the other rows should still be applied.
    """
    decisions: list[dict] = []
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
            errors.append({"line": lineno, "reason": "decision is not a JSON object", "raw": line.strip()[:200]})
            continue
        row = dict(row)
        row["line"] = lineno
        decisions.append(row)
    return decisions, errors


def _candidate_forms(record: dict) -> list[str]:
    """Every form this record could legitimately choose.

    Why the chosen/runner-up fallback: review records carry a full score table,
    but a hand-made or older record may only have the final fields, and a human
    decision on it should still be checkable.
    """
    forms: list[str] = []
    for score in record.get("scores") or []:
        form = score.get("form")
        if form and form not in forms:
            forms.append(form)
    for form in (record.get("chosen"), record.get("runner_up")):
        if form and form not in forms:
            forms.append(form)
    return forms


def _method_counts(records: list[dict]) -> dict[str, int]:
    """Count records by method, keeping the artifact's stable key order."""
    counts: dict[str, int] = {}
    for record in records:
        method = record.get("method") or "unknown"
        counts[method] = counts.get(method, 0) + 1
    return dict(sorted(counts.items()))


def apply_decisions(base_doc: dict, decisions: list[dict], now: str | None = None) -> tuple[dict, dict]:
    """Validate decisions against the artifact and merge the accepted ones.

    Returns the resolved document plus a report with applied, kept-unclear,
    rejected and duplicate rows so the caller can print every outcome.
    The input document is not mutated.
    """
    doc = copy.deepcopy(base_doc)
    records = doc.get("records") or []
    index: dict[tuple[str, str], dict] = {}
    for record in records:
        key = (record.get("lexeme"), record.get("script"))
        index.setdefault(key, record)

    stamp = now or datetime.now(timezone.utc).isoformat()
    applied: list[dict] = []
    kept_unclear: list[dict] = []
    rejected: list[dict] = []
    duplicates: list[dict] = []
    seen: dict[tuple[str, str], int | None] = {}

    for decision in decisions:
        line = decision.get("line")
        lexeme = decision.get("lexeme")
        script = decision.get("script")
        note = decision.get("reviewer_note")
        note = note if isinstance(note, str) else ("" if note is None else str(note))

        if not isinstance(lexeme, str) or not lexeme.strip():
            rejected.append({"line": line, "reason": "missing or empty lexeme", "decision": decision})
            continue
        lexeme = lexeme.strip()
        if script not in SCRIPTS:
            rejected.append(
                {"line": line, "lexeme": lexeme, "reason": f"script {script!r} is not one of {SCRIPTS}", "decision": decision}
            )
            continue
        if "form" not in decision:
            rejected.append({"line": line, "lexeme": lexeme, "script": script, "reason": "missing form", "decision": decision})
            continue
        form = decision.get("form")
        if form is not None and (not isinstance(form, str) or not form.strip()):
            rejected.append(
                {"line": line, "lexeme": lexeme, "script": script, "reason": "form must be a non-empty string or null", "decision": decision}
            )
            continue

        key = (lexeme, script)
        if key in seen:
            duplicates.append({"line": line, "previous_line": seen[key], "lexeme": lexeme, "script": script})
        seen[key] = line

        record = index.get(key)
        if record is None:
            rejected.append(
                {"line": line, "lexeme": lexeme, "script": script, "reason": "unknown lexeme/script in the artifact", "decision": decision}
            )
            continue

        if form is None:
            # Keep the note: "unclear" is a reviewed outcome, and losing why the
            # reviewer stopped would force the same item to be judged twice.
            record["reviewer_note"] = note
            record["reviewed_at"] = stamp
            record["review_status"] = "kept_unclear"
            kept_unclear.append(
                {"line": line, "lexeme": lexeme, "script": script, "reviewer_note": note, "previous_method": record.get("method")}
            )
            continue

        candidates = _candidate_forms(record)
        if form not in candidates:
            rejected.append(
                {
                    "line": line,
                    "lexeme": lexeme,
                    "script": script,
                    "reason": f"form {form!r} is not a candidate for this item",
                    "candidates": candidates,
                    "decision": decision,
                }
            )
            continue

        previous_method = record.get("method")
        record["chosen"] = form
        record["method"] = "human"
        record["confidence"] = "reviewed"
        record["reviewer_note"] = note
        record["previous_method"] = previous_method
        record["reviewed_at"] = stamp
        applied.append(
            {
                "line": line,
                "lexeme": lexeme,
                "script": script,
                "form": form,
                "previous_method": previous_method,
                "reviewer_note": note,
            }
        )

    by_script: dict[str, dict[str, int]] = {}
    for script in SCRIPTS:
        by_script[script] = {
            "applied": sum(1 for row in applied if row["script"] == script),
            "kept_unclear": sum(1 for row in kept_unclear if row["script"] == script),
            "rejected": sum(1 for row in rejected if row.get("script") == script),
        }

    # The base counts describe the queue before review; a resolved artifact
    # that still says "review: 1035" would be lying about what it contains.
    doc["counts"] = _method_counts(records)
    doc["by_script"] = {
        script: _method_counts([record for record in records if record.get("script") == script])
        for script in SCRIPTS
    }
    doc["resolved_at"] = stamp
    doc["resolution"] = {
        "source": "human review",
        "applied": len(applied),
        "kept_unclear": len(kept_unclear),
        "rejected": len(rejected),
        "duplicates": len(duplicates),
        "by_script": by_script,
    }
    report = {
        "applied": applied,
        "kept_unclear": kept_unclear,
        "rejected": rejected,
        "duplicates": duplicates,
        "by_script": by_script,
    }
    return doc, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.review_apply")
    parser.add_argument("--decisions", required=True, help="JSONL exported by docs/script_review.html")
    parser.add_argument("--final", default=DEFAULT_FINAL, help="base script_conflict_final.json")
    parser.add_argument("--out", default=DEFAULT_OUT, help="resolved artifact to write")
    parser.add_argument("--dry-run", action="store_true", help="validate and report without writing")
    args = parser.parse_args(argv)

    decisions, parse_errors = load_decisions(args.decisions)
    base_doc = json.loads(Path(args.final).read_text(encoding="utf-8"))
    resolved, report = apply_decisions(base_doc, decisions)

    # Malformed JSONL rows are rejections too, so the printed report is complete.
    rejected = report["rejected"] + [
        {"line": error["line"], "reason": error["reason"], "decision": {"raw": error.get("raw")}}
        for error in parse_errors
    ]

    print(f"decisions={len(decisions) + len(parse_errors)} applied={len(report['applied'])} "
          f"kept_unclear={len(report['kept_unclear'])} rejected={len(rejected)} "
          f"duplicates={len(report['duplicates'])}")
    for script in SCRIPTS:
        counts = report["by_script"][script]
        print(f"  {script}: applied={counts['applied']} kept_unclear={counts['kept_unclear']} rejected={counts['rejected']}")
    for row in report["applied"]:
        print(f"  applied line {row['line']}: {row['lexeme']} [{row['script']}] -> {row['form']}")
    for row in report["kept_unclear"]:
        print(f"  kept unclear line {row['line']}: {row['lexeme']} [{row['script']}]")
    for row in rejected:
        print(f"  REJECTED line {row['line']}: {row['reason']}")
    for row in report["duplicates"]:
        print(f"  duplicate line {row['line']}: {row['lexeme']} [{row['script']}] also decided on line {row['previous_line']}")

    if args.dry_run:
        print("dry run: nothing written")
        return 0
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(resolved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
