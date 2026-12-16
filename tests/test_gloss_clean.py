"""Tests for atomic gloss references and typo flags (inline fixtures)."""
from __future__ import annotations

import unittest
from collections import Counter

from harari_ctx.gloss_clean import (
    build_report,
    clean_definition,
    has_non_latin_script,
    is_non_english,
    is_placeholder,
    normalize_reference,
    split_references,
    suggest_typo,
)


def _refs(definition: str) -> list[str]:
    return [normalize_reference(r) for r in split_references(definition)]


class SplitReferencesTest(unittest.TestCase):
    def test_comma_list_is_split(self):
        self.assertEqual(_refs("Item,device,equioment"), ["item", "device", "equioment"])

    def test_semicolon_and_slash_are_split(self):
        self.assertEqual(_refs("even if / even though"), ["even if", "even though"])
        self.assertEqual(_refs("with; from; by"), ["with", "from", "by"])

    def test_parenthetical_is_never_split(self):
        self.assertEqual(
            _refs("hatch, produce many children (man or cattle)"),
            ["hatch", "produce many children (man or cattle)"],
        )

    def test_short_parallel_or_is_split(self):
        self.assertEqual(_refs("to or toward or from"), ["to", "toward", "from"])
        self.assertEqual(_refs("be frightened or be startled"), ["be frightened", "be startled"])

    def test_prose_or_is_kept(self):
        prose = (
            "a piece of cloth put on the head helping to carry something "
            "or serving as base for a pot"
        )
        self.assertEqual(_refs(prose), [prose])

    def test_or_construction_is_not_a_list(self):
        self.assertEqual(_refs("either... or"), ["either... or"])

    def test_phrase_with_or_inside_word_is_untouched(self):
        self.assertEqual(_refs("one another"), ["one another"])


class NormalizeTest(unittest.TestCase):
    def test_case_and_whitespace_are_noise(self):
        self.assertEqual(normalize_reference("  The   Yard "), "the yard")

    def test_placeholders_carry_no_meaning(self):
        for token in ("...", "?", "-", "  "):
            self.assertTrue(is_placeholder(normalize_reference(token)), token)
        self.assertFalse(is_placeholder("yard"))


class LanguageTest(unittest.TestCase):
    def test_ethiopic_script_is_not_latin(self):
        self.assertTrue(has_non_latin_script("ዋኔ"))
        self.assertFalse(has_non_latin_script("ṭāhir"))

    def test_non_latin_script_is_non_english(self):
        self.assertTrue(is_non_english("ዋኔ", english_vocab=set()))

    def test_diacritic_only_reference_is_non_english(self):
        self.assertTrue(is_non_english("bärdi", english_vocab=set()))

    def test_one_english_word_keeps_a_mixed_reference_english(self):
        self.assertFalse(is_non_english("baking gourde", english_vocab={"baking"}))

    def test_plain_ascii_unknown_is_not_called_foreign(self):
        self.assertFalse(is_non_english("clotrh", english_vocab=set()))


class TypoTest(unittest.TestCase):
    def setUp(self):
        self.freq = Counter({"cloth": 20, "the": 30, "made": 12, "of": 25, "sheep": 4})
        self.known = {t for t, c in self.freq.items() if c >= 3}

    def test_close_neighbour_is_suggested(self):
        self.assertEqual(suggest_typo("clotrh", self.known, self.freq), ("cloth", 1))

    def test_typo_is_flagged_but_never_corrected(self):
        out = clean_definition(
            "a clotrh made of sheep hair",
            self.known,
            self.freq,
            english_vocab=set(self.freq),
            foreign_vocab=set(),
        )
        self.assertEqual(out["references"], ["a clotrh made of sheep hair"])
        self.assertEqual(
            out["flags"]["suspected_typo"],
            [{"token": "clotrh", "suggestion": "cloth", "distance": 1}],
        )
        self.assertIn("clotrh", out["references"][0])

    def test_known_word_is_not_flagged(self):
        out = clean_definition(
            "a cloth made of sheep hair",
            self.known,
            self.freq,
            english_vocab=set(self.freq),
            foreign_vocab=set(),
        )
        self.assertEqual(out["flags"]["suspected_typo"], [])

    def test_parenthetical_only_is_flagged(self):
        out = clean_definition(
            "(v.)", self.known, self.freq, english_vocab=set(self.freq), foreign_vocab=set()
        )
        self.assertEqual(out["flags"]["parenthetical_only"], ["(v.)"])


class ReportTest(unittest.TestCase):
    def test_references_are_grouped_across_entries(self):
        entries = [
            {"id": "e1", "headword": "a", "senses": [{"sense_number": 1, "definition": "yard, court"}]},
            {"id": "e2", "headword": "b", "senses": [{"sense_number": 1, "definition": "yard"}]},
        ]
        report = build_report(entries, word_list=None, lexicon_path=None)
        clean = report["clean_glosses"]
        self.assertEqual(clean["reference_counts"]["yard"], 2)
        self.assertEqual(clean["summary"]["entries_scanned"], 2)
        self.assertEqual(clean["summary"]["definitions_multi_reference"], 1)
        self.assertTrue(clean["entries"]["e1"]["flags"]["multi_reference"])
        self.assertFalse(clean["entries"]["e2"]["flags"]["multi_reference"])

    def test_source_definitions_are_kept_verbatim(self):
        entries = [
            {"id": "e1", "headword": "a", "senses": [{"sense_number": 1, "definition": "Item,device"}]}
        ]
        report = build_report(entries, word_list=None, lexicon_path=None)
        sense = report["clean_glosses"]["entries"]["e1"]["senses"][0]
        self.assertEqual(sense["definition"], "Item,device")
        self.assertEqual(sense["references"], ["item", "device"])


if __name__ == "__main__":
    unittest.main()
