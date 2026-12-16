"""Unit tests for the lexical retrieval baseline.

The fixtures are inline and tiny on purpose: each one isolates one rung of
the lookup ladder or one branch of the hit rule, so a failure names the
behavior that broke instead of pointing at the 19k-lexeme index.
"""
from __future__ import annotations

import unittest

from harari_ctx.retrieval import LexiconIndex, _gloss_tokens, evaluate, hit


def _lexeme(*, latin=None, geez=None, arabic=None, glosses=(), variants=()) -> dict:
    scripts = {}
    if latin:
        scripts["latin"] = [{"form": latin}]
    if geez:
        scripts["geez"] = [{"form": geez}]
    if arabic:
        scripts["arabic"] = [{"form": arabic}]
    senses = [
        {
            "canonical_gloss": gloss,
            "variants": [{"gloss": v} for v in variants] if i == 0 else [],
        }
        for i, gloss in enumerate(glosses)
    ]
    return {"scripts": scripts, "senses": senses}


LEXEMES = {
    "sherif": _lexeme(latin="sherif", glosses=["honor"], variants=["dignity"]),
    "habari": _lexeme(latin="ḥabari", geez="ሐበሪ", arabic="هبري", glosses=["blossom"]),
    "habari2": _lexeme(geez="ሐበሪ", glosses=["news", "report"]),
    "sab": _lexeme(latin="sab", geez="ሰብ", glosses=["people"]),
}


class LadderTest(unittest.TestCase):
    def setUp(self):
        self.index = LexiconIndex(LEXEMES)

    def test_exact_normalized_match(self):
        result = self.index.lookup("sherif")
        self.assertEqual(result[0]["rung"], "exact")
        self.assertEqual(result[0]["lexeme"], "sherif")

    def test_canonical_transliteration_match(self):
        # normalize("šerif") = "serif" is not indexed, but to_canonical()
        # unifies it with the stored "sherif".
        result = self.index.lookup("šerif")
        self.assertEqual(result[0]["rung"], "transliteration")
        self.assertEqual(result[0]["lexeme"], "sherif")

    def test_script_form_match_geez_and_arabic(self):
        for form in ("ሐበሪ", "هبري"):
            with self.subTest(form=form):
                result = self.index.lookup(form)
                self.assertEqual(result[0]["rung"], "script")
                self.assertIn("habari", [c["lexeme"] for c in result])

    def test_parenthetical_variant_is_expanded(self):
        result = self.index.lookup("ሐበ (ሐበሪ)")
        self.assertTrue(result)
        self.assertIn("habari", [c["lexeme"] for c in result])

    def test_bounded_edit_distance(self):
        result = self.index.lookup("habar")
        self.assertEqual(result[0]["rung"], "edit-distance")
        self.assertEqual(result[0]["lexeme"], "habari")

    def test_edit_budget_is_zero_for_short_forms(self):
        # "sax" is 3 chars: no edits allowed, and it is not an exact key.
        self.assertEqual(self.index.lookup("sax"), [])

    def test_no_match_returns_empty(self):
        self.assertEqual(self.index.lookup("zzzz"), [])
        self.assertEqual(self.index.lookup(""), [])

    def test_k_limits_homographs(self):
        self.assertEqual(len(self.index.lookup("ሐበሪ", k=1)), 1)
        self.assertEqual(len(self.index.lookup("ሐበሪ", k=5)), 2)

    def test_candidates_only_use_lexicon_glosses(self):
        for candidate in self.index.lookup("ሐበሪ", k=5):
            allowed = self.index.gloss_tokens[candidate["lexeme"]]
            self.assertTrue(set(candidate["gloss_tokens"]) <= allowed)


class HitRuleTest(unittest.TestCase):
    def test_normalization_drops_case_diacritics_punctuation_articles(self):
        self.assertEqual(_gloss_tokens("The Ṭāhir, pure!"), {"tahir", "pure"})

    def test_overlap_is_a_hit(self):
        self.assertTrue(hit({"house", "big"}, {"house"}))
        self.assertTrue(hit({"መታወር"}, {"መታወር", "ሌላ"}))

    def test_disjoint_or_empty_is_a_miss(self):
        self.assertFalse(hit({"house"}, {"tree"}))
        self.assertFalse(hit(set(), {"tree"}))
        self.assertFalse(hit({"house"}, set()))


class EvaluateTest(unittest.TestCase):
    def test_coverage_and_hits_are_counted_honestly(self):
        index = LexiconIndex(LEXEMES)
        rows = [
            ("ሰብ", "people", "har-am"),  # covered, top-1 hit
            ("ሰብ", "tree", "har-am"),  # covered, no hit
            ("zzzz", "people", "har-am"),  # not covered: a miss
        ]
        report = evaluate(index, rows, {}, k=5)["scores"]["ALL"]
        self.assertAlmostEqual(report["coverage"], 2 / 3, places=4)
        self.assertAlmostEqual(report["top1"], 1 / 3, places=4)
        self.assertAlmostEqual(report["top5"], 1 / 3, places=4)

    def test_reference_atomic_glosses_extend_the_reference_set(self):
        index = LexiconIndex(LEXEMES)
        rows = [("ሰብ", "crowd", "har-am")]
        # "crowd" alone does not overlap the candidate "people"; the atomic
        # reference for that definition does.
        plain = evaluate(index, rows, {}, k=5)["scores"]["ALL"]
        extended = evaluate(index, rows, {"crowd": ["people"]}, k=5)["scores"]["ALL"]
        self.assertEqual(plain["top1"], 0.0)
        self.assertEqual(extended["top1"], 1.0)


if __name__ == "__main__":
    unittest.main()
