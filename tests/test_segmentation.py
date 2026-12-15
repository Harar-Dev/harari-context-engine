"""Tests for the segmentation layer (stdlib unittest).

Every fixture is inline: the segmenter only needs a handful of lexemes and an
affix inventory, so these tests never read the 42 MB lexicon or the corpus.
"""
from __future__ import annotations

import unittest
from collections import Counter

from harari_ctx.concordance import LexemeIndex
from harari_ctx.segmentation import (
    Affix,
    AffixInventory,
    Segmenter,
    _suffix_forms,
    _vowel_less,
    build_inventory,
    collect_unmatched,
    confidence_tier,
    discover_affixes,
    finalize_stats,
    grammar_seeds,
    latin_hint,
    script_of,
    split_chain,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

BASE_FORMS = frozenset({"ቤት", "ጋር", "ሞሻ", "ባይቲ"})


def _affix(form: str, kind: str = "suffix", script: str = "geez", confidence: str = "high") -> Affix:
    return Affix(
        form=form,
        kind=kind,
        script=script,
        confidence=confidence,
        gloss="test affix",
        stats={"tokens": 10, "base_types": 10},
    )


INVENTORY = AffixInventory(
    [
        _affix("ቤ"),
        _affix("ች"),
        _affix("ያች"),
        _affix("ም"),
        _affix("ዞ"),
        _affix("ችቤ"),
        _affix("አ", kind="prefix"),
        _affix("ዚ", kind="prefix"),
        _affix("ሽ", confidence="low"),
    ]
)


class SplitChainTest(unittest.TestCase):
    def test_empty_surface_is_an_empty_chain(self) -> None:
        self.assertEqual(split_chain("", {"ቤ"}, 3), ())

    def test_prefers_the_fewest_parts(self) -> None:
        # ችቤ is listed as one affix and as ች + ቤ; the one-part reading wins.
        self.assertEqual(split_chain("ችቤ", {"ች", "ቤ", "ችቤ"}, 3), ("ችቤ",))

    def test_falls_back_to_smaller_parts(self) -> None:
        self.assertEqual(split_chain("ችቤ", {"ች", "ቤ"}, 3), ("ች", "ቤ"))

    def test_respects_max_parts(self) -> None:
        self.assertIsNone(split_chain("ችቤ", {"ች", "ቤ"}, 1))

    def test_unknown_material_is_not_forced(self) -> None:
        self.assertIsNone(split_chain("ችሽ", {"ች", "ቤ"}, 3))


class SegmenterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.segmenter = Segmenter(BASE_FORMS, INVENTORY)

    def test_suffix_split(self) -> None:
        segment, _ = self.segmenter.segment("ጋርቤ")
        self.assertIsNotNone(segment)
        self.assertEqual(segment.base, "ጋር")
        self.assertEqual(segment.suffixes, ("ቤ",))

    def test_prefix_split(self) -> None:
        segment, _ = self.segmenter.segment("ዚጋር")
        self.assertIsNotNone(segment)
        self.assertEqual(segment.base, "ጋር")
        self.assertEqual(segment.prefixes, ("ዚ",))

    def test_prefix_and_suffix_together(self) -> None:
        segment, _ = self.segmenter.segment("ዚሞሻችቤ")
        self.assertIsNotNone(segment)
        self.assertEqual(segment.base, "ሞሻ")
        self.assertEqual(segment.prefixes, ("ዚ",))
        self.assertEqual(segment.suffixes, ("ችቤ",))

    def test_longest_base_wins(self) -> None:
        # Both ጋር and ጋርቤ are lexemes; the longer base explains more of the token.
        segmenter = Segmenter(frozenset({"ጋር", "ጋርቤ"}), INVENTORY)
        segment, _ = segmenter.segment("ጋርቤ")
        self.assertEqual(segment.base, "ጋርቤ")

    def test_no_split_without_a_known_affix(self) -> None:
        segment, alternatives = self.segmenter.segment("ጋርሽሽ")
        self.assertIsNone(segment)
        self.assertEqual(alternatives, 0)

    def test_low_confidence_affix_is_not_a_rule(self) -> None:
        # ሽ exists in the inventory but only as low confidence.
        segment, _ = self.segmenter.segment("ጋርሽ")
        self.assertIsNone(segment)

    def test_no_base_means_no_segmentation(self) -> None:
        segment, _ = self.segmenter.segment("ቤ")
        self.assertIsNone(segment)

    def test_ambiguity_is_counted(self) -> None:
        # ቤትቤ: base ቤት + ቤ, and base ቤት... only one base length, but ቤት is a
        # single analysis; a second one comes from ቤት as a prefix? No - the
        # same base can be reached with different affix chains only when the
        # chain has two readings, so this stays unambiguous.
        segment, alternatives = self.segmenter.segment("ቤትችቤ")
        self.assertIsNotNone(segment)
        self.assertEqual(segment.suffixes, ("ችቤ",))
        self.assertEqual(alternatives, 1)


class DiscoveryTest(unittest.TestCase):
    def test_counts_only_lexeme_residuals(self) -> None:
        unmatched = Counter({"ጋርቤ": 3, "ሞሻቤ": 2, "ቤጋር": 1})
        found = discover_affixes(
            unmatched,
            base_forms=frozenset({"ጋር", "ሞሻ"}),
            attested=frozenset({"ጋር"}),
            kind="suffix",
        )
        self.assertEqual(found["ቤ"]["tokens"], 5)
        self.assertEqual(len(found["ቤ"]["bases"]), 2)
        self.assertEqual(found["ቤ"]["attested"], {"ጋር"})

    def test_short_residuals_are_ignored(self) -> None:
        # A one-character base (ቤ) carries no morphological evidence.
        found = discover_affixes(
            Counter({"ቤሽ": 1}),
            base_forms=frozenset({"ቤ"}),
            attested=frozenset({"ቤ"}),
            kind="suffix",
        )
        self.assertEqual(found, {})

    def test_prefix_discovery(self) -> None:
        found = discover_affixes(
            Counter({"አጋር": 2, "አሞሻ": 1}),
            base_forms=frozenset({"ጋር", "ሞሻ"}),
            attested=frozenset({"ጋር", "ሞሻ"}),
            kind="prefix",
        )
        self.assertEqual(found["አ"]["tokens"], 3)
        self.assertEqual(len(found["አ"]["bases"]), 2)


class ConfidenceTest(unittest.TestCase):
    def test_finalize_stats(self) -> None:
        stats = finalize_stats(
            {"tokens": 10, "bases": Counter({"ጋር": 6, "ሞሻ": 4}), "attested": {"ጋር"}}
        )
        self.assertEqual(stats["base_types"], 2)
        self.assertEqual(stats["attested_base_types"], 1)
        self.assertEqual(stats["attested_share"], 0.5)
        self.assertEqual(stats["top_base_share"], 0.6)

    def test_suffix_tiers(self) -> None:
        strong = {
            "tokens": 100,
            "base_types": 40,
            "attested_base_types": 30,
            "attested_share": 0.75,
        }
        self.assertEqual(confidence_tier(strong, "suffix"), "high")
        weak = {
            "tokens": 100,
            "base_types": 40,
            "attested_base_types": 5,
            "attested_share": 0.125,
        }
        self.assertEqual(confidence_tier(weak, "suffix"), "low")

    def test_prefixes_need_more_evidence_than_suffixes(self) -> None:
        stats = {
            "tokens": 60,
            "base_types": 20,
            "attested_base_types": 12,
            "attested_share": 0.6,
        }
        self.assertEqual(confidence_tier(stats, "suffix"), "medium")
        self.assertEqual(confidence_tier(stats, "prefix"), "medium")
        borderline = {
            "tokens": 60,
            "base_types": 14,
            "attested_base_types": 12,
            "attested_share": 0.85,
        }
        # 14 types is enough for a suffix but not for a prefix.
        self.assertEqual(confidence_tier(borderline, "suffix"), "medium")
        self.assertEqual(confidence_tier(borderline, "prefix"), "low")


class SeedTest(unittest.TestCase):
    def test_only_hyphenated_cells_are_affixes(self) -> None:
        self.assertEqual(_suffix_forms("-āč (-ach)"), ["āč", "ach"])
        self.assertEqual(_suffix_forms("-it / -t"), ["it", "t"])
        # whole words listed in the same tables are examples, not affixes
        self.assertEqual(_suffix_forms("axāxāč (also axaxié)"), [])
        self.assertEqual(_suffix_forms("ənñāč"), [])

    def test_grammar_seeds_carry_their_citation(self) -> None:
        grammar = {
            "nouns": [
                {
                    "form": "-āč (-ach)",
                    "category": "plural-suffix",
                    "gloss": "plural suffix",
                    "confidence": "high",
                }
            ]
        }
        seeds = grammar_seeds(grammar, {})
        ach = [seed for seed in seeds if seed["form"] == "ach"]
        self.assertTrue(ach)
        self.assertTrue(any(seed["evidence_kind"] == "grammar_reference" for seed in ach))
        self.assertTrue(any("grammar_reference.json" in seed["source"] for seed in ach))

    def test_consonant_skeleton(self) -> None:
        self.assertEqual(_vowel_less("khâ"), "kh")
        self.assertEqual(_vowel_less("ach"), "ch")
        self.assertEqual(_vowel_less("yach"), "ych")

    def test_latin_hint_needs_the_whole_table(self) -> None:
        self.assertIsNone(latin_hint("ቤ", {}))
        self.assertEqual(latin_hint("ቤ", {"ቤ": "be"}), "be")


class InventoryTest(unittest.TestCase):
    def test_grammar_seed_is_admitted_even_without_corpus_support(self) -> None:
        seeded = [
            {
                "form": "-kha",
                "kind": "suffix",
                "gloss": "your (m.)",
                "confidence": "high",
                "source": "grammar_reference.json pronouns[12]",
                "evidence_kind": "grammar_reference",
            }
        ]
        inventory = build_inventory(seeded, {}, frozenset(), frozenset(), {}, {})
        record = inventory.get("suffix", "latin", "kha")
        self.assertIsNotNone(record)
        self.assertEqual(record.confidence, "high")
        self.assertTrue(record.usable)

    def test_one_letter_seed_without_corpus_support_is_listed_not_used(self) -> None:
        seeded = [
            {
                "form": "-e",
                "kind": "suffix",
                "gloss": "my",
                "confidence": "high",
                "source": "grammar_reference.json pronouns[10]",
                "evidence_kind": "grammar_reference",
            }
        ]
        inventory = build_inventory(seeded, {}, frozenset(), frozenset(), {}, {})
        record = inventory.get("suffix", "latin", "e")
        self.assertEqual(record.confidence, "high")
        self.assertFalse(record.usable)

    def test_composition_needs_high_confidence_parts(self) -> None:
        # 30 distinct bases with all of them attested reaches the high tier
        bases = {f"ጋ{i}": 1 for i in range(30)}
        attested = set(bases)
        discovered = {
            "suffix": {
                form: {"tokens": 60, "bases": Counter(bases), "attested": attested}
                for form in ("ቤ", "ም", "ቤም")
            }
        }
        inventory = build_inventory([], discovered, frozenset(attested), frozenset(attested), {}, {})
        record = inventory.get("suffix", "geez", "ቤም")
        self.assertEqual(record.confidence, "high")
        self.assertEqual(record.parts, ["ቤ", "ም"])


class UnmatchedTest(unittest.TestCase):
    def test_collect_unmatched_mirrors_the_concordance(self) -> None:
        lexemes = {
            "gār": {"scripts": {"latin": [{"form": "gār"}], "geez": [{"form": "ጋር"}]}},
        }
        index = LexemeIndex(lexemes, [])
        sources = [("src", ["ጋርቤ ጋር", "ቤት"])]
        collected = collect_unmatched(sources, index)
        self.assertEqual(collected["unmatched"], Counter({"ጋርቤ": 1, "ቤት": 1}))
        self.assertEqual(collected["matched_by_source"]["src"], 1)
        self.assertEqual(collected["tokens_by_source"]["src"], 3)

    def test_script_of(self) -> None:
        self.assertEqual(script_of("ቤት"), "geez")
        self.assertEqual(script_of("bēt"), "latin")


if __name__ == "__main__":
    unittest.main()
