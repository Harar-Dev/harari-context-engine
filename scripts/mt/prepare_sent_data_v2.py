#!/usr/bin/env python3
"""Rebuild the sentence-level MT splits from the MASTER parallel corpus.

Why this exists: ``data/mt_sent`` was built from ``results/
sentence_pairs_tagged_v2.jsonl`` (26,642 rows) before the catalog alignments,
dictionary parallels and example bank were folded into ``results/
master_parallel.jsonl`` (36,604 unique pairs, each with provenance).  This
script applies the SAME rules and seed as ``prepare_sent_data.py`` to the
master file, so v2 is a strict superset of the material v1 could see, minus
non-translation rows.

What is reused from v1: ``filter_confidence``, ``filter_length``,
``dedupe_rows``, ``drop_containment``, ``assign_splits`` and ``leak_check``.
The normalization, group key (first 5 normalized Harari tokens) and the
90/5/5 grouped split with seed 1729 are therefore identical, not copied.

The one new semantic filter is language.  A parallel pair is only an MT pair
when the other side is a translation:

* keep ``en``, ``am``, ``om``, ``de``
* drop ``other`` - the parallel side is Harari or a Harari transliteration
  (``har``/``translit`` labels), not a translation
* drop ``unknown`` - no target language was established
* drop ``ar`` - Arabic is not in the MT target set

Every dropped row is counted in the manifest.  Nothing is translated,
repaired or upgraded.

Input row (read-only, from ``results/master_parallel.jsonl``)::

    {"harari": "...", "parallel": "...", "lang": "en|am|om|de|other|...",
     "origin": "...", "locator": "...", "confidence": "high|medium|low",
     "script_style": "fidel|latin_plain|...", "origins": [...]}

Output layout under ``--out`` (default ``data/mt_sent_v2``) matches v1::

    train.src train.tgt train.direction
    dev.src   dev.tgt   dev.direction
    eval.src  eval.tgt  eval.direction
    manifest.json

``src`` is Harari, ``tgt`` the translation, ``direction`` is ``har-en`` /
``har-am`` / ``har-om`` / ``har-de``.  A JSON comparison with v1 is written to
``--report`` (default ``results/mt_sent_v2_report.json``).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MT_DIR = Path(__file__).resolve().parent
for path in (ROOT, MT_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import prepare_sent_data as base  # noqa: E402

DEFAULT_INPUT = ROOT / "results" / "master_parallel.jsonl"
DEFAULT_OUT = ROOT / "data" / "mt_sent_v2"
DEFAULT_OLD_OUT = ROOT / "data" / "mt_sent"
DEFAULT_REPORT = ROOT / "results" / "mt_sent_v2_report.json"

# Only these languages are translation targets.  See the module docstring for
# why ``other``, ``unknown`` and ``ar`` are not.
LANGUAGES_KEEP = ("en", "am", "om", "de")
DIRECTIONS = {"en": "har-en", "am": "har-am", "om": "har-om", "de": "har-de"}

SPLITS = base.SPLITS
DEFAULT_MIN_TOKENS = base.DEFAULT_MIN_TOKENS
DEFAULT_MAX_TOKENS = base.DEFAULT_MAX_TOKENS
DEFAULT_SEED = base.DEFAULT_SEED


# ---------------------------------------------------------------------------
# Master-row mapping
# ---------------------------------------------------------------------------

def map_master_row(row: dict) -> dict:
    """Map one master row to the fields the v1 rules understand.

    ``harari_norm`` is deliberately not carried over: it is a matching key and
    is recomputed from the display text by the shared helpers, so a stale key
    can never decide a dedupe or group.  ``origins`` is copied so provenance
    survives into the manifest and the report.
    """
    harari = base.clean_text(row.get("harari", ""))
    parallel = base.clean_text(row.get("parallel", ""))
    origins = [
        dict(entry) for entry in (row.get("origins") or [])
        if isinstance(entry, dict)
    ]
    return {
        "harari": harari,
        "parallel": parallel,
        "lang": str(row.get("lang") or "").strip().lower(),
        "confidence": str(row.get("confidence") or ""),
        "origin": str(row.get("origin") or ""),
        "locator": str(row.get("locator") or ""),
        "script_style": str(row.get("script_style") or "") or base.script_of(harari),
        "origins": origins,
    }


def origin_family(origin: str) -> str:
    """Coarse source family used in the report (catalog, example bank, ...)."""
    if origin.startswith("catalog_"):
        return "catalog"
    known = {
        "results/parallel_corpus.jsonl": "parallel_corpus",
        "results/sentence_pairs.jsonl": "sentence_pairs",
        "results/example_bank.jsonl": "example_bank",
        "results/hararibooks_harari.jsonl": "hararibooks",
    }
    return known.get(origin, origin or "unknown")


def direction_of(row: dict) -> str:
    return DIRECTIONS[row["lang"]]


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------

def filter_traceable(rows: list[dict]):
    """Keep rows with at least one origin.  No row is emitted without a source."""
    kept: list[dict] = []
    dropped: Counter = Counter()
    for row in rows:
        if not row.get("origin") and not row.get("origins"):
            dropped["no_origin"] += 1
            continue
        kept.append(row)
    return kept, dropped


def filter_language(rows: list[dict], keep: tuple[str, ...] = LANGUAGES_KEEP):
    """Keep only translation targets; ``other``/``unknown``/``ar`` are dropped.

    The label is evidence from the master build, so it is filtered as-is - a
    row is never relabelled to make it pass.
    """
    kept: list[dict] = []
    dropped: Counter = Counter()
    for row in rows:
        lang = row.get("lang", "")
        if lang not in keep:
            dropped[f"language:{lang or 'missing'}"] += 1
            continue
        kept.append(row)
    return kept, dropped


# ---------------------------------------------------------------------------
# Counting and output
# ---------------------------------------------------------------------------

def _counts(rows: list[dict], field) -> dict:
    return dict(sorted(Counter(field(row) for row in rows).items()))


def _provenance_counts(rows: list[dict]) -> dict:
    """Count every origin on every row; a row can contribute more than once."""
    counter: Counter = Counter()
    for row in rows:
        for entry in row.get("origins", ()):
            origin = entry.get("origin")
            if origin:
                counter[origin] += 1
    return dict(sorted(counter.items()))


def _tagged(rows: list[dict]) -> dict:
    return {
        "by_language": _counts(rows, lambda row: row["lang"]),
        "by_direction": _counts(rows, direction_of),
        "by_confidence": _counts(rows, lambda row: row["confidence"]),
        "by_script_style": _counts(rows, lambda row: row["script_style"]),
        "by_source_script": _counts(rows, lambda row: base.script_of(row["harari"])),
        "by_origin": _counts(rows, lambda row: row["origin"]),
        "by_origin_family": _counts(rows, lambda row: origin_family(row["origin"])),
        "by_origin_provenance": _provenance_counts(rows),
    }


def _write_split(out: Path, name: str, rows: list[dict]) -> dict:
    sources = [row["harari"] for row in rows]
    targets = [row["parallel"] for row in rows]
    directions = [direction_of(row) for row in rows]
    files = {}
    for suffix, lines in (("src", sources), ("tgt", targets), ("direction", directions)):
        path = out / f"{name}.{suffix}"
        base._write_lines(path, lines)
        files[suffix] = {
            "name": path.name,
            "lines": len(lines),
            "sha256": base._sha256(path),
        }
    return {
        "rows": len(rows),
        "groups": len({base.group_key(row) for row in rows}),
        **_tagged(rows),
        "files": files,
    }


# ---------------------------------------------------------------------------
# Comparison with v1
# ---------------------------------------------------------------------------

def _read_old_pairs(directory: Path) -> dict[str, list[tuple[str, str]]]:
    """Recover v1's normalized pair keys from its src/tgt files, per split."""
    pairs: dict[str, list[tuple[str, str]]] = {}
    for name in SPLITS:
        src = directory / f"{name}.src"
        tgt = directory / f"{name}.tgt"
        if not src.exists() or not tgt.exists():
            pairs[name] = []
            continue
        sources = src.read_text(encoding="utf-8").splitlines()
        targets = tgt.read_text(encoding="utf-8").splitlines()
        pairs[name] = [
            base.pair_key({"harari": harari, "parallel": parallel})
            for harari, parallel in zip(sources, targets)
        ]
    return pairs


def _old_manifest(directory: Path) -> dict | None:
    path = directory / "manifest.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def build_report(old_dir: Path, splits: dict[str, list[dict]],
                 manifest: dict) -> dict:
    """Compare v2 against v1 by row, split, origin, language and leak check.

    "New" means the normalized (Harari, translation) pair was not present in
    any v1 split file.  A pair can be old material that v1's filters dropped,
    so this answers "what does the MT split gain", not "what is new in the
    master corpus".
    """
    old_pairs = _read_old_pairs(old_dir)
    old_manifest = _old_manifest(old_dir)
    old_all = {pair for pairs in old_pairs.values() for pair in pairs}
    new_by_split = {
        name: [(base.pair_key(row), row) for row in splits[name]]
        for name in SPLITS
    }
    new_all = {pair for entries in new_by_split.values() for pair, _ in entries}

    new_only = new_all - old_all
    shared = new_all & old_all
    old_only = old_all - new_all

    new_rows = [
        row for entries in new_by_split.values()
        for pair, row in entries if pair in new_only
    ]
    per_split = {}
    for name in SPLITS:
        entries = new_by_split[name]
        keys = {pair for pair, _ in entries}
        per_split[name] = {
            "before": old_manifest["splits"][name]["rows"] if old_manifest else len(old_pairs[name]),
            "after": manifest["splits"][name]["rows"],
            "new_rows": len(keys & new_only),
            "shared_rows": len(keys & shared),
            "removed_rows": len(set(old_pairs[name]) - keys),
        }
    per_split["total"] = {
        "before": old_manifest["totals"]["rows"] if old_manifest else len(old_all),
        "after": manifest["totals"]["rows"],
        "new_rows": len(new_only),
        "shared_rows": len(shared),
        "removed_rows": len(old_only),
    }

    def distribution(rows: list[dict], field) -> dict:
        return dict(sorted(Counter(field(row) for row in rows).items()))

    return {
        "generated_by": "scripts/mt/prepare_sent_data_v2.py",
        "old_source": {
            "path": str(old_dir.relative_to(ROOT)) if old_dir.is_relative_to(ROOT) else str(old_dir),
            "rows": old_manifest["totals"]["rows"] if old_manifest else len(old_all),
            "recorded_input": (old_manifest or {}).get("source"),
        },
        "new_source": manifest["source"],
        "rows_per_split": per_split,
        "new_rows_by_origin": distribution(new_rows, lambda row: row["origin"]),
        "new_rows_by_origin_family": distribution(new_rows, lambda row: origin_family(row["origin"])),
        "new_rows_by_language": distribution(new_rows, lambda row: row["lang"]),
        "language_distribution": {
            "before": (old_manifest or {}).get("totals", {}).get("by_language", {}),
            "after": manifest["totals"]["by_language"],
        },
        "direction_distribution": {
            "before": (old_manifest or {}).get("totals", {}).get("by_direction", {}),
            "after": manifest["totals"]["by_direction"],
        },
        "script_style_distribution": {
            "before": (old_manifest or {}).get("totals", {}).get("by_source_script", {}),
            "after": manifest["totals"]["by_script_style"],
            "note": "v1 counted script from text; v2 records the master script_style tag",
        },
        "leak_check": {
            "before": (old_manifest or {}).get("leak_check"),
            "after": manifest["leak_check"],
        },
    }


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def build(input_path: Path, out_dir: Path, min_tokens: int, max_tokens: int,
          seed: int, report_path: Path | None = None,
          old_dir: Path = DEFAULT_OLD_OUT) -> dict:
    raw = base.load_jsonl(input_path)
    rows = [map_master_row(row) for row in raw]
    pipeline: list[dict] = []

    def record(step: str, kept: list[dict], dropped: Counter | None = None) -> None:
        entry = {
            "step": step,
            "rows": len(kept),
            "by_language": _counts(kept, lambda row: row.get("lang", "")),
        }
        if dropped:
            entry["dropped"] = dict(sorted(dropped.items()))
        pipeline.append(entry)

    record("input", rows)

    traceable, dropped = filter_traceable(rows)
    record("origin", traceable, dropped)

    translated, dropped = filter_language(traceable)
    record("language", translated, dropped)

    confident, dropped = base.filter_confidence(translated)
    record("confidence", confident, dropped)

    in_range, dropped = base.filter_length(
        confident, min_tokens, max_tokens, directions=DIRECTIONS
    )
    record("length", in_range, dropped)

    deduped = base.dedupe_rows(in_range)
    record("dedupe", deduped, Counter({"duplicate_pair": len(in_range) - len(deduped)}))

    contained = base.drop_containment(deduped)
    record("containment", contained, Counter({"contained_harari": len(deduped) - len(contained)}))

    splits, group_targets = base.assign_splits(contained, seed)
    leaks = base.leak_check(splits)

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_splits = {
        name: _write_split(out_dir, name, splits[name]) for name in SPLITS
    }

    all_rows = [row for name in SPLITS for row in splits[name]]
    manifest = {
        "version": 2,
        "generated_by": "scripts/mt/prepare_sent_data_v2.py",
        "source": {
            "path": str(input_path.relative_to(ROOT)) if input_path.is_relative_to(ROOT) else str(input_path),
            "rows": len(raw),
            "master_fields": [
                "harari", "parallel", "lang", "origin", "locator",
                "confidence", "script_style", "harari_norm", "origins",
            ],
        },
        "language_filter": {
            "keep": list(LANGUAGES_KEEP),
            "why": (
                "only a translation target makes an MT pair; other = Harari or "
                "Harari transliteration, unknown = no label, ar = outside the target set"
            ),
        },
        "normalization": (
            "output: NFC, remove zero-width/control characters, collapse whitespace; "
            "matching: harari_ctx.normalize.normalize(to_canonical(text)) for Harari, "
            "normalize(text) for the translation"
        ),
        "rules": {
            "language": list(LANGUAGES_KEEP),
            "confidence": list(base.CONFIDENCE_KEEP),
            "length_tokens": {
                "min": min_tokens,
                "max": max_tokens,
                "counted_on": "whitespace tokens, each side, after cleaning",
                "why": (
                    "the floor removes one-token dictionary headwords so this is a "
                    "sentence split; raise --min-tokens 1 to keep them"
                ),
            },
            "dedupe": "normalized (harari, parallel); keep the highest confidence copy",
            "containment": (
                "drop a pair whose normalized Harari token sequence is a contiguous "
                "subsequence of a longer kept pair"
            ),
            "group_key": f"normalized first {base.GROUP_TOKENS} Harari tokens",
            "split": {
                "ratios": base.SPLIT_WEIGHTS,
                "seed": seed,
                "method": (
                    "groups ordered by sha256('<seed>\\0<group>'); dev then eval then "
                    "train; dev/eval get at least one group when there are >= 3"
                ),
            },
        },
        "pipeline": pipeline,
        "splits": manifest_splits,
        "group_targets": group_targets,
        "totals": {
            "rows": len(all_rows),
            "groups": len({base.group_key(row) for row in all_rows}),
            **_tagged(all_rows),
        },
        "leak_check": leaks,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    if report_path is not None:
        report = build_report(old_dir, splits, manifest)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--old-out", type=Path, default=DEFAULT_OLD_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--min-tokens", type=int, default=DEFAULT_MIN_TOKENS)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)

    if args.min_tokens < 1 or args.max_tokens < args.min_tokens:
        parser.error("need 1 <= --min-tokens <= --max-tokens")

    manifest = build(
        args.input, args.out, args.min_tokens, args.max_tokens, args.seed,
        report_path=args.report, old_dir=args.old_out,
    )
    print(
        f"wrote {args.out}: {manifest['totals']['rows']} rows "
        f"({', '.join(f'{k} {v}' for k, v in manifest['totals']['by_direction'].items())}), "
        f"leak check {'passed' if manifest['leak_check']['passed'] else 'FAILED'}",
        file=sys.stderr,
    )
    return 0 if manifest["leak_check"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
