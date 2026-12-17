"""Inline fixtures for the Latin-with-diacritics conversion and round trip.

Why these cases: each one is a decision the converter makes that a careless
implementation gets wrong - the glottal carrier, h vs ḥ, the 4th-order long
ā, U+135E, gemination and the map's Latin stand-ins inside Fidel fields.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.latinize import (
    RoundTrip,
    build_mt,
    convert_latin_runs,
    fidelize,
    latinize,
    text_stats,
)
from harari_ctx.scripts import normalize_ethiopic

CLEAN_WORDS = (
    "በረ",  # bara
    "አብ",  # ab
    "ሐረር",  # ḥarar
    "ደብበል",  # dabbal (geminate)
    "ባ",  # bā (4th order)
    "ጸሐይ",  # ṣaḥay
    "ሰላም",  # salām
)


class TestEthiopicToLatin(unittest.TestCase):
    def test_short_vowels(self):
        self.assertEqual(latinize("በ"), "ba")
        self.assertEqual(latinize("ቡ"), "bu")
        self.assertEqual(latinize("ቢ"), "bi")
        self.assertEqual(latinize("ቤ"), "be")
        self.assertEqual(latinize("ቦ"), "bo")
        self.assertEqual(latinize("ብ"), "b")

    def test_long_vowels(self):
        # 4th order is long ā in this map; the other long vowels add U+0301.
        self.assertEqual(latinize("ባ"), "bā")
        self.assertEqual(latinize("ቤ\u0301"), "bē")
        self.assertEqual(latinize("ቢ\u0301"), "bī")
        self.assertEqual(latinize("ቦ\u0301"), "bō")
        self.assertEqual(latinize("ቡ\u0301"), "bū")

    def test_length_mark(self):
        # U+135E after the 1st order means long ā; after another order it only
        # lengthens the vowel (the project normalizes it away for comparison).
        self.assertEqual(latinize("በ\u135e"), "bā")
        self.assertEqual(latinize("ቢ\u135e"), "bī")

    def test_glottal_carrier(self):
        # The vowel writes the glottal stop: writing ʼa would round-trip to እአ.
        self.assertEqual(latinize("አ"), "a")
        self.assertEqual(latinize("ኢ"), "i")
        self.assertEqual(latinize("እ"), "ʼ")
        self.assertEqual(latinize("ዐ"), "ʿa")
        self.assertEqual(latinize("ዕ"), "ʿ")

    def test_h_versus_h(self):
        self.assertEqual(latinize("ህ"), "h")
        self.assertEqual(latinize("ሕ"), "ḥ")
        self.assertEqual(latinize("ሀ"), "ha")
        self.assertEqual(latinize("ሐ"), "ḥa")

    def test_gemination(self):
        self.assertEqual(latinize("ደብበል"), "dabbal")
        self.assertEqual(latinize("አልለ"), "alla")
        self.assertEqual(latinize("ችች"), "čč")

    def test_punctuation(self):
        self.assertEqual(latinize("ሀረሪ።"), "harari.")
        self.assertEqual(latinize("ቃል፡ቃል"), "qāl qāl")

    def test_mixed_script_keeps_latin(self):
        self.assertEqual(latinize("harari"), "harari")
        self.assertEqual(latinize("aብ"), "ab")


class TestFidelize(unittest.TestCase):
    def test_display_conversion(self):
        self.assertEqual(fidelize("ḥarar"), "ሐረር")
        self.assertEqual(fidelize("dabbal"), "ደብበል")
        self.assertEqual(fidelize("bā"), "ባ")
        self.assertEqual(fidelize("ab"), "አብ")

    def test_clean_words_round_trip_exactly(self):
        for word in CLEAN_WORDS:
            with self.subTest(word=word):
                self.assertEqual(fidelize(latinize(word)), word)

    def test_length_mark_round_trips_after_normalization(self):
        original = "ቢ\u135e"
        back = fidelize(latinize(original))
        self.assertEqual(
            normalize_ethiopic(back), normalize_ethiopic(original)
        )

    def test_latin_runs_inside_fidel(self):
        self.assertEqual(convert_latin_runs("aብ"), "አብ")
        self.assertEqual(convert_latin_runs("ሰiሰ"), "ሰኢሰ")


class TestTextStats(unittest.TestCase):
    def test_counts(self):
        stats = text_stats(["ab cd", "e"])
        self.assertEqual(stats["lines"], 2)
        self.assertEqual(stats["words"], 3)
        self.assertEqual(stats["chars"], 6)
        self.assertEqual(stats["chars_without_spaces"], 5)
        self.assertEqual(stats["chars_per_word"], 2.0)


class TestBuildMt(unittest.TestCase):
    def test_only_src_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "v2"
            src.mkdir()
            (src / "train.src").write_text("በረ\nአብ\n", encoding="utf-8")
            (src / "train.tgt").write_text("gloss one\ngloss two\n", encoding="utf-8")
            (src / "train.direction").write_text("har-en\nhar-en\n", encoding="utf-8")
            dataset = root / "dataset.json"
            dataset.write_text(
                json.dumps(
                    {
                        "entries": [
                            {"headword": "bara", "headword_geez": "በረ"},
                            {"headword": "ab", "headword_geez": "አብ"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            out = root / "v2_lat"
            manifest = build_mt(src, out, dataset_path=dataset)
            self.assertEqual((out / "train.src").read_text(encoding="utf-8"), "bara\nab\n")
            self.assertEqual(
                (out / "train.tgt").read_text(encoding="utf-8"), "gloss one\ngloss two\n"
            )
            self.assertEqual(
                (out / "train.direction").read_text(encoding="utf-8"), "har-en\nhar-en\n"
            )
            self.assertIsNotNone(manifest["round_trip"]["normalized_rate"])
            self.assertTrue((out / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
