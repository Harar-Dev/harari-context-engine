"""Build the adoption bundle under data/adopt/.

WHY: the night's accepted corrections are scattered over three reports.  This
script turns them into one reviewed bundle: reconciled pages 55/65/107, the 12
headword aliases, and the 286 parallel-pair drops.  It only reads the harari
project; every output is written under this worktree.

Run:  python3 data/adopt/build_bundle.py
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import adoptlib as lib

PAGES = (55, 65, 107)


def _richness(entry) -> tuple:
    """Prefer the fuller of two entries that share a reconciliation key."""
    senses = entry.get("senses", [])
    examples = sum(len(s.get("examples") or []) for s in senses)
    etymology = entry.get("etymology") or {}
    cognates = sum(len(g.get("forms") or []) for g in etymology.get("cognates") or [])
    notes = len(etymology.get("notes") or "")
    return (len(senses), examples, cognates, notes, len(json.dumps(entry, ensure_ascii=False)))


def _dedup(entries):
    """One entry per (normalized headword, sense text), keeping the fullest."""
    kept = {}
    order = []
    for entry in entries:
        key = lib.entry_key(entry)
        if key not in kept:
            kept[key] = entry
            order.append(key)
        elif _richness(entry) > _richness(kept[key]):
            kept[key] = entry
    return {key: kept[key] for key in order}


def _merge_refs(a, b):
    out, seen = [], set()
    for item in (a or []) + (b or []):
        marker = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            out.append(item)
    return out


def _merge_entries(old, new, index_rows):
    """Union two entries that agree on headword and sense text.

    The re-extraction is the base because it is the cleaner read; old content is
    added only where it is not already present.
    """
    merged = copy.deepcopy(new)
    old_supported = bool(lib.matching_index_rows(old.get("headword"), index_rows))
    new_supported = bool(lib.matching_index_rows(new.get("headword"), index_rows))
    if old_supported and not new_supported:
        merged["headword"] = old.get("headword")

    seen = {lib.sense_norm(s.get("definition")) for s in merged.get("senses", [])}
    for sense in old.get("senses", []):
        marker = lib.sense_norm(sense.get("definition"))
        if marker and marker not in seen:
            merged.setdefault("senses", []).append(copy.deepcopy(sense))
            seen.add(marker)

    if _richness(old.get("etymology") or {}) > _richness(new.get("etymology") or {}):
        merged["etymology"] = copy.deepcopy(old.get("etymology"))

    merged["derived_forms"] = _merge_refs(new.get("derived_forms"), old.get("derived_forms"))
    merged["cross_references"] = _merge_refs(
        new.get("cross_references"), old.get("cross_references")
    )
    for field in ("headword_geez", "headword_arabic", "part_of_speech", "phonetic_notes"):
        if not merged.get(field) and old.get(field):
            merged[field] = old[field]

    merged["origin"] = "both"
    merged["reconciliation"] = {
        "old_headword": old.get("headword"),
        "new_headword": new.get("headword"),
        "old_source": old.get("source"),
        "new_source": new.get("source"),
    }
    return merged


def build_page(page, index_pages):
    old_doc = lib.load_json(
        lib.HARARI_ROOT / "extracted" / "dictionary" / f"page_{page:03d}.json"
    )
    new_doc = lib.load_json(lib.bundle_dir().parent / "prep" / "repage" / "merged" / f"page_{page:03d}.json")
    index_rows = index_pages.get(page, [])
    index_pos = {row: i for i, row in enumerate(index_rows)}

    old_map = _dedup(old_doc.get("entries", []))
    new_map = _dedup(new_doc.get("entries", []))
    old_keys, new_keys = set(old_map), set(new_map)

    def read_pos(key):
        if key in new_map:
            return list(new_map).index(key)
        return len(new_map) + list(old_map).index(key)

    def sort_key(key):
        entry = new_map.get(key) or old_map[key]
        rows = lib.matching_index_rows(entry.get("headword"), index_rows)
        if rows:
            return (0, min(index_pos[r] for r in rows), key[0], key[1])
        return (1, read_pos(key), key[0], key[1])

    entries, dropped = [], []
    for key in sorted(old_keys | new_keys, key=sort_key):
        old, new = old_map.get(key), new_map.get(key)
        rows = lib.matching_index_rows((new or old).get("headword"), index_rows)
        supported = bool(rows)
        if old and new:
            entry = _merge_entries(old, new, index_rows)
            status = "keep" if supported else "review"
            note = None if supported else (
                "both reads attest it but the printed index does not list this spelling"
            )
        elif new:
            entry = copy.deepcopy(new)
            entry["origin"] = "new"
            status = "keep" if supported else "review"
            note = None if supported else (
                "only the re-extraction attests it and the printed index does not support it"
            )
        else:
            # Old-only: keep it only when the printed index backs the headword.
            if not supported:
                dropped.append(
                    {
                        "headword": old.get("headword"),
                        "senses": [s.get("definition") for s in old.get("senses", [])],
                        "origin": "old",
                        "reason": "old-only entry with no printed-index support",
                        "source": old.get("source"),
                    }
                )
                continue
            entry = copy.deepcopy(old)
            entry["origin"] = "old"
            status, note = "keep", None

        entry["adoption"] = {
            "index_support": supported,
            "index_rows": rows,
            "status": status,
            "note": note,
        }
        entries.append(entry)

    # Flag, never merge, entries that look like two spellings of one lexeme:
    # the task says the union is deduped on the exact key, so a near match is
    # ambiguity for a human, not grounds for silently dropping a read.
    for i, entry in enumerate(entries):
        hw = lib.normalize(entry.get("headword") or "")
        senses = {lib.sense_norm(s.get("definition")) for s in entry.get("senses", [])}
        near = []
        for j, other in enumerate(entries):
            if i == j:
                continue
            ohw = lib.normalize(other.get("headword") or "")
            if hw != ohw and hw.replace(" ", "") != ohw.replace(" ", ""):
                continue
            osenses = {lib.sense_norm(s.get("definition")) for s in other.get("senses", [])}
            if not senses or not osenses:
                continue
            overlap = len(senses & osenses) / len(senses | osenses)
            prefix = any(
                a.startswith(b) or b.startswith(a)
                for a in senses for b in osenses
                if min(len(a), len(b)) >= 4
            )
            if overlap >= 0.5 or prefix:
                near.append(j)
        entry["adoption"]["possible_duplicate_of"] = near

    def matched_headwords(entries_) -> int:
        seen = set()
        for entry in entries_:
            hw = lib.normalize(entry.get("headword") or "")
            if hw not in seen and lib.matching_index_rows(entry.get("headword"), index_rows):
                seen.add(hw)
        return len(seen)

    summary = {
        "old_entries": len(old_doc.get("entries", [])),
        "old_unique_keys": len(old_map),
        "new_entries": len(new_doc.get("entries", [])),
        "new_unique_keys": len(new_map),
        "union_keys": len(old_keys | new_keys),
        "kept": len(entries),
        "review": sum(1 for e in entries if e["adoption"]["status"] == "review"),
        "dropped_old_only": len(dropped),
        "index_rows": len(index_rows),
        "old_index_matched": matched_headwords(old_doc.get("entries", [])),
        "new_index_matched": matched_headwords(new_doc.get("entries", [])),
        "kept_index_matched": matched_headwords(entries),
    }

    return {
        "page": page,
        "source": old_doc.get("source"),
        "header": old_doc.get("header"),
        "dictionary_page_number": old_doc.get("dictionary_page_number"),
        "reconciled_from": {
            "old": str(lib.HARARI_ROOT / "extracted" / "dictionary" / f"page_{page:03d}.json"),
            "new": f"data/prep/repage/merged/page_{page:03d}.json",
        },
        "index_rows": index_rows,
        "summary": summary,
        "entries": entries,
        "dropped": dropped,
    }


def build_aliases():
    gaps = lib.load_json(lib.repo_root() / "results" / "dataset_gaps.json")
    records = []
    for row in gaps.get("absent_headwords", []):
        matched = row.get("matched_entry") or {}
        records.append(
            {
                "entry_id": matched.get("id"),
                "alias": row.get("headword"),
                "evidence": {
                    "page": row.get("page"),
                    "headword_normalized": row.get("headword_normalized"),
                    "page_senses": row.get("page_senses"),
                    "verdict": row.get("verdict"),
                    "reason": row.get("reason"),
                    "matched_headword": matched.get("headword"),
                    "score": matched.get("score"),
                    "alias_forms": sorted(lib.headword_forms(row.get("headword"))),
                },
            }
        )
    return records


def build_pair_drops():
    review = lib.load_json(lib.repo_root() / "results" / "pairs_review.json")
    seen = {}
    for pair in review.get("pairs", []):
        if pair.get("verdict") != "drop":
            continue
        record = pair.get("record") or {}
        item = {"type": record.get("type"), "harariText": record.get("harariText")}
        if record.get("sourceRef"):
            item["sourceRef"] = record["sourceRef"]
        marker = (item["type"], item["harariText"], item.get("sourceRef"))
        seen[marker] = item
    return [seen[k] for k in sorted(seen, key=lambda x: (x[0] or "", x[1] or "", x[2] or ""))]


def main():
    out = lib.bundle_dir()
    index_pages = lib.load_index()

    pages_dir = out / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    for page in PAGES:
        lib.dump_json(pages_dir / f"page_{page:03d}.json", build_page(page, index_pages))

    lib.dump_json(out / "aliases.json", build_aliases())

    with open(out / "pair_drops.jsonl", "w", encoding="utf-8") as fh:
        for item in build_pair_drops():
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    print("wrote pages, aliases.json, pair_drops.jsonl under", out)


if __name__ == "__main__":
    main()
