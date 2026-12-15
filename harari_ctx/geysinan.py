"""Integrate the Gey Sinan Harari materials (rmzi/gey-sinan) and gold-test the script map.

Why this module exists: Gey Sinan (https://github.com/rmzi/gey-sinan) ships a
Harari dictionary CSV that is already one of the merged dataset's sources, plus
a small phrase CSV that spells the same phrases in Latin, Ethiopic and Arabic.
The dictionary CSV shows what the dataset kept or lost on import; the phrase
CSV is the only independently spelled gold set we have for the Latin -> script
TECkit mapping in harari_ctx.scripts, so it is used to measure that mapping
instead of trusting it.

Both directions of the dictionary diff are reported, but the "dataset-only"
direction is restricted to entries whose source is Gey Sinan: every other
dataset entry comes from a different source and could never appear in this CSV.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

from .normalize import normalize
from .scripts import (
    DEFAULT_DATASET,
    ScriptMapping,
    build_mapping,
    normalize_arabic,
    normalize_ethiopic,
)

REPO_URL = "https://github.com/rmzi/gey-sinan"
CSV_URL = f"{REPO_URL}/blob/main/harari-dictionary.csv"
PHRASES_URL = f"{REPO_URL}/blob/main/phrases.csv"
GEYSINAN_SOURCE_PREFIX = "Gey Sinan"

DEFAULT_CSV = Path("data/external/gey_sinan_dictionary.csv")
DEFAULT_PHRASES = Path("data/external/gey_sinan_phrases.csv")
DEFAULT_MAPS = Path("data/script_maps")
DEFAULT_OUTPUT = Path("results/gey_sinan_script_eval.json")
DEFAULT_MISSING = Path("data/external/gey_sinan_missing.jsonl")

# The CSV writes glottal stops as ASCII punctuation: ? and ' for hamza, % for
# ʿ, @ for ʿ. Dropping every non-alphanumeric character is therefore the only
# way to tell a true gap from a transliteration-convention difference.
_NON_WORD = re.compile(r"[^0-9a-z\u1200-\u137f\u0600-\u06ff]")


def loose_key(text: str) -> str:
    """Alphanumeric-only key used to separate real gaps from spelling variants.

    Why: normalize() keeps ``%``/``@``/``?`` while the dataset spells the same
    sound as ʾ/ʿ, so a strict diff reports dozens of headwords that are in fact
    present under another convention.
    """
    return _NON_WORD.sub("", normalize(text))


def read_csv(path: str | Path) -> list[dict]:
    """Read a Gey Sinan CSV, dropping the section-marker rows.

    Why: phrases.csv marks sections with rows whose id starts with ``#`` and
    whose other fields are empty; they are layout, not data.
    """
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        has_id = "id" in (reader.fieldnames or [])
    if not has_id:  # harari-dictionary.csv has no id column
        return rows
    return [
        row
        for row in rows
        if (row.get("id") or "").strip() and not (row.get("id") or "").startswith("#")
    ]


def read_dictionary_csv(path: str | Path) -> list[dict]:
    """Dictionary rows with a non-empty Latin headword."""
    return [row for row in read_csv(path) if (row.get("harari_latin") or "").strip()]


def read_dataset_entries(path: str | Path) -> list[dict]:
    """Entries of the merged dataset (schema v2: {"entries": [...]})."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("entries", [])
    return data


def _source_label(entry: dict) -> str:
    return ((entry.get("source") or {}).get("label") or "")


def diff_dictionary(csv_rows: list[dict], entries: list[dict]) -> dict:
    """Compare CSV headwords with dataset headwords, both directions.

    Why two key sets: the strict, documented normalize() decides what is
    missing, while the loose key only classifies each miss so a reader can see
    how many are convention differences rather than lost words.
    """
    dataset_by_headword: dict[str, str] = {}
    dataset_loose: dict[str, str] = {}
    geysinan_by_headword: dict[str, str] = {}
    for entry in entries:
        headword = entry.get("headword") or ""
        if not headword:
            continue
        dataset_by_headword.setdefault(normalize(headword), headword)
        dataset_loose.setdefault(loose_key(headword), headword)
        if _source_label(entry).startswith(GEYSINAN_SOURCE_PREFIX):
            geysinan_by_headword.setdefault(normalize(headword), headword)

    csv_by_headword: dict[str, dict] = {}
    for row in csv_rows:
        csv_by_headword.setdefault(normalize(row["harari_latin"]), row)

    missing = []
    for key, row in csv_by_headword.items():
        if key in dataset_by_headword:
            continue
        missing.append(
            {
                "headword": row["harari_latin"],
                "english": row.get("english") or "",
                "category": row.get("category") or "",
            }
        )
    missing.sort(key=lambda item: item["headword"])
    with_counterpart = [
        item for item in missing if loose_key(item["headword"]) in dataset_loose
    ]
    dataset_only = sorted(
        headword
        for key, headword in geysinan_by_headword.items()
        if key not in csv_by_headword
    )
    return {
        "csv_rows": len(csv_rows),
        "csv_headwords_unique": len(csv_by_headword),
        "dataset_entries": len(entries),
        "dataset_headwords_unique": len(dataset_by_headword),
        "geysinan_sourced_headwords_unique": len(geysinan_by_headword),
        "missing_from_dataset": len(missing),
        "missing_with_loose_counterpart": len(with_counterpart),
        "missing_without_any_counterpart": len(missing) - len(with_counterpart),
        "dataset_only_geysinan": len(dataset_only),
        "missing": missing,
        "dataset_only_headwords": dataset_only,
    }


def write_missing(path: str | Path, diff: dict, csv_sha256: str) -> None:
    """Write the missing headwords as JSONL with a provenance header record.

    Why a header record: JSONL has no comments, and the first object carrying a
    ``_header`` key is skipped by any reader that looks at ``headword``.
    """
    header = {
        "_header": (
            "Gey Sinan harari-dictionary.csv headwords absent from dataset.slim.json "
            "under harari_ctx.normalize.normalize(). Rows after this one are "
            "{headword, english, category}."
        ),
        "_source": REPO_URL,
        "_csv_url": CSV_URL,
        "_csv_sha256": csv_sha256,
        "_strict_missing": diff["missing_from_dataset"],
        "_with_loose_counterpart": diff["missing_with_loose_counterpart"],
        "_without_any_counterpart": diff["missing_without_any_counterpart"],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(header, ensure_ascii=False) + "\n")
        for item in diff["missing"]:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")


_NORMALIZERS = {"geez": normalize_ethiopic, "arabic": normalize_arabic}
_REFERENCE_FIELDS = {"geez": "harari_ethiopic", "arabic": "harari_arabic"}


def _collapse(text: str) -> str:
    return " ".join((text or "").split())


def compare_phrase(mapping: ScriptMapping, phrase: dict, script: str) -> dict:
    """Run one phrase through the map and compare with its reference spelling.

    Exact means the produced string equals the reference after whitespace
    collapse; normalized means both are equal after the script's canonicalizer
    (the same form scripts.align_entries compares dataset fields with).
    """
    latin = phrase["harari_latin"]
    expected = phrase[_REFERENCE_FIELDS[script]]
    result = mapping.transliterate(latin, script)
    produced = result.text
    exact = _collapse(produced) == _collapse(expected)
    normalized = _NORMALIZERS[script](produced) == _NORMALIZERS[script](expected)
    return {
        "id": phrase.get("id"),
        "latin": latin,
        "expected": expected,
        "produced": produced,
        "fully_mapped": result.ok,
        "misses": list(result.misses),
        "exact": exact,
        "normalized": normalized,
    }


def evaluate_script(
    mapping: ScriptMapping, phrases: list[dict], script: str, max_failures: int = 100
) -> dict:
    """Exact/normalized match rates for one target script over the phrase gold set.

    Every phrase carrying a reference spelling is tested, even when the map
    cannot convert it fully: an empty or partial output is a real failure of
    the map and must not silently shrink the denominator. ``fully_mapped``
    reports how many outputs were complete, so the two effects stay separable.
    """
    field = _REFERENCE_FIELDS[script]
    compared = [
        compare_phrase(mapping, phrase, script)
        for phrase in phrases
        if (phrase.get("harari_latin") or "").strip() and (phrase.get(field) or "").strip()
    ]
    tested = len(compared)
    exact = sum(1 for item in compared if item["exact"])
    normalized = sum(1 for item in compared if item["normalized"])
    fully_mapped = sum(1 for item in compared if item["fully_mapped"])
    failures = [item for item in compared if not item["normalized"]]
    return {
        "phrases_with_reference": tested,
        "fully_mapped": fully_mapped,
        "exact": exact,
        "normalized": normalized,
        "exact_rate": round(exact / tested, 4) if tested else None,
        "normalized_rate": round(normalized / tested, 4) if tested else None,
        "failure_count": len(failures),
        "failures": failures[:max_failures],
    }


def _sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(
    dictionary_csv: str | Path = DEFAULT_CSV,
    phrases_csv: str | Path = DEFAULT_PHRASES,
    dataset: str | Path = DEFAULT_DATASET,
    maps_dir: str | Path = DEFAULT_MAPS,
    output: str | Path = DEFAULT_OUTPUT,
    missing_output: str | Path = DEFAULT_MISSING,
) -> dict:
    """Run the diff and the gold test and write both result files."""
    csv_rows = read_dictionary_csv(dictionary_csv)
    entries = read_dataset_entries(dataset)
    diff = diff_dictionary(csv_rows, entries)
    csv_sha = _sha256(dictionary_csv)
    write_missing(missing_output, diff, csv_sha)

    phrase_rows = read_csv(phrases_csv)
    mapping, map_stats = build_mapping(
        Path(maps_dir) / "har-latn2ethi.map", Path(maps_dir) / "har-latn2arab.map"
    )
    report = {
        "generated_for": "Gey Sinan integration",
        "inputs": {
            "dictionary_csv": str(dictionary_csv),
            "dictionary_csv_sha256": csv_sha,
            "phrases_csv": str(phrases_csv),
            "phrases_csv_sha256": _sha256(phrases_csv),
            "dataset": str(dataset),
            "repo": REPO_URL,
            "csv_url": CSV_URL,
            "phrases_url": PHRASES_URL,
            "map_stats": map_stats,
        },
        "dictionary_diff": {k: v for k, v in diff.items() if k != "missing"},
        "script_gold_test": {
            "phrase_rows": len(phrase_rows),
            "scripts": {
                script: evaluate_script(mapping, phrase_rows, script)
                for script in ("geez", "arabic")
            },
            "definitions": {
                "exact": "produced == reference after whitespace collapse",
                "normalized": "canonicalizer(produced) == canonicalizer(reference); "
                "canonicalizer is scripts.normalize_ethiopic / normalize_arabic",
                "fully_mapped": "every alphabetic Latin character had a mapping rule",
            },
        },
    }
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Diff the Gey Sinan dictionary CSV against the dataset and "
        "gold-test the Latin->Ethiopic/Arabic script mapping on its phrases."
    )
    parser.add_argument("--dictionary-csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--phrases-csv", type=Path, default=DEFAULT_PHRASES)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--maps-dir", type=Path, default=DEFAULT_MAPS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--missing-output", type=Path, default=DEFAULT_MISSING)
    args = parser.parse_args(argv)

    report = run(
        dictionary_csv=args.dictionary_csv,
        phrases_csv=args.phrases_csv,
        dataset=args.dataset,
        maps_dir=args.maps_dir,
        output=args.output,
        missing_output=args.missing_output,
    )
    diff = report["dictionary_diff"]
    print(
        f"dictionary: {diff['csv_rows']} CSV rows, {diff['missing_from_dataset']} missing "
        f"({diff['missing_with_loose_counterpart']} with a loose counterpart), "
        f"{diff['dataset_only_geysinan']} Gey-Sinan-sourced dataset-only headwords"
    )
    for script, stats in report["script_gold_test"]["scripts"].items():
        print(
            f"{script}: {stats['phrases_with_reference']} phrases, "
            f"{stats['fully_mapped']} fully mapped, exact {stats['exact']}, "
            f"normalized {stats['normalized']}"
        )
    print(f"wrote {args.output} and {args.missing_output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
