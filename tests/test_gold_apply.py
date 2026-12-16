"""Unit tests for harari_ctx.gold_apply with inline fixtures.

Why inline: applying a gold-sample export is pure bookkeeping over a lexicon
and a list of human verdicts. Hand-written fixtures pin the validation rules
(unknown lexeme, bad verdict, lexeme outside the sample, non-string optional
fields) and the summary counts without needing the real 19,131-lexeme lexicon or
a browser export.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.gold_apply import apply_verdicts, load_verdicts


def lexemes() -> dict:
    return {
        "ba": {"sources": ["Gey Sinan Harari dictionary", "Leslau 1963, Harari dictionary"]},
        "sa": {"sources": ["Leslau 1963, Harari dictionary"]},
        "no": {"sources": ["vision"]},
    }


SAMPLE = ["ba", "sa"]
CONCORDANCE = {"ba": 5, "sa": 1, "no": 0}


class ApplyVerdictsTest(unittest.TestCase):
    def test_valid_file_is_applied(self):
        records, report = apply_verdicts(
            [
                {"line": 1, "lexeme": "sa", "verdict": "partial", "corrected_gloss": " to sit ", "note": None},
                {"line": 2, "lexeme": "ba", "verdict": "correct", "corrected_gloss": "", "note": "clear"},
            ],
            lexemes(),
            sample=SAMPLE,
            concordance=CONCORDANCE,
            now="2026-12-16T12:00:00+00:00",
        )
        # Output follows the sample order, not the export order.
        self.assertEqual([row["lexeme"] for row in records], ["ba", "sa"])
        self.assertEqual(records[0], {"lexeme": "ba", "verdict": "correct", "corrected_gloss": None, "note": "clear"})
        self.assertEqual(records[1], {"lexeme": "sa", "verdict": "partial", "corrected_gloss": "to sit", "note": None})
        self.assertEqual(report["rejected"], [])
        self.assertEqual(report["duplicates"], [])

    def test_unknown_lexeme_is_rejected(self):
        records, report = apply_verdicts(
            [{"line": 1, "lexeme": "nope", "verdict": "correct"}],
            lexemes(),
            sample=SAMPLE,
        )
        self.assertEqual(records, [])
        self.assertEqual(len(report["rejected"]), 1)
        self.assertIn("unknown lexeme", report["rejected"][0]["reason"])

    def test_bad_verdict_is_rejected(self):
        records, report = apply_verdicts(
            [{"line": 1, "lexeme": "ba", "verdict": "maybe"}],
            lexemes(),
            sample=SAMPLE,
        )
        self.assertEqual(records, [])
        self.assertEqual(len(report["rejected"]), 1)
        self.assertIn("is not one of", report["rejected"][0]["reason"])

    def test_lexeme_outside_the_sample_is_rejected(self):
        records, report = apply_verdicts(
            [{"line": 1, "lexeme": "no", "verdict": "correct"}],
            lexemes(),
            sample=SAMPLE,
        )
        self.assertEqual(records, [])
        self.assertIn("not in the gold sample", report["rejected"][0]["reason"])

    def test_non_string_optional_field_is_rejected(self):
        records, report = apply_verdicts(
            [{"line": 1, "lexeme": "ba", "verdict": "correct", "note": ["not", "a", "string"]}],
            lexemes(),
            sample=SAMPLE,
        )
        self.assertEqual(records, [])
        self.assertIn("note must be a string or null", report["rejected"][0]["reason"])

    def test_summary_counts(self):
        _, report = apply_verdicts(
            [
                {"line": 1, "lexeme": "ba", "verdict": "correct"},
                {"line": 2, "lexeme": "sa", "verdict": "incorrect", "note": "wrong sense"},
            ],
            lexemes(),
            sample=SAMPLE,
            concordance=CONCORDANCE,
        )
        summary = report["summary"]
        self.assertEqual(summary["applied"], 2)
        self.assertEqual(summary["by_verdict"], {"correct": 1, "partial": 0, "incorrect": 1})
        # ba attests two sources, sa one - Leslau is counted twice on purpose.
        self.assertEqual(summary["by_source"]["Leslau 1963, Harari dictionary"]["total"], 2)
        self.assertEqual(summary["by_source"]["Gey Sinan Harari dictionary"]["correct"], 1)
        self.assertEqual(summary["by_concordance_bucket"]["attested"]["total"], 1)
        self.assertEqual(summary["by_concordance_bucket"]["weakly_attested"]["incorrect"], 1)

    def test_duplicate_verdicts_are_reported_and_last_wins(self):
        records, report = apply_verdicts(
            [
                {"line": 1, "lexeme": "ba", "verdict": "incorrect"},
                {"line": 2, "lexeme": "ba", "verdict": "correct"},
            ],
            lexemes(),
            sample=SAMPLE,
        )
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["verdict"], "correct")
        self.assertEqual(report["duplicates"][0]["previous_line"], 1)


class LoadVerdictsTest(unittest.TestCase):
    def test_bad_lines_are_reported_and_good_lines_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "verdicts.jsonl"
            path.write_text(
                "\n".join(
                    [
                        json.dumps({"lexeme": "ba", "verdict": "correct"}),
                        "{not json",
                        json.dumps(["not", "an", "object"]),
                        json.dumps({"lexeme": "sa", "verdict": "partial"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            rows, errors = load_verdicts(path)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["line"] for row in rows], [1, 4])
        self.assertEqual([error["line"] for error in errors], [2, 3])


if __name__ == "__main__":
    unittest.main()
