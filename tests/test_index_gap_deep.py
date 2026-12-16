"""Tests for the deep index-gap pass (stdlib unittest).

Every fixture is inline: a synthetic evidence record is enough to exercise
each decision rule, so the tests never read the real dataset, the book or the
24 MB index.
"""
from __future__ import annotations

import unittest

from harari_ctx.index_gap_deep import (
    decide,
    folds_between,
    levenshtein,
    optional_variants,
    summarize,
    _statement_keyword,
)


def _evidence(**overrides) -> dict:
    """A minimal evidence record with everything ``decide`` reads."""
    base = {
        "headword": "form",
        "index_pages": [10],
        "canonical": "",
        "geez": {"text": "", "normalized": "", "ok": False,
                 "misses": [], "index_forms": []},
        "normalized_matches": [],
        "canonical_matches": [],
        "geez_matches": [],
        "optional_prefix_matches": [],
        "nearest_dataset": [],
        "nearest_book": [],
        "same_page": [],
        "text_occurrences": [],
        "fuzzy_text_occurrences": [],
        "geez_text_occurrences": [],
        "cross_references": [],
        "variant_statement": None,
        "truncation": None,
    }
    base.update(overrides)
    return base


def _cand(headword: str, *, page: int = 10, distance: int = 1,
          similarity: float = 0.9, folds: list[str] | None = None,
          ident: str | None = None, source: str = "book") -> dict:
    return {
        "headword": headword, "id": ident, "page": page, "source": source,
        "distance": distance, "similarity": similarity,
        "folds": folds or [], "on_index_page": page == 10,
    }


class DistanceTest(unittest.TestCase):
    def test_levenshtein(self) -> None:
        self.assertEqual(levenshtein("kitten", "sitting"), 3)
        self.assertEqual(levenshtein("", "abc"), 3)
        self.assertEqual(levenshtein("abc", "abc"), 0)


class FoldTest(unittest.TestCase):
    def test_notation_glyph(self) -> None:
        # ð is the printed glyph for d, not a phoneme.
        self.assertEqual(folds_between("bäräð", "bäräd"), ["notation"])

    def test_vowel_length_and_schwa(self) -> None:
        self.assertEqual(folds_between("mārār", "mərār"), ["vowel"])

    def test_gemination(self) -> None:
        self.assertEqual(folds_between("atṭūb", "atūb"), ["gemination"])

    def test_laryngeal_is_reported(self) -> None:
        self.assertIn("laryngeal", folds_between("ḥariir", "harir"))

    def test_real_consonant_difference_is_not_folded(self) -> None:
        self.assertEqual(folds_between("finčān", "fiŋgān"), ["consonant"])

    def test_non_confusable_vowels_are_not_a_vowel_fold(self) -> None:
        # a vs i is a different vowel, not a length/schwa notation.
        self.assertEqual(folds_between("abāda", "ibāda"), ["consonant"])


class OptionalAffixTest(unittest.TestCase):
    def test_parenthetical_prefix_is_removed(self) -> None:
        self.assertEqual(optional_variants("(a)qälälä"), ["qälälä"])

    def test_plain_form_has_no_variants(self) -> None:
        self.assertEqual(optional_variants("qälälä"), [])


class StatementTest(unittest.TestCase):
    def test_keyword_next_to_the_form(self) -> None:
        quote = "murād noun also murāda expectation, marriage"
        self.assertEqual(_statement_keyword(quote, "murāda"), "also")

    def test_keyword_far_from_the_form_is_ignored(self) -> None:
        quote = "māḫaza of the same age mazāy best friend, also"
        self.assertIsNone(_statement_keyword(quote, "māḫaza"))


class DecideTest(unittest.TestCase):
    def test_normalized_match_is_high(self) -> None:
        row = decide(_evidence(normalized_matches=[
            {"headword": "bassās", "id": "har:bassas", "page": 55},
        ]))
        self.assertEqual(row["decision"], "spelling_variant")
        self.assertEqual(row["confidence"], "high")
        self.assertEqual(row["chosen_entry"]["headword"], "bassās")

    def test_compound_truncation_names_the_entry(self) -> None:
        row = decide(_evidence(
            headword="fənčəq",
            truncation={"headword": "fənčəq āša", "id": "har:fancaq-asa",
                        "page": 71, "source": "book"},
        ))
        self.assertEqual(row["decision"], "spelling_variant")
        self.assertEqual(row["chosen_entry"]["headword"], "fənčəq āša")

    def test_book_statement_is_a_variant(self) -> None:
        row = decide(_evidence(variant_statement={
            "headword": "ṭāma", "page": 162, "keyword": "variant",
            "quote": "ṭāma verb variant: ṭēma taste good",
        }))
        self.assertEqual(row["decision"], "spelling_variant")
        self.assertEqual(row["chosen_entry"]["headword"], "ṭāma")

    def test_gemination_match_is_capped_at_low(self) -> None:
        row = decide(_evidence(
            headword="ṭubbuqo",
            same_page=[_cand("ṭubbuqqo", folds=["gemination"])],
        ))
        self.assertEqual(row["decision"], "spelling_variant")
        self.assertEqual(row["confidence"], "low")
        self.assertIn("gemination", row["folds"])
        self.assertIn("low confidence", row["reason"])

    def test_index_error_for_inline_explanation(self) -> None:
        row = decide(_evidence(headword="fisso (for fit-zo)"))
        self.assertEqual(row["decision"], "index_error")
        self.assertIn("inline explanation", row["reason"])

    def test_index_error_when_no_trace_at_all(self) -> None:
        row = decide(_evidence(
            nearest_dataset=[_cand("zzzz", similarity=0.4, source="dataset")],
        ))
        self.assertEqual(row["decision"], "index_error")

    def test_text_only_occurrence_stays_uncertain(self) -> None:
        row = decide(_evidence(text_occurrences=[
            {"page": 10, "headword": "other", "kind": "exact",
             "quote": "the form appears in a note"},
        ]))
        self.assertEqual(row["decision"], "still_uncertain")
        self.assertIn("entry attestation", row["reason"])

    def test_truly_missing_needs_a_book_quote(self) -> None:
        row = decide(_evidence(
            headword="kāngi",
            nearest_book=[_cand("kāngi", similarity=1.0,
                                folds=[], page=101)],
            nearest_dataset=[_cand("kāŋi", similarity=0.9,
                                   folds=["consonant"], source="dataset")],
            index_pages=[101],
        ))
        self.assertEqual(row["decision"], "truly_missing")
        self.assertTrue(row["quote"])
        self.assertIn("kāngi", row["quote"])

    def test_exact_book_headword_with_dataset_counterpart_is_not_missing(self) -> None:
        row = decide(_evidence(
            headword="bäräð",
            nearest_book=[_cand("bäräd", similarity=0.97,
                                folds=["notation"], page=53)],
            nearest_dataset=[_cand("bäräd", similarity=0.97,
                                   folds=["notation"], source="dataset")],
            index_pages=[53],
        ))
        self.assertNotEqual(row["decision"], "truly_missing")


class SummaryTest(unittest.TestCase):
    def test_counts_and_changed_from_v1(self) -> None:
        rows = [
            {"decision": "spelling_variant", "confidence": "high"},
            {"decision": "spelling_variant", "confidence": "low"},
            {"decision": "still_uncertain", "confidence": "low"},
        ]
        summary = summarize(rows)
        self.assertEqual(summary["uncertain_in"], 3)
        self.assertEqual(summary["decisions"],
                         {"spelling_variant": 2, "still_uncertain": 1})
        self.assertEqual(summary["changed_from_v1"], 2)


if __name__ == "__main__":
    unittest.main()
