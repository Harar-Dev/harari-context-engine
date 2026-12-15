"""Tests for the attested concordance (stdlib unittest).

Every fixture is inline: the tokenizer and the matching ladder only need a
handful of lexemes, so these tests never read the real 42 MB lexicon.
"""
from __future__ import annotations

import unittest

from harari_ctx.concordance import (
    AMBIGUOUS,
    LexemeIndex,
    _count_buckets,
    build_concordance,
    tokenize,
)


def _lexeme(latin: list[str] | None = None, geez: list[str] | None = None) -> dict:
    return {
        "scripts": {
            "latin": [{"form": form} for form in latin or []],
            "geez": [{"form": form} for form in geez or []],
        }
    }


LEXEMES = {
    "gār": _lexeme(latin=["gār"], geez=["ጋር"]),
    "sikha": _lexeme(latin=["sikha"]),
    "besa": _lexeme(latin=["bēsa"]),
    "a batala": _lexeme(latin=["a batala"]),
    "l": _lexeme(geez=["ል"]),
    "m": _lexeme(geez=["ል"]),
}

LEMMA_LINKS = [{"headword": "abesa", "base_headword": "besa"}]


class TokenizeTest(unittest.TestCase):
    def test_ethiopic_punctuation_separates_words(self) -> None:
        self.assertEqual(
            tokenize("አዳ፣ ቁራስዋ ዘይያርነት።"),
            ["አዳ", "ቁራስዋ", "ዘይያርነት"],
        )

    def test_latin_keeps_apostrophes_and_inner_hyphens(self) -> None:
        self.assertEqual(
            tokenize("yirgābgi-ma usuʼ, gē!"),
            ["yirgābgi-ma", "usuʼ", "gē"],
        )

    def test_leading_apostrophe_belongs_to_the_word(self) -> None:
        # The lexicon has headwords such as "'ddd ahli".
        self.assertEqual(tokenize("'ddd ahli"), ["'ddd", "ahli"])

    def test_stray_hyphen_and_digits_are_separators(self) -> None:
        self.assertEqual(tokenize("ካቲብ፡- 2012 ኢ.ሒ"), ["ካቲብ", "ኢ", "ሒ"])

    def test_combining_marks_stay_with_their_letter(self) -> None:
        self.assertEqual(tokenize("bēsa"), ["bēsa"])

    def test_mixed_script_is_split_into_runs(self) -> None:
        self.assertEqual(tokenize("ጋር gār"), ["ጋር", "gār"])


class MatchingLadderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.index = LexemeIndex(LEXEMES, LEMMA_LINKS)

    def _match(self, text: str):
        tokens = tokenize(text)
        level, key, length = self.index.match_at(tokens, 0)
        return level, key, length

    def test_exact_normalized_match(self) -> None:
        # Diacritics are stripped by normalize(), so the unmarked spelling
        # still reaches the lexeme.
        self.assertEqual(self._match("gar")[:2], ("exact", "gār"))

    def test_exact_geez_form(self) -> None:
        self.assertEqual(self._match("ጋር")[:2], ("exact", "gār"))

    def test_canonical_transliteration_second(self) -> None:
        # siḫa normalizes to "sia" (no exact hit) but canonically is "sixa".
        self.assertEqual(self._match("siḫa")[:2], ("canonical", "sikha"))

    def test_lemma_only_when_exact_and_canonical_fail(self) -> None:
        self.assertEqual(self._match("abesa")[:2], ("lemma", "besa"))

    def test_longest_exact_span_wins(self) -> None:
        self.assertEqual(self._match("a batala")[:2], ("exact", "a batala"))

    def test_homograph_is_ambiguous_not_forced(self) -> None:
        level, key, length = self._match("ል")
        self.assertEqual(level, "exact")
        self.assertIs(key, AMBIGUOUS)
        self.assertEqual(length, 1)

    def test_unknown_token_matches_nothing(self) -> None:
        self.assertEqual(self._match("zzz"), (None, None, 1))


class CountingTest(unittest.TestCase):
    def test_counts_occurrences_lines_sources_and_examples(self) -> None:
        index = LexemeIndex(LEXEMES, LEMMA_LINKS)
        sources = [
            ("s1", ["ጋር ጋር", "siḫa", "ጋር"]),
            ("s2", ["abesa", "ል", "zzz"]),
        ]
        records, summary = build_concordance(sources, index)

        gar = records["gār"]
        self.assertEqual(gar["count"], 3)
        # "ጋር ጋር" and "ጋር" are two distinct lines in s1.
        self.assertEqual(len(gar["lines"]), 2)
        self.assertEqual(dict(gar["sources"]), {"s1": 3})
        self.assertEqual(gar["match"], "exact")

        self.assertEqual(records["sikha"]["match"], "canonical")
        self.assertEqual(records["besa"]["match"], "lemma")

        self.assertEqual(summary["ambiguous"]["ል"], 1)
        self.assertEqual(summary["unmatched"]["zzz"], 1)
        self.assertNotIn("l", records)
        self.assertNotIn("m", records)

    def test_examples_are_capped_at_three(self) -> None:
        index = LexemeIndex(LEXEMES, LEMMA_LINKS)
        sources = [("s1", [f"ጋር {n}" for n in range(5)])]
        records, _ = build_concordance(sources, index)
        self.assertEqual(records["gār"]["count"], 5)
        self.assertEqual(len(records["gār"]["examples"]), 3)

    def test_count_buckets(self) -> None:
        buckets = _count_buckets([1, 2, 3, 5, 6, 10, 11, 50, 51, 100, 101])
        self.assertEqual(
            buckets,
            {"1": 1, "2": 1, "3-5": 2, "6-10": 2, "11-50": 2,
             "51-100": 2, ">100": 1},
        )


if __name__ == "__main__":
    unittest.main()
