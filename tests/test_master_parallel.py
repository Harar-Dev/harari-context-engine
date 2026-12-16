"""Inline-fixture tests for the master parallel corpus builder.

Every fixture is a tiny source row, so a failure names the mapping or dedupe
rule instead of a data file.  The real build is tested by the module's own run,
not by these unit tests.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harari_ctx.master_parallel import (  # noqa: E402
    build_master,
    dedupe_exact,
    drop_containment,
    harari_norm,
    map_catalog,
    map_example_bank,
    map_hararibooks,
    map_parallel_corpus,
    map_row,
)


def catalog_row(harari: str, parallel: str, lang: str = "en", confidence: str = "high") -> dict:
    return {
        "harari": harari,
        "parallel": parallel,
        "lang": lang,
        "locator": "L1",
        "confidence": confidence,
    }


class SchemaMappingTest(unittest.TestCase):
    def test_parallel_corpus_row_keeps_upstream_source_in_locator(self) -> None:
        row = {
            "harari": "ሐለባ",
            "parallel": "አለበ",
            "lang": "am",
            "source": "text/HarariDictionary-quraseh.txt",
            "locator": "line 795",
            "confidence": "high",
        }
        record = map_parallel_corpus(row)
        self.assertIsNotNone(record)
        self.assertEqual(record["lang"], "am")
        self.assertEqual(record["confidence"], "high")
        self.assertEqual(record["script_style"], "fidel")
        self.assertEqual(record["origin"], "results/parallel_corpus.jsonl")
        self.assertIn("line 795", record["locator"])
        self.assertEqual(record["harari_norm"], harari_norm("ሐለባ"))
        self.assertEqual(len(record["origins"]), 1)
        self.assertEqual(record["origins"][0]["lang_source"], "source_label:am")

    def test_example_bank_keeps_every_provenance_entry(self) -> None:
        row = {
            "text": "gē sinān",
            "translation": "the language of the city",
            "translation_lang": "en",
            "provenance": [
                {
                    "kind": "parallel_pair",
                    "source": "dataset.slim.json",
                    "locator": "entry e1 sense 1",
                    "confidence": "medium",
                },
                {
                    "kind": "dataset_example",
                    "source": "text/book.txt",
                    "locator": "page 4",
                    "confidence": "high",
                },
            ],
        }
        record = map_example_bank(row)
        self.assertIsNotNone(record)
        self.assertEqual(record["lang"], "en")
        self.assertEqual(record["confidence"], "high")
        self.assertEqual(len(record["origins"]), 2)
        self.assertEqual(
            [entry["locator"] for entry in record["origins"]],
            ["entry e1 sense 1", "page 4"],
        )

    def test_hararibooks_needs_a_paired_translation(self) -> None:
        base = {
            "text": "ሐረሪ ቃል",
            "lang": "har",
            "source_file": "files/book.pdf",
            "line": 7,
            "translation_lang": "amh",
        }
        self.assertIsNone(map_hararibooks({**base, "paired_translation": None}))
        record = map_hararibooks({**base, "paired_translation": "የሐረሪ ቃል"})
        self.assertIsNotNone(record)
        self.assertEqual(record["lang"], "am")
        self.assertIn("line 7", record["locator"])

    def test_translit_label_maps_to_other(self) -> None:
        record = map_catalog(catalog_row("ዚሕጠኝማ", "Zihtagh ma", "translit"), "x.jsonl")
        self.assertIsNotNone(record)
        self.assertEqual(record["lang"], "other")
        self.assertEqual(record["script_style"], "fidel")

    def test_unknown_label_is_filled_by_the_classifier_and_says_so(self) -> None:
        row = catalog_row("gē sinān", "the man is in the house", "unknown")
        record = map_catalog(row, "x.jsonl")
        self.assertIsNotNone(record)
        self.assertEqual(record["lang"], "en")
        self.assertTrue(record["origins"][0]["lang_source"].startswith("classifier:"))

    def test_source_label_wins_over_a_disagreeing_classifier(self) -> None:
        # Ethiopic text is classified am, but the source says en: the label wins
        # and the disagreement is recorded rather than hidden.
        row = catalog_row("gē", "ሰው ሁሉ", "en")
        record = map_catalog(row, "x.jsonl")
        self.assertIsNotNone(record)
        self.assertEqual(record["lang"], "en")
        self.assertIn("classifier:am", record["origins"][0]["lang_source"])

    def test_empty_side_is_not_mapped(self) -> None:
        self.assertIsNone(map_row("x.jsonl", catalog_row("gē", "")))

    def test_punctuation_only_harari_is_skipped_and_counted(self) -> None:
        _, report = build_master([("a.jsonl", catalog_row(")", "something", "am"))])
        self.assertEqual(report["totals"]["unique_pairs"], 0)
        self.assertEqual(
            report["skipped_by_reason"]["a.jsonl"],
            {"empty_normalized_side": 1},
        )


class ExactDedupeTest(unittest.TestCase):
    def test_same_normalized_pair_merges_provenance_and_best_confidence(self) -> None:
        rows = [
            ("a.jsonl", catalog_row("gē sinān", "city", "en", "medium")),
            ("b.jsonl", catalog_row("ge sinan", "City", "en", "high")),
        ]
        records, report = build_master(rows)
        self.assertEqual(len(records), 1)
        self.assertEqual({entry["origin"] for entry in records[0]["origins"]}, {"a.jsonl", "b.jsonl"})
        self.assertEqual(records[0]["confidence"], "high")
        self.assertEqual(report["totals"]["exact_merged_away"], 1)
        self.assertEqual(report["totals"]["unique_pairs"], 1)
        self.assertTrue(report["totals"]["reconciles"])

    def test_richest_record_wins_when_provenance_differs(self) -> None:
        rich = map_example_bank({
            "text": "Gē sinān",
            "translation": "city",
            "translation_lang": "en",
            "provenance": [
                {"locator": "one", "confidence": "low"},
                {"locator": "two", "confidence": "low"},
            ],
        })
        poor = map_catalog(catalog_row("ge sinan", "city", "en", "high"), "b.jsonl")
        kept, stats = dedupe_exact([poor, rich])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["harari"], "Gē sinān")
        self.assertEqual(len(kept[0]["origins"]), 3)
        self.assertEqual(stats["merged_away"], 1)

    def test_language_conflict_is_reported_not_hidden(self) -> None:
        rows = [
            ("a.jsonl", catalog_row("gē", "city", "en")),
            ("b.jsonl", catalog_row("ge", "city", "de")),
        ]
        records, report = build_master(rows)
        self.assertEqual(len(records), 1)
        self.assertEqual(len(report["examples"]["lang_conflicts"]), 1)
        self.assertEqual(report["examples"]["lang_conflicts"][0]["languages"], ["de", "en"])


class ContainmentTest(unittest.TestCase):
    def test_short_pair_is_dropped_only_in_the_same_language(self) -> None:
        rows = [
            ("a.jsonl", catalog_row("gē sinān", "the language of the city", "en")),
            ("b.jsonl", catalog_row("gē", "city", "en")),
            ("c.jsonl", catalog_row("gē", "Stadt", "de")),
        ]
        records, report = build_master(rows)
        pairs = {(record["harari"], record["lang"]) for record in records}
        self.assertIn(("gē sinān", "en"), pairs)
        self.assertIn(("gē", "de"), pairs)
        self.assertNotIn(("gē", "en"), pairs)
        self.assertEqual(report["totals"]["containment_dropped"], 1)
        self.assertEqual(report["containment_by_lang"], {"en": 1})
        self.assertTrue(report["totals"]["reconciles"])

    def test_longest_survives_even_when_input_order_is_short_first(self) -> None:
        kept, stats = drop_containment([
            map_catalog(catalog_row("gē", "city", "en"), "short.jsonl"),
            map_catalog(catalog_row("gē sinān", "city language", "en"), "long.jsonl"),
        ])
        self.assertEqual([record["harari"] for record in kept], ["gē sinān"])
        self.assertEqual(stats["dropped_count"], 1)

    def test_equal_length_is_not_containment(self) -> None:
        kept, stats = drop_containment([
            map_catalog(catalog_row("gē", "city", "en"), "a.jsonl"),
            map_catalog(catalog_row("gē", "town", "en"), "b.jsonl"),
        ])
        self.assertEqual(len(kept), 2)
        self.assertEqual(stats["dropped_count"], 0)


class ReportTest(unittest.TestCase):
    def test_overlap_matrix_counts_shared_exact_keys(self) -> None:
        rows = [
            ("a.jsonl", catalog_row("gē", "city", "en")),
            ("b.jsonl", catalog_row("ge", "City", "en")),
            ("b.jsonl", catalog_row("lāl", "night", "en")),
        ]
        _, report = build_master(rows)
        self.assertEqual(report["overlap_matrix"]["a.jsonl"]["b.jsonl"], 1)
        self.assertEqual(report["overlap_matrix"]["a.jsonl"]["a.jsonl"], 1)
        self.assertEqual(report["overlap_matrix"]["b.jsonl"]["b.jsonl"], 2)
        self.assertEqual(report["biggest_overlaps"][0]["shared"], 1)

    def test_dropped_records_are_accounted_for(self) -> None:
        rows = [
            ("a.jsonl", catalog_row("gē sinān", "the language of the city", "en")),
            ("b.jsonl", catalog_row("gē", "city", "en")),
            ("c.jsonl", catalog_row("gē", "city", "en")),
        ]
        _, report = build_master(rows)
        table = report["by_origin"]
        for origin, counts in table.items():
            self.assertEqual(
                counts["mapped_records"],
                counts["kept_records_primary_origin"]
                + counts["exact_merged_away"]
                + counts["containment_dropped"],
                origin,
            )
        self.assertEqual(report["totals"]["input_rows"], 3)
        self.assertEqual(report["totals"]["unique_pairs"], 1)
        self.assertTrue(report["totals"]["reconciles"])


if __name__ == "__main__":
    unittest.main()
