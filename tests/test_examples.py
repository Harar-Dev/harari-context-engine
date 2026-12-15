"""Tests for the attested example bank (stdlib unittest)."""
from __future__ import annotations

import unittest

from harari_ctx.examples import (
    LexemeMatcher,
    build_example_bank,
    canonical_text,
    classify,
    deduplicate,
    extract_dataset_examples,
    extract_examples,
    extract_parallel_examples,
    tokenize,
    translation_language,
)


class TextHelpersTest(unittest.TestCase):
    def test_tokenize_keeps_clitics_and_apostrophes(self) -> None:
        self.assertEqual(
            tokenize("yirgābgi-ma yōlāl, gē usuʼ!"),
            ["yirgābgi-ma", "yōlāl", "gē", "usuʼ"],
        )

    def test_canonical_text_unifies_notation(self) -> None:
        self.assertEqual(canonical_text("baʾara"), canonical_text("ba'ara"))
        self.assertEqual(canonical_text("  gē   usuʼ "), "gē usuʼ")

    def test_translation_language(self) -> None:
        self.assertEqual(translation_language("he eats"), "en")
        self.assertEqual(translation_language("ይበላል"), "am")
        self.assertEqual(translation_language("يأكل"), "other")
        self.assertEqual(translation_language(""), "unknown")
        # A declared language wins over the script guess.
        self.assertEqual(translation_language("hello", "am"), "am")


class ClassificationTest(unittest.TestCase):
    def test_form_based_classes(self) -> None:
        self.assertEqual(classify("bāya"), "word")
        self.assertEqual(classify("ṭil bāya"), "phrase")
        self.assertEqual(classify("yirgābgi-ma yōlāl"), "phrase")
        self.assertEqual(classify("one two three four five six"), "sentence")
        self.assertEqual(classify("what?"), "sentence")
        self.assertEqual(classify("   "), "unknown")

    def test_idiom_and_proverb_need_an_explicit_hint(self) -> None:
        self.assertEqual(classify("ṭil bāya", ["idiom"]), "idiom")
        self.assertEqual(classify("ṭil bāya", ["proverb"]), "proverb")
        self.assertEqual(classify("ṭil bāya"), "phrase")


class ExtractionTest(unittest.TestCase):
    def test_dataset_shapes_and_key_aliases(self) -> None:
        entries = [{
            "id": "har:test",
            "headword": "bāya",
            "source": {"label": "Test source", "page": 12, "method": "imported"},
            "senses": [{
                "definition": "x",
                "examples": [
                    {"type": "phrase", "text": "ṭil bāya",
                     "translation": "be quiet",
                     "literal_translation": "be silent"},
                    {"type": "phrase", "text": "gārā abāt",
                     "translation": "compound", "literal": "house and yard"},
                    {"type": "phrase", "text": "no gloss"},
                    {"type": "phrase", "text": "   ", "translation": "empty"},
                ],
            }],
        }]
        raw, skipped = extract_dataset_examples(entries)
        self.assertEqual(len(raw), 3)
        self.assertEqual(skipped["empty_text"], 1)
        self.assertEqual(raw[0]["provenance"][0]["entry_id"], "har:test")
        self.assertEqual(raw[0]["provenance"][0]["page"], 12)
        self.assertEqual(raw[1]["literal_translation"], "house and yard")
        self.assertIsNone(raw[2]["translation"])
        self.assertEqual(raw[2]["translation_lang"], "unknown")

    def test_parallel_pair_shape(self) -> None:
        rows = [
            {"harari": "gārā abāt", "parallel": "house and yard", "lang": "en",
             "source": "text/test.txt", "locator": "line 1",
             "confidence": "high"},
            {"harari": "", "parallel": "x", "lang": "en"},
        ]
        raw, skipped = extract_parallel_examples(rows)
        self.assertEqual(len(raw), 1)
        self.assertEqual(skipped["empty_text"], 1)
        self.assertEqual(raw[0]["translation_lang"], "en")
        self.assertEqual(raw[0]["provenance"][0]["kind"], "parallel_pair")
        self.assertEqual(raw[0]["provenance"][0]["locator"], "line 1")


class DedupeTest(unittest.TestCase):
    def test_same_canonical_text_merges_and_keeps_the_richest(self) -> None:
        entries = [{
            "id": "har:a",
            "headword": "gē usuʼ",
            "source": {"label": "Test source", "page": 1, "method": "imported"},
            "senses": [{"examples": [
                {"type": "phrase", "text": "gē usuʼ"},
                {"type": "phrase", "text": "gē usuʾ",
                 "translation": "a Harari"},
            ]}],
        }]
        rows = [{
            "harari": "gē usuʼ", "parallel": "inhabitant of Harar",
            "lang": "en", "source": "text/test.txt", "locator": "line 1",
            "confidence": "high",
        }]
        raw, _ = extract_examples(entries, rows)
        records = deduplicate(raw, LexemeMatcher(["gē usuʼ"]))
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["duplicate_count"], 3)
        self.assertEqual(len(record["provenance"]), 3)
        self.assertEqual(len(record["translations"]), 2)
        self.assertIsNotNone(record["translation"])
        self.assertEqual(len(record["variants"]), 2)
        self.assertEqual(record["lexemes"], ["gē usuʼ"])

    def test_bank_report_counts(self) -> None:
        entries = [{
            "id": "har:a",
            "headword": "bāya",
            "source": {"label": "Test source", "method": "imported"},
            "senses": [{"examples": [
                {"type": "phrase", "text": "bāya",
                 "translation": "to say"},
            ]}],
        }]
        rows = [
            {"harari": "bāya", "parallel": "to say", "lang": "en",
             "source": "text/test.txt", "locator": "line 1",
             "confidence": "high"},
        ]
        records, report = build_example_bank(entries, rows, ["bāya"])
        self.assertEqual(len(records), 1)
        self.assertEqual(report["totals"]["raw_examples"], 2)
        self.assertEqual(report["totals"]["unique_examples"], 1)
        self.assertEqual(report["totals"]["duplicates_collapsed"], 1)
        self.assertEqual(report["by_type"]["word"]["total"], 1)


class LexemeMatcherTest(unittest.TestCase):
    def test_longest_match_wins(self) -> None:
        matcher = LexemeMatcher(["bāya", "ṭil bāya", "gārā abāt", "abāt"])
        self.assertEqual(matcher.match("ṭil bāya zāf"), ["ṭil bāya"])
        self.assertEqual(matcher.match("gārā abāt"), ["gārā abāt"])
        self.assertEqual(matcher.match("bāya"), ["bāya"])

    def test_diacritics_are_ignored(self) -> None:
        matcher = LexemeMatcher(["ṭil bāya"])
        self.assertEqual(matcher.match("til baya"), ["ṭil bāya"])


if __name__ == "__main__":
    unittest.main()
