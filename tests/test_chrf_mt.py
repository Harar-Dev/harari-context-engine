"""Tests for the MT chrF implementation (stdlib unittest).

Expected numbers are derived by hand from the n-gram counts written in each
docstring, so the test does not depend on an external metric library.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "mt"))

from chrf import (  # noqa: E402  (path is set up above)
    add_stats,
    chrf,
    chrf_score,
    chrf_stats,
    corpus_chrf,
)


class ChrfTest(unittest.TestCase):
    def test_identical_is_100(self) -> None:
        for text in ["the cat sat", "ሐለስ", "weellisoonni dhalaa teessu"]:
            self.assertEqual(chrf(text, text), 100.0)

    def test_empty_hypothesis_is_0(self) -> None:
        # No hypothesis n-grams exist, so every order is skipped.
        self.assertEqual(chrf("", "the cat"), 0.0)

    def test_known_short_pair(self) -> None:
        # hyp "abcd" vs ref "abce":
        #   n=1: 3/4 matches -> F=0.75
        #   n=2: 2/3          -> F=0.6666667
        #   n=3: 1/2          -> F=0.5
        #   n=4: 0/1          -> F=0, but the order still counts
        # mean over 4 orders = 1.9166667 / 4 = 0.4791667
        self.assertAlmostEqual(chrf("abcd", "abce"), 47.9166666667, places=6)

    def test_beta_weights_recall(self) -> None:
        # hyp "aa" vs ref "aaa":
        #   n=1: p=1, r=2/3, F2 = 5*(2/3)/(4+2/3) = 10/14
        #   n=2: p=1, r=1/2, F2 = 5*(1/2)/(4+1/2) = 5/9
        # mean = (10/14 + 5/9) / 2
        self.assertAlmostEqual(chrf("aa", "aaa", beta=2.0), 63.4920634921, places=6)

    def test_spaces_do_not_matter_for_character_ngrams(self) -> None:
        self.assertEqual(chrf("a b c", "abc"), 100.0)

    def test_word_order_extends_to_chrf_plus_plus(self) -> None:
        # hyp "the cat" vs ref "the dog", char orders 1..6 then words 1..2:
        #   chars: 0.5 + 0.4 + 0.25 + 0 + 0 + 0 = 1.15
        #   words: unigram 0.5, bigram 0
        #   (1.15 + 0.5) / 8 orders = 0.20625
        self.assertAlmostEqual(chrf("the cat", "the dog", word_order=2), 20.625, places=6)

    def test_stats_shape(self) -> None:
        self.assertEqual(len(chrf_stats("a b", "a c")), 6)
        self.assertEqual(len(chrf_stats("a b", "a c", word_order=2)), 8)

    def test_corpus_score_aggregates_counts_not_sentences(self) -> None:
        # Sentence scores are 100 and 0, so their mean is 50. Aggregated:
        #   n=1: hyp/ref 3 each, 1 match -> 1/3
        #   n=2: hyp/ref 1 each, 0 matches -> 0
        #   mean over orders = 1/6 -> 16.6667
        hyps = ["a", "bb"]
        refs = ["a", "cc"]
        corpus = corpus_chrf(hyps, refs)
        self.assertAlmostEqual(corpus, 100.0 / 6.0, places=6)
        sentence_mean = sum(chrf(h, r) for h, r in zip(hyps, refs)) / 2
        self.assertAlmostEqual(sentence_mean, 50.0, places=6)
        self.assertNotAlmostEqual(corpus, sentence_mean, places=3)

    def test_add_stats_is_elementwise(self) -> None:
        left = chrf_stats("ab", "ab")
        right = chrf_stats("cd", "ef")
        merged = add_stats(left, right)
        self.assertEqual(merged[0], (4, 4, 2))
        self.assertEqual(chrf_score(merged), 50.0)


if __name__ == "__main__":
    unittest.main()
