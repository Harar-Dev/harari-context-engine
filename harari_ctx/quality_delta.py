"""Measure the whole-dataset reconcile answer before and after the pipeline.

Why: ``results/dataset_reconcile.json`` holds the model's findings on the
original 31,756-entry dataset.  ``data/derived/dataset_v2.json`` is the
unified lexicon the whole pipeline produced.  Asking the same question of
both is the only way to see what actually improved, and a control pass over
the original data is needed because the model's answer is noisy: without it
a "new" finding cannot be told apart from a rephrasing.

The module is stdlib-only and does nothing on import.  ``python3 -m
harari_ctx.quality_delta`` runs the two requests and writes the comparison.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .client import complete
from .dataset import build_view, load_dataset
from .normalize import normalize
from .tasks import _extract_json, _prompt

V2_PATH = "data/derived/dataset_v2.json"
ORIGINAL_PATH = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
RECONCILE_PATH = "results/dataset_reconcile.json"
V2_RUN_PATH = "results/quality_delta_v2_run.json"
CONTROL_RUN_PATH = "results/quality_delta_control_run.json"
COMPARISON_PATH = "results/quality_delta.json"
MAX_TOKENS = 24000

SECTIONS = (
    "cross_script_conflicts",
    "duplicate_or_split_entries",
    "morphology",
    "data_quality",
)
MORPHOLOGY_FIELDS = ("gender", "plural", "honorific_register", "tense_aspect")


# --------------------------------------------------------------------------
# loading and the v2 -> compact-line adapter
# --------------------------------------------------------------------------

def load_v2_lexemes(path: str | Path = V2_PATH) -> list[dict]:
    """The lexeme list from the derived lexicon document."""
    doc = json.loads(Path(path).read_text())
    return doc["lexemes"]


def _elected_form(forms: list[dict]) -> str:
    """The elected attested form; derived forms carry no ``elected`` flag."""
    if not forms:
        return ""
    for form in forms:
        if form.get("elected"):
            return form.get("form") or ""
    return forms[0].get("form") or ""


def _script_form(scripts: dict, name: str) -> str:
    """Elected form for a script; Arabic may only have a derived proposal."""
    return _elected_form(scripts.get(name) or [])


def v2_lexeme_line(lexeme: dict, max_senses: int = 3) -> str:
    """One v2 lexeme as the compact line the original reconcile prompt used.

    Why this mapping: the original view was one line per source entry with
    ``H: headword G: Ge'ez A: Arabic P: POS D: glosses S: source``.  A v2
    lexeme is the merge of several entries, so the same fields are filled
    from the merged record (see docs/writeback.md for the v2 schema):

    - ``H`` <- ``headword`` (the elected spelling).  ``headword_canonical``
      is not used because the original H was never normalized.
    - ``G`` <- the elected ``scripts.geez`` form.
    - ``A`` <- the elected ``scripts.arabic`` form; when no Arabic is
      attested, the first high-confidence derived form is used instead
      (derived forms have no ``elected`` flag).
    - ``P`` <- ``pos``; omitted when a POS conflict left it null, exactly as
      the original omitted a missing part of speech.
    - ``D`` <- ``senses[].canonical_gloss``, first ``max_senses``, joined by
      `` | `` (the original cap and separator).
    - ``S`` <- every source label of the lexeme joined by `` | ``.  The
      original had one source per line; a merged line has several, and
      truncating them the old way would make them indistinguishable.

    The view shows the elected form per script: v2 keeps every variant and a
    ``script_conflict`` flag, but the compact format has one G and one A, so
    non-elected spellings are not visible to the model.
    """
    parts = [f"H:{lexeme.get('headword', '')}"]
    geez = _script_form(lexeme.get("scripts") or {}, "geez")
    arabic = _script_form(lexeme.get("scripts") or {}, "arabic")
    if geez:
        parts.append(f"G:{geez}")
    if arabic:
        parts.append(f"A:{arabic}")
    if lexeme.get("pos"):
        parts.append(f"P:{lexeme['pos']}")
    senses = [
        (sense.get("canonical_gloss") or "").strip()
        for sense in (lexeme.get("senses") or [])[:max_senses]
    ]
    senses = [sense for sense in senses if sense]
    if senses:
        parts.append("D:" + " | ".join(senses))
    sources = [s for s in (lexeme.get("sources") or []) if s]
    if sources:
        parts.append("S:" + " | ".join(sources))
    return " ".join(parts)


def build_v2_view(lexemes: list[dict], max_senses: int = 3) -> str:
    """The whole derived lexicon in one string, one line per lexeme."""
    return "\n".join(v2_lexeme_line(lexeme, max_senses) for lexeme in lexemes)


def build_original_view(entries: list[dict]) -> str:
    """The exact original view; delegated so it cannot drift from the run."""
    return build_view(entries)


def reconcile_prompt(view: str) -> str:
    """The same prompt ``tasks.dataset_reconcile`` sent, imported not retyped."""
    return _prompt("dataset_reconcile.md") + "\n\n--- FULL DATASET ---\n" + view


# --------------------------------------------------------------------------
# one request per view
# --------------------------------------------------------------------------

def run_view(
    view: str,
    *,
    records: int,
    model: str | None = None,
    max_tokens: int = MAX_TOKENS,
    timeout: int | None = None,
) -> dict:
    """One reconcile request over a view; the raw reply is always kept.

    Why parse separately: a truncated or prose-wrapped answer must be
    reported as such, not turned into invented findings.
    """
    kwargs = {"max_tokens": max_tokens}
    if model:
        kwargs["model"] = model
    if timeout:
        kwargs["timeout"] = timeout
    response = complete(reconcile_prompt(view), **kwargs)
    result = {
        "task": "dataset_reconcile",
        "records": records,
        "context_chars": len(view),
        "usage": response["usage"],
        "seconds": response["seconds"],
        "model": response["model"],
        "raw": response["content"],
        "report": None,
        "parse_error": None,
    }
    try:
        result["report"] = _extract_json(response["content"])
    except (ValueError, json.JSONDecodeError) as exc:
        result["parse_error"] = str(exc)
    return result


def write_json(doc: dict, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False))


# --------------------------------------------------------------------------
# comparison
# --------------------------------------------------------------------------

def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _cross_label(item: dict) -> str:
    """Identity of a cross-script finding: its first (usually Latin) form."""
    forms = item.get("forms")
    first = forms[0] if isinstance(forms, list) and forms else forms
    return str(first or item.get("geez") or item.get("arabic") or item.get("problem", ""))


def report_items(report: dict | None) -> dict[str, dict[str, str]]:
    """Flatten one model report into ``section -> {match key: display label}``.

    Why keys: the model words every claim itself, so a claim needs a stable
    identity before "new" and "gone" mean anything.  Matching is exact after
    ``normalize`` (diacritics and case folded), which is deliberately
    conservative: a paraphrase counts as one gone and one new.  The control
    pass exists to measure how much of that churn is just noise.
    """
    items: dict[str, dict[str, str]] = {section: {} for section in SECTIONS}
    if not isinstance(report, dict):
        return items

    for item in _as_list(report.get("cross_script_conflicts")):
        if isinstance(item, dict):
            label = _cross_label(item)
            items["cross_script_conflicts"].setdefault(normalize(label), label)

    for item in _as_list(report.get("duplicate_or_split_entries")):
        if isinstance(item, dict):
            label = str(item.get("canonical", ""))
            if label:
                items["duplicate_or_split_entries"].setdefault(normalize(label), label)

    morphology = report.get("morphology")
    if isinstance(morphology, dict):
        for name in MORPHOLOGY_FIELDS:
            sub = morphology.get(name)
            if not isinstance(sub, dict):
                continue
            for field in ("rule", "rules", "examples", "forms"):
                for value in _as_list(sub.get(field)):
                    if isinstance(value, str) and value.strip():
                        label = f"{name}/{field}: {value.strip()}"
                        items["morphology"].setdefault(normalize(label), label)

    quality = report.get("data_quality")
    if isinstance(quality, dict):
        for field in ("worst_sources", "recommended_fixes"):
            for value in _as_list(quality.get(field)):
                if isinstance(value, str) and value.strip():
                    label = f"{field}: {value.strip()}"
                    items["data_quality"].setdefault(normalize(label), label)
    return items


def compare_items(base: dict[str, str], other: dict[str, str]) -> dict:
    """Which items survived, appeared or disappeared between two reports."""
    base_keys, other_keys = set(base), set(other)
    same = sorted(base_keys & other_keys)
    new = sorted(other_keys - base_keys)
    gone = sorted(base_keys - other_keys)
    return {
        "counts": {
            "base": len(base_keys),
            "other": len(other_keys),
            "same": len(same),
            "new": len(new),
            "gone": len(gone),
        },
        "same": [other[key] for key in same],
        "new": [other[key] for key in new],
        "gone": [base[key] for key in gone],
    }


def compare_reports(original: dict, control: dict, v2: dict) -> dict:
    """Per-section noise (control vs original) and delta (v2 vs control)."""
    original_items = report_items(original)
    control_items = report_items(control)
    v2_items = report_items(v2)
    sections = {}
    for section in SECTIONS:
        sections[section] = {
            "counts": {
                "original": len(original_items[section]),
                "control": len(control_items[section]),
                "v2": len(v2_items[section]),
            },
            "noise_control_vs_original": compare_items(
                original_items[section], control_items[section]
            ),
            "delta_v2_vs_control": compare_items(
                control_items[section], v2_items[section]
            ),
        }
    return {"sections": sections}


def input_drift(original_entries: list[dict], lexemes: list[dict]) -> dict:
    """How the current original file differs from the one v2 was built from.

    Why record it: the original reconcile and the write-back ran on 31,756
    entries, but dataset.slim.json is rebuilt by hand and may have changed
    since.  The control is only as exact as this drift is small.
    """
    original_ids = {entry.get("id") for entry in original_entries}
    v2_ids = {entry.get("id") for lexeme in lexemes for entry in lexeme.get("entries", [])}
    return {
        "original_entries_now": len(original_entries),
        "v2_source_entries": sum(lexeme.get("entry_count", 0) for lexeme in lexemes),
        "only_in_v2_provenance": len(v2_ids - original_ids),
        "only_in_current_original": len(original_ids - v2_ids),
        "shared": len(v2_ids & original_ids),
    }


def _run_summary(run: dict) -> dict:
    return {
        "records": run.get("records"),
        "context_chars": run.get("context_chars"),
        "usage": run.get("usage"),
        "seconds": run.get("seconds"),
        "model": run.get("model"),
        "valid": isinstance(run.get("report"), dict),
        "parse_error": run.get("parse_error"),
    }


def build_comparison(
    original: dict,
    control_run: dict,
    v2_run: dict,
    *,
    drift: dict | None = None,
    original_metadata: dict | None = None,
) -> dict:
    """The saved comparison: original vs control vs v2, with noise and delta.

    Original is the report saved by the earlier run; control and v2 are the
    two new runs.  An invalid reply is reported as invalid and its section is
    not compared, so a broken run can never look like an improvement.
    """
    control = control_run.get("report")
    v2 = v2_run.get("report")
    valid_control = isinstance(control, dict)
    valid_v2 = isinstance(v2, dict)
    doc = {
        "generated_by": "harari_ctx.quality_delta",
        "runs": {
            "original": {
                "source": RECONCILE_PATH,
                "metadata": original_metadata or {},
            },
            "control": _run_summary(control_run),
            "v2": _run_summary(v2_run),
        },
        "reports_valid": {
            "original": isinstance(original, dict),
            "control": valid_control,
            "v2": valid_v2,
        },
        "drift": drift or {},
        "data_quality_text": {
            "original": (original.get("data_quality") or {}).get("geez_coverage"),
            "control": (control.get("data_quality") or {}).get("geez_coverage")
            if valid_control else None,
            "v2": (v2.get("data_quality") or {}).get("geez_coverage")
            if valid_v2 else None,
        },
    }
    if isinstance(original, dict) and valid_control and valid_v2:
        doc.update(compare_reports(original, control, v2))
    return doc


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.quality_delta",
        description="Ask the same whole-dataset question before and after the pipeline.",
    )
    parser.add_argument("--v2", default=V2_PATH, help="derived lexicon (dataset.v2)")
    parser.add_argument("--original", default=ORIGINAL_PATH, help="original dataset.slim.json")
    parser.add_argument("--reconcile", default=RECONCILE_PATH, help="saved original findings")
    parser.add_argument("--out-dir", default="results", help="where the runs and comparison go")
    parser.add_argument("--model", default=None, help="SubQ model id (default: client default)")
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    parser.add_argument(
        "--timeout", type=int, default=None, help="seconds per request (client default: 1800)"
    )
    parser.add_argument(
        "--only",
        choices=("both", "v2", "control", "compare"),
        default="both",
        help="re-run one side (or just re-compare saved runs); the rest is loaded from disk",
    )
    args = parser.parse_args(argv)

    out = Path(args.out_dir)
    lexemes = load_v2_lexemes(args.v2)
    entries = load_dataset(args.original)

    if args.only in ("both", "v2"):
        v2_view = build_v2_view(lexemes)
        v2_run = run_view(
            v2_view,
            records=len(lexemes),
            model=args.model,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )
        write_json(v2_run, out / Path(V2_RUN_PATH).name)
        print(
            f"v2: lines={len(lexemes)} context_chars={len(v2_view):,} "
            f"prompt_tokens={v2_run['usage'].get('prompt_tokens', '?'):,} "
            f"seconds={v2_run['seconds']} valid={isinstance(v2_run['report'], dict)}"
        )
    else:
        v2_run = json.loads((out / Path(V2_RUN_PATH).name).read_text())

    if args.only in ("both", "control"):
        original_view = build_original_view(entries)
        control_run = run_view(
            original_view,
            records=len(entries),
            model=args.model,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
        )
        write_json(control_run, out / Path(CONTROL_RUN_PATH).name)
        print(
            f"control: entries={len(entries)} context_chars={len(original_view):,} "
            f"prompt_tokens={control_run['usage'].get('prompt_tokens', '?'):,} "
            f"seconds={control_run['seconds']} valid={isinstance(control_run['report'], dict)}"
        )
    else:
        control_run = json.loads((out / Path(CONTROL_RUN_PATH).name).read_text())

    original = json.loads(Path(args.reconcile).read_text())
    metadata_path = Path(args.reconcile).with_name("reconcile_metadata.json")
    original_metadata = (
        json.loads(metadata_path.read_text()) if metadata_path.exists() else None
    )
    comparison = build_comparison(
        original,
        control_run,
        v2_run,
        drift=input_drift(entries, lexemes),
        original_metadata=original_metadata,
    )
    write_json(comparison, out / Path(COMPARISON_PATH).name)

    for section, data in (comparison.get("sections") or {}).items():
        counts = data["counts"]
        noise = data["noise_control_vs_original"]["counts"]
        delta = data["delta_v2_vs_control"]["counts"]
        print(
            f"{section}: original={counts['original']} control={counts['control']} "
            f"v2={counts['v2']} | noise same/new/gone="
            f"{noise['same']}/{noise['new']}/{noise['gone']} | delta same/new/gone="
            f"{delta['same']}/{delta['new']}/{delta['gone']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
