"""Inline-fixture tests for the heuristic language/script tagger.

Every fixture states the evidence the rule should see, so a failure names the
rule (script, function words, diacritics) rather than a data file.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harari_ctx.langtag import (  # noqa: E402
    harari_script_style,
    lexicon_shares,
    lexicon_target_lang,
    tag_row,
    target_lang,
)

# Inline lexicons: each fixture says exactly which token belongs to which
# language, so a failure names the rule (overlap, margin, minimum share).
LEXICONS = {
    "oromo": {"latin": frozenset({"nama", "mana", "dhufe"}), "ethiopic": frozenset()},
    "amharic": {"latin": frozenset(), "ethiopic": frozenset({"ሰው", "ሁሉ"})},
    "english": {"latin": frozenset({"the", "and", "of"}), "ethiopic": frozenset()},
    "harari": {"latin": frozenset({"harari"}), "ethiopic": frozenset({"ሐረር"})},
}


class TargetLanguageTest(unittest.TestCase):
    def test_english_function_words(self) -> None:
        result = target_lang("The quality of our life depends on communication.")
        self.assertEqual(result["lang"], "en", result)
        self.assertGreater(result["confidence"], 0.5)
        self.assertTrue(result["evidence"])

    def test_german_function_words(self) -> None:
        result = target_lang("Das ist nicht mein Buch und es ist sehr gut.")
        self.assertEqual(result["lang"], "de", result)

    def test_oromo_function_words_and_spelling(self) -> None:
        result = target_lang("Namoonni kan biyyaa akka walitti dhufan.")
        self.assertEqual(result["lang"], "om", result)

    def test_ethiopic_is_amharic_by_default(self) -> None:
        result = target_lang("ሰው ሁሉ በነጻነት ይወለዳል።")
        self.assertEqual(result["lang"], "am", result)
        self.assertGreaterEqual(result["confidence"], 0.5)

    def test_high_harari_marker_share_is_other(self) -> None:
        # Every token carries a Harari fidel or suffix, so it is not a target
        # language we name; "other" is honest.
        result = target_lang("ዚጋራብዞ ኩት ዛል ኸነ")
        self.assertEqual(result["lang"], "other", result)

    def test_arabic_script(self) -> None:
        result = target_lang("مرحبا بكم في هذا المكان")
        self.assertEqual(result["lang"], "ar", result)

    def test_balanced_mixed_script_is_other(self) -> None:
        result = target_lang("ሐረር ሰብ hello")
        self.assertEqual(result["lang"], "other", result)

    def test_no_evidence_is_unknown(self) -> None:
        self.assertEqual(target_lang("xyzzy plugh")["lang"], "unknown")
        self.assertEqual(target_lang("")["lang"], "unknown")

    def test_confidence_is_bounded_and_tags_are_known(self) -> None:
        for text in ("the book", "Das Buch", "kan mana", "ሐረር", "مرحبا", ""):
            result = target_lang(text)
            self.assertGreaterEqual(result["confidence"], 0.0)
            self.assertLessEqual(result["confidence"], 1.0)
            self.assertIn(result["lang"], {"en", "am", "om", "de", "ar", "other", "unknown"})


class LexiconOverlapTest(unittest.TestCase):
    def test_clear_latin_winner(self) -> None:
        result = lexicon_target_lang("nama mana", LEXICONS)
        self.assertEqual(result["lang"], "om", result)
        self.assertGreater(result["confidence"], 0.5)
        self.assertEqual(result["shares"]["oromo"], 1.0)

    def test_clear_ethiopic_winner(self) -> None:
        result = lexicon_target_lang("ሰው ሁሉ", LEXICONS)
        self.assertEqual(result["lang"], "am", result)

    def test_harari_lexicon_maps_to_other(self) -> None:
        result = lexicon_target_lang("ሐረር harari", LEXICONS)
        self.assertEqual(result["lang"], "other", result)

    def test_tie_abstains(self) -> None:
        # One Oromo hit and one English hit: no margin, so no guess.
        result = lexicon_target_lang("the nama", LEXICONS)
        self.assertEqual(result["lang"], "unknown", result)
        self.assertEqual(result["shares"]["oromo"], 0.5)
        self.assertEqual(result["shares"]["english"], 0.5)

    def test_margin_required_even_with_half_the_tokens(self) -> None:
        # 5 Oromo hits vs 4 English hits: share 0.5 >= minimum but the lead
        # is only 0.1, below the 0.2 margin.
        lexicons = {
            "oromo": {"latin": frozenset({"a"}), "ethiopic": frozenset()},
            "english": {"latin": frozenset({"b"}), "ethiopic": frozenset()},
        }
        result = lexicon_target_lang("a a a a a b b b b z", lexicons)
        self.assertEqual(result["lang"], "unknown", result)
        self.assertAlmostEqual(result["shares"]["oromo"], 0.5, places=3)
        self.assertAlmostEqual(result["shares"]["english"], 0.4, places=3)

    def test_minimum_share_required(self) -> None:
        result = lexicon_target_lang("nama x y z", LEXICONS)
        self.assertEqual(result["lang"], "unknown", result)
        self.assertAlmostEqual(result["shares"]["oromo"], 0.25, places=3)

    def test_shared_token_gets_fractional_weight(self) -> None:
        lexicons = {
            "oromo": {"latin": frozenset({"w"}), "ethiopic": frozenset()},
            "english": {"latin": frozenset({"w"}), "ethiopic": frozenset()},
        }
        shares = lexicon_shares("w", lexicons)
        self.assertAlmostEqual(shares["oromo"], 0.5, places=3)
        self.assertAlmostEqual(shares["english"], 0.5, places=3)

    def test_no_tokens_is_unknown(self) -> None:
        self.assertEqual(lexicon_target_lang("", LEXICONS)["lang"], "unknown")
        self.assertEqual(lexicon_target_lang("123 ...", LEXICONS)["lang"], "unknown")

    def test_target_lang_uses_lexicon_only_as_fallback(self) -> None:
        # Pass 1 already knows this is English; the lexicon must not override.
        self.assertEqual(target_lang("the book", LEXICONS)["lang"], "en")
        # "xyzzy" has no pass-1 evidence but is in the Oromo fixture lexicon.
        lexicons = {"oromo": {"latin": frozenset({"xyzzy"}), "ethiopic": frozenset()}}
        self.assertEqual(target_lang("xyzzy")["lang"], "unknown")
        self.assertEqual(target_lang("xyzzy", lexicons)["lang"], "om")


class ScriptStyleTest(unittest.TestCase):
    def test_fidel(self) -> None:
        self.assertEqual(harari_script_style("ሐረር ሰብ"), "fidel")

    def test_latin_plain(self) -> None:
        self.assertEqual(harari_script_style("harari sab"), "latin_plain")

    def test_latin_academic_with_underdots(self) -> None:
        self.assertEqual(harari_script_style("ḥarari ṣab"), "latin_academic")

    def test_latin_academic_with_macron(self) -> None:
        self.assertEqual(harari_script_style("hārarī"), "latin_academic")

    def test_arabic(self) -> None:
        self.assertEqual(harari_script_style("هرر"), "arabic")

    def test_mixed_script(self) -> None:
        self.assertEqual(harari_script_style("ሐረር harari"), "mixed")

    def test_no_letters_falls_back_to_mixed(self) -> None:
        self.assertEqual(harari_script_style("123 ..."), "mixed")


class TagRowTest(unittest.TestCase):
    def test_adds_fields_without_mutating_input(self) -> None:
        row = {
            "harari": "ሐረር ሰብ",
            "parallel": "The people of Harar",
            "lang": "en",
            "source_file": "test.txt",
            "locator": "lines 1-1",
            "confidence": "high",
        }
        tagged = tag_row(row)
        self.assertNotIn("target_lang", row)
        self.assertEqual(tagged["target_lang"], "en")
        self.assertEqual(tagged["harari_script_style"], "fidel")
        self.assertIn("target_lang_confidence", tagged)


if __name__ == "__main__":
    unittest.main()
