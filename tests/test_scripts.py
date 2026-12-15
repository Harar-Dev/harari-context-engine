"""Unit tests for harari_ctx.scripts using small inline fixtures.

Why inline: the real mapping resources live outside the repo and are large;
the parser, mapping and aligner are exercised on hand-written maps and
lexicons so the suite stays hermetic, fast and independent of external files.
"""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.scripts import (
    ARAB_MAP_NAME,
    AMHARIC_LEXICON_NAME,
    ETHI_MAP_NAME,
    HARARI_LEXICON_NAME,
    align_entries,
    build_mapping,
    fold_latin,
    load_fidel_lexicon,
    main,
    normalize_arabic,
    normalize_ethiopic,
    parse_teckit_map,
)

# Line numbers matter: rules are asserted through their provenance ("file:line").
ETHI_MAP = "\n".join(
    [
        "; TECkit fixture",
        'LHSName "harLatin"',
        "pass(Unicode)",
        "Class[lower] = ('a'..'z')",
        "U+0062 U+0061\t<>\tU+1260",
        "U+0062\t<>\tU+1265",
        "U+0061\t<>\tU+12A0",
        "U+0073 U+0068\t<>\tU+123D",
        "U+0073\t<>\tU+1235",
        "U+0068\t<>\tU+1215",
        "U+0020\t<>\tU+1361",
    ]
) + "\n"

ARAB_MAP = "\n".join(
    [
        "; TECkit fixture",
        "U+0062 U+0061\t<>\tU+0628 U+064E",
        "U+0062\t<>\tU+0628",
        "'harari'\t<>\t'هَرَرِ'",
        "U+0062 U+0061 U+0064\t>\tU+0628 U+0627 U+062F",
        "U+0062 U+0061\t<\tU+0628 U+064F",
    ]
) + "\n"

ENTRIES = [
    {"id": "1", "headword": "ba", "headword_geez": "በ"},
    {"id": "2", "headword": "ba", "headword_geez": "ብ"},
    {"id": "3", "headword": "ba"},
    {"id": "4", "headword": "xa", "headword_geez": "በ"},
    {"id": "5", "headword": "ba", "headword_geez": "በ፞"},
    {"id": "6", "headword": "ab", "headword_geez": "ብ"},
]


class ParseTests(unittest.TestCase):
    def test_parses_codepoint_rules_and_skips_noise(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ethi.map"
            path.write_text(ETHI_MAP, encoding="utf-8")
            rules = parse_teckit_map(path)
        self.assertEqual(len(rules), 7)  # comment/class lines are not rules
        first = rules[0]
        self.assertEqual(
            (first.left, first.right, first.direction, first.line), ("ba", "በ", "<>", 5)
        )
        self.assertEqual(rules[-1].right, "፡")  # space -> Ethiopic word space

    def test_parses_quoted_word_rule(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "arab.map"
            path.write_text(ARAB_MAP, encoding="utf-8")
            rules = parse_teckit_map(path)
        quoted = [r for r in rules if r.left == "harari"]
        self.assertEqual(len(quoted), 1)
        self.assertEqual(quoted[0].right, "هَرَرِ")


class FoldTests(unittest.TestCase):
    def test_macron_becomes_length_marker_and_marks_are_stripped(self):
        self.assertEqual(fold_latin("Bāḥ"), "bâh")

    def test_glottal_apostrophes_fold_to_modifier_apostrophe(self):
        self.assertEqual(fold_latin("ʾaʔa"), "ʼaʼa")

    def test_schwa_is_dropped(self):
        self.assertEqual(fold_latin("kət"), "kt")

    def test_map_letters_are_kept(self):
        self.assertEqual(fold_latin("ȧḋḣṡṫż"), "ȧḋḣṡṫż")


class NormalizeTests(unittest.TestCase):
    def test_ethiopic_vowel_length_mark_becomes_third_order(self):
        self.assertEqual(normalize_ethiopic("በ፞"), "ባ")

    def test_ethiopic_keeps_only_ethiopic_characters(self):
        self.assertEqual(normalize_ethiopic("aብበይ"), "ብበይ")

    def test_ethiopic_drops_combining_acute(self):
        self.assertEqual(normalize_ethiopic("ኤ\u0301"), "ኤ")

    def test_arabic_drops_marks_and_folds_variants(self):
        self.assertEqual(normalize_arabic("بَحَر"), "بحر")
        self.assertEqual(normalize_arabic("أَلِف"), "الف")
        self.assertEqual(normalize_arabic("مُصْطَفَى"), "مصطفي")
        self.assertEqual(normalize_arabic("زَكَاة"), "زكاه")


class LexiconTests(unittest.TestCase):
    def test_both_lexicon_shapes_load_as_word_lists(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "harari.json").write_text('{"ሀ": 2, "ለ": 1}', encoding="utf-8")
            (d / "amharic.json").write_text('["ለ", "ሉ"]', encoding="utf-8")
            self.assertEqual(load_fidel_lexicon(d / "harari.json"), ["ሀ", "ለ"])
            self.assertEqual(load_fidel_lexicon(d / "amharic.json"), ["ለ", "ሉ"])


class MappingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        d = Path(self._tmp.name)
        (d / "ethi.map").write_text(ETHI_MAP, encoding="utf-8")
        (d / "arab.map").write_text(ARAB_MAP, encoding="utf-8")
        self.mapping, self.meta = build_mapping(
            d / "ethi.map", d / "arab.map", ["በረ"], ["ሸማ"]
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_longest_match_wins(self):
        # "ba" is one rule, so it beats b + a; same for the Arabic "bad" rule.
        self.assertEqual(self.mapping.transliterate("ba", "geez").text, "በ")
        self.assertEqual(self.mapping.transliterate("bad", "arabic").text, "باد")

    def test_unknown_letter_marks_word_incomplete(self):
        result = self.mapping.transliterate("bax", "geez")
        self.assertFalse(result.ok)
        self.assertEqual(result.misses, ("x",))

    def test_provenance_names_map_rule_and_attesting_lexicon(self):
        form = self.mapping.pair("ba", "geez")
        self.assertEqual(form.text, "በ")
        self.assertIn("ethi.map:5", form.sources)
        self.assertIn(HARARI_LEXICON_NAME, form.sources)
        self.assertNotIn(AMHARIC_LEXICON_NAME, form.sources)  # በ is not in ሸማ

    def test_arabic_word_exception_is_normalized(self):
        self.assertEqual(self.mapping.pair("harari", "arabic").text, "هرر")

    def test_stats_count_keys_per_script(self):
        stats = self.mapping.stats()
        self.assertEqual(stats["latin_keys"], 8)
        self.assertEqual(stats["keys_with_geez"], 6)
        self.assertEqual(stats["keys_with_arabic"], 4)
        self.assertEqual(stats["keys_with_both"], 2)
        self.assertEqual(self.meta["resources"]["ethi.map"]["usable_rules"], 6)


class AlignTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        d = Path(self._tmp.name)
        (d / "ethi.map").write_text(ETHI_MAP, encoding="utf-8")
        (d / "arab.map").write_text(ARAB_MAP, encoding="utf-8")
        self.mapping, _ = build_mapping(d / "ethi.map", d / "arab.map")

    def tearDown(self):
        self._tmp.cleanup()

    def test_verdicts_per_entry(self):
        aligned = align_entries(ENTRIES, self.mapping, max_examples=1)
        geez = aligned["scripts"]["geez"]
        self.assertEqual(geez["entries_checked"], 4)
        self.assertEqual(geez["agree"], 1)
        self.assertEqual(geez["conflict"], 2)
        self.assertEqual(geez["agree_ignoring_initial_vowel"], 1)
        self.assertEqual(geez["entries_missing_existing"], 1)
        self.assertEqual(geez["no_mapping"], 1)
        self.assertEqual(len(aligned["conflicts"]["geez"]), 1)  # capped

    def test_arabic_is_all_missing_when_field_absent(self):
        aligned = align_entries(ENTRIES, self.mapping)
        self.assertEqual(aligned["scripts"]["arabic"]["entries_missing_existing"], 6)
        self.assertEqual(aligned["scripts"]["arabic"]["entries_checked"], 0)


class MainTests(unittest.TestCase):
    def test_main_writes_report_from_fixture_resources(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            external = root / "external"
            (external / "github").mkdir(parents=True)
            (external / "corpus").mkdir()
            (external / "github" / ETHI_MAP_NAME).write_text(ETHI_MAP, encoding="utf-8")
            (external / "github" / ARAB_MAP_NAME).write_text(ARAB_MAP, encoding="utf-8")
            (external / "corpus" / HARARI_LEXICON_NAME).write_text(
                '{"በረ": 3}', encoding="utf-8"
            )
            (external / "corpus" / AMHARIC_LEXICON_NAME).write_text(
                '["ሸማ"]', encoding="utf-8"
            )
            dataset = root / "dataset.json"
            dataset.write_text(json.dumps({"entries": ENTRIES}), encoding="utf-8")
            out = root / "results" / "script_alignment.json"

            with contextlib.redirect_stdout(io.StringIO()):
                code = main(
                    [
                        "--dataset", str(dataset),
                        "--external", str(external),
                        "--out", str(out),
                        "--max-examples", "2",
                    ]
                )

            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["entries_total"], 6)
        for script in ("geez", "arabic"):
            section = report["scripts"][script]
            for key in ("entries_checked", "agree", "conflict", "entries_missing_existing"):
                self.assertIn(key, section)
        self.assertEqual(report["scripts"]["geez"]["agree"], 1)
        self.assertEqual(report["mapping"]["resources"][ETHI_MAP_NAME]["rules_parsed"], 7)


if __name__ == "__main__":
    unittest.main()
