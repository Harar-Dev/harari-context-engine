"""Tests for the Leslau page-completeness check (stdlib unittest).

Every fixture is inline: the flagging logic only needs a handful of entries,
so these tests never read the real 152 page files or the 31,756-entry dataset.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.page_completeness import (
    count_dataset_entries,
    entry_text,
    evaluate_page,
    last_entry_duplicate,
    last_entry_truncation,
    load_pages,
    neighbour_medians,
    page_stats,
    read_page_file,
    repeated_entry_run,
    summarise,
)


def entry(headword: str, definition: str, **extra) -> dict:
    """One minimal extraction entry."""
    data = {"headword": headword, "senses": [{"definition": definition}]}
    data.update(extra)
    return data


def page(number: int, count: int, text_each: int = 50) -> dict:
    """A stats record as neighbour_medians expects it."""
    return {"page": number, "entries": count, "text_chars": count * text_each}


class MeasureTest(unittest.TestCase):
    def test_text_counts_definitions_notes_examples_and_etymology(self) -> None:
        # WHY: text length is the second completeness signal; it must include
        # everything printed after the headword, and nothing of the headword.
        item = {
            "headword": "gār",
            "senses": [{
                "definition": "house",
                "usage_notes": "in compounds",
                "examples": [{"text": "gār abba", "translation": "husband",
                              "literal_translation": "man of the house"}],
            }],
            "etymology": {"notes": "from Cushitic"},
        }
        text = entry_text(item)
        for expected in ("house", "in compounds", "gār abba", "husband", "man of the house", "from Cushitic"):
            self.assertIn(expected, text)
        self.assertNotEqual(text.split()[0], "gār")

    def test_page_stats_counts_entries_headwords_and_empty_senses(self) -> None:
        entries = [
            entry("abba", "brother"),
            entry("abba", "father"),
            {"headword": "", "senses": []},
        ]
        stats = page_stats(7, entries)
        self.assertEqual(stats["entries"], 3)
        self.assertEqual(stats["headwords"], 2)
        self.assertEqual(stats["unique_headwords"], 1)
        self.assertEqual(stats["empty_headwords"], 1)
        self.assertEqual(stats["empty_senses"], 1)

    def test_repeated_entry_run(self) -> None:
        entries = [entry("x", "one"), entry("y", "same"), entry("y", "same"), entry("y", "same")]
        self.assertEqual(repeated_entry_run(entries), 3)


class TruncationTest(unittest.TestCase):
    def test_mid_word_ending_is_truncation(self) -> None:
        entries = [entry("a", "fine"), entry("b", "a small tooth irregularly grow-")]
        reason = last_entry_truncation(entries)
        self.assertIsNotNone(reason)
        self.assertIn("mid-word", reason)

    def test_dangling_connector_is_truncation(self) -> None:
        entries = [entry("a", "fine"), entry("b", "recite well the Koran or the")]
        reason = last_entry_truncation(entries)
        self.assertIsNotNone(reason)
        self.assertIn("'the'", reason)

    def test_unbalanced_bracket_is_truncation(self) -> None:
        entries = [entry("a", "kind of (large bird")]
        self.assertIn("bracket", last_entry_truncation(entries) or "")

    def test_no_definition_is_truncation(self) -> None:
        entries = [{"headword": "a", "senses": []}]
        self.assertIsNotNone(last_entry_truncation(entries))

    def test_complete_last_entry_is_not_truncation(self) -> None:
        entries = [entry("a", "fine"), entry("b", "tooth")]
        self.assertIsNone(last_entry_truncation(entries))

    def test_duplicate_last_entry_is_reported(self) -> None:
        entries = [entry("sin gilgil", "a small tooth grow-"),
                   entry("sin gəlgəl", "a small tooth grow-")]
        reason = last_entry_duplicate(entries)
        self.assertIsNotNone(reason)
        self.assertIn("two characters", reason)


class FlagTest(unittest.TestCase):
    def test_empty_page_is_suspicious(self) -> None:
        record = evaluate_page(1, [], neighbour_entries=20, neighbour_text=1000,
                               neighbour_pages=[2, 3])
        self.assertEqual(record["status"], "suspicious")
        self.assertIn("empty_page", record["flags"])
        self.assertIn("No entries", record["likely_issue"])

    def test_cut_last_entry_is_suspicious(self) -> None:
        record = evaluate_page(1, [entry("a", "fine"), entry("b", "ends with the")])
        self.assertEqual(record["status"], "suspicious")
        self.assertIn("truncated_last_entry", record["flags"])

    def test_duplicate_last_entry_is_only_review(self) -> None:
        record = evaluate_page(1, [entry("x", "same"), entry("x", "same")])
        self.assertEqual(record["status"], "review")
        self.assertIn("duplicate_last_entry", record["flags"])

    def test_below_index_is_suspicious(self) -> None:
        entries = [entry(f"h{i}", "gloss") for i in range(5)]
        record = evaluate_page(1, entries, quality_row={"index": 10, "json": 5, "coverage": 0.5})
        self.assertEqual(record["status"], "suspicious")
        self.assertIn("below_index", record["flags"])

    def test_one_entry_gap_with_stale_coverage_is_not_below_index(self) -> None:
        # WHY: page_quality's coverage was scored against an older JSON file;
        # a stale score must not turn a one-entry gap into a defect.
        entries = [entry(f"h{i}", "gloss") for i in range(9)]
        record = evaluate_page(1, entries, quality_row={"index": 10, "json": 3, "coverage": 0.5})
        self.assertNotIn("below_index", record["flags"])
        self.assertIn("headword_mismatch_stale", record["flags"])
        self.assertIn("quality_stale", record["flags"])

    def test_sparse_page_is_review(self) -> None:
        entries = [entry(f"h{i}", "gloss") for i in range(5)]
        record = evaluate_page(1, entries, neighbour_entries=20, neighbour_text=1000,
                               neighbour_pages=[2, 3, 4])
        self.assertIn("sparse_vs_neighbours", record["flags"])
        self.assertEqual(record["status"], "review")

    def test_sparse_page_explained_by_index_is_not_flagged_sparse(self) -> None:
        entries = [entry(f"h{i}", f"gloss{i} " * 40) for i in range(5)]
        record = evaluate_page(1, entries, neighbour_entries=20, neighbour_text=1000,
                               neighbour_pages=[2, 3, 4],
                               quality_row={"index": 5, "json": 5, "coverage": 1.0})
        self.assertNotIn("sparse_vs_neighbours", record["flags"])
        self.assertIn("index_explains_sparse", record["flags"])
        self.assertEqual(record["status"], "ok")

    def test_short_text_is_review(self) -> None:
        entries = [entry(f"h{i}", "x") for i in range(20)]
        record = evaluate_page(1, entries, neighbour_entries=20, neighbour_text=2000,
                               neighbour_pages=[2, 3])
        self.assertIn("short_text", record["flags"])
        self.assertEqual(record["status"], "review")

    def test_empty_senses_is_suspicious(self) -> None:
        record = evaluate_page(1, [entry("a", "fine"), {"headword": "b", "senses": []}])
        self.assertIn("empty_senses", record["flags"])
        self.assertEqual(record["status"], "suspicious")


class NeighbourTest(unittest.TestCase):
    def test_median_excludes_self_and_uses_window(self) -> None:
        pages = [page(1, 10), page(2, 20), page(3, 30), page(4, 40), page(20, 100)]
        medians = neighbour_medians(pages, window=5)
        # page 3 sees 1, 2 and 4 (page 20 is out of the window) and not itself.
        self.assertEqual(medians[3]["entries"], 20)
        self.assertEqual(medians[3]["pages"], [1, 2, 4])
        # page 20 has no neighbour within five pages.
        self.assertIsNone(medians[20]["entries"])

    def test_edge_page_is_compared_with_existing_neighbours(self) -> None:
        medians = neighbour_medians([page(1, 10), page(2, 30), page(3, 20)], window=5)
        self.assertEqual(medians[1]["entries"], 25)
        self.assertEqual(medians[1]["pages"], [2, 3])


class InputTest(unittest.TestCase):
    def test_reads_dict_list_and_page_number_from_filename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "page_007.json").write_text(
                json.dumps({"entries": [entry("a", "one")]}), encoding="utf-8")
            (root / "page_008.json").write_text(
                json.dumps([entry("b", "two")]), encoding="utf-8")
            page_number, entries = read_page_file(root / "page_007.json")
            self.assertEqual(page_number, 7)
            self.assertEqual(len(entries), 1)
            pages = load_pages(root)
        self.assertEqual([p["page"] for p in pages], [7, 8])
        self.assertEqual(pages[1]["entries"][0]["headword"], "b")

    def test_dataset_counts_are_restricted_to_methods(self) -> None:
        # WHY: other dictionaries number their own pages, so only entries made
        # by the page-extraction methods may be attributed to a Leslau page.
        dataset = {"entries": [
            {"source": {"page": 5, "method": "vision"}},
            {"source": {"page": 5, "method": "vision"}},
            {"source": {"page": 5, "method": "imported"}},
            {"source": {"page": 6, "method": "ocr+vision"}},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dataset.json"
            path.write_text(json.dumps(dataset), encoding="utf-8")
            counts = count_dataset_entries(path, {"vision", "ocr+vision"})
        self.assertEqual(counts, {5: 2, 6: 1})


class SummaryTest(unittest.TestCase):
    def test_summary_counts_statuses_and_pages(self) -> None:
        records = [
            evaluate_page(1, [], neighbour_pages=[2]),
            evaluate_page(2, [entry("x", "same"), entry("x", "same")]),
            evaluate_page(3, [entry("y", "fine")]),
        ]
        summary = summarise(records)
        self.assertEqual(summary["pages"], 3)
        self.assertEqual(summary["status_counts"], {"suspicious": 1, "review": 1, "ok": 1})
        self.assertEqual(summary["suspicious_pages"], [1])
        self.assertEqual(summary["review_pages"], [2])
        self.assertEqual(summary["flag_counts"]["empty_page"], 1)


if __name__ == "__main__":
    unittest.main()
