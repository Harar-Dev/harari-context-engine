"""Master parallel corpus: one deduplicated, provenance-tagged dataset.

Why this module exists: the same Harari pair now arrives from several places -
dictionary parallels, aligned book sentences, mined examples and catalog
alignments.  Any MT or corpus work needs one file with clear provenance and no
double counting, so every source record is mapped to one schema, deduplicated
in two passes, and every surviving pair keeps the list of source lines it came
from.

The two passes are deliberately different:

* exact: the normalized ``(harari, parallel)`` key is identical, so the records
  really are the same pair; their provenance is merged.
* containment: a shorter Harari side is a strict substring of a longer kept
  one *with the same translation language*.  This catches book sentences that
  were also mined as a fragment, but it can also drop a legitimate short pair
  (see the limits in ``docs/master_parallel.md``).

No pair is invented here.  A record that cannot be traced to a source line is
skipped and counted, never guessed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from .langtag import harari_script_style, target_lang
from .normalize import normalize
from .translit import to_canonical

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PARALLEL = ROOT / "results" / "parallel_corpus.jsonl"
DEFAULT_SENTENCES = ROOT / "results" / "sentence_pairs.jsonl"
DEFAULT_EXAMPLES = ROOT / "results" / "example_bank.jsonl"
DEFAULT_HARARIBOOKS = ROOT / "results" / "hararibooks_harari.jsonl"
DEFAULT_OUT = ROOT / "results" / "master_parallel.jsonl"
DEFAULT_REPORT = ROOT / "results" / "master_parallel_report.json"

# The catalog is an external, read-only input.  Only its aligned pairs are
# read; the raw book text stays outside this repository.
DEFAULT_EXTERNAL = Path(
    os.environ.get(
        "HARARI_EXTERNAL_SOURCES", "/home/hash/projects/harari/external_sources"
    )
)
DEFAULT_CATALOG_DIRS = (
    "catalog_2026/aligned",
    "catalog_2026_more/aligned",
)

LANG_VALUES = ("en", "am", "om", "de", "ar", "other", "unknown")
SCRIPT_STYLES = ("fidel", "latin_plain", "latin_academic", "arabic", "mixed")
CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}

# A source's own label wins when it names a language.  ``har`` is Harari itself
# and ``translit`` is a Harari transliteration, not a target language, so both
# map to ``other`` - the same convention langtag uses for non-target text.
LANG_ALIASES = {
    "en": "en", "eng": "en", "english": "en",
    "am": "am", "amh": "am", "amharic": "am",
    "om": "om", "oro": "om", "oromo": "om",
    "de": "de", "deu": "de", "ger": "de", "german": "de",
    "ar": "ar", "ara": "ar", "arabic": "ar",
    "har": "other", "harari": "other", "translit": "other", "other": "other",
    "unknown": "unknown",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _clean(value) -> str:
    """Whitespace and invisible-character cleanup shared by every source."""
    if not isinstance(value, str):
        return ""
    for char in ("\u200b", "\ufeff", "\x00"):
        value = value.replace(char, "")
    return " ".join(value.split()).strip()


def harari_norm(text: str) -> str:
    """Matching key for the Harari side.

    ``translit.to_canonical`` unifies notation (kh/x, sh/š, ...) and
    ``normalize.normalize`` folds case and diacritics, so two spellings of one
    pair meet.  This is a matching key, not a display transliteration: the
    original ``harari`` field is always kept.
    """
    return normalize(to_canonical(text))


def parallel_norm(text: str) -> str:
    """Matching key for the translation side (no Harari transliteration rules)."""
    return normalize(text)


def _confidence(value, default: str = "medium") -> str:
    text = str(value or "").strip().casefold()
    return text if text in CONFIDENCE_RANK else default


def _label_lang(label) -> str | None:
    """Map a source label to the schema language, or None when it says nothing."""
    if not label:
        return None
    mapped = LANG_ALIASES.get(str(label).strip().casefold())
    if mapped is None or mapped == "unknown":
        return None
    return mapped


def _tag_language(parallel: str, label) -> tuple[str, str]:
    """Return ``(lang, evidence)``; a real source label wins over the classifier.

    The classifier always runs so the report can show when the two disagree and
    so an absent/unknown label is filled honestly rather than guessed.
    """
    classifier = target_lang(parallel)
    mapped = _label_lang(label)
    if mapped is not None:
        evidence = f"source_label:{label}"
        if classifier["lang"] != mapped:
            evidence += (
                f"; classifier:{classifier['lang']}"
                f"({classifier['confidence']})"
            )
        return mapped, evidence
    return (
        classifier["lang"],
        f"classifier:{classifier['lang']}({classifier['confidence']})",
    )


def _short(value, limit: int = 200) -> str:
    text = _clean(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _origin_entry(
    origin: str,
    locator: str,
    confidence: str,
    lang_label,
    lang_source: str,
    upstream=None,
    kind=None,
) -> dict:
    entry = {
        "origin": origin,
        "locator": _clean(locator),
        "confidence": confidence,
        "lang_label": _clean(lang_label) or None,
        "lang_source": lang_source,
    }
    if upstream:
        entry["upstream"] = _short(upstream)
    if kind:
        entry["kind"] = kind
    return entry


def _record(
    harari: str,
    parallel: str,
    lang: str,
    origin: str,
    locator: str,
    confidence: str,
    lang_source: str,
    lang_label=None,
    upstream=None,
    origins: list[dict] | None = None,
) -> dict:
    return {
        "harari": harari,
        "parallel": parallel,
        "lang": lang,
        "origin": origin,
        "locator": locator,
        "confidence": confidence,
        "script_style": harari_script_style(harari),
        "harari_norm": harari_norm(harari),
        "origins": origins
        if origins is not None
        else [_origin_entry(origin, locator, confidence, lang_label, lang_source, upstream)],
    }


# ---------------------------------------------------------------------------
# Source mapping: one record in, one schema record out
# ---------------------------------------------------------------------------

def map_parallel_corpus(row: dict, origin: str = "results/parallel_corpus.jsonl") -> dict | None:
    harari, parallel = _clean(row.get("harari")), _clean(row.get("parallel"))
    if not harari or not parallel:
        return None
    confidence = _confidence(row.get("confidence"))
    lang, lang_source = _tag_language(parallel, row.get("lang"))
    locator = " ".join(
        part for part in (_clean(row.get("source")), _clean(row.get("locator"))) if part
    )
    return _record(
        harari, parallel, lang, origin, locator, confidence, lang_source,
        row.get("lang"), upstream=row.get("source"),
    )


def map_sentence_pairs(row: dict, origin: str = "results/sentence_pairs.jsonl") -> dict | None:
    harari, parallel = _clean(row.get("harari")), _clean(row.get("parallel"))
    if not harari or not parallel:
        return None
    confidence = _confidence(row.get("confidence"))
    lang, lang_source = _tag_language(parallel, row.get("lang"))
    locator = " ".join(
        part for part in (_clean(row.get("source_file")), _clean(row.get("locator"))) if part
    )
    return _record(
        harari, parallel, lang, origin, locator, confidence, lang_source,
        row.get("lang"), upstream=row.get("source_file"),
    )


def map_example_bank(row: dict, origin: str = "results/example_bank.jsonl") -> dict | None:
    harari, parallel = _clean(row.get("text")), _clean(row.get("translation"))
    if not harari or not parallel:
        return None
    provenance = row.get("provenance") or []
    confidences = [_confidence(p.get("confidence"), "low") for p in provenance]
    confidence = max(confidences, key=CONFIDENCE_RANK.get) if confidences else "medium"
    lang, lang_source = _tag_language(parallel, row.get("translation_lang"))
    origins = [
        _origin_entry(
            origin,
            _clean(p.get("locator")),
            _confidence(p.get("confidence"), "low"),
            row.get("translation_lang"),
            lang_source,
            upstream=p.get("source"),
            kind=p.get("kind"),
        )
        for p in provenance
    ]
    if not origins:
        origins = [
            _origin_entry(
                origin, "", confidence, row.get("translation_lang"), lang_source
            )
        ]
    locator = origins[0]["locator"]
    return _record(
        harari, parallel, lang, origin, locator, confidence, lang_source,
        row.get("translation_lang"), origins=origins,
    )


def map_hararibooks(row: dict, origin: str = "results/hararibooks_harari.jsonl") -> dict | None:
    parallel = _clean(row.get("paired_translation"))
    harari = _clean(row.get("text"))
    if not harari or not parallel:
        return None
    confidence = _confidence(row.get("confidence"), "medium")
    lang, lang_source = _tag_language(parallel, row.get("translation_lang"))
    locator = " ".join(
        part for part in (
            _clean(row.get("source_file")),
            f"line {row['line']}" if row.get("line") is not None else "",
        ) if part
    )
    return _record(
        harari, parallel, lang, origin, locator, confidence, lang_source,
        row.get("translation_lang"), upstream=row.get("source_file"),
    )


def map_catalog(row: dict, origin: str) -> dict | None:
    harari, parallel = _clean(row.get("harari")), _clean(row.get("parallel"))
    if not harari or not parallel:
        return None
    confidence = _confidence(row.get("confidence"))
    lang, lang_source = _tag_language(parallel, row.get("lang"))
    return _record(
        harari, parallel, lang, origin, _clean(row.get("locator")),
        confidence, lang_source, row.get("lang"),
    )


def map_row(origin: str, row: dict) -> dict | None:
    """Dispatch a raw row to its mapper using the row's own shape."""
    if "paired_translation" in row:
        return map_hararibooks(row, origin)
    if "translation" in row and "text" in row:
        return map_example_bank(row, origin)
    if "source_file" in row:
        return map_sentence_pairs(row, origin)
    if "source" in row and "parallel" in row:
        return map_parallel_corpus(row, origin)
    if "parallel" in row:
        return map_catalog(row, origin)
    return None


def _skip_reason(origin: str, row: dict) -> str:
    if "paired_translation" in row and not _clean(row.get("paired_translation")):
        return "no_paired_translation"
    if "translation" in row and not _clean(row.get("translation")):
        return "no_translation"
    if not _clean(row.get("harari") or row.get("text")):
        return "empty_harari"
    if not _clean(row.get("parallel") or row.get("paired_translation") or row.get("translation")):
        return "empty_parallel"
    return "unrecognised_row"


# ---------------------------------------------------------------------------
# Pass 1: exact duplicates, provenance merged
# ---------------------------------------------------------------------------

def _origin_key(entry: dict) -> tuple:
    return (
        entry.get("origin", ""),
        entry.get("locator", ""),
        entry.get("confidence", ""),
        entry.get("upstream", ""),
    )


def _merge_origins(*lists) -> list[dict]:
    seen: set[tuple] = set()
    merged: list[dict] = []
    for entries in lists:
        for entry in entries:
            key = _origin_key(entry)
            if key in seen:
                continue
            seen.add(key)
            merged.append(dict(entry))
    return merged


def _richness(record: dict) -> tuple:
    """Most provenance first, then best confidence (task's keep rule)."""
    return (
        len(record["origins"]),
        CONFIDENCE_RANK.get(record["confidence"], 0),
    )


def dedupe_exact(records: list[dict]) -> tuple[list[dict], dict]:
    """Merge records with the same normalized ``(harari, parallel)`` key."""
    groups: dict[tuple[str, str], list[dict]] = {}
    order: list[tuple[str, str]] = []
    for record in records:
        key = (record["harari_norm"], parallel_norm(record["parallel"]))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(record)

    kept: list[dict] = []
    merged: list[dict] = []
    conflicts: list[dict] = []
    multi: list[dict] = []
    for key in order:
        group = groups[key]
        best = max(group, key=_richness)
        survivor = dict(best)
        survivor["origins"] = _merge_origins(*(record["origins"] for record in group))
        survivor["confidence"] = max(
            (record["confidence"] for record in group),
            key=lambda value: CONFIDENCE_RANK.get(value, 0),
        )
        kept.append(survivor)

        languages = sorted({record["lang"] for record in group})
        if len(languages) > 1:
            conflicts.append({
                "harari": _short(survivor["harari"], 120),
                "parallel": _short(survivor["parallel"], 160),
                "languages": languages,
                "kept": survivor["lang"],
                "origins": [
                    {"origin": entry["origin"], "locator": entry["locator"]}
                    for entry in survivor["origins"][:6]
                ],
            })
        if len(group) > 1:
            multi.append({
                "harari": _short(survivor["harari"], 120),
                "parallel": _short(survivor["parallel"], 160),
                "lang": survivor["lang"],
                "confidence": survivor["confidence"],
                "records": len(group),
                "origins": [
                    {"origin": entry["origin"], "locator": entry["locator"]}
                    for entry in survivor["origins"][:6]
                ],
            })
            merged.extend(record for record in group if record is not best)

    return kept, {
        "groups": len(groups),
        "merged_away": len(merged),
        "merged_records": merged,
        "lang_conflicts": conflicts,
        "multi_groups": multi,
    }


# ---------------------------------------------------------------------------
# Pass 2: containment, same translation language only
# ---------------------------------------------------------------------------

def drop_containment(records: list[dict]) -> tuple[list[dict], dict]:
    """Drop a Harari side strictly contained in a longer kept one of the same lang.

    A blob of the kept longer strings (joined by NUL, which the cleaned text
    never contains) makes each membership test one C-level substring search.
    Processing longest first means the blob only holds longer strings; a strict
    substring therefore always has a longer host.
    """
    by_lang: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        by_lang[record["lang"]].append(record)

    kept: list[dict] = []
    dropped: list[dict] = []
    for lang in sorted(by_lang):
        group = sorted(
            by_lang[lang],
            key=lambda record: (
                -len(record["harari_norm"]),
                record["harari_norm"],
                record["parallel"],
            ),
        )
        blob = ""
        index = 0
        while index < len(group):
            # Equal-length strings cannot strictly contain each other, so a
            # whole length group is checked against the strictly longer blob
            # and only then added to it.
            length = len(group[index]["harari_norm"])
            end = index
            while end < len(group) and len(group[end]["harari_norm"]) == length:
                end += 1
            survivors: list[dict] = []
            for record in group[index:end]:
                needle = record["harari_norm"]
                if needle and needle in blob:
                    dropped.append(record)
                else:
                    survivors.append(record)
            kept.extend(survivors)
            blob += "".join(record["harari_norm"] + "\x00" for record in survivors)
            index = end
    return kept, {
        "dropped": dropped,
        "dropped_count": len(dropped),
        "by_lang": dict(sorted(Counter(record["lang"] for record in dropped).items())),
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _overlap(records: list[dict]) -> tuple[dict, list[dict]]:
    """Shared exact keys per origin pair; the diagonal is distinct keys."""
    keys: dict[tuple[str, str], set[str]] = defaultdict(set)
    for record in records:
        keys[(record["harari_norm"], parallel_norm(record["parallel"]))].add(
            record["origin"]
        )

    origins = sorted({record["origin"] for record in records})
    matrix = {origin: Counter() for origin in origins}
    for names in keys.values():
        ordered = sorted(names)
        for name in ordered:
            matrix[name][name] += 1
        for left, right in combinations(ordered, 2):
            matrix[left][right] += 1
            matrix[right][left] += 1

    pairs = [
        {"a": left, "b": right, "shared": matrix[left][right]}
        for left, right in combinations(origins, 2)
        if matrix[left][right]
    ]
    pairs.sort(key=lambda item: (-item["shared"], item["a"], item["b"]))
    return (
        {origin: dict(sorted(row.items())) for origin, row in sorted(matrix.items())},
        pairs,
    )


def _example(record: dict) -> dict:
    return {
        "harari": _short(record["harari"], 120),
        "parallel": _short(record["parallel"], 160),
        "lang": record["lang"],
        "origin": record["origin"],
        "locator": record["locator"],
        "confidence": record["confidence"],
        "script_style": record["script_style"],
    }


def _by_origin_table(
    rows_read: Counter,
    mapped: Counter,
    skipped: Counter,
    final: list[dict],
    exact_merged: Counter,
    containment_dropped: Counter,
) -> dict:
    kept_primary = Counter(record["origin"] for record in final)
    containing = Counter(
        origin for record in final for origin in {entry["origin"] for entry in record["origins"]}
    )
    entries = Counter(
        entry["origin"] for record in final for entry in record["origins"]
    )
    table = {}
    for origin in sorted(set(rows_read) | set(mapped) | set(kept_primary)):
        table[origin] = {
            "input_rows": rows_read.get(origin, 0),
            "mapped_records": mapped.get(origin, 0),
            "skipped_rows": skipped.get(origin, 0),
            "kept_records_primary_origin": kept_primary.get(origin, 0),
            "kept_records_containing_origin": containing.get(origin, 0),
            "provenance_entries": entries.get(origin, 0),
            "exact_merged_away": exact_merged.get(origin, 0),
            "containment_dropped": containment_dropped.get(origin, 0),
        }
    return table


def build_report(
    mapped: list[dict],
    exact_kept: list[dict],
    exact_stats: dict,
    final: list[dict],
    containment: dict,
    rows_read: Counter,
    skipped: Counter,
    skip_reasons: dict,
    limit: int = 10,
) -> dict:
    mapped_by_origin = Counter(record["origin"] for record in mapped)
    exact_merged_by_origin = Counter(record["origin"] for record in exact_stats["merged_records"])
    containment_by_origin = Counter(record["origin"] for record in containment["dropped"])
    overlap, overlap_pairs = _overlap(mapped)

    tag_sources = Counter(
        entry["lang_source"].split(":")[0]
        for record in final
        for entry in record["origins"]
    )
    classifier_filled = [
        record for record in final
        if any(
            entry["lang_source"].startswith("classifier:")
            for entry in record["origins"]
        )
    ]
    label_overrides = [
        record for record in final
        if any(
            entry["lang_source"].startswith("source_label:")
            and "; classifier:" in entry["lang_source"]
            for entry in record["origins"]
        )
    ]

    total_mapped = len(mapped)
    reconciled = (
        len(final) + exact_stats["merged_away"] + containment["dropped_count"]
        == total_mapped
    )

    return {
        "generated_by": "harari_ctx.master_parallel",
        "schema": [
            "harari", "parallel", "lang", "origin", "locator", "confidence",
            "script_style", "harari_norm", "origins",
        ],
        "sources": sorted(rows_read),
        "totals": {
            "input_rows": sum(rows_read.values()),
            "mapped_records": total_mapped,
            "skipped_rows": sum(skipped.values()),
            "exact_groups": exact_stats["groups"],
            "exact_merged_away": exact_stats["merged_away"],
            "after_exact_dedupe": len(exact_kept),
            "containment_dropped": containment["dropped_count"],
            "unique_pairs": len(final),
            "provenance_entries": sum(len(record["origins"]) for record in final),
            "records_with_classifier_filled_tag": sum(
                1 for record in final
                if any(entry["lang_source"].startswith("classifier:") for entry in record["origins"])
            ),
            "label_vs_classifier_disagreements": sum(
                1 for record in final for entry in record["origins"]
                if "; classifier:" in entry["lang_source"]
            ),
            "identity_pairs": sum(
                1 for record in final
                if record["harari_norm"] == parallel_norm(record["parallel"])
            ),
            "reconciles": reconciled,
            "reconcile_note": (
                "unique_pairs + exact_merged_away + containment_dropped == mapped_records"
            ),
        },
        "by_origin": _by_origin_table(
            rows_read, mapped_by_origin, skipped, final,
            exact_merged_by_origin, containment_by_origin,
        ),
        "skipped_by_reason": {
            origin: dict(sorted(reasons.items()))
            for origin, reasons in sorted(skip_reasons.items())
        },
        "by_lang": dict(sorted(Counter(record["lang"] for record in final).items())),
        "by_script_style": dict(sorted(
            Counter(record["script_style"] for record in final).items()
        )),
        "by_confidence": dict(sorted(
            Counter(record["confidence"] for record in final).items()
        )),
        "lang_tag_source": dict(sorted(tag_sources.items())),
        "containment_by_lang": containment["by_lang"],
        "overlap_matrix": overlap,
        "biggest_overlaps": overlap_pairs[:limit * 3],
        "examples": {
            "exact_merged": exact_stats["multi_groups"][:limit],
            "containment_dropped": [
                _example(record) for record in containment["dropped"][:limit]
            ],
            "classifier_filled": [_example(record) for record in classifier_filled[:limit]],
            "source_label_overrode_classifier": [
                _example(record) for record in label_overrides[:limit]
            ],
            "lang_conflicts": exact_stats["lang_conflicts"][:limit],
        },
        "limits": [
            "Translation languages are partly heuristic: a source label wins when it has one, otherwise harari_ctx.langtag fills the tag and the origins entry records which cue fired.",
            "'translit' labels are mapped to 'other': they are Harari transliterations, not a translation language.",
            "Containment can drop a legitimate short pair: a Harari fragment that is a strict substring of a longer kept pair in the same language is removed even when it is a real independent example.",
            "Containment compares normalized Harari text literally, not token boundaries, so a short word inside a longer word also counts.",
            "harari_norm is a matching key (diacritics and case folded); the original harari field is what should be displayed.",
            "example_bank rows without a translation are skipped, not invented.",
            "hararibooks rows are included only when paired_translation is present; the source provides no alignment confidence, so those pairs are 'medium'.",
            "Catalog origins are read-only external paths; only their aligned pairs enter this corpus, never the raw book text.",
        ],
    }


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def build_master(source_rows, limit: int = 10) -> tuple[list[dict], dict]:
    """Map, deduplicate and report.  ``source_rows`` yields ``(origin, row)``."""
    rows_read: Counter = Counter()
    skipped: Counter = Counter()
    skip_reasons: dict[str, Counter] = defaultdict(Counter)
    mapped: list[dict] = []

    for origin, row in source_rows:
        rows_read[origin] += 1
        record = map_row(origin, row)
        if record is not None and (
            not record["harari_norm"] or not parallel_norm(record["parallel"])
        ):
            # Nothing survives normalization (punctuation-only or invisible
            # text): it cannot be matched or counted as a pair honestly.
            record = None
            reason = "empty_normalized_side"
        else:
            reason = None
        if record is None:
            skipped[origin] += 1
            skip_reasons[origin][reason or _skip_reason(origin, row)] += 1
            continue
        mapped.append(record)

    exact_kept, exact_stats = dedupe_exact(mapped)
    final, containment = drop_containment(exact_kept)
    final.sort(key=lambda record: (
        record["lang"], record["harari_norm"], parallel_norm(record["parallel"]),
        record["origin"], record["locator"],
    ))
    report = build_report(
        mapped, exact_kept, exact_stats, final, containment,
        rows_read, skipped, skip_reasons, limit,
    )
    return final, report


def _origin_for(path: Path, base: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(base.resolve()))
    except ValueError:
        for parent in resolved.parents:
            if parent.name == "external_sources":
                return str(resolved.relative_to(parent))
        return resolved.name


def _read_jsonl(path: Path):
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def load_source_rows(
    parallel: Path = DEFAULT_PARALLEL,
    sentences: Path = DEFAULT_SENTENCES,
    examples: Path = DEFAULT_EXAMPLES,
    hararibooks: Path = DEFAULT_HARARIBOOKS,
    catalog_dirs: tuple[Path, ...] | None = None,
    external_root: Path = DEFAULT_EXTERNAL,
):
    """Yield ``(origin, row)`` for every input, in a stable order."""
    for path in (parallel, sentences, examples, hararibooks):
        path = Path(path)
        if not path.exists():
            continue
        origin = _origin_for(path, ROOT)
        for row in _read_jsonl(path):
            yield origin, row

    if catalog_dirs is None:
        catalog_dirs = tuple(external_root / name for name in DEFAULT_CATALOG_DIRS)
    for directory in catalog_dirs:
        directory = Path(directory)
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.jsonl")):
            origin = _origin_for(path, external_root)
            for row in _read_jsonl(path):
                yield origin, row


def write_outputs(
    records: list[dict],
    report: dict,
    out: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
) -> None:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def run(
    parallel: Path = DEFAULT_PARALLEL,
    sentences: Path = DEFAULT_SENTENCES,
    examples: Path = DEFAULT_EXAMPLES,
    hararibooks: Path = DEFAULT_HARARIBOOKS,
    catalog_dirs: tuple[Path, ...] | None = None,
    external_root: Path = DEFAULT_EXTERNAL,
    out: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
    limit: int = 10,
) -> dict:
    rows = load_source_rows(
        parallel, sentences, examples, hararibooks, catalog_dirs, external_root
    )
    records, report = build_master(rows, limit)
    write_outputs(records, report, out, report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.master_parallel",
        description="Build the deduplicated master parallel corpus with provenance.",
    )
    parser.add_argument("--parallel", type=Path, default=DEFAULT_PARALLEL)
    parser.add_argument("--sentences", type=Path, default=DEFAULT_SENTENCES)
    parser.add_argument("--examples", type=Path, default=DEFAULT_EXAMPLES)
    parser.add_argument("--hararibooks", type=Path, default=DEFAULT_HARARIBOOKS)
    parser.add_argument("--external-root", type=Path, default=DEFAULT_EXTERNAL)
    parser.add_argument(
        "--catalog-dir", type=Path, action="append", default=None,
        help="aligned catalog directory (repeatable; defaults to both catalog batches)",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--examples-per-section", type=int, default=10)
    args = parser.parse_args(argv)

    catalog_dirs = (
        tuple(args.catalog_dir)
        if args.catalog_dir
        else tuple(args.external_root / name for name in DEFAULT_CATALOG_DIRS)
    )
    report = run(
        args.parallel, args.sentences, args.examples, args.hararibooks,
        catalog_dirs, args.external_root, args.out, args.report,
        args.examples_per_section,
    )
    totals = report["totals"]
    print(
        f"{totals['unique_pairs']} unique pairs from {totals['mapped_records']} mapped "
        f"records ({totals['exact_merged_away']} exact duplicates, "
        f"{totals['containment_dropped']} containment drops); "
        f"languages {', '.join(f'{k} {v}' for k, v in report['by_lang'].items())}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
