"""Unit tests for harari_ctx.script_crosscheck with inline fixtures.

Why inline: the real passes are 1188 JSONL records over a 31k-entry corpus, but
the comparison logic only needs a handful of records to exercise agreement,
flips, rejection and the high/review consolidation.
"""
from __future__ import annotations

import unittest

from harari_ctx.script_crosscheck import (
    build_report,
    compare_passes,
    consolidate,
    validate_choices,
)

ITEMS = [
    {"id": "s1", "lexeme": "a", "script": "geez", "candidates": ["በ", "ብ"]},
    {"id": "s2", "lexeme": "b", "script": "arabic", "candidates": ["اب", "ابو"]},
    {"id": "s3", "lexeme": "c", "script": "geez", "candidates": ["ሀ", "ሐ"]},
]

PASS1 = [
    {"id": "s1", "form": "በ", "evidence": "first geez"},
    {"id": "s2", "form": "اب", "evidence": "first arabic"},
    {"id": "s3", "form": "ሀ", "evidence": "first ha"},
]

PASS2 = [
    {"id": "s1", "form": "በ", "evidence": "second geez"},
    {"id": "s2", "form": "ابو", "evidence": "second arabic"},
    {"id": "s3", "form": "ሀ", "evidence": "second ha"},
]


class ValidateChoicesTest(unittest.TestCase):
    def test_valid_records_are_indexed_by_id(self):
        result = validate_choices(ITEMS, PASS1, "pass1")
        self.assertEqual(result["unique_ids"], 3)
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["by_id"]["s1"]["form"], "በ")

    def test_duplicate_id_is_kept_once_and_reported(self):
        records = [
            {"id": "s1", "form": "በ"},
            {"id": "s1", "form": "ብ"},
        ]
        result = validate_choices(ITEMS, records, "pass1")
        self.assertEqual(result["duplicate_ids"], ["s1"])
        self.assertEqual(result["unique_ids"], 1)
        self.assertEqual(result["by_id"]["s1"]["form"], "በ")

    def test_unknown_id_is_rejected(self):
        result = validate_choices(ITEMS, [{"id": "nope", "form": "በ"}], "pass1")
        self.assertEqual(result["unknown_ids"], ["nope"])
        self.assertEqual(result["unique_ids"], 0)

    def test_form_outside_candidates_is_rejected(self):
        result = validate_choices(ITEMS, [{"id": "s1", "form": "x"}], "pass1")
        self.assertEqual(len(result["invalid_forms"]), 1)
        self.assertEqual(result["invalid_forms"][0]["id"], "s1")
        self.assertNotIn("s1", result["by_id"])

    def test_missing_ids_are_listed(self):
        result = validate_choices(ITEMS, PASS1[:1], "pass1")
        self.assertEqual(result["missing"], ["s2", "s3"])

    def test_absent_evidence_becomes_empty_string(self):
        result = validate_choices(ITEMS, [{"id": "s1", "form": "በ"}], "pass1")
        self.assertEqual(result["by_id"]["s1"]["evidence"], "")


class ComparePassesTest(unittest.TestCase):
    def setUp(self):
        self.pass1 = validate_choices(ITEMS, PASS1, "pass1")["by_id"]
        self.pass2 = validate_choices(ITEMS, PASS2, "pass2")["by_id"]

    def test_overall_and_per_script_rates(self):
        result = compare_passes(ITEMS, self.pass1, self.pass2)
        self.assertEqual(result["overall"]["compared"], 3)
        self.assertEqual(result["overall"]["agree"], 2)
        self.assertEqual(result["overall"]["flips"], 1)
        self.assertEqual(result["by_script"]["geez"]["agree"], 2)
        self.assertEqual(result["by_script"]["arabic"]["agree"], 0)

    def test_flip_keeps_both_forms_and_evidences(self):
        result = compare_passes(ITEMS, self.pass1, self.pass2)
        self.assertEqual(len(result["flips"]), 1)
        flip = result["flips"][0]
        self.assertEqual(flip["id"], "s2")
        self.assertEqual(flip["pass1"]["form"], "اب")
        self.assertEqual(flip["pass2"]["form"], "ابو")
        self.assertEqual(flip["pass1"]["evidence"], "first arabic")
        self.assertEqual(flip["pass2"]["evidence"], "second arabic")

    def test_missing_side_is_not_compared(self):
        partial = {"s1": self.pass2["s1"]}
        result = compare_passes(ITEMS, self.pass1, partial)
        self.assertEqual(result["overall"]["compared"], 1)
        self.assertIsNone(compare_passes(ITEMS, {}, {})["overall"]["agreement_rate"])


class ConsolidateTest(unittest.TestCase):
    def setUp(self):
        self.pass1 = validate_choices(ITEMS, PASS1, "pass1")["by_id"]
        self.pass2 = validate_choices(ITEMS, PASS2, "pass2")["by_id"]

    def test_high_only_when_both_passes_agree(self):
        result = consolidate(ITEMS, self.pass1, self.pass2)
        self.assertEqual(result["counts"], {"high": 2, "review": 1})
        by_id = {record["id"]: record for record in result["records"]}
        self.assertEqual(by_id["s1"]["confidence"], "high")
        self.assertEqual(by_id["s1"]["form"], "በ")
        self.assertEqual(by_id["s2"]["confidence"], "review")
        self.assertIsNone(by_id["s2"]["form"])
        self.assertEqual(by_id["s2"]["pass1_form"], "اب")
        self.assertEqual(by_id["s2"]["pass2_form"], "ابو")

    def test_missing_second_pass_is_review(self):
        result = consolidate(ITEMS, self.pass1, {"s1": self.pass2["s1"]})
        by_id = {record["id"]: record for record in result["records"]}
        self.assertEqual(by_id["s2"]["confidence"], "review")
        self.assertEqual(by_id["s3"]["confidence"], "review")

    def test_by_script_counts(self):
        result = consolidate(ITEMS, self.pass1, self.pass2)
        self.assertEqual(result["by_script"]["geez"], {"high": 2})
        self.assertEqual(result["by_script"]["arabic"], {"review": 1})


class BuildReportTest(unittest.TestCase):
    def test_report_has_counts_agreement_and_consolidated_view(self):
        first = validate_choices(ITEMS, PASS1, "pass1")
        second = validate_choices(ITEMS, PASS2, "pass2")
        report = build_report(ITEMS, first, second, meta={"pass1": "a", "pass2": "b"})
        self.assertEqual(report["counts"]["items"], 3)
        self.assertEqual(report["counts"]["pass1_valid"], 3)
        self.assertEqual(report["agreement"]["overall"]["agree"], 2)
        self.assertEqual(report["consolidated"]["counts"], {"high": 2, "review": 1})
        # The per-id maps stay out of the serialized validation summary.
        self.assertNotIn("by_id", report["validation"]["pass1"])


if __name__ == "__main__":
    unittest.main()
