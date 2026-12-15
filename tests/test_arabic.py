"""Unit tests for harari_ctx.arabic using small inline fixtures.

Why inline: the real dataset and TECkit maps live outside the repo and are
large, so every stage (folding, tokenization, EM alignment, tables, holdout,
coverage, conflicts, CLI) is exercised on hand-written data that stays fast
and hermetic.
"""
from __future__ import annotations

import contextlib
import collections
import io
import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.arabic import (
    NO_LETTER,
    AlignmentModel,
    ArabicModel,
    AttestedPair,
    Counts,
    _clean_latin_headword,
    _levenshtein,
    _metrics,
    _vowel_outcomes_dict,
    align_latin,
    collect_pairs,
    conflicts,
    consonant_skeleton,
    coverage,
    fold_arabic_letters,
    geez_tokens,
    holdout_geez,
    holdout_latin,
    latin_tokens,
    latin_vowel_outcomes,
    main,
    split_pairs,
    split_syllable,
    top_outcome,
    viterbi_counts,
    vowel_key,
)
from harari_ctx.scripts import build_mapping


def pair(geez: str, arabic: str, latin: str = "", entry_id: str = "e", source: str = "fixture") -> AttestedPair:
    return AttestedPair(latin=latin, geez=geez, arabic=arabic, entry_id=entry_id, source=source)


# A tiny but fully consistent corpus: each Ge'ez consonant always attests the
# same Arabic letter, so a correct aligner must recover the identity.
CONSISTENT = [
    pair("በረ", "بر"),
    pair("በተ", "بت"),
    pair("ረተ", "رت"),
    pair("በረተ", "برت"),
    pair("ተበ", "تب"),
    pair("ረበ", "رب"),
    pair("ተረ", "تر"),
    pair("በረተ", "برت", entry_id="e2"),
]

ETHI_MAP = "\n".join(
    [
        "; TECkit fixture",
        "U+0062 U+0061\t<>\tU+1260",
        "U+0062\t<>\tU+1265",
        "U+0061\t<>\tU+12A0",
    ]
) + "\n"
ARAB_MAP = "\n".join(["; TECkit fixture", "U+0062\t<>\tU+0628"]) + "\n"


class FoldTests(unittest.TestCase):
    def test_presentation_forms_fold_to_base_letters(self):
        # U+FE91 is the initial form of beh, U+FEAE the final form of reh.
        self.assertEqual(fold_arabic_letters("\ufe91\ufeae"), "بر")

    def test_marks_and_variants_are_folded(self):
        self.assertEqual(fold_arabic_letters("أَبَا"), "ابا")
        self.assertEqual(fold_arabic_letters("إىة"), "ايه")
        self.assertEqual(fold_arabic_letters("بَـا"), "با")
        self.assertEqual(fold_arabic_letters("abc"), "")


class SyllableTests(unittest.TestCase):
    def test_vowel_order_is_the_eighth_part(self):
        self.assertEqual(split_syllable("በ"), (0x1260, 0))
        self.assertEqual(split_syllable("ባ"), (0x1260, 3))
        self.assertEqual(split_syllable("ብ"), (0x1260, 5))
        self.assertEqual(split_syllable("አ"), (0x12A0, 0))

    def test_non_syllables_return_none(self):
        self.assertIsNone(split_syllable("a"))
        self.assertIsNone(split_syllable("፡"))  # Ethiopic wordspace

    def test_tokens_interleave_row_and_vowel(self):
        self.assertEqual(geez_tokens("በረ"), [("R", 0x1260), ("V", 0), ("R", 0x1228), ("V", 0)])
        self.assertEqual(latin_tokens("ab"), [("L", "a"), ("L", "b")])

    def test_latin_headword_keeps_first_variant(self):
        self.assertEqual(_clean_latin_headword("ab, cd"), "ab")
        self.assertEqual(_clean_latin_headword("(altä)ēmāra"), "êmâra")
        self.assertEqual(_clean_latin_headword("['x'] y"), "y")


class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.streams = [(geez_tokens(p.geez), list(p.arabic)) for p in CONSISTENT]
        self.model = AlignmentModel.train(self.streams)

    def test_em_recovers_the_identity_mapping(self):
        for row, letter in ((0x1260, "ب"), (0x1228, "ر"), (0x1270, "ت")):
            top = self.model.top(("R", row)) or ("", 0.0)
            self.assertEqual(top[0], letter)

    def test_viterbi_counts_are_integer_support(self):
        counts = viterbi_counts(self.model, CONSISTENT, "geez")
        # every consonant occurs six times in the fixture
        self.assertEqual(counts.row[0x1260]["ب"], 6)
        self.assertEqual(counts.row[0x1228]["ر"], 6)
        self.assertEqual(counts.row[0x1270]["ت"], 6)
        # provenance examples are capped and name the attested pair
        examples = counts.examples[(("R", 0x1260), "ب")]
        self.assertLessEqual(len(examples), 3)
        self.assertTrue(all("በ" in ex and "ب" in ex for ex in examples))

    def test_empty_streams_train_to_an_empty_model(self):
        self.assertEqual(AlignmentModel.train([]).probs, {})


class TableAndPredictionTests(unittest.TestCase):
    def setUp(self):
        self.model = AlignmentModel.train([(geez_tokens(p.geez), list(p.arabic)) for p in CONSISTENT])
        self.counts = viterbi_counts(self.model, CONSISTENT, "geez")
        self.arabic = ArabicModel(self.counts, Counts(), geez_probs=self.model)

    def test_row_table_lists_support_and_share(self):
        table = self.arabic.row_table()
        top = table[0x1260][0]
        self.assertEqual(top.letter, "ب")
        self.assertEqual(top.count, 6)
        # share is the EM probability, not the hard count ratio
        self.assertAlmostEqual(top.share, self.model.probs[("R", 0x1260)]["ب"])

    def test_prediction_concatenates_consonants(self):
        prediction = self.arabic.predict_geez("በረ")
        self.assertEqual(prediction.text, "بر")
        self.assertEqual(prediction.confidence, "high")
        self.assertEqual(prediction.misses, ())

    def test_unknown_syllable_is_a_miss_and_low_confidence(self):
        prediction = self.arabic.predict_geez("በዠ")
        self.assertEqual(prediction.misses, ("ዠ",))
        self.assertEqual(prediction.confidence, "low")

    def test_vowel_letter_is_emitted_only_above_the_threshold(self):
        counts = Counts()
        counts.row[0x1260]["ب"] = 10
        counts.vowel[3]["ا"] = 9
        counts.vowel[3]["ي"] = 1
        probs = AlignmentModel(
            {
                ("R", 0x1260): {"ب": 1.0},
                ("V", 3): {"ا": 0.95, "ي": 0.05},
            }
        )
        model = ArabicModel(counts, Counts(), min_vowel_prob=0.9, geez_probs=probs)
        self.assertEqual(model.predict_geez("ባ").text, "با")
        strict = ArabicModel(counts, Counts(), min_vowel_prob=0.99, geez_probs=probs)
        self.assertEqual(strict.predict_geez("ባ").text, "ب")

    def test_vowel_letter_equal_to_consonant_is_not_doubled(self):
        counts = Counts()
        counts.row[0x12C8]["و"] = 10  # ወ
        counts.vowel[6]["و"] = 10  # o
        probs = AlignmentModel({("R", 0x12C8): {"و": 1.0}, ("V", 6): {"و": 1.0}})
        model = ArabicModel(counts, Counts(), geez_probs=probs)
        self.assertEqual(model.predict_geez("ዎ").text, "و")

    def test_latin_prediction_uses_the_latin_table(self):
        latin_pairs = [pair("", "بر", latin="br") for _ in range(3)] + [
            pair("", "بت", latin="bt"),
            pair("", "رت", latin="rt"),
        ]
        model = AlignmentModel.train([(latin_tokens(p.latin), list(p.arabic)) for p in latin_pairs])
        counts = viterbi_counts(model, latin_pairs, "latin")
        arabic = ArabicModel(Counts(), counts, latin_probs=model)
        self.assertEqual(arabic.predict_latin("br").text, "بر")


class VowelOutcomeTests(unittest.TestCase):
    """The aligned outcome model that lets a Latin vowel write nothing."""

    def setUp(self):
        # A hand-set model: the Latin vowels only ever write their own mater,
        # except short e, which has no Arabic spelling in these pairs.
        self.pairs = [
            pair("", "با", latin="ba"),
            pair("", "ب", latin="be"),
            pair("", "بي", latin="bê"),
        ]
        self.model = AlignmentModel(
            {
                ("L", "b"): {"ب": 0.8, "ا": 0.01},
                ("L", "a"): {"ا": 0.8, "ب": 0.01},
                ("L", "e"): {"ت": 0.8},
                ("L", "ê"): {"ي": 0.8},
                AlignmentModel.NULL: {"ب": 0.01, "ا": 0.01, "ي": 0.01},
            }
        )

    def test_vowel_key_groups_by_base_and_length(self):
        self.assertEqual(vowel_key("a"), ("a", "short"))
        self.assertEqual(vowel_key("â"), ("a", "long"))
        self.assertEqual(vowel_key("ê"), ("e", "long"))

    def test_tie_prefers_the_empty_outcome(self):
        self.assertEqual(top_outcome(collections.Counter({"ا": 2, NO_LETTER: 2})), NO_LETTER)

    def test_alignment_can_leave_a_letter_unmatched(self):
        outcomes = align_latin(self.model, "be", "ب")
        self.assertEqual(len(outcomes), 2)
        self.assertIsNone(outcomes[1])  # the short e writes nothing

    def test_outcomes_count_written_and_unwritten_vowels(self):
        table = latin_vowel_outcomes(self.model, self.pairs)
        self.assertGreaterEqual(table[("a", "short")]["ا"], 1)
        self.assertGreaterEqual(table[("e", "short")][NO_LETTER], 1)
        self.assertGreaterEqual(table[("e", "long")]["ي"], 1)

    def test_prediction_skips_a_vowel_with_no_attested_letter(self):
        counts = Counts()
        counts.latin["b"]["ب"] = 10
        model = AlignmentModel({("L", "b"): {"ب": 1.0}})
        vowels = {("e", "short"): collections.Counter({NO_LETTER: 5})}
        arabic = ArabicModel(Counts(), counts, latin_probs=model, latin_vowel_counts=vowels)
        self.assertEqual(arabic.predict_latin("be").text, "ب")

    def test_report_table_keeps_the_empty_outcome(self):
        rendered = _vowel_outcomes_dict({("e", "short"): collections.Counter({NO_LETTER: 3, "ث": 1})})
        outcomes = rendered["e (short)"]["outcomes"]
        self.assertIsNone(outcomes[0]["arabic"])
        self.assertEqual(outcomes[0]["count"], 3)

    def test_holdout_latin_reports_both_predictors(self):
        # The same split is scored with and without the vowel outcome model;
        # both must return a full metric block.
        improved = holdout_latin(self.pairs, holdout_mod=2)
        baseline = holdout_latin(self.pairs, holdout_mod=2, use_vowel_outcomes=False)
        for result in (improved, baseline):
            self.assertIn("exact_match", result)
            self.assertIn("consonant_skeleton", result)
            self.assertIn("cer", result)



    def test_split_is_deterministic_and_disjoint(self):
        pairs = CONSISTENT + [pair("በረ", "بر")]  # duplicated spelling
        train, test = split_pairs(pairs, holdout_mod=2)
        self.assertEqual(len(train) + len(test), len(pairs))
        self.assertEqual(set(id(p) for p in train) & set(id(p) for p in test), set())
        # identical pairs hash to the same bucket, so they never straddle
        same = [p for p in pairs if p.geez == "በረ" and p.arabic == "بر"]
        sides = {id(p) in {id(x) for x in test} for p in same}
        self.assertEqual(len(sides), 1)
        train2, test2 = split_pairs(pairs, holdout_mod=2)
        self.assertEqual([p.arabic for p in test], [p.arabic for p in test2])

    def test_metrics_on_perfect_predictions(self):
        result = _metrics([("بر", "بر"), ("بت", "بت")])
        self.assertEqual(result["exact_match"], 1.0)
        self.assertEqual(result["consonant_skeleton"], 1.0)
        self.assertEqual(result["cer"], 0.0)

    def test_skeleton_ignores_mater_lectionis(self):
        self.assertEqual(consonant_skeleton("اببا"), "بب")
        self.assertEqual(consonant_skeleton("بر"), "بر")

    def test_levenshtein(self):
        self.assertEqual(_levenshtein("", "اب"), 2)
        self.assertEqual(_levenshtein("بر", "بر"), 0)
        self.assertEqual(_levenshtein("برت", "بت"), 1)

    def test_holdout_on_a_consistent_corpus_is_perfect(self):
        pairs = [pair(geez, arabic, entry_id=f"e{i}") for i, (geez, arabic) in enumerate(
            [("በረ", "بر"), ("በተ", "بت"), ("ረተ", "رت"), ("በረተ", "برت"), ("ተበ", "تب"),
             ("ረበ", "رب"), ("ተረ", "تر"), ("በረ", "بر"), ("በተ", "بت"), ("ረተ", "رت")]
        )]
        result = holdout_geez(pairs, holdout_mod=5)
        self.assertGreater(result["test"], 0)
        self.assertEqual(result["exact_match"], 1.0)
        self.assertEqual(result["consonant_skeleton"], 1.0)
        self.assertIn("high", result["by_confidence"])


class CoverageTests(unittest.TestCase):
    def setUp(self):
        model = AlignmentModel.train([(geez_tokens(p.geez), list(p.arabic)) for p in CONSISTENT])
        counts = viterbi_counts(model, CONSISTENT, "geez")
        self.arabic = ArabicModel(counts, Counts(), geez_probs=model)

    def test_buckets_and_skips(self):
        entries = [
            {"id": "1", "headword_geez": "በረ"},
            {"id": "2", "headword_geez": "በዠ"},  # unattested row
            {"id": "3", "headword_geez": "በረ", "headword_arabic": "بر"},  # already has Arabic
            {"id": "4", "headword": "ba"},  # no Ge'ez
            {"id": "5", "headword_geez": "abc"},  # unusable Ge'ez
        ]
        result = coverage(entries, self.arabic)
        self.assertEqual(result["entries_missing_arabic"], 4)
        self.assertEqual(result["no_geez"], 1)
        self.assertEqual(result["unusable_geez"], 1)
        self.assertEqual(result["mappable"], 2)
        self.assertEqual(result["high"], 1)
        self.assertEqual(result["low"], 1)
        self.assertEqual(result["examples"]["high"][0]["proposed"], "بر")

    def test_low_confidence_is_split_by_cause(self):
        entries = [{"id": "1", "headword_geez": "በዠ"}]
        result = coverage(entries, self.arabic)
        self.assertEqual(result["low"], 1)
        self.assertEqual(result["low_with_misses"], 1)


class ConflictTests(unittest.TestCase):
    def test_split_row_is_reported_with_candidates(self):
        counts = Counts()
        counts.row[0x1320]["ك"] = 6
        counts.row[0x1320]["ط"] = 4
        counts.examples[(("R", 0x1320), "ك")] = ["ጥ>ك"]
        counts.examples[(("R", 0x1320), "ط")] = ["ጠ>ط"]
        found = conflicts(counts)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["token"], "ጠ")
        self.assertEqual(found[0]["candidates"][0]["arabic"], "ك")
        self.assertEqual(found[0]["candidates"][0]["examples"], ["ጥ>ك"])

    def test_dominant_row_is_not_a_conflict(self):
        counts = Counts()
        counts.row[0x1260]["ب"] = 19
        counts.row[0x1260]["ت"] = 1
        self.assertEqual(conflicts(counts), [])

    def test_cap_is_respected(self):
        counts = Counts()
        for row in range(0x1200, 0x1200 + 8 * 10, 8):
            counts.row[row]["ب"] = 5
            counts.row[row]["ت"] = 5
        self.assertEqual(len(conflicts(counts, max_conflicts=3)), 3)


class PairTests(unittest.TestCase):
    def test_collects_geez_and_latin_pairs_and_counts_skips(self):
        entries = [
            {"id": "1", "headword": "ba", "headword_geez": "በ", "headword_arabic": "ب"},
            {"id": "2", "headword": "ba", "headword_arabic": "با"},
            {"id": "3", "headword": "ba", "headword_geez": "በ"},
            {"id": "4", "headword": "ba", "headword_geez": "በ", "headword_arabic": "abc"},
        ]
        collection = collect_pairs(entries)
        self.assertEqual(len(collection.geez), 1)
        self.assertEqual(len(collection.latin), 2)  # entries 1 and 2
        self.assertEqual(collection.stats["arabic_unusable"], 1)
        self.assertEqual(collection.stats["geez_arabic_pairs"], 1)

    def test_mixed_latin_geez_field_uses_the_mapping(self):
        with tempfile.TemporaryDirectory() as td:
            ethi = Path(td) / "ethi.map"
            arab = Path(td) / "arab.map"
            ethi.write_text(ETHI_MAP, encoding="utf-8")
            arab.write_text(ARAB_MAP, encoding="utf-8")
            mapping, _ = build_mapping(ethi, arab)
        entries = [{"id": "1", "headword": "ba", "headword_geez": "ba", "headword_arabic": "با"}]
        pair_list = collect_pairs(entries, mapping).geez
        self.assertEqual(len(pair_list), 1)
        self.assertEqual(pair_list[0].geez, "በ")


class MainTests(unittest.TestCase):
    def test_main_writes_the_derivation_report(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            maps = root / "maps"
            maps.mkdir()
            (maps / "har-latn2ethi.map").write_text(ETHI_MAP, encoding="utf-8")
            (maps / "har-latn2arab.map").write_text(ARAB_MAP, encoding="utf-8")
            entries = [
                {"id": f"e{i}", "headword": geez, "headword_geez": geez, "headword_arabic": arabic}
                for i, (geez, arabic) in enumerate(
                    [("በረ", "بر"), ("በተ", "بت"), ("ረተ", "رت"), ("በረተ", "برت"), ("ተበ", "تب")]
                )
            ]
            dataset = root / "dataset.json"
            dataset.write_text(json.dumps({"entries": entries}), encoding="utf-8")
            out = root / "results" / "arabic_derivation.json"

            with contextlib.redirect_stdout(io.StringIO()):
                code = main(
                    [
                        "--dataset", str(dataset),
                        "--maps-dir", str(maps),
                        "--out", str(out),
                        "--holdout-mod", "2",
                    ]
                )

            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["pairs"]["geez_arabic_pairs"], 5)
        self.assertIn("geez_consonants", report["tables"])
        self.assertIn("latin_vowels", report["tables"])
        self.assertIn("geez_to_arabic", report["holdout"])
        self.assertIn("latin_to_arabic", report["comparison"])
        self.assertIn("coverage", report)
        self.assertIn("conflicts", report)
        self.assertEqual(report["method"]["holdout_mod"], 2)


if __name__ == "__main__":
    unittest.main()
