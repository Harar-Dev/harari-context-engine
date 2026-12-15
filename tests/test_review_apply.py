"""Unit tests for harari_ctx.review_apply with inline fixtures.

Why inline: applying a review export is pure bookkeeping over records and
decisions. Hand-written fixtures pin the validation rules (unknown lexeme, bad
script, non-candidate form) and the merge behavior without needing the 1,188
real conflict items or a browser export.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.review_apply import apply_decisions, load_decisions


def base_doc() -> dict:
    return {
        "generated_at": "2026-12-15T20:23:22+00:00",
        "counts": {"map": 1, "review": 2},
        "records": [
            {
                "id": "s1",
                "lexeme": "ba",
                "script": "geez",
                "method": "review",
                "chosen": None,
                "runner_up": "ብ",
                "scores": [
                    {"form": "በ", "count": 1, "score": 1.5},
                    {"form": "ብ", "count": 1, "score": 0.5},
                ],
            },
            {
                "id": "s2",
                "lexeme": "ba",
                "script": "arabic",
                "method": "review",
                "chosen": None,
                "runner_up": "ب",
                "scores": [
                    {"form": "با", "count": 1, "score": 1.5},
                    {"form": "ب", "count": 1, "score": 0.5},
                ],
            },
            {
                "id": "s3",
                "lexeme": "sa",
                "script": "geez",
                "method": "map",
                "chosen": "ሰ",
                "runner_up": "ሳ",
                "scores": [
                    {"form": "ሰ", "count": 2, "score": 9.0},
                    {"form": "ሳ", "count": 1, "score": 1.0},
                ],
            },
        ],
    }


class ApplyDecisionsTest(unittest.TestCase):
    def test_valid_decision_is_applied(self):
        doc, report = apply_decisions(
            base_doc(),
            [{"lexeme": "ba", "script": "geez", "form": "በ", "reviewer_note": "map looks right"}],
            now="2026-12-15T22:00:00+00:00",
        )
        record = doc["records"][0]
        self.assertEqual(record["chosen"], "በ")
        self.assertEqual(record["method"], "human")
        self.assertEqual(record["confidence"], "reviewed")
        self.assertEqual(record["reviewer_note"], "map looks right")
        self.assertEqual(record["previous_method"], "review")
        self.assertEqual(record["reviewed_at"], "2026-12-15T22:00:00+00:00")
        self.assertEqual(len(report["applied"]), 1)
        self.assertEqual(report["rejected"], [])

    def test_unknown_lexeme_is_rejected(self):
        doc, report = apply_decisions(
            base_doc(),
            [{"lexeme": "nope", "script": "geez", "form": "በ"}],
        )
        self.assertEqual(report["applied"], [])
        self.assertEqual(len(report["rejected"]), 1)
        self.assertIn("unknown lexeme", report["rejected"][0]["reason"])
        self.assertEqual(doc["records"][0]["method"], "review")

    def test_bad_script_is_rejected(self):
        _, report = apply_decisions(
            base_doc(),
            [{"lexeme": "ba", "script": "latin", "form": "ba"}],
        )
        self.assertEqual(len(report["rejected"]), 1)
        self.assertIn("not one of", report["rejected"][0]["reason"])

    def test_non_candidate_form_is_rejected(self):
        _, report = apply_decisions(
            base_doc(),
            [{"lexeme": "ba", "script": "arabic", "form": "ليس-مرشحا"}],
        )
        self.assertEqual(len(report["rejected"]), 1)
        self.assertIn("not a candidate", report["rejected"][0]["reason"])
        self.assertEqual(report["rejected"][0]["candidates"], ["با", "ب"])

    def test_existing_methods_are_merged_not_dropped(self):
        doc, report = apply_decisions(
            base_doc(),
            [{"lexeme": "sa", "script": "geez", "form": "ሳ", "reviewer_note": "override map"}],
        )
        # The untouched review record keeps its method, the map record is human now.
        self.assertEqual(doc["records"][0]["method"], "review")
        self.assertEqual(doc["records"][1]["method"], "review")
        self.assertEqual(doc["records"][2]["method"], "human")
        self.assertEqual(doc["records"][2]["previous_method"], "map")
        self.assertEqual(doc["records"][2]["chosen"], "ሳ")
        self.assertEqual(report["applied"][0]["previous_method"], "map")
        self.assertEqual(doc["counts"], {"human": 1, "review": 2})
        self.assertEqual(doc["by_script"]["geez"], {"human": 1, "review": 1})
        self.assertEqual(doc["by_script"]["arabic"], {"review": 1})

    def test_no_decision_leaves_existing_methods_alone(self):
        doc, report = apply_decisions(base_doc(), [])
        self.assertEqual([r["method"] for r in doc["records"]], ["review", "review", "map"])
        self.assertEqual(doc["resolution"]["applied"], 0)
        self.assertEqual(report["applied"], [])

    def test_keep_unclear_does_not_resolve_the_record(self):
        doc, report = apply_decisions(
            base_doc(),
            [{"lexeme": "ba", "script": "arabic", "form": None, "reviewer_note": "sources disagree"}],
        )
        record = doc["records"][1]
        self.assertEqual(record["method"], "review")
        self.assertIsNone(record["chosen"])
        self.assertEqual(record["review_status"], "kept_unclear")
        self.assertEqual(record["reviewer_note"], "sources disagree")
        self.assertEqual(len(report["kept_unclear"]), 1)
        self.assertEqual(report["kept_unclear"][0]["reviewer_note"], "sources disagree")

    def test_duplicate_decisions_are_reported_and_last_wins(self):
        doc, report = apply_decisions(
            base_doc(),
            [
                {"line": 1, "lexeme": "ba", "script": "geez", "form": "ብ"},
                {"line": 2, "lexeme": "ba", "script": "geez", "form": "በ"},
            ],
        )
        self.assertEqual(doc["records"][0]["chosen"], "በ")
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(report["duplicates"][0]["previous_line"], 1)

    def test_input_document_is_not_mutated(self):
        original = base_doc()
        apply_decisions(original, [{"lexeme": "ba", "script": "geez", "form": "በ"}])
        self.assertEqual(original["records"][0]["method"], "review")
        self.assertIsNone(original["records"][0]["chosen"])


class LoadDecisionsTest(unittest.TestCase):
    def test_bad_lines_are_reported_and_good_lines_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decisions.jsonl"
            path.write_text(
                "\n".join(
                    [
                        json.dumps({"lexeme": "ba", "script": "geez", "form": "በ", "reviewer_note": ""}),
                        "{not json",
                        json.dumps(["not", "an", "object"]),
                        json.dumps({"lexeme": "ba", "script": "arabic", "form": "با", "reviewer_note": "ok"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            decisions, errors = load_decisions(path)
        self.assertEqual(len(decisions), 2)
        self.assertEqual([d["line"] for d in decisions], [1, 4])
        self.assertEqual(len(errors), 2)
        self.assertEqual(errors[0]["line"], 2)
        self.assertEqual(errors[1]["line"], 3)


if __name__ == "__main__":
    unittest.main()
