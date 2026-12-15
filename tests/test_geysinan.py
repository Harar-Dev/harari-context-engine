"""Unit tests for harari_ctx.geysinan with small inline fixtures.

Why inline: the real Gey Sinan CSVs and the merged dataset are committed data
that may change; the diff and the gold-test comparison are exercised on
hand-written rows so the suite stays hermetic and pins the logic, not the data.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.geysinan import (
    diff_dictionary,
    evaluate_script,
    loose_key,
    read_csv,
    write_missing,
)
from harari_ctx.scripts import MappedForm, ScriptMapping


def _mapping(table: dict[str, dict[str, str]], max_key_len: int = 2) -> ScriptMapping:
    return ScriptMapping(
        {
            latin: {script: MappedForm(text, ("fixture:1",)) for script, text in forms.items()}
            for latin, forms in table.items()
        },
        max_key_len,
    )


def _entry(headword: str, label: str = "other source") -> dict:
    return {"headword": headword, "source": {"label": label}}


GEYSINAN = "Gey Sinan Harari dictionary (rmzi/gey-sinan, GitHub)"


class LooseKeyTest(unittest.TestCase):
    def test_punctuation_stands_for_glottal_marks(self):
        # The CSV writes ʾ as ?/' and ʿ as %, the dataset as ʾ/ʿ.
        self.assertEqual(loose_key("a%a'ib"), loose_key("aʾa'ib"))
        self.assertEqual(loose_key("axxa?"), loose_key("axxaʾ"))


class DiffTest(unittest.TestCase):
    def test_missing_and_dataset_only_directions(self):
        csv_rows = [
            {"harari_latin": "axxa?", "english": "now", "category": "adverb"},
            {"harari_latin": "inigdy", "english": "eyelash", "category": "noun"},
            {"harari_latin": "zem", "english": "how", "category": "adv"},
        ]
        entries = [
            _entry("axxā", GEYSINAN),  # same word, another convention
            _entry("zem", GEYSINAN),
            _entry("koot", GEYSINAN),  # dataset-only within the Gey Sinan source
            _entry("unrelated", "Leslau 1963"),
        ]
        diff = diff_dictionary(csv_rows, entries)
        self.assertEqual(diff["csv_rows"], 3)
        self.assertEqual(diff["missing_from_dataset"], 2)
        self.assertEqual(diff["missing_with_loose_counterpart"], 1)
        self.assertEqual(diff["missing_without_any_counterpart"], 1)
        # Strict matching counts convention differences in both directions:
        # 'axxa?' is missing and 'axxā' is dataset-only, although they are the
        # same word once punctuation is ignored.
        self.assertEqual(diff["dataset_only_geysinan"], 2)
        self.assertEqual(diff["dataset_only_headwords"], ["axxā", "koot"])
        self.assertEqual(
            [item["headword"] for item in diff["missing"]], ["axxa?", "inigdy"]
        )

    def test_dataset_only_ignores_other_sources(self):
        diff = diff_dictionary([], [_entry("zem", GEYSINAN), _entry("other", "Glosbe")])
        self.assertEqual(diff["dataset_only_headwords"], ["zem"])
        self.assertEqual(diff["missing_from_dataset"], 0)


class ReadCsvTest(unittest.TestCase):
    def test_section_marker_rows_are_dropped(self):
        text = (
            "id,harari_latin,harari_ethiopic,harari_arabic,english\n"
            "# GREETINGS,,,,\n"
            "phr-1,salaam,ሰላም,سلام,peace\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "phrases.csv"
            path.write_text(text, encoding="utf-8")
            rows = read_csv(path)
        self.assertEqual([row["id"] for row in rows], ["phr-1"])

    def test_dictionary_csv_without_id_column_keeps_every_row(self):
        text = "harari_latin,english,category,notes\nzem,how,adv,\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dict.csv"
            path.write_text(text, encoding="utf-8")
            rows = read_csv(path)
        self.assertEqual(len(rows), 1)


class GoldTestTest(unittest.TestCase):
    def _phrase(self, latin: str, ethiopic: str = "", arabic: str = "") -> dict:
        return {
            "id": "phr-x",
            "harari_latin": latin,
            "harari_ethiopic": ethiopic,
            "harari_arabic": arabic,
        }

    def test_exact_and_normalized_are_separate_measures(self):
        mapping = _mapping({"ha": {"geez": "ሐ"}, "ba": {"geez": "ባ"}, "na": {"geez": "ና"}})
        phrases = [
            self._phrase("ha", "ሐ"),  # exact
            self._phrase("ba", "በ\u135e"),  # same after vowel-length normalization
            self._phrase("na", "ነ"),  # vowel order differs: a real failure
            self._phrase("ha"),  # no reference: not tested
        ]
        stats = evaluate_script(mapping, phrases, "geez")
        self.assertEqual(stats["phrases_with_reference"], 3)
        self.assertEqual(stats["fully_mapped"], 3)
        self.assertEqual(stats["exact"], 1)
        self.assertEqual(stats["normalized"], 2)
        self.assertEqual(stats["failure_count"], 1)
        self.assertEqual(stats["failures"][0]["latin"], "na")
        self.assertAlmostEqual(stats["normalized_rate"], 0.6667)

    def test_unmappable_phrase_still_counts_as_tested(self):
        mapping = _mapping({"ha": {"geez": "ሐ"}})
        stats = evaluate_script(mapping, [self._phrase("salaam", arabic="سلام")], "arabic")
        self.assertEqual(stats["phrases_with_reference"], 1)
        self.assertEqual(stats["fully_mapped"], 0)
        self.assertEqual(stats["exact"], 0)
        self.assertEqual(stats["normalized"], 0)
        self.assertEqual(stats["failure_count"], 1)
        self.assertTrue(stats["failures"][0]["misses"])


class WriteMissingTest(unittest.TestCase):
    def test_header_record_then_plain_records(self):
        diff = {
            "missing_from_dataset": 1,
            "missing_with_loose_counterpart": 0,
            "missing_without_any_counterpart": 1,
            "missing": [{"headword": "inigdy", "english": "eyelash", "category": "noun"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.jsonl"
            write_missing(path, diff, "deadbeef")
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertIn("_header", records[0])
        self.assertEqual(records[0]["_csv_sha256"], "deadbeef")
        self.assertEqual(
            records[1], {"headword": "inigdy", "english": "eyelash", "category": "noun"}
        )


if __name__ == "__main__":
    unittest.main()
