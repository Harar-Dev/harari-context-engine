"""Tests for the canonical POS taxonomy (stdlib unittest).

Every fixture is inline: the mapping and the conflict rule are pure functions,
so the real 31k-entry dataset is never read.  The tests pin the two things a
downstream merge depends on - which raw labels collapse to which class, and
when a disagreement counts as resolved rather than merely tie-broken.
"""
from __future__ import annotations

import unittest
from collections import Counter

from harari_ctx.pos import (
    PRIORITY,
    TAXONOMY,
    _OVERRIDES,
    build_report,
    canonical_classes,
    conflict_summary,
    entry_pos_tags,
    label_key,
    phrase_head,
    resolve_lexemes,
)


def _entry(
    headword: str,
    pos: str | None,
    source: str,
    *,
    sense_pos: list[str | None] | None = None,
) -> dict:
    senses = []
    for i, tag in enumerate(sense_pos or []):
        sense: dict = {"definition": f"sense {i}"}
        if tag:
            sense["part_of_speech"] = tag
        senses.append(sense)
    return {
        "id": f"har:{headword}-{source}",
        "headword": headword,
        "part_of_speech": pos,
        "senses": senses,
        "source": {"label": source},
    }


class LabelKeyTest(unittest.TestCase):
    def test_case_and_punctuation_are_ignored(self):
        self.assertEqual(canonical_classes("Noun"), canonical_classes("n."))
        self.assertEqual(label_key("N."), "n")
        self.assertEqual(label_key("  Adj  "), "adj")
        self.assertEqual(label_key("v.phr."), "v phr")

    def test_slash_separates_compound_classes(self):
        self.assertEqual(label_key("Noun / Adjective"), "noun / adjective")


class MappingTest(unittest.TestCase):
    CASES = [
        ("noun", ("noun",)),
        ("n.", ("noun",)),
        ("Noun", ("noun",)),
        ("verb", ("verb",)),
        ("v.", ("verb",)),
        ("adjective", ("adjective",)),
        ("adj.", ("adjective",)),
        ("adverb", ("adverb",)),
        ("pronoun", ("pronoun",)),
        ("numeral", ("numeral",)),
        ("preposition", ("preposition",)),
        ("postposition", ("postposition",)),
        ("conjunction", ("conjunction",)),
        ("particle", ("particle",)),
        ("interjection", ("interjection",)),
        ("phrase", ("phrase",)),
        ("expression", ("expression",)),
        ("affirmative particle", ("particle",)),
        ("exclamation", ("interjection",)),
        ("copula", ("verb",)),
        ("proper noun", ("noun",)),
        ("demonstrative pronoun", ("pronoun",)),
        ("number", ("numeral",)),
        ("ordinal", ("numeral",)),
        ("idiom", ("expression",)),
        ("verb phrase", ("phrase",)),
        ("noun phrase", ("phrase",)),
        ("v.phr.", ("phrase",)),
        ("noun/adjective", ("noun", "adjective")),
        ("adjective/noun", ("noun", "adjective")),
        ("noun / conjunction / adverb", ("noun", "adverb", "conjunction")),
        ("noun/suffix", ("noun", "affix")),
        ("noun/food", ("noun",)),
        ("noun (plural)", ("noun",)),
        ("suffix", ("affix",)),
        ("prefix", ("affix",)),
        ("affix", ("affix",)),
        ("food", ("unknown",)),
        ("interrogative", ("unknown",)),
        ("onom.", ("unknown",)),
        ("unknown", ("unknown",)),
        ("", ("unknown",)),
    ]

    def test_cases(self):
        for raw, expected in self.CASES:
            with self.subTest(raw=raw):
                self.assertEqual(canonical_classes(raw), expected)

    def test_every_override_lands_in_the_taxonomy(self):
        for raw, classes in _OVERRIDES.items():
            with self.subTest(raw=raw):
                self.assertTrue(classes)
                self.assertTrue(set(classes) <= set(TAXONOMY))

    def test_taxonomy_has_no_duplicates(self):
        self.assertEqual(len(TAXONOMY), len(set(TAXONOMY)))
        self.assertEqual(set(PRIORITY), set(TAXONOMY))

    def test_phrase_head_is_kept_separately(self):
        self.assertEqual(phrase_head("verb phrase"), "verb")
        self.assertEqual(phrase_head("noun phrase"), "noun")
        self.assertEqual(phrase_head("v.phr."), "verb")
        self.assertIsNone(phrase_head("phrase"))
        self.assertIsNone(phrase_head("noun"))


class ResolveLexemesTest(unittest.TestCase):
    def test_source_majority_wins(self):
        entries = [
            _entry("x", "noun", "A"),
            _entry("x", "verb", "B"),
            _entry("x", "verb", "C"),
        ]
        record = resolve_lexemes(entries)["x"]
        self.assertEqual(record["primary"], "verb")
        self.assertEqual(record["secondary"], ["noun"])
        self.assertEqual(record["basis"], "source_majority")

    def test_tie_falls_back_to_taxonomy_priority(self):
        entries = [_entry("x", "verb", "A"), _entry("x", "noun", "B")]
        record = resolve_lexemes(entries)["x"]
        self.assertEqual(record["primary"], "noun")
        self.assertEqual(record["secondary"], ["verb"])
        self.assertEqual(record["basis"], "priority_tie")

    def test_one_source_cannot_stack_evidence(self):
        # Two entries from the same source disagreeing is still one source
        # per class, not a majority.
        entries = [_entry("x", "noun", "A"), _entry("x", "verb", "A")]
        record = resolve_lexemes(entries)["x"]
        self.assertEqual(record["source_counts"], {"noun": 1, "verb": 1})
        self.assertEqual(record["basis"], "priority_tie")

    def test_multi_class_label_expands_to_a_conflict(self):
        record = resolve_lexemes([_entry("x", "noun/adjective", "A")])["x"]
        self.assertEqual(record["pos"], ["noun", "adjective"])
        self.assertEqual(record["primary"], "noun")
        self.assertEqual(record["secondary"], ["adjective"])
        self.assertEqual(record["basis"], "priority_tie")

    def test_single_class(self):
        record = resolve_lexemes([_entry("x", "noun", "A")])["x"]
        self.assertEqual(record["pos"], ["noun"])
        self.assertEqual(record["secondary"], [])
        self.assertEqual(record["basis"], "single")

    def test_no_pos_is_empty_not_unknown(self):
        record = resolve_lexemes([_entry("x", None, "A")])["x"]
        self.assertEqual(record["pos"], [])
        self.assertIsNone(record["primary"])
        self.assertEqual(record["basis"], "no_pos")

    def test_headwords_are_grouped_by_normalization(self):
        resolved = resolve_lexemes([_entry("X", "noun", "A"), _entry("x", "verb", "B")])
        self.assertIn("x", resolved)
        self.assertEqual(len(resolved), 1)

    def test_sense_level_pos_is_read(self):
        entry = _entry("x", "noun", "A", sense_pos=["verb"])
        self.assertEqual(entry_pos_tags(entry), ["noun", "verb"])
        record = resolve_lexemes([entry])["x"]
        self.assertEqual(record["pos"], ["noun", "verb"])


class ConflictSummaryTest(unittest.TestCase):
    def test_tie_is_flagged_not_resolved(self):
        entries = [_entry("x", "noun", "A"), _entry("x", "verb", "B")]
        resolved = resolve_lexemes(entries)
        lexicon = {"x": {"pos": ["noun", "verb"]}}
        summary = conflict_summary(resolved, lexicon)
        self.assertEqual(summary["multi_pos_before"], 1)
        self.assertEqual(summary["multi_pos_after"], 1)
        self.assertEqual(summary["primary_by_source_majority"], 0)
        self.assertEqual(summary["primary_by_priority_tie"], 1)
        self.assertEqual(summary["introduced_by_mapping"], 0)
        self.assertEqual(len(summary["examples_flagged"]), 1)

    def test_mapping_can_collapse_a_conflict(self):
        entries = [_entry("x", "suffix", "A"), _entry("x", "affix", "B")]
        resolved = resolve_lexemes(entries)
        lexicon = {"x": {"pos": ["suffix", "affix"]}}
        summary = conflict_summary(resolved, lexicon)
        self.assertEqual(summary["multi_pos_before"], 1)
        self.assertEqual(summary["multi_pos_after"], 0)
        self.assertEqual(summary["collapsed_by_mapping"], 1)

    def test_mapping_can_introduce_a_conflict(self):
        resolved = resolve_lexemes([_entry("x", "noun/adjective", "A")])
        lexicon = {"x": {"pos": ["noun"]}}
        summary = conflict_summary(resolved, lexicon)
        self.assertEqual(summary["multi_pos_before"], 0)
        self.assertEqual(summary["multi_pos_after"], 1)
        self.assertEqual(summary["introduced_by_mapping"], 1)


class BuildReportTest(unittest.TestCase):
    def test_counts_unmapped_and_documented_only_labels(self):
        entries = [_entry("x", "noun", "A"), _entry("x", "verb", "B")]
        lexicon = {"x": {"pos": ["noun", "verb"]}}
        label_counts = {
            "noun": Counter({"dataset_entries": 1, "lexicon_v1": 1}),
            "verb": Counter({"dataset_entries": 1, "lexicon_v1": 1}),
            "food": Counter({"gey_sinan_csv": 2}),
            "n.": Counter({"abbreviation_map": 0}),
        }
        report = build_report(entries, lexicon, label_counts)
        self.assertEqual(report["raw_label_count"], 4)
        self.assertEqual(report["observed_label_count"], 3)
        self.assertEqual(report["unmapped_label_count"], 1)
        self.assertEqual(report["unmapped"][0]["raw"], "food")
        self.assertEqual(report["multi_class_label_count"], 0)
        self.assertFalse(report["raw_labels"]["n."]["observed"])
        self.assertEqual(report["raw_labels"]["n."]["canonical"], ["noun"])
        self.assertEqual(report["corpus"]["entries_without_pos"], 0)
        self.assertEqual(report["lexemes"]["multi_pos_before"], 1)
        self.assertEqual(report["lexemes"]["multi_pos_after"], 1)


if __name__ == "__main__":
    unittest.main()
