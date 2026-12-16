"""Tests for multi-reference MT re-scoring (stdlib unittest).

Fixtures are inline: the mapping rule and the max-over-references aggregation
are the two behaviours that decide the reported number, so they are tested
without touching the large clean_glosses artifact or the inbox predictions.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "mt"))

import chrf  # noqa: E402  (path is set up above)
from harari_ctx.eval_multiref import (  # noqa: E402
    best_stats,
    build_reference_index,
    reference_set,
    score_run,
)


def fixture_entries() -> dict:
    return {
        "har:cat-a": {
            "senses": [
                {"definition": "Cat", "references": ["cat", "feline"]},
            ]
        },
        "har:cat-b": {
            "senses": [
                {"definition": "cat", "references": ["domestic cat"]},
            ]
        },
        "har:dog": {
            "senses": [
                {"definition": "Dog", "references": ["dog"]},
            ]
        },
        "har:empty": {
            "senses": [
                {"definition": "", "references": ["ignored"]},
            ]
        },
    }


class ReferenceMappingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.index = build_reference_index(fixture_entries())

    def test_shared_definition_takes_union_of_references(self) -> None:
        # "Cat" and "cat" normalize to the same key, so both entries contribute.
        self.assertEqual(
            self.index["cat"], ["cat", "domestic cat", "feline"]
        )

    def test_original_reference_is_kept_first(self) -> None:
        refs = reference_set("CAT", self.index)
        self.assertEqual(refs[0], "CAT")
        self.assertEqual(refs[1:], ["cat", "domestic cat", "feline"])

    def test_exact_duplicate_of_original_is_dropped(self) -> None:
        self.assertEqual(reference_set("dog", self.index), ["dog"])

    def test_unmatched_reference_keeps_only_original(self) -> None:
        self.assertEqual(reference_set("unknown", self.index), ["unknown"])

    def test_empty_definition_is_not_indexed(self) -> None:
        self.assertNotIn("", self.index)


class MaxOverReferencesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.index = build_reference_index(fixture_entries())

    def test_best_reference_wins(self) -> None:
        stats, score = best_stats("cat", ["dog", "cat"])
        self.assertEqual(score, 100.0)
        self.assertEqual(stats, chrf.chrf_stats("cat", "cat"))

    def test_tie_keeps_the_earlier_reference(self) -> None:
        stats, _ = best_stats("cat", ["cat", "cat"])
        self.assertEqual(stats, chrf.chrf_stats("cat", "cat"))

    def test_corpus_aggregates_the_winning_stats(self) -> None:
        predictions = ["feline", "dog"]
        references = ["cat", "Dog"]
        directions = ["har-en", "har-en"]
        report = score_run(predictions, references, directions, self.index)

        winner_cat = best_stats("feline", reference_set("cat", self.index))
        winner_dog = best_stats("dog", reference_set("Dog", self.index))
        expected = chrf.chrf_score(
            chrf.add_stats(winner_cat[0], winner_dog[0])
        )
        self.assertAlmostEqual(report["overall"]["chrf"], round(expected, 4))

        # The single-reference score for the same rows is strictly lower:
        # row 1 only matches "cat" through a character overlap, not exactly.
        single = chrf.corpus_chrf(predictions, references)
        self.assertGreater(report["overall"]["chrf"], single)

    def test_reference_set_distribution(self) -> None:
        report = score_run(
            predictions=["x", "x", "x", "x"],
            references=["cat", "dog", "unknown", "unknown"],
            directions=["har-en"] * 4,
            index=self.index,
        )
        sets = report["reference_sets"]
        self.assertEqual(sets["rows"], 4)
        self.assertEqual(sets["rows_without_match"], 2)
        self.assertEqual(sets["rows_with_extra_references"], 1)
        self.assertEqual(sets["size_distribution_of_matched_rows"]["1"], 1)
        self.assertEqual(sets["size_distribution_of_matched_rows"]["3+"], 1)


if __name__ == "__main__":
    unittest.main()
