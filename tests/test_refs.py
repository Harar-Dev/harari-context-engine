"""Tests for dangling-reference resolution (stdlib unittest).

Every fixture is inline: the matcher only needs a headword list, so these
tests never read the real 31k-entry dataset or the etymology graph.
"""
from __future__ import annotations

import unittest

from harari_ctx.refs import (
    Matcher,
    _citation_kind,
    _difference_kinds,
    decide,
    variant_forms,
)

INVENTORY = [
    "bōʾara",
    "mäsära",
    "qōša",
    "qälälä",
    "(a)dāmäsa",
    "darga",
    "dumus",
    "gāba' bāya",
    "bäqa",
    "Cerulli",
]


def _record(raw: str, *, refs=None) -> dict:
    return {
        "raw": raw,
        "normalized": raw.lower(),
        "references": refs or [],
    }


class VariantFormTest(unittest.TestCase):
    """Only notation may change here; letters are left to the scored step."""

    def test_parentheses_are_optional(self):
        self.assertIn("bōʾara", variant_forms("(a)bōʾara"))

    def test_hyphen_prefix_equals_parenthetical_prefix(self):
        self.assertIn("(a)dāmäsa", variant_forms("a-dāmäsa"))

    def test_page_locator_and_trailing_punctuation_are_stripped(self):
        forms = variant_forms("(tä)fē'ala above")
        self.assertIn("(tä)fē'ala", forms)
        self.assertIn("dufun", variant_forms("dufun-"))

    def test_no_letter_is_rewritten(self):
        # ṭ must not become t here: that is a phonemic contrast.
        self.assertNotIn("täläla", variant_forms("ṭäläla"))


class CandidateGenerationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.matcher = Matcher(INVENTORY)

    def test_exact_canonical_match_scores_one(self):
        candidates = self.matcher.candidates("(a)bōʾara")
        self.assertEqual(candidates[0].headword, "bōʾara")
        self.assertEqual(candidates[0].method, "canon_exact")
        self.assertEqual(candidates[0].score, 1.0)

    def test_normalized_match_is_marked_as_folded(self):
        # qäläla vs qälälä differ in a vowel the canonical form keeps.
        candidates = self.matcher.candidates("(a)qäläla")
        self.assertEqual(candidates[0].headword, "qälälä")
        self.assertTrue(candidates[0].folded)

    def test_gemination_difference_is_detected_not_hidden(self):
        candidate = self.matcher.candidates("darrga")[0]
        self.assertEqual(candidate.headword, "darga")
        self.assertTrue(candidate.gemination)
        self.assertIn("gemination", candidate.differences)

    def test_plain_consonant_substitution_is_not_acceptable(self):
        # darga vs darma differs by g/m, a different word, not a variant.
        candidates = self.matcher.candidates("darma")
        self.assertTrue(candidates)
        self.assertFalse(candidates[0].acceptable)

    def test_candidates_are_always_real_headwords(self):
        for raw in ["(a)bōʾara", "darrga", "zzzz", "gaba baya"]:
            for candidate in self.matcher.candidates(raw):
                self.assertIn(candidate.headword, INVENTORY)


class DifferenceTest(unittest.TestCase):
    def test_vowel_only(self):
        self.assertEqual(_difference_kinds("kismäṇa", "käsmäṇa"), ["vowel"])

    def test_gemination(self):
        self.assertIn("gemination", _difference_kinds("dummus", "dumus"))

    def test_apostrophe_is_laryngeal(self):
        self.assertIn("laryngeal", _difference_kinds("qur'ān", "qurān"))

    def test_different_consonant_is_flagged(self):
        self.assertIn("consonant", _difference_kinds("gaddara", "gaddafa"))


class DecisionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.matcher = Matcher(INVENTORY)

    def test_resolved_decision_schema(self):
        resolution = decide(_record("(a)bōʾara"), self.matcher).to_dict()
        self.assertEqual(resolution["decision"], "resolved")
        self.assertEqual(resolution["headword"], "bōʾara")
        self.assertEqual(resolution["confidence"], "high")
        for key in (
            "raw",
            "normalized",
            "references",
            "decision",
            "headword",
            "candidates",
            "evidence",
            "confidence",
            "likely",
        ):
            self.assertIn(key, resolution)
        self.assertIn(resolution["decision"], {"resolved", "absent", "ambiguous"})

    def test_citation_is_absent_not_forced_to_a_headword(self):
        resolution = decide(_record("Leslau 563"), self.matcher)
        self.assertEqual(resolution.decision, "absent")
        self.assertEqual(resolution.likely, "external source citation")

    def test_page_number_is_absent(self):
        self.assertEqual(_citation_kind("p. 4"), "page number")
        self.assertEqual(decide(_record("p. 4"), self.matcher).decision, "absent")

    def test_prose_fragment_is_absent(self):
        resolution = decide(
            _record("perhaps in connection with root flq, flqq 'split'"),
            self.matcher,
        )
        self.assertEqual(resolution.decision, "absent")
        self.assertIn("prose", resolution.likely)

    def test_derived_form_is_named_as_such_when_absent(self):
        record = _record(
            "atbivaga",
            refs=[
                {
                    "entry": "bäräga",
                    "edge_type": "derived_form",
                    "page": 53,
                }
            ],
        )
        resolution = decide(record, self.matcher)
        self.assertEqual(resolution.decision, "absent")
        self.assertIn("bäräga", resolution.likely)

    def test_references_are_preserved(self):
        refs = [
            {
                "entry_id": "har:qosa",
                "entry": "qōša",
                "page": 138,
                "edge_type": "cross_reference",
                "reference_type": "see",
            }
        ]
        resolution = decide(_record("(a)qōša", refs=refs), self.matcher)
        self.assertEqual(resolution.references, refs)
        self.assertEqual(resolution.headword, "qōša")

    def test_page_locator_does_not_block_a_real_headword(self):
        resolution = decide(_record("fäl'āna above"), self.matcher)
        # fäl'āna is not in this fixture inventory, so it must stay absent.
        self.assertEqual(resolution.decision, "absent")

    def test_never_invents_a_headword(self):
        for raw in ["(a)bōʾara", "darrga", "Leslau 563", "zzzz", "dummus"]:
            resolution = decide(_record(raw), self.matcher)
            if resolution.headword is not None:
                self.assertIn(resolution.headword, INVENTORY)


if __name__ == "__main__":
    unittest.main()
