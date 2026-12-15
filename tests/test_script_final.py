"""Unit tests for harari_ctx.script_final with inline fixtures.

Why inline: the real run needs the 1,188 items plus the TECkit maps, the
derivation tables and the fidel lexicon, but the scoring and the margin rule
are pure functions over a handful of candidates. Hand-written fixtures pin the
weight ordering and the review rule without touching external files.
"""
from __future__ import annotations

import unittest

from harari_ctx.script_final import (
    REVIEW_MARGIN,
    WEIGHTS,
    arabic_skeleton,
    decide,
    geez_expected_skeleton,
    latin_expected_skeleton,
    score_candidates,
    strip_initial_glottal,
)

GEEZ_ITEM = {
    "id": "s1",
    "lexeme": "ba",
    "script": "geez",
    "headwords": ["ba"],
    "candidates": ["በ", "ብ"],
    "counts": [1, 1],
}

ARAB_ITEM = {
    "id": "s2",
    "lexeme": "ba",
    "script": "arabic",
    "headwords": ["ba"],
    "candidates": ["با", "ب"],
    "counts": [1, 1],
}


class SkeletonHelpersTest(unittest.TestCase):
    def test_arabic_skeleton_drops_matres(self):
        self.assertEqual(arabic_skeleton("بَاب"), "بب")
        self.assertEqual(arabic_skeleton("ابو"), "ب")

    def test_initial_glottal_carrier_is_optional(self):
        self.assertEqual(strip_initial_glottal("አበለ"), "በለ")
        self.assertEqual(strip_initial_glottal("በለ"), "በለ")

    def test_latin_skeleton_uses_confident_consonants_only(self):
        table = {
            "b": {"correspondences": [{"arabic": "ب", "share": 0.99}]},
            "a": {"correspondences": [{"arabic": "ا", "share": 0.99}]},
            "x": {"correspondences": [{"arabic": "ك", "share": 0.40}]},
        }
        # Vowels are skipped; a low-share consonant makes the prediction unusable.
        self.assertEqual(latin_expected_skeleton("ba", table), "ب")
        self.assertIsNone(latin_expected_skeleton("bax", table))

    def test_geez_skeleton_reads_the_consonant_row(self):
        table = {
            "ለ": {"correspondences": [{"arabic": "ل", "share": 0.99}]},
            "በ": {"correspondences": [{"arabic": "ب", "share": 0.99}]},
        }
        self.assertEqual(geez_expected_skeleton("በለ", table), "بل")
        self.assertIsNone(geez_expected_skeleton("በሐ", table))


class ScoreCandidatesTest(unittest.TestCase):
    def test_each_component_has_its_documented_weight(self):
        rows = score_candidates(
            GEEZ_ITEM,
            map_forms={"በ"},
            fidel_kinds={"ብ": "substring"},
            pass_forms=("ብ", None),
        )
        by_form = {row["form"]: row for row in rows}
        self.assertEqual(
            by_form["በ"]["components"],
            {"map": WEIGHTS["map"], "count": WEIGHTS["count"]},
        )
        self.assertEqual(
            by_form["ብ"]["components"],
            {
                "fidel_substring": WEIGHTS["fidel_substring"],
                "count": WEIGHTS["count"],
                "pass": WEIGHTS["pass"],
            },
        )

    def test_only_candidates_are_scored(self):
        rows = score_candidates(GEEZ_ITEM, map_forms={"not-a-candidate"})
        self.assertEqual([row["form"] for row in rows], GEEZ_ITEM["candidates"])

    def test_two_pass_votes_stack(self):
        rows = score_candidates(GEEZ_ITEM, pass_forms=("በ", "በ"))
        by_form = {row["form"]: row for row in rows}
        self.assertEqual(by_form["በ"]["components"]["pass"], 2 * WEIGHTS["pass"])

    def test_derivation_is_counted_once_per_candidate(self):
        rows = score_candidates(
            ARAB_ITEM, derivation_forms={"با", "ب"}
        )
        self.assertTrue(all(row["components"]["derivation"] == WEIGHTS["derivation"] for row in rows))


class MarginRuleTest(unittest.TestCase):
    def test_map_match_beats_two_agreeing_passes(self):
        rows = score_candidates(
            GEEZ_ITEM, map_forms={"በ"}, pass_forms=("ብ", "ብ")
        )
        result = decide(rows, pass1_form="ብ", pass2_form="ብ")
        self.assertEqual(result["chosen"], "በ")
        self.assertEqual(result["method"], "map")
        self.assertGreaterEqual(result["margin"], REVIEW_MARGIN)

    def test_two_agreeing_passes_alone_stay_in_review(self):
        rows = score_candidates(GEEZ_ITEM, pass_forms=("በ", "በ"))
        result = decide(rows, pass1_form="በ", pass2_form="በ")
        self.assertIsNone(result["chosen"])
        self.assertEqual(result["method"], "review")
        self.assertLess(result["margin"], REVIEW_MARGIN)

    def test_map_and_derivation_disagreeing_is_review(self):
        rows = score_candidates(
            ARAB_ITEM, map_forms={"با"}, derivation_forms={"ب"}
        )
        result = decide(rows)
        self.assertIsNone(result["chosen"])
        self.assertEqual(result["margin"], WEIGHTS["map"] - WEIGHTS["derivation"])

    def test_tied_candidates_are_review(self):
        rows = score_candidates(GEEZ_ITEM)
        result = decide(rows)
        self.assertIsNone(result["chosen"])
        self.assertEqual(result["margin"], 0)

    def test_derivation_alone_is_a_scored_final(self):
        rows = score_candidates(ARAB_ITEM, derivation_forms={"با"})
        result = decide(rows)
        self.assertEqual(result["chosen"], "با")
        self.assertEqual(result["method"], "scored")

    def test_agreed_passes_plus_fidel_can_be_agreed(self):
        rows = score_candidates(
            GEEZ_ITEM,
            fidel_kinds={"በ": "exact"},
            pass_forms=("በ", "በ"),
        )
        result = decide(rows, pass1_form="በ", pass2_form="በ")
        self.assertEqual(result["chosen"], "በ")
        self.assertEqual(result["method"], "agreed")

    def test_review_never_returns_a_form(self):
        rows = score_candidates(GEEZ_ITEM)
        result = decide(rows)
        self.assertIsNone(result["chosen"])
        self.assertIn(result["method"], {"review"})


if __name__ == "__main__":
    unittest.main()
