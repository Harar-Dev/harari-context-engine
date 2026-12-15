"""Page-completeness check for the Leslau dictionary extraction.

WHY: the dictionary was read page by page with a vision model.  A page that
yielded implausibly few entries, no entries at all, or a last entry cut in the
middle of a gloss is likely a failed read - and its entries disappear from the
merged dataset without any error.  Judging a page in isolation cannot tell
"this page really has few headwords" from "the read stopped early"; judging it
against its neighbours and against the printed-index count that
``page_quality.json`` already recorded can.

Nothing here invents headwords.  A suspicious page is reported with the
evidence: its own counts, the median of the neighbouring pages, the index
count, and (when a dataset is given) how many of its entries survived.  The
report says "likely missing entries" and never guesses what they were.

Inputs are read-only; only ``--out`` is written.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from pathlib import Path

from .normalize import normalize

#: The harar.dev digitization tree.  Override with HARARI_ROOT when the inputs
#: live somewhere else; nothing outside --out is ever written.
HARARI_ROOT = Path(os.environ.get("HARARI_ROOT", "/home/hash/projects/harari"))
DEFAULT_PAGES = HARARI_ROOT / "extracted" / "dictionary"
DEFAULT_QUALITY = HARARI_ROOT / "page_quality.json"
DEFAULT_DATASET = HARARI_ROOT / "dictionary-engine" / "data" / "processed" / "dataset.slim.json"
DEFAULT_OUT = Path("results/page_completeness.json")

#: Pages within this distance on either side form the comparison neighbourhood.
NEIGHBOUR_WINDOW = 5
#: Entry count below this fraction of the neighbour median is "sparse".
SPARSE_ENTRY_RATIO = 0.6
#: Text length below this fraction of the neighbour median is "short".
SHORT_TEXT_RATIO = 0.5
#: Entries short of the printed index before a page is clearly missing entries.
INDEX_SHORTFALL = 2
#: page_quality coverage below this means the index headwords were not found.
LOW_COVERAGE = 0.7
#: page_quality's JSON count is stale when it differs from the current file by
#: more than this; its matched/missing figures then no longer describe the file.
QUALITY_STALE_GAP = 2

#: Flags that mean the page itself is demonstrably damaged.
HARD_FLAGS = (
    "empty_page",
    "empty_headword",
    "empty_senses",
    "truncated_last_entry",
    "below_index",
    "headword_mismatch",
)
#: Flags that are worth a look but are not proof of a failed read.
REVIEW_FLAGS = (
    "sparse_vs_neighbours",
    "short_text",
    "duplicate_last_entry",
    "headword_mismatch_stale",
    "repeated_entry_run",
)
#: Flags that only annotate a page and never change its status.
INFO_FLAGS = (
    "index_explains_sparse",
    "above_index",
    "quality_stale",
    "hyphen_headword_run",
    "edge_of_range",
)

_MID_WORD_END = ("-", "\u2010", "\u2011", "\u2012", "\u2013", "\u2014")
_DANGLING_END = re.compile(
    r"(?:^|\s)(?:the|of|and|or|to|with|from|be|by|for|in|on|at|as|that|which|"
    r"who|is|are|was|were|his|her|its|their|this|these|a|an)$",
    re.IGNORECASE,
)
_PAGE_IN_NAME = re.compile(r"(\d+)")


# ---------------------------------------------------------------------------
# Reading page files
# ---------------------------------------------------------------------------


def read_page_file(path: Path) -> tuple[int | None, list[dict]]:
    """Return (page number, entries) from one extraction file.

    WHY: the 152 files do not all share a shape - most are
    ``{"entries": [...]}`` without a page key, a few carry ``page`` or
    ``page_number``, and one is a bare list.  The page number is normally in
    the filename (``page_025.json``), so the filename wins and the JSON keys
    are only a fallback.
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    page: int | None = None
    match = _PAGE_IN_NAME.search(path.stem)
    if match:
        page = int(match.group(1))
    if isinstance(data, dict):
        entries = data.get("entries") or []
        if page is None:
            for key in ("page", "page_number", "dictionary_page_number", "book_page"):
                value = data.get(key)
                if isinstance(value, int):
                    page = value
                    break
    elif isinstance(data, list):
        entries = data
    else:
        entries = []
    return page, [entry for entry in entries if isinstance(entry, dict)]


def load_pages(directory: Path) -> list[dict]:
    """Load every ``page_*.json`` in *directory*, sorted by page number."""
    pages = []
    for path in sorted(Path(directory).glob("page_*.json")):
        page, entries = read_page_file(path)
        if page is None:
            raise ValueError(f"cannot determine the page number of {path}")
        pages.append({"page": page, "entries": entries, "file": path.name})
    pages.sort(key=lambda item: item["page"])
    return pages


# ---------------------------------------------------------------------------
# Per-page measurements
# ---------------------------------------------------------------------------


def entry_text(entry: dict) -> str:
    """All running text of an entry: definitions, notes, examples, etymology.

    WHY: the headword is counted separately, so text length should measure how
    much of the entry's content survived.  A page with normal entry count but
    half the usual text is likely to have cut definitions.
    """
    chunks: list[str] = []
    for sense in entry.get("senses") or []:
        if not isinstance(sense, dict):
            continue
        chunks.append(sense.get("definition"))
        chunks.append(sense.get("usage_notes"))
        for example in sense.get("examples") or []:
            if isinstance(example, dict):
                chunks.append(example.get("text"))
                chunks.append(example.get("translation"))
                chunks.append(example.get("literal_translation"))
    etymology = entry.get("etymology")
    if isinstance(etymology, dict):
        chunks.append(etymology.get("notes"))
    return " ".join(c for c in chunks if isinstance(c, str) and c.strip())


def entry_definitions(entry: dict) -> list[str]:
    """Non-empty sense definitions of one entry, in order."""
    defs = []
    for sense in entry.get("senses") or []:
        if not isinstance(sense, dict):
            continue
        definition = sense.get("definition")
        if isinstance(definition, str) and definition.strip():
            defs.append(definition.strip())
    return defs


def _headword_key(entry: dict) -> str:
    """Folded headword without the trailing hyphen used for bound forms."""
    return normalize(entry.get("headword") or "").rstrip("- ").strip()


def _gloss_key(entry: dict) -> str:
    """Folded gloss with punctuation removed, to compare near-identical reads."""
    gloss = normalize(" ".join(entry_definitions(entry)))
    return re.sub(r"[^a-z0-9]+", " ", gloss).strip()


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance, used only to spot near-identical last entries."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(
                previous[j] + 1,        # deletion
                current[j - 1] + 1,     # insertion
                previous[j - 1] + (ca != cb),  # substitution
            ))
        previous = current
    return previous[-1]


def _unbalanced(text: str) -> bool:
    """True when a definition opens more brackets than it closes."""
    return text.count("(") > text.count(")") or text.count("[") > text.count("]")


def last_entry_truncation(entries: list[dict]) -> str | None:
    """Why the last entry looks cut, or None if it looks complete.

    WHY: the extractor reads top to bottom; if it stops early, the damage
    shows at the last entry.  Only unambiguous signs are used - a definition
    ending mid-word, a dangling connector, an unclosed bracket, or a cut
    headword that repeats an earlier one - so pages that merely end with a
    short gloss are not flagged.
    """
    if not entries:
        return None
    last = entries[-1]
    headword = (last.get("headword") or "").strip()
    if not headword:
        return "last entry has no headword"
    defs = entry_definitions(last)
    if not defs:
        return "last entry has no definition"
    definition = defs[-1]
    if definition.endswith(_MID_WORD_END):
        return f"last definition ends mid-word: {definition[-25:]!r}"
    if _unbalanced(definition):
        return "unbalanced bracket in last definition"
    match = _DANGLING_END.search(definition)
    if match:
        word = match.group(0).strip()
        return f"last definition ends with the connector {word!r}: {definition[-35:]!r}"
    if headword.endswith("-"):
        base = _headword_key(last)
        if any(_headword_key(entry) == base for entry in entries[:-1]):
            return f"last headword {headword!r} repeats an earlier headword but ends with a hyphen"
    return None


def last_entry_duplicate(entries: list[dict]) -> str | None:
    """Why the last entry repeats the previous one, or None.

    WHY: a repeated read inflates the count and hides the entries that should
    have followed it, so it matters even on a page whose count looks normal.
    """
    if len(entries) < 2:
        return None
    previous, last = entries[-2], entries[-1]
    gloss = _gloss_key(last)
    if not gloss or gloss != _gloss_key(previous):
        return None
    headword, previous_headword = _headword_key(last), _headword_key(previous)
    if headword == previous_headword:
        return f"same headword {last.get('headword')!r} and gloss as the previous entry"
    if _edit_distance(headword, previous_headword) <= 2:
        return (f"headword {previous.get('headword')!r} vs {last.get('headword')!r} "
                "differ by at most two characters but the gloss is identical")
    return None


def repeated_entry_run(entries: list[dict]) -> int:
    """Longest run of consecutive entries with the same headword and gloss."""
    longest = 0
    run = 1
    for i in range(1, len(entries)):
        same = (_headword_key(entries[i]) == _headword_key(entries[i - 1])
                and _headword_key(entries[i])
                and _gloss_key(entries[i]) == _gloss_key(entries[i - 1]))
        run = run + 1 if same else 1
        longest = max(longest, run)
    return longest


def page_stats(page: int, entries: list[dict]) -> dict:
    """Counts and text volume for one page, independent of its neighbours."""
    headwords = [(entry.get("headword") or "").strip() for entry in entries]
    headwords = [h for h in headwords if h]
    empty_senses = sum(1 for entry in entries if not entry_definitions(entry))
    return {
        "page": page,
        "entries": len(entries),
        "headwords": len(headwords),
        "unique_headwords": len({normalize(h) for h in headwords}),
        "text_chars": sum(len(entry_text(entry)) for entry in entries),
        "avg_definition_chars": (
            round(sum(len(d) for e in entries for d in entry_definitions(e)) / len(entries), 1)
            if entries else 0.0
        ),
        "empty_headwords": len(entries) - len(headwords),
        "empty_senses": empty_senses,
        "hyphen_headwords": sum(1 for h in headwords if h.endswith("-")),
        "longest_repeated_run": repeated_entry_run(entries),
    }


def neighbour_medians(stats_list: list[dict], window: int = NEIGHBOUR_WINDOW) -> dict[int, dict]:
    """Median entry count and text length of the pages within *window*.

    WHY: a page is compared with pages on both sides, never with itself.  At
    the edge of the range the neighbourhood is one-sided, which is honest: the
    page is then judged against the pages that exist.  Each item needs only
    ``page``, ``entries`` and ``text_chars``.
    """
    ordered = sorted(stats_list, key=lambda item: item["page"])
    medians = {}
    for i, stats in enumerate(ordered):
        neighbours = [
            other for j, other in enumerate(ordered)
            if j != i and abs(other["page"] - stats["page"]) <= window
        ]
        if neighbours:
            medians[stats["page"]] = {
                "entries": statistics.median([n["entries"] for n in neighbours]),
                "text_chars": statistics.median([n["text_chars"] for n in neighbours]),
                "pages": sorted(n["page"] for n in neighbours),
            }
        else:
            medians[stats["page"]] = {"entries": None, "text_chars": None, "pages": []}
    return medians


# ---------------------------------------------------------------------------
# Flagging
# ---------------------------------------------------------------------------


def _ratio(value: int, median: float | None) -> float | None:
    if median is None or median <= 0:
        return None
    return round(value / median, 3)


def evaluate_page(
    page: int,
    entries: list[dict],
    *,
    neighbour_entries: float | None = None,
    neighbour_text: float | None = None,
    neighbour_pages: list[int] | None = None,
    quality_row: dict | None = None,
    dataset_entries: int | None = None,
) -> dict:
    """Measure one page and decide whether it is suspicious.

    ``quality_row`` is one record of page_quality.json (printed-index count,
    the JSON count it was scored against, and its coverage).  ``dataset_entries``
    is how many entries of the merged dataset are attributed to this page.
    """
    stats = page_stats(page, entries)
    entry_ratio = _ratio(stats["entries"], neighbour_entries)
    text_ratio = _ratio(stats["text_chars"], neighbour_text)
    truncation = last_entry_truncation(entries)
    duplicate = last_entry_duplicate(entries)

    index_expected = quality_row.get("index") if quality_row else None
    index_gap = stats["headwords"] - index_expected if index_expected is not None else None
    coverage = quality_row.get("coverage") if quality_row else None
    quality_json = quality_row.get("json") if quality_row else None
    quality_stale = (
        quality_json is not None
        and abs(quality_json - stats["entries"]) > QUALITY_STALE_GAP
    )

    flags: list[str] = []

    if stats["entries"] == 0:
        flags.append("empty_page")
    if stats["empty_headwords"]:
        flags.append("empty_headword")
    if stats["empty_senses"]:
        flags.append("empty_senses")
    if truncation:
        flags.append("truncated_last_entry")

    if index_gap is not None and index_expected:
        if index_gap <= -INDEX_SHORTFALL:
            flags.append("below_index")
        elif (index_gap < 0 and coverage is not None and coverage < LOW_COVERAGE
              and not quality_stale):
            # A one-entry gap only counts when the index comparison is current;
            # a stale comparison cannot promote it to a defect.
            flags.append("below_index")
        elif index_gap >= 5:
            flags.append("above_index")

    if coverage is not None and coverage < LOW_COVERAGE:
        flags.append("headword_mismatch_stale" if quality_stale else "headword_mismatch")
    if quality_stale:
        flags.append("quality_stale")

    if entry_ratio is not None and entry_ratio < SPARSE_ENTRY_RATIO:
        if index_expected is not None and stats["headwords"] >= index_expected:
            flags.append("index_explains_sparse")
        else:
            flags.append("sparse_vs_neighbours")
    if text_ratio is not None and text_ratio < SHORT_TEXT_RATIO:
        flags.append("short_text")
    if duplicate:
        flags.append("duplicate_last_entry")
    if stats["longest_repeated_run"] >= 3:
        flags.append("repeated_entry_run")
    if stats["hyphen_headwords"] >= 2:
        flags.append("hyphen_headword_run")

    if flags and neighbour_pages:
        # Only note the edge of the range when the neighbourhood is one-sided.
        if (not any(p < page for p in neighbour_pages)
                or not any(p > page for p in neighbour_pages)):
            flags.append("edge_of_range")

    if any(flag in HARD_FLAGS for flag in flags):
        status = "suspicious"
    elif any(flag in REVIEW_FLAGS for flag in flags):
        status = "review"
    else:
        status = "ok"

    evidence = _neighbour_evidence(
        stats, neighbour_entries, neighbour_text, neighbour_pages, index_expected
    )
    return {
        "page": page,
        **stats,
        "neighbour_entries_median": neighbour_entries,
        "neighbour_text_median": neighbour_text,
        "neighbour_pages": neighbour_pages or [],
        "entry_ratio": entry_ratio,
        "text_ratio": text_ratio,
        "index_expected": index_expected,
        "index_gap": index_gap,
        "quality_json": quality_json,
        "quality_coverage": coverage,
        "quality_stale": quality_stale,
        "dataset_entries": dataset_entries,
        "dataset_delta": (
            dataset_entries - stats["entries"] if dataset_entries is not None else None
        ),
        "truncation_reason": truncation,
        "duplicate_reason": duplicate,
        "flags": flags,
        "status": status,
        "likely_issue": _likely_issue(flags, stats, truncation, duplicate, index_expected, coverage),
        "neighbour_evidence": evidence,
    }


def _neighbour_evidence(
    stats: dict,
    neighbour_entries: float | None,
    neighbour_text: float | None,
    neighbour_pages: list[int] | None,
    index_expected: int | None,
) -> str:
    """A one-line, number-only summary of what the surrounding pages show."""
    if not neighbour_pages or neighbour_entries is None:
        return "No neighbouring pages to compare with."
    span = (f"pages {min(neighbour_pages)}-{max(neighbour_pages)}"
            if len(neighbour_pages) > 1 else f"page {neighbour_pages[0]}")
    text = (f"median {neighbour_entries:g} entries / {neighbour_text:g} text chars over {span}"
            if neighbour_text is not None else f"median {neighbour_entries:g} entries over {span}")
    index = (f"printed index lists {index_expected} headwords"
             if index_expected is not None else "no printed-index row for this page")
    return f"This page: {stats['entries']} entries / {stats['text_chars']} text chars; {text}; {index}."


def _likely_issue(
    flags: list[str],
    stats: dict,
    truncation: str | None,
    duplicate: str | None,
    index_expected: int | None,
    coverage: float | None,
) -> str:
    """One or two plain sentences saying what is probably wrong.

    Deliberately never names an entry that should be there: only the page, the
    evidence and the direction (missing vs misread vs duplicated).
    """
    reasons: list[str] = []
    if "empty_page" in flags:
        reasons.append("No entries were extracted at all; the page read failed.")
    if truncation:
        reasons.append(f"The last entry is cut ({truncation}), so the read probably stopped early "
                       "and entries after it may be missing.")
    if "below_index" in flags and index_expected is not None:
        reasons.append(f"The printed index lists {index_expected} headwords but only "
                       f"{stats['headwords']} were extracted ({stats['headwords'] - index_expected:+d}); "
                       "likely missing entries.")
    if "headword_mismatch" in flags:
        reasons.append(f"The entry count is close to the printed index count but the index comparison "
                       f"matched only {round((coverage or 0) * 100)}% of its headwords; headwords were "
                       "probably misread rather than omitted.")
    if "headword_mismatch_stale" in flags:
        reasons.append("The old index comparison was poor but was made on a different JSON snapshot, "
                       "so it only says 're-check', not 'missing'.")
    if "sparse_vs_neighbours" in flags:
        reasons.append("The page has far fewer entries than its neighbours and no printed-index count "
                       "accounts for it; likely missing entries.")
    if "edge_of_range" in flags:
        reasons.append("This page is at the edge of the extraction range, so part of the difference "
                       "may be the end of a section rather than a failed read.")
    if "short_text" in flags:
        reasons.append("Entries are present but the text is far shorter than on neighbouring pages; "
                       "definitions may be cut.")
    if duplicate:
        reasons.append(f"The last entry repeats the previous one ({duplicate}); the page may have "
                       "been read twice over the same lines.")
    if "empty_senses" in flags:
        reasons.append(f"{stats['empty_senses']} entries have no sense definition.")
    if "index_explains_sparse" in flags:
        reasons.append("The low entry count is explained by the printed index, which lists no more "
                       "headwords for this page.")
    if "above_index" in flags and index_expected is not None:
        reasons.append(f"More headwords ({stats['headwords']}) than the printed index lists "
                       f"({index_expected}); the page may contain split or duplicate entries.")
    return " ".join(reasons[:2]) if reasons else ""


def count_dataset_entries(dataset_path: Path, methods: set[str]) -> dict[int, int]:
    """Entries per page in the merged dataset, restricted to *methods*.

    WHY: the dataset mixes several dictionaries, and each one numbers its own
    pages - page 25 of another source is not page 25 of Leslau.  Only entries
    produced by the page-extraction methods can be compared with a page file.
    """
    data = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    entries = data.get("entries") if isinstance(data, dict) else data
    counts: dict[int, int] = {}
    for entry in entries or []:
        source = entry.get("source") or {}
        if methods and source.get("method") not in methods:
            continue
        page = source.get("page")
        if isinstance(page, int):
            counts[page] = counts.get(page, 0) + 1
    return counts


# ---------------------------------------------------------------------------
# Whole-book analysis
# ---------------------------------------------------------------------------


def summarise(records: list[dict]) -> dict:
    """Book-level totals and the counts of every flag and status."""
    status_counts = {"suspicious": 0, "review": 0, "ok": 0}
    flag_counts: dict[str, int] = {}
    for record in records:
        status_counts[record["status"]] += 1
        for flag in record["flags"]:
            flag_counts[flag] = flag_counts.get(flag, 0) + 1
    entry_counts = [record["entries"] for record in records]
    return {
        "pages": len(records),
        "entries": sum(entry_counts),
        "headwords": sum(record["headwords"] for record in records),
        "text_chars": sum(record["text_chars"] for record in records),
        "median_entries_per_page": statistics.median(entry_counts) if entry_counts else 0,
        "status_counts": status_counts,
        "flag_counts": dict(sorted(flag_counts.items(), key=lambda item: (-item[1], item[0]))),
        "hard_flag_counts": {f: flag_counts[f] for f in HARD_FLAGS if f in flag_counts},
        "review_flag_counts": {f: flag_counts[f] for f in REVIEW_FLAGS if f in flag_counts},
        "info_flag_counts": {f: flag_counts[f] for f in INFO_FLAGS if f in flag_counts},
        "suspicious_pages": [r["page"] for r in records if r["status"] == "suspicious"],
        "review_pages": [r["page"] for r in records if r["status"] == "review"],
    }


def analyse(
    pages_dir: Path,
    quality_path: Path | None = None,
    dataset_path: Path | None = None,
    window: int = NEIGHBOUR_WINDOW,
) -> dict:
    """Run the completeness check over every page file and return the report."""
    pages = load_pages(pages_dir)
    for item in pages:
        item["stats"] = page_stats(item["page"], item["entries"])
    medians = neighbour_medians([item["stats"] for item in pages], window)

    quality: dict[int, dict] = {}
    if quality_path and Path(quality_path).exists():
        for row in json.loads(Path(quality_path).read_text(encoding="utf-8")):
            if isinstance(row, dict) and isinstance(row.get("page"), int):
                quality[row["page"]] = row

    dataset_counts: dict[int, int] = {}
    methods: set[str] = set()
    for item in pages:
        for entry in item["entries"]:
            method = (entry.get("source") or {}).get("method")
            if isinstance(method, str):
                methods.add(method)
    if dataset_path and Path(dataset_path).exists():
        dataset_counts = count_dataset_entries(dataset_path, methods)

    records = []
    for item in pages:
        neighbours = medians[item["page"]]
        records.append(evaluate_page(
            item["page"],
            item["entries"],
            neighbour_entries=neighbours["entries"],
            neighbour_text=neighbours["text_chars"],
            neighbour_pages=neighbours["pages"],
            quality_row=quality.get(item["page"]),
            dataset_entries=(dataset_counts.get(item["page"])
                             if dataset_path and Path(dataset_path).exists() else None),
        ))

    return {
        "inputs": {
            "pages": str(pages_dir),
            "quality": str(quality_path) if quality_path else None,
            "dataset": str(dataset_path) if dataset_path else None,
        },
        "thresholds": {
            "neighbour_window": window,
            "sparse_entry_ratio": SPARSE_ENTRY_RATIO,
            "short_text_ratio": SHORT_TEXT_RATIO,
            "index_shortfall": INDEX_SHORTFALL,
            "low_coverage": LOW_COVERAGE,
            "quality_stale_gap": QUALITY_STALE_GAP,
        },
        "summary": summarise(records),
        "pages": records,
    }


def write_report(report: dict, out: Path) -> Path:
    """Write the report JSON, creating its directory if needed."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.page_completeness",
        description="Check the Leslau dictionary page extractions for failed pages.",
    )
    parser.add_argument("--pages", type=Path, default=DEFAULT_PAGES,
                        help="directory of extracted/dictionary/page_*.json")
    parser.add_argument("--quality", type=Path, default=DEFAULT_QUALITY,
                        help="page_quality.json from the earlier index comparison")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET,
                        help="merged dataset.slim.json, to count what survived")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="where to write the report JSON")
    parser.add_argument("--window", type=int, default=NEIGHBOUR_WINDOW,
                        help="pages on each side used for the neighbour median")
    parser.add_argument("--top", type=int, default=12,
                        help="how many suspicious pages to print")
    args = parser.parse_args(argv)

    report = analyse(args.pages, args.quality, args.dataset, args.window)
    out = write_report(report, args.out)
    summary = report["summary"]
    counts = summary["status_counts"]
    print(f"pages={summary['pages']} entries={summary['entries']} "
          f"median={summary['median_entries_per_page']:g}/page")
    print(f"suspicious={counts['suspicious']} review={counts['review']} ok={counts['ok']}")
    worst = sorted(
        (r for r in report["pages"] if r["status"] == "suspicious"),
        key=lambda r: (
            -sum(flag in HARD_FLAGS for flag in r["flags"]),
            r["index_gap"] if r["index_gap"] is not None else 0,
            r["page"],
        ),
    )[:args.top]
    for record in worst:
        print(f"  page {record['page']}: {','.join(record['flags'])} - {record['likely_issue']}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
