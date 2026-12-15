"""Deterministic sense-merge groundwork: cluster cross-source senses by gloss.

Why: one lexeme is described by many source entries and each source words the
same sense differently. Exact normalized-gloss clustering merges the obvious
duplicates for free, so a model (Savant) is only asked to adjudicate the
clusters where the sources actually disagree.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .dataset import load_dataset
from .normalize import normalize, strip_diacritics

DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)

_ARTICLES = frozenset({"the", "a", "an"})


def normalize_gloss(gloss: str) -> str:
    """Canonical form for comparing glosses: only noise is removed.

    Case, diacritics, punctuation and English articles carry no meaning for
    sense identity, so they are dropped; everything else (word order, the
    actual words, other languages' scripts) is preserved so clusters stay
    conservative.
    """
    s = strip_diacritics(gloss or "").casefold()
    s = "".join(c if c.isalnum() else " " for c in s)
    return " ".join(t for t in s.split() if t not in _ARTICLES)


def _raw_key(gloss: str) -> str:
    """Light cleanup only: keeps articles and diacritics so wording survives."""
    s = "".join(c if c.isalnum() else " " for c in gloss.casefold())
    return " ".join(s.split())


def _source_label(entry: dict) -> str:
    src = entry.get("source") or {}
    return src.get("label") or src.get("method") or "unknown"


def collect_senses(entries: list[dict]) -> list[dict]:
    """One record per usable sense definition, tagged with lexeme and source."""
    records: list[dict] = []
    for entry in entries:
        lexeme = normalize(entry.get("headword") or "")
        source = _source_label(entry)
        for sense in entry.get("senses") or []:
            gloss = (sense.get("definition") or "").strip()
            normalized = normalize_gloss(gloss)
            if not normalized:
                continue
            records.append(
                {
                    "lexeme": lexeme,
                    "headword": entry.get("headword") or "",
                    "gloss": gloss,
                    "normalized": normalized,
                    "source": source,
                }
            )
    return records


def build_clusters(records: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Group sense records by (lexeme, normalized gloss).

    The lexeme is part of the key because identical glosses under different
    headwords are different senses; homograph splitting happens later.
    """
    clusters: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for record in records:
        clusters[(record["lexeme"], record["normalized"])].append(record)
    return dict(clusters)


def _cluster_entry(key: tuple[str, str], members: list[dict]) -> dict:
    lexeme, normalized = key
    sources = sorted({m["source"] for m in members})
    raw = sorted({_raw_key(m["gloss"]) for m in members})
    headwords = sorted({m["headword"] for m in members})
    return {
        "lexeme": lexeme,
        "headword": headwords[0] if headwords else "",
        "normalized_gloss": normalized,
        "size": len(members),
        "source_count": len(sources),
        "sources": sources,
        "raw_definitions": sorted({m["gloss"] for m in members}),
        "needs_adjudication": len(sources) > 1 and len(raw) > 1,
    }


def build_report(entries: list[dict], top_n: int = 25) -> dict:
    """Stats plus the largest clusters; every number derivable from the input."""
    records = collect_senses(entries)
    clusters = build_clusters(records)
    summaries = [_cluster_entry(k, v) for k, v in clusters.items()]
    summaries.sort(key=lambda c: (-c["size"], c["lexeme"], c["normalized_gloss"]))

    lexemes = {r["lexeme"] for r in records}
    glosses = {r["normalized"] for r in records}
    return {
        "generated_by": "harari_ctx.lexicon",
        "stats": {
            "entries": len(entries),
            "entries_with_usable_senses": sum(
                1
                for e in entries
                if any(
                    normalize_gloss(s.get("definition") or "")
                    for s in (e.get("senses") or [])
                )
            ),
            "sense_records": len(records),
            "skipped_sense_records": sum(
                len(e.get("senses") or []) for e in entries
            )
            - len(records),
            "distinct_lexemes": len(lexemes),
            "distinct_senses": len(glosses),
            "clusters": len(clusters),
            "singleton_clusters": sum(1 for v in clusters.values() if len(v) == 1),
            "multi_source_clusters": sum(
                1 for v in clusters.values() if len({m["source"] for m in v}) > 1
            ),
            "needs_adjudication": sum(1 for c in summaries if c["needs_adjudication"]),
            "distinct_source_labels": len({r["source"] for r in records}),
        },
        "stat_definitions": {
            "entries": "entry records loaded from the merged dataset",
            "entries_with_usable_senses": "entries with at least one sense whose gloss survives normalization",
            "sense_records": "non-empty sense definitions after gloss normalization (one per sense)",
            "skipped_sense_records": "sense definitions dropped because nothing survives gloss normalization (empty, punctuation-only, or only articles)",
            "distinct_lexemes": "distinct normalized headwords (harari_ctx.normalize)",
            "distinct_senses": "distinct normalized gloss strings across all lexemes (global gloss vocabulary)",
            "clusters": "distinct (lexeme, normalized gloss) pairs",
            "singleton_clusters": "clusters with exactly one member sense",
            "multi_source_clusters": "clusters whose members come from more than one source label",
            "needs_adjudication": "multi-source clusters whose sources worded the definition differently after light cleanup; exact normalized equality alone is not proof the merge is right, so Savant should confirm",
            "distinct_source_labels": "distinct source labels (source.label, else source.method)",
        },
        "gloss_normalization": [
            "strip diacritics (combining marks)",
            "casefold",
            "replace punctuation with spaces",
            "collapse whitespace",
            "drop article tokens: the, a, an",
        ],
        "top_clusters": summaries[:top_n],
    }


def run(dataset_path: str | Path, out_dir: str | Path, top_n: int = 25) -> dict:
    """Cluster the merged dataset and save results/sense_clusters.json."""
    report = build_report(load_dataset(dataset_path), top_n=top_n)
    report["dataset"] = str(dataset_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sense_clusters.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="harari_ctx.lexicon")
    p.add_argument("--dataset", default=DEFAULT_DATASET, help="dataset.slim.json")
    p.add_argument("--out", default="results", help="output directory")
    p.add_argument("--top", type=int, default=25, help="clusters to keep")
    args = p.parse_args(argv)

    report = run(args.dataset, args.out, top_n=args.top)
    stats = report["stats"]
    print(f"entries={stats['entries']} lexemes={stats['distinct_lexemes']}")
    print(
        f"senses={stats['sense_records']} distinct_senses={stats['distinct_senses']} "
        f"clusters={stats['clusters']} singletons={stats['singleton_clusters']}"
    )
    print(f"multi_source={stats['multi_source_clusters']} needs_adjudication={stats['needs_adjudication']}")
    print(f"wrote {Path(args.out) / 'sense_clusters.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
