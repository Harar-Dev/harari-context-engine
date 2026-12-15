"""Cross-check two independent passes over the script-conflict items.

Why: one adjudication pass can look internally consistent and still be wrong,
so a second pass made without seeing the first is compared item by item. The
module only trusts a consolidated choice when both passes picked the same
candidate; every disagreement stays ``review`` instead of being averaged away.

The comparison is deliberately pure: it takes item records and two choice
lists, so it can be tested without the 31k-entry corpus or the 41MB lexicon.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

DEFAULT_ITEMS = "results/script_items.json"
DEFAULT_PASS1 = "results/script_adjudication_choices.jsonl"
DEFAULT_PASS2 = "results/script_adjudication_choices_pass2.jsonl"
DEFAULT_OUT = "results/script_adjudication_crosscheck.json"

SCRIPTS = ("geez", "arabic")


# ---------------------------------------------------------------------------
# Loading and validation
# ---------------------------------------------------------------------------


def load_items(path: str | Path = DEFAULT_ITEMS) -> list[dict]:
    """Read the conflict items; only id, script, lexeme and candidates matter."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_choices(path: str | Path) -> list[dict]:
    """Read one JSONL pass, ignoring blank lines.

    Why JSONL: both passes append in batches, so a crash leaves whole records
    and never a half-written decision list.
    """
    records: list[dict] = []
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
    return records


def validate_choices(items: list[dict], records: list[dict], label: str = "") -> dict:
    """Check ids are unique and every form belongs to that item's candidates.

    Why reject rather than repair: an invented form or an unknown id means the
    pass is not trustworthy for that item, and silently dropping it would make
    agreement look better than it is.
    """
    candidates = {item["id"]: list(item.get("candidates") or []) for item in items}
    by_id: dict[str, dict] = {}
    duplicate_ids: list[str] = []
    unknown_ids: list[str] = []
    invalid_forms: list[dict] = []
    problems: list[str] = []
    for record in records:
        item_id = record.get("id")
        form = record.get("form")
        if item_id not in candidates:
            unknown_ids.append(item_id)
            problems.append(f"{label}: unknown id {item_id!r}")
            continue
        if item_id in by_id:
            duplicate_ids.append(item_id)
            problems.append(f"{label}: duplicate id {item_id!r}")
            continue
        if form not in candidates[item_id]:
            invalid_forms.append(
                {"id": item_id, "form": form, "candidates": candidates[item_id]}
            )
            problems.append(f"{label}: form {form!r} is not a candidate of {item_id!r}")
            continue
        by_id[item_id] = {
            "id": item_id,
            "form": form,
            "evidence": record.get("evidence") or "",
        }
    return {
        "label": label,
        "records": len(records),
        "unique_ids": len(by_id),
        "missing": [item_id for item_id in candidates if item_id not in by_id],
        "duplicate_ids": duplicate_ids,
        "unknown_ids": unknown_ids,
        "invalid_forms": invalid_forms,
        "problems": problems,
        "by_id": by_id,
    }


def validation_summary(validation: dict) -> dict:
    """Public part of a validation result (the per-id map is not serialized)."""
    return {
        key: validation[key]
        for key in (
            "label",
            "records",
            "unique_ids",
            "missing",
            "duplicate_ids",
            "unknown_ids",
            "invalid_forms",
            "problems",
        )
    }


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def compare_passes(
    items: list[dict], pass1: dict[str, dict], pass2: dict[str, dict]
) -> dict:
    """Agreement rate per script plus every flipped item with both evidences.

    Why per script: Ge'ez and Arabic have very different map coverage, so one
    combined rate would hide a pass that only works for one writing system.
    """
    script_of = {item["id"]: item.get("script") for item in items}
    lexeme_of = {item["id"]: item.get("lexeme") for item in items}
    shared = [item["id"] for item in items if item["id"] in pass1 and item["id"] in pass2]
    agree = [item_id for item_id in shared if pass1[item_id]["form"] == pass2[item_id]["form"]]
    flips = [
        {
            "id": item_id,
            "lexeme": lexeme_of.get(item_id),
            "script": script_of.get(item_id),
            "pass1": pass1[item_id],
            "pass2": pass2[item_id],
        }
        for item_id in shared
        if pass1[item_id]["form"] != pass2[item_id]["form"]
    ]

    def stats(ids: list[str], agreed: list[str]) -> dict:
        return {
            "compared": len(ids),
            "agree": len(agreed),
            "flips": len(ids) - len(agreed),
            "agreement_rate": round(len(agreed) / len(ids), 4) if ids else None,
        }

    by_script = {}
    for script in SCRIPTS:
        ids = [item_id for item_id in shared if script_of[item_id] == script]
        agreed = [item_id for item_id in agree if script_of[item_id] == script]
        by_script[script] = stats(ids, agreed)
    return {
        "overall": stats(shared, agree),
        "by_script": by_script,
        "flips": flips,
    }


def consolidate(items: list[dict], pass1: dict[str, dict], pass2: dict[str, dict]) -> dict:
    """Keep a form only when both passes agree; otherwise mark it for review.

    Why no voting or tie-break: there are exactly two passes, so a disagreement
    has no majority and the honest state is "unresolved", not a guess.
    """
    records = []
    for item in items:
        item_id = item["id"]
        first = pass1.get(item_id)
        second = pass2.get(item_id)
        agrees = bool(first and second and first["form"] == second["form"])
        records.append(
            {
                "id": item_id,
                "script": item.get("script"),
                "confidence": "high" if agrees else "review",
                "form": first["form"] if agrees else None,
                "pass1_form": first["form"] if first else None,
                "pass2_form": second["form"] if second else None,
            }
        )
    counts = Counter(record["confidence"] for record in records)
    by_script = {
        script: dict(Counter(r["confidence"] for r in records if r["script"] == script))
        for script in SCRIPTS
    }
    return {
        "counts": {"high": counts.get("high", 0), "review": counts.get("review", 0)},
        "by_script": by_script,
        "records": records,
    }


def build_report(
    items: list[dict],
    pass1: dict,
    pass2: dict,
    meta: dict | None = None,
) -> dict:
    """Assemble the crosscheck artifact from two validated passes."""
    agreement = compare_passes(items, pass1["by_id"], pass2["by_id"])
    consolidated = consolidate(items, pass1["by_id"], pass2["by_id"])
    return {
        "meta": meta or {},
        "counts": {
            "items": len(items),
            "pass1_records": pass1["records"],
            "pass2_records": pass2["records"],
            "pass1_valid": pass1["unique_ids"],
            "pass2_valid": pass2["unique_ids"],
        },
        "validation": {
            "pass1": validation_summary(pass1),
            "pass2": validation_summary(pass2),
        },
        "agreement": agreement,
        "consolidated": consolidated,
    }


def main(argv: list[str] | None = None) -> int:
    """Run both validations and the comparison on the real artifacts."""
    parser = argparse.ArgumentParser(
        prog="harari_ctx.script_crosscheck",
        description="Compare two independent script-adjudication passes.",
    )
    parser.add_argument("--items", default=DEFAULT_ITEMS)
    parser.add_argument("--pass1", default=DEFAULT_PASS1)
    parser.add_argument("--pass2", default=DEFAULT_PASS2)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    items = load_items(args.items)
    first = validate_choices(items, load_choices(args.pass1), "pass1")
    second = validate_choices(items, load_choices(args.pass2), "pass2")
    report = build_report(
        items,
        first,
        second,
        meta={"items": args.items, "pass1": args.pass1, "pass2": args.pass2},
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    overall = report["agreement"]["overall"]
    print(
        f"pass1={first['unique_ids']} pass2={second['unique_ids']} "
        f"agree={overall['agree']}/{overall['compared']} "
        f"({overall['agreement_rate']}) flips={overall['flips']}"
    )
    for script, stats in report["agreement"]["by_script"].items():
        print(f"  {script}: {stats['agree']}/{stats['compared']} ({stats['agreement_rate']})")
    print(
        f"consolidated: high={report['consolidated']['counts']['high']} "
        f"review={report['consolidated']['counts']['review']}"
    )
    print(f"wrote {args.out}")
    problems = first["problems"] + second["problems"]
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
