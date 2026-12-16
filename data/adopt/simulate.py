"""Dry-run the adoption bundle; never writes to the harari project.

WHY: a human must be able to approve one bundle instead of hand-checking three
correction classes.  This applies the bundle to in-memory copies of the current
pages, the dataset and the parallel-pair universe, then reports before/after
counts.  The only file written is data/adopt/results/adoption_bundle.json.

Run:  python3 data/adopt/simulate.py
"""
from __future__ import annotations

import json
from pathlib import Path

import adoptlib as lib

PAGES = (55, 65, 107)


def _matched_headwords(entries, index_rows) -> int:
    seen = set()
    for entry in entries:
        key = lib.normalize(entry.get("headword") or "")
        if key not in seen and lib.matching_index_rows(entry.get("headword"), index_rows):
            seen.add(key)
    return len(seen)


def _simulate_pages(index_pages) -> dict:
    out = {}
    for page in PAGES:
        bundle = lib.load_json(lib.bundle_dir() / "pages" / f"page_{page:03d}.json")
        before = lib.load_json(
            lib.HARARI_ROOT / "extracted" / "dictionary" / f"page_{page:03d}.json"
        )
        rows = index_pages.get(page, [])
        after_entries = bundle.get("entries", [])
        result = {
            "index_rows": len(rows),
            "before_entries": len(before.get("entries", [])),
            "after_entries": len(after_entries),
            "before_index_matched": _matched_headwords(before.get("entries", []), rows),
            "after_index_matched": _matched_headwords(after_entries, rows),
            "after_review": sum(
                1 for e in after_entries
                if (e.get("adoption") or {}).get("status") == "review"
            ),
            "dropped_old_only": len(bundle.get("dropped", [])),
        }
        # The simulation must reproduce the builder's own summary, not trust it.
        stored = bundle.get("summary", {})
        result["summary_consistent"] = all(
            stored.get(k) == result[v]
            for k, v in (
                ("kept", "after_entries"),
                ("review", "after_review"),
                ("dropped_old_only", "dropped_old_only"),
                ("index_rows", "index_rows"),
                ("old_index_matched", "before_index_matched"),
                ("kept_index_matched", "after_index_matched"),
            )
        )
        out[str(page)] = result
    return out


def _simulate_dataset(aliases, index_forms) -> dict:
    dataset = lib.load_dataset()
    before_forms = lib.dataset_forms(dataset)
    entries_by_id = {e.get("id"): e for e in dataset.get("entries", [])}
    headword_index = (dataset.get("indexes") or {}).get("by_headword_normalized", {})

    after_forms = set(before_forms)
    targets_found, targets_missing = 0, []
    alias_forms = set()
    collisions = []
    for record in aliases:
        entry_id = record.get("entry_id")
        entry = entries_by_id.get(entry_id)
        if entry is None:
            targets_missing.append(entry_id)
            continue
        targets_found += 1
        forms = lib.headword_forms(record.get("alias"))
        alias_forms |= forms
        after_forms |= forms
        for form in sorted(forms):
            owner = headword_index.get(form)
            if owner and owner != entry_id:
                collisions.append(
                    {"form": form, "headword_owner": owner, "alias_target": entry_id}
                )

    covered_before = len(index_forms & before_forms)
    covered_after = len(index_forms & after_forms)
    return {
        "entries": len(dataset.get("entries", [])),
        "unique_headword_forms_before": len(before_forms),
        "lookup_forms_after": len(after_forms),
        "aliases": len(aliases),
        "alias_targets_found": targets_found,
        "alias_targets_missing": targets_missing,
        "alias_forms": len(alias_forms),
        "alias_forms_new_to_dataset": len(alias_forms - before_forms),
        "alias_form_collisions_with_other_headwords": collisions,
        "index_headword_forms": len(index_forms),
        "index_covered_before": covered_before,
        "index_covered_after": covered_after,
        "index_coverage_before": round(covered_before / len(index_forms), 6) if index_forms else None,
        "index_coverage_after": round(covered_after / len(index_forms), 6) if index_forms else None,
    }


def _seed_pair_universe() -> set:
    """Unique (type, harariText, sourceRef) keys over the seed pair files.

    WHY this file list: the seeds directory also holds running-text dumps
    (scanned books, sentences) that have a harariText field but are not
    parallel pairs.  flagcheck_report.json already decided which files carry
    pair rows, so we reuse that decision instead of globbing everything.
    """
    seeds = lib.HARARI_ROOT / "external_sources" / "seeds"
    report = lib.load_json(lib.repo_root() / "results" / "flagcheck_report.json")
    files = [
        name for name, info in report.get("universe", {}).get("files", {}).items()
        if info.get("pair_rows")
    ]
    universe = set()
    for name in sorted(files):
        path = seeds / name
        if not path.exists():
            continue
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "harariText" not in row:
                    continue
                universe.add((row.get("type"), row.get("harariText"), row.get("sourceRef")))
    return universe


def _simulate_pairs(pair_drops) -> dict:
    universe = _seed_pair_universe()
    drop_keys = {(d.get("type"), d.get("harariText"), d.get("sourceRef")) for d in pair_drops}
    present = drop_keys & universe
    review = lib.load_json(lib.repo_root() / "results" / "pairs_review.json")
    drop_pairs = [p for p in review.get("pairs", []) if p.get("verdict") == "drop"]
    positions = sum(len(p.get("positions", [])) for p in drop_pairs)
    return {
        "unique_pairs_before": len(universe),
        "drop_keys": len(drop_keys),
        "drop_keys_found_in_universe": len(present),
        "drop_keys_missing_from_universe": sorted(
            str(k) for k in drop_keys - universe
        ),
        "unique_pairs_after": len(universe - drop_keys),
        "reviewed_pairs_before": review.get("counts", {}).get("unique_pairs"),
        "reviewed_pairs_after": (
            review.get("counts", {}).get("unique_pairs", 0) - len(drop_pairs)
        ),
        "reviewed_drop_pairs": len(drop_pairs),
        "source_positions_removed": positions,
    }


def main() -> int:
    index_pages = lib.load_index()
    index_forms = set()
    for rows in index_pages.values():
        for row in rows:
            index_forms |= lib.headword_forms(row)

    aliases = lib.load_json(lib.bundle_dir() / "aliases.json")
    with open(lib.bundle_dir() / "pair_drops.jsonl", encoding="utf-8") as fh:
        pair_drops = [json.loads(line) for line in fh if line.strip()]

    results = {
        "generated_by": "data/adopt/simulate.py",
        "method": (
            "applies the bundle to in-memory copies; reads the harari project "
            "read-only; writes only this file"
        ),
        "pages": _simulate_pages(index_pages),
        "dataset": _simulate_dataset(aliases, index_forms),
        "parallel_pairs": _simulate_pairs(pair_drops),
    }

    lib.dump_json(lib.bundle_dir() / "results" / "adoption_bundle.json", results)

    print("pages (before -> after entries, index rows):")
    for page, r in results["pages"].items():
        print(
            f"  {page}: {r['before_entries']} -> {r['after_entries']} "
            f"(index {r['index_rows']}, review {r['after_review']}, "
            f"dropped old-only {r['dropped_old_only']}, "
            f"index matched {r['before_index_matched']} -> {r['after_index_matched']}, "
            f"consistent={r['summary_consistent']})"
        )
    ds = results["dataset"]
    print("dataset:")
    print(
        f"  headword forms {ds['unique_headword_forms_before']} -> "
        f"lookup forms {ds['lookup_forms_after']}; index coverage "
        f"{ds['index_covered_before']}/{ds['index_headword_forms']} "
        f"({ds['index_coverage_before']:.4f}) -> "
        f"{ds['index_covered_after']}/{ds['index_headword_forms']} "
        f"({ds['index_coverage_after']:.4f}); alias targets "
        f"{ds['alias_targets_found']}/{ds['aliases']}; alias/headword "
        f"collisions {len(ds['alias_form_collisions_with_other_headwords'])}"
    )
    pp = results["parallel_pairs"]
    print("parallel pairs:")
    print(
        f"  unique {pp['unique_pairs_before']} -> {pp['unique_pairs_after']} "
        f"(dropped {pp['drop_keys']}, all found={pp['drop_keys_found_in_universe'] == pp['drop_keys']}); "
        f"reviewed {pp['reviewed_pairs_before']} -> {pp['reviewed_pairs_after']}; "
        f"source positions removed {pp['source_positions_removed']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
