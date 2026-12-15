"""Tests for the stricter parallel-pair checker (stdlib unittest).

Every fixture is inline: a small headword set and a handful of pair strings
exercise each flag, so the tests never read the real 14 MB dataset or the
60+ MB of seed files.  One integration test writes a miniature source tree to
a temporary directory and checks dedupe, the old-flag comparison and the
language-tag conflict end to end.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.flagcheck import (
    FLAG_SPECS,
    Lexicon,
    alnum_length,
    build_report,
    flag_pair,
    language_conflicts,
    load_old_flags,
    load_pairs,
    load_review_verdicts,
    notation_variants,
    pair_key,
    script,
    strip_parentheticals,
    target_language,
)

# A miniature lexicon: real headwords plus one notation variant (maʼat).
LEXICON = Lexicon([
    "ሐረር", "ሰብ", "አባ", "i", "ኢ", "ደፍ", "መጥረግ", "አቡራ", "maʼat",
])


class HelperTest(unittest.TestCase):
    def test_target_language(self) -> None:
        self.assertEqual(target_language("har-am"), "am")
        self.assertEqual(target_language("har-en"), "en")
        self.assertEqual(target_language("har-om"), "om")
        self.assertEqual(target_language(""), "")
        self.assertEqual(target_language("xx"), "")

    def test_script(self) -> None:
        self.assertEqual(script("ሐረር"), "ethiopic")
        self.assertEqual(script("dry"), "latin")
        self.assertEqual(script("ሲዲ (CD)"), "mixed")
        self.assertEqual(script("??"), "none")
        self.assertEqual(script("مقال"), "arabic")

    def test_strip_parentheticals(self) -> None:
        self.assertEqual(strip_parentheticals("ደብተር (ደፍጠር)").strip(), "ደብተር")
        self.assertEqual(strip_parentheticals("ሙቅ（ለሙቀት）").strip(), "ሙቅ")

    def test_notation_variants_only_for_latin(self) -> None:
        self.assertEqual(notation_variants("ma?at"), "maʾat")
        self.assertEqual(notation_variants("a%a'ib"), "aʿa'ib")
        # A question mark in Ethiopic is punctuation, not a glottal stop.
        self.assertEqual(notation_variants("መቺ?"), "መቺ?")

    def test_alnum_length_ignores_punctuation(self) -> None:
        self.assertEqual(alnum_length("a, b!"), 2)
        self.assertEqual(alnum_length("  "), 0)

    def test_pair_key_collapses_spelling(self) -> None:
        self.assertEqual(pair_key("ሐረር", "Harar", "am"),
                         pair_key(" ሐረር ", "harar", "am"))

    def test_every_flag_has_a_spec(self) -> None:
        produced = flag_pair("zzz", "?", "en", LEXICON, tag_conflict=True)
        self.assertTrue(set(produced) <= set(FLAG_SPECS))
        self.assertEqual(produced, [f for f in FLAG_SPECS if f in produced])


class FlagTest(unittest.TestCase):
    def flags(self, harari: str, translation: str, lang: str = "en",
              tag_conflict: bool = False) -> list[str]:
        return flag_pair(harari, translation, lang, LEXICON, tag_conflict)

    def test_empty_side(self) -> None:
        self.assertEqual(self.flags("", "word"), ["empty_side"])
        self.assertEqual(self.flags("word", "   "), ["empty_side"])

    def test_placeholder_gloss(self) -> None:
        self.assertIn("placeholder_gloss", self.flags("ሐረር", "???"))
        self.assertIn("placeholder_gloss", self.flags("ሐረር", "75)", "om"))
        self.assertNotIn("placeholder_gloss", self.flags("ሐረር", "wrong"))

    def test_identical_sides(self) -> None:
        self.assertIn("identical_sides", self.flags("ሐረር", "ሐረር", "am"))
        self.assertNotIn("identical_sides", self.flags("ሐረር", "ሐረር!", "am"))

    def test_identity_after_parenthetical(self) -> None:
        # The translation dropped the headword's variant: no meaning added.
        self.assertIn("identity_after_parenthetical",
                      self.flags("ደብተር (ደፍጠር)", "ደብተር", "am"))
        # The translation adds a definition in parentheses: not an identity.
        self.assertNotIn("identity_after_parenthetical",
                         self.flags("ሐላዋ", "ሐላዋ (sweet food)", "am"))

    def test_translation_fragment(self) -> None:
        self.assertIn("translation_fragment",
                      self.flags("መጥረግ , መማሻ", "መጥረግ", "am"))
        self.assertNotIn("translation_fragment",
                         self.flags("መጥረግ", "መጥረግ መማሻ", "am"))

    def test_harari_not_attested(self) -> None:
        self.assertIn("harari_not_attested", self.flags("zzz", "x"))
        self.assertNotIn("harari_not_attested", self.flags("ሐረር", "x", "am"))

    def test_notation_variant_is_attested(self) -> None:
        # ma?at is Leslau's maʼat; the lexicon has maʼat.
        self.assertEqual(LEXICON.attest("ma?at"), "notation")
        self.assertNotIn("harari_not_attested", self.flags("ma?at", "silver"))

    def test_harari_garbled(self) -> None:
        self.assertIn("harari_garbled", self.flags("aha88i'i", "x"))
        self.assertIn("harari_garbled", self.flags("in¢igdy", "x"))
        # '+' is morphological notation and '?' is a glottal stop.
        self.assertNotIn("harari_garbled", self.flags("afiy+noun", "x"))

    def test_translation_markup(self) -> None:
        self.assertIn("translation_markup",
                      self.flags("ሐረር", "quality<< kat>>"))
        self.assertNotIn("translation_markup", self.flags("ሐረር", "quality"))

    def test_unbalanced_parentheses(self) -> None:
        self.assertIn("unbalanced_parentheses",
                      self.flags("ሐረር", "butchered (animal", "am"))
        self.assertIn("unbalanced_parentheses",
                      self.flags("ሴለን(", "Ballast", "en"))
        self.assertNotIn("unbalanced_parentheses",
                         self.flags("ሐረር", "ok (fine)", "am"))

    def test_mixed_script_translation(self) -> None:
        self.assertIn("mixed_script_translation",
                      self.flags("ሐረር", "haajanuuነ እንበለው", "am"))
        # A short parenthetical is a normal Amharic gloss.
        self.assertNotIn("mixed_script_translation",
                         self.flags("ሐረር", "ሙሉ (even number)", "am"))

    def test_translation_language_mismatch(self) -> None:
        self.assertIn("translation_language_mismatch",
                      self.flags("ሐረር", "ሰላም", "en"))
        self.assertIn("translation_language_mismatch",
                      self.flags("ሐረር", "selam", "am"))
        self.assertNotIn("translation_language_mismatch",
                         self.flags("ሐረር", "ሰላም", "am"))

    def test_implausible_length_ratio(self) -> None:
        self.assertIn("implausible_length_ratio",
                      self.flags("ደፍ", "x" * 80, "om"))
        self.assertIn("implausible_length_ratio",
                      self.flags("ሐረር " * 30, "short", "am"))
        self.assertNotIn("implausible_length_ratio",
                         self.flags("ሐረር", "a normal gloss", "am"))

    def test_no_vowel_rule_counts_y(self) -> None:
        # The old rule's false alarms: y is a vowel in these English glosses.
        for gloss in ("dry", "fly", "myrrh", "why"):
            self.assertNotIn("no_vowel_latin_gloss", self.flags("ሐረር", gloss))
        self.assertIn("no_vowel_latin_gloss", self.flags("ሐረር", "bcdf"))

    def test_single_char_requires_unattested(self) -> None:
        # i and ኢ are real headwords, so they are not suspicious.
        self.assertNotIn("single_char_harari", self.flags("i", "yes"))
        self.assertNotIn("single_char_harari", self.flags("ኢ", "yes", "am"))
        self.assertIn("single_char_harari", self.flags("q", "x"))

    def test_language_tag_conflict(self) -> None:
        self.assertIn("language_tag_conflict",
                      self.flags("አቡራ", "karoora", "en", tag_conflict=True))
        self.assertNotIn("language_tag_conflict",
                         self.flags("አቡራ", "karoora", "en"))


class LoaderTest(unittest.TestCase):
    def test_pair_universe_excludes_sentences_and_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            seeds = root / "seeds"
            seeds.mkdir()
            rows = [
                {"type": "PARALLEL", "harariText": "ሐረር", "translation": "Harar",
                 "languagePair": "har-am"},
                {"type": "PARALLEL", "harariText": "ሐረር", "translation": "Harar",
                 "languagePair": "har-am"},  # same content: one pair
                {"type": "SENTENCE", "harariText": "ሐረር ሰብ", "translation": "Harar people",
                 "languagePair": ""},
                {"type": None, "harariText": "ሐረር", "translation": "",
                 "languagePair": "har-en"},  # archive row: no translation
                {"type": "WORD", "harariText": "i", "translation": "yes",
                 "languagePair": "har-en"},
            ]
            (seeds / "parallels.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8",
            )
            corpus = root / "corpus.jsonl"
            corpus.write_text(json.dumps(
                {"harari": "አቡራ", "amharic": ["ቁልፍ"], "oromo": ["fura"]},
                ensure_ascii=False) + "\n", encoding="utf-8")
            pairs, stats = load_pairs(seeds, corpus)

        self.assertEqual(len(pairs), 4)  # 2 seed pairs + 2 corpus glosses
        self.assertEqual(stats["seed_pair_rows"], 3)
        self.assertEqual(stats["corpus_glosses"], 2)
        self.assertEqual({k[0] for k in pairs}, {"am", "en", "om"})

    def test_language_conflicts(self) -> None:
        pairs = {
            ("en", "h", "t"): {},
            ("om", "h", "t"): {},
            ("am", "h", "other"): {},
        }
        self.assertEqual(language_conflicts(pairs), {("h", "t"): ["en", "om"]})

    def test_old_flags_and_review(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            old = root / "old.jsonl"
            old.write_text(json.dumps({
                "flags": ["identical sides"],
                "harariText": "ሐረር", "translation": "ሐረር",
                "languagePair": "har-am", "seedKey": "k1",
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            meta, rows = load_old_flags(old)
            review = root / "review.json"
            review.write_text(json.dumps(
                {"pairs": [{"seed_key": "k1", "verdict": "drop"}]}),
                encoding="utf-8")
            verdicts = load_review_verdicts(review)

        self.assertEqual(rows, 1)
        self.assertEqual(len(meta), 1)
        key = next(iter(meta))
        self.assertEqual(meta[key]["flags"], {"identical sides"})
        self.assertEqual(verdicts, {"k1": "drop"})


class ReportTest(unittest.TestCase):
    """A miniature end-to-end run over a temporary source tree."""

    def test_build_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            seeds = root / "seeds"
            seeds.mkdir()
            rows = [
                {"type": "PARALLEL", "harariText": "ሐረር", "translation": "ሐረር",
                 "languagePair": "har-am", "seedKey": "k1"},
                {"type": "PARALLEL", "harariText": "i", "translation": "yes",
                 "languagePair": "har-en", "seedKey": "k2"},
            ]
            (seeds / "parallels.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8",
            )
            corpus = root / "corpus.jsonl"
            # The same content tagged am and om: a language-tag conflict.
            corpus.write_text("\n".join([
                json.dumps({"harari": "አቡራ", "amharic": ["karoora"],
                            "oromo": []}, ensure_ascii=False),
                json.dumps({"harari": "አቡራ", "amharic": [],
                            "oromo": ["karoora"]}, ensure_ascii=False),
            ]) + "\n", encoding="utf-8")
            old = root / "old.jsonl"
            old.write_text(json.dumps({
                "flags": ["identical sides"], "harariText": "ሐረር",
                "translation": "ሐረር", "languagePair": "har-am", "seedKey": "k1",
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            review = root / "review.json"
            review.write_text(json.dumps(
                {"pairs": [{"seed_key": "k1", "verdict": "drop"}]}),
                encoding="utf-8")

            pairs, stats = load_pairs(seeds, corpus)
            lexicon = Lexicon(["ሐረር", "i", "አቡራ"])
            old_meta, old_rows = load_old_flags(old)
            report = build_report(
                pairs, lexicon, old_meta, load_review_verdicts(review),
                {"seeds": str(seeds)}, stats, old_rows=old_rows,
            )

        self.assertEqual(report["universe"]["unique_pairs"], 4)
        comp = report["comparison"]
        self.assertEqual(comp["old_flagged_pairs"], 1)
        self.assertEqual(comp["agreed_pairs"], 1)
        self.assertEqual(comp["old_flags_considered_clean"], 0)
        # Both copies of the conflicted content are new suspicious pairs.
        self.assertEqual(comp["new_suspicious_pairs"], 2)
        self.assertEqual(report["flags"]["language_tag_conflict"]["count"], 2)
        self.assertEqual(
            report["cross_pair"]["language_tag_conflicts"][0]["languages"],
            ["am", "om"],
        )
        self.assertEqual(report["flags"]["identical_sides"]["count"], 1)


if __name__ == "__main__":
    unittest.main()
