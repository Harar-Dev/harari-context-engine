"""Diff the pre-missing page backups against the current page extractions.

Why this module exists: ``backup_before_missing`` holds page JSONs that were
saved before a repair.  Nobody remembers what they are, and a backup that is
*newer* than the page would hide nothing, while a backup that is *older* can
prove that the current page lost entries.  The only way to tell the two apart
is to compare each backup entry with the current extraction and with the
dataset that was built from it.

The comparison is multiset-aware: a page may list the same headword twice
(homonyms, or a duplicated read), so one backup occurrence is paired with one
current occurrence and the leftovers are reported as ``in_backup_only`` or
``in_current_only``.  Entries are keyed by normalized headword plus normalized
sense text, using ``harari_ctx.normalize`` so diacritics and punctuation do
not create phantom differences.

For every entry the module also records where it stands in the dataset:
same page, another page, headword present with different sense text, or
absent entirely.  That answers the recovery question - an entry that exists
only in a backup is worth recovering only if it never reached the dataset.

The module is read-only: it never writes to the harari project, only to the
``--output`` path (by default ``results/backup_diff.json`` in this checkout).
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .normalize import normalize

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BACKUPS = Path("/home/hash/projects/harari/backup_before_missing")
DEFAULT_PAGES = Path("/home/hash/projects/harari/extracted/dictionary")
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_OUTPUT = ROOT / "results" / "backup_diff.json"

MAX_EXAMPLES = 3

_PAGE_RE = re.compile(r"page_(\d+)\.json$")


def page_number(path: Path) -> int:
    """Page id from ``page_026.json``; the number is the only stable label."""
    match = _PAGE_RE.search(path.name)
    if not match:
        raise ValueError(f"not a page file: {path}")
    return int(match.group(1))


def entry_senses(entry: dict) -> list[str]:
    """Sense definitions in order, as plain strings."""
    return [str(s.get("definition") or "") for s in entry.get("senses") or []]


def entry_key(entry: dict) -> tuple[str, str]:
    """Identity used for matching: normalized headword plus sense text.

    Sense text is part of the key because the same headword can be a
    homonym with a completely different meaning; matching on the headword
    alone would pair the wrong entries.
    """
    headword = normalize(str(entry.get("headword") or ""))
    senses = normalize(" | ".join(entry_senses(entry)))
    return headword, senses


def entry_quote(entry: dict) -> dict:
    """The backup entry as the book wrote it, for the report's examples."""
    return {
        "headword": entry.get("headword"),
        "part_of_speech": entry.get("part_of_speech"),
        "senses": entry_senses(entry),
        "source": entry.get("source") or {},
    }


def load_page_entries(path: Path) -> list[dict]:
    """Entries from a page JSON (``{"entries": [...]}`` or a bare list)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return list(data.get("entries") or [])
    return list(data)


def load_dataset_entries(path: Path) -> list[dict]:
    """Entries from the built dataset (``{"entries": [...]}`` or a list)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return list(data.get("entries") or [])
    return list(data)


class DatasetIndex:
    """Lookup tables for deciding whether an entry reached the dataset.

    Exact keys decide sense-level membership; the headword map answers the
    weaker question "is this word in the dataset at all, maybe elsewhere?".
    Both are needed: a backup entry whose sense text was later edited still
    points at real, already-digitized data.
    """

    def __init__(self, entries: list[dict]) -> None:
        self.exact: Counter = Counter()
        self.pages: dict[tuple[str, str], set] = defaultdict(set)
        self.headwords: dict[str, set] = defaultdict(set)
        for entry in entries:
            key = entry_key(entry)
            self.exact[key] += 1
            page = (entry.get("source") or {}).get("page")
            self.pages[key].add(page)
            self.headwords[key[0]].add(page)

    def status(self, key: tuple[str, str], page: int) -> str:
        """Where the entry stands: same page, elsewhere, headword only, absent."""
        if self.exact.get(key):
            pages = self.pages.get(key) or set()
            if page in pages:
                return "in_dataset_same_page"
            return "in_dataset_other_page"
        if key[0] in self.headwords:
            return "headword_in_dataset"
        return "headword_absent"


_DATASET_SUFFIX = {
    "in_dataset_same_page": "and_dataset",
    "in_dataset_other_page": "and_dataset",
    "headword_in_dataset": "headword_in_dataset",
    "headword_absent": "not_in_dataset",
}


def classify(presence: str, dataset_status: str) -> str:
    """One readable class name combining page presence and dataset presence."""
    return f"{presence}_{_DATASET_SUFFIX[dataset_status]}"


def make_record(entry: dict, key: tuple[str, str], page: int,
                presence: str, dataset: DatasetIndex) -> dict:
    status = dataset.status(key, page)
    return {
        "page": page,
        "presence": presence,
        "dataset_status": status,
        "classification": classify(presence, status),
        "headword": entry.get("headword"),
        "headword_normalized": key[0],
        "senses_normalized": key[1],
        "quote": entry_quote(entry),
    }


def compare_page(page: int, backup_entries: list[dict],
                 current_entries: list[dict],
                 dataset: DatasetIndex) -> list[dict]:
    """Pair backup and current entries by key, then classify every leftover.

    Pairing is greedy in file order: each backup occurrence consumes one
    identical current occurrence.  What is left over on either side is the
    real difference, which is exactly what a multiset diff should report.
    """
    current_by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for entry in current_entries:
        current_by_key[entry_key(entry)].append(entry)
    remaining = Counter({k: len(v) for k, v in current_by_key.items()})

    records: list[dict] = []
    for entry in backup_entries:
        key = entry_key(entry)
        if remaining[key] > 0:
            remaining[key] -= 1
            presence = "in_both"
        else:
            presence = "in_backup_only"
        records.append(make_record(entry, key, page, presence, dataset))

    for key, count in remaining.items():
        for entry in current_by_key[key][:count]:
            records.append(
                make_record(entry, key, page, "in_current_only", dataset))
    return records


def _counts(records: list[dict], field: str) -> dict:
    return dict(sorted(Counter(r[field] for r in records).items()))


def _cap(examples: list[dict], limit: int) -> list[dict]:
    return examples[:limit]


def summarize_page(page: int, records: list[dict],
                   backup_entries: int, current_entries: int,
                   limit: int = MAX_EXAMPLES) -> dict:
    """Per-page counts plus capped examples of the recoverable classes."""
    backup_only = [r for r in records if r["presence"] == "in_backup_only"]
    absent = [r for r in records
              if r["presence"] == "in_backup_only"
              and r["dataset_status"] == "headword_absent"]
    return {
        "page": page,
        "backup_entries": backup_entries,
        "current_entries": current_entries,
        "presence_counts": _counts(records, "presence"),
        "classification_counts": _counts(records, "classification"),
        "dataset_status_counts": _counts(records, "dataset_status"),
        "in_backup_only": len(backup_only),
        "in_backup_only_absent_from_dataset": len(absent),
        "in_backup_only_examples": _cap(backup_only, limit),
        "in_backup_only_absent_examples": _cap(absent, limit),
        "in_current_only_examples": _cap(
            [r for r in records if r["presence"] == "in_current_only"], limit),
    }


def build_report(backup_dir: Path, pages_dir: Path, dataset_path: Path,
                 limit: int = MAX_EXAMPLES) -> dict:
    """Read every backup page once and assemble the whole comparison."""
    dataset = DatasetIndex(load_dataset_entries(dataset_path))
    backup_files = sorted(backup_dir.glob("page_*.json"), key=page_number)

    pages: list[dict] = []
    all_presence: Counter = Counter()
    all_classification: Counter = Counter()
    all_dataset_status: Counter = Counter()
    backup_total = 0
    current_total = 0

    for backup_path in backup_files:
        page = page_number(backup_path)
        current_path = pages_dir / backup_path.name
        if not current_path.exists():
            # A backup without a current page is itself the interesting case;
            # compare it against an empty page so every entry stays visible.
            current_entries = []
        else:
            current_entries = load_page_entries(current_path)
        backup_entries = load_page_entries(backup_path)
        records = compare_page(page, backup_entries, current_entries, dataset)
        summary = summarize_page(
            page, records, len(backup_entries), len(current_entries), limit)
        pages.append(summary)

        backup_total += len(backup_entries)
        current_total += len(current_entries)
        all_presence.update(r["presence"] for r in records)
        all_classification.update(r["classification"] for r in records)
        all_dataset_status.update(r["dataset_status"] for r in records)

    backup_only = [
        r for p in pages for r in p["in_backup_only_examples"]]
    backup_only_absent = [
        r for p in pages for r in p["in_backup_only_absent_examples"]]

    return {
        "source": {
            "backups": str(backup_dir),
            "pages": str(pages_dir),
            "dataset": str(dataset_path),
        },
        "method": (
            "multiset diff of (normalize(headword), normalize(sense text)) "
            "between each backup page and its current extraction; every entry "
            "is then looked up in the dataset by exact key and by headword"
        ),
        "summary": {
            "pages": len(pages),
            "backup_entries": backup_total,
            "current_entries": current_total,
            "presence_counts": dict(sorted(all_presence.items())),
            "classification_counts": dict(sorted(all_classification.items())),
            "dataset_status_counts": dict(sorted(all_dataset_status.items())),
            "in_backup_only": all_presence.get("in_backup_only", 0),
            "in_backup_only_absent_from_dataset": sum(
                p["in_backup_only_absent_from_dataset"] for p in pages),
            "in_backup_only_examples": _cap(backup_only, 20),
            "in_backup_only_absent_examples": _cap(backup_only_absent, 20),
        },
        "pages": pages,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backups", type=Path, default=DEFAULT_BACKUPS)
    parser.add_argument("--pages", type=Path, default=DEFAULT_PAGES)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--max-examples", type=int, default=MAX_EXAMPLES)
    args = parser.parse_args(argv)

    report = build_report(
        args.backups, args.pages, args.dataset, args.max_examples)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    summary = report["summary"]
    print(f"pages          : {summary['pages']}")
    print(f"backup entries : {summary['backup_entries']}")
    print(f"current entries: {summary['current_entries']}")
    for name, count in summary["presence_counts"].items():
        print(f"  {name:16s}: {count}")
    print(f"backup-only absent from dataset: "
          f"{summary['in_backup_only_absent_from_dataset']}")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
