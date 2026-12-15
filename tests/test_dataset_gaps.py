"""Tests for the dataset-gap reconciliation (stdlib unittest).

Every fixture is inline and tiny.  The tests exercise the matching rules and
each verdict without reading the real 31,756-entry dataset or the harari
checkout, so they stay fast and independent of the corpus.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.dataset_gaps import (
    CandidateIndex,
    build_report,
    classify_absent,
    classify_sense_mismatch,
    compare_senses,
    match_keys,
    paren_variants,
    script_key,
    sense_tokens,
    tokenize,
)


def _entry(headword: str, definition: str, page: int = 1,
           geez: str | None = None, arabic: str | None = None,
           entry_id: str | None = None) -> dict:
    return {
        "id": entry_id or f"har:{headword}-{page}",
        "headword": headword,
        "headword_normalized": headword.lower(),
        "headword_geez": geez,
        "headword_arabic": arabic,
        "senses": [{"definition": definition}],
        "source": {"page": page},
    }


def _record(headword: str, senses: list[str], page: int = 1,
            status: str = "headword_absent") -> dict:
    return {
        "page": page,
        "presence": "in_both",
        "dataset_status": status,
        "headword": headword,
        "headword_normalized": headword.lower(),
        "senses_normalized": " | ".join(senses),
        "quote": {
            "headword": headword,
            "part_of_speech": None,
            "senses": senses,
            "source": {"page": page},
        },
        "page_geez": None,
        "page_arabic": None,
    }


class HeadwordKeyTests(unittest.TestCase):
    def test_parenthesized_prefix_expands_to_both_spellings(self):
        self.assertEqual(
            paren_variants("(ad)däräqa"),
            {"(ad)däräqa", "addäräqa", "däräqa"})

    def test_match_keys_use_normalizer_and_canonical_translit(self):
        keys = match_keys("ḫāṭi")
        self.assertIn("xāṭi", keys)  # transliteration folds ḫ to x
        self.assertIn("hati", keys)  # normalizer strips the diacritic

    def test_script_key_ignores_length_marks_and_spacing(self):
        self.assertEqual(script_key("ከ፞ŋi"), script_key("ከ ŋi"))
        self.assertEqual(script_key("اَكاتارا"), script_key("اكاتارا"))


class SenseTokenTests(unittest.TestCase):
    def test_punctuation_diacritics_and_case_do_not_matter(self):
        self.assertEqual(tokenize("Be fat (animal), fertile';"),
                         tokenize("be fat animal fertile"))

    def test_sense_tokens_read_dicts_and_strings(self):
        a = sense_tokens([{"definition": "wash clothes"}, "sell"])
        b = sense_tokens(["wash clothes", "sell"])
        self.assertEqual(a, b)

    def test_compare_senses_covers_each_verdict(self):
        self.assertEqual(
            compare_senses(["tear (n.)"], ["tear n."])["detail"],
            "notation_only")
        self.assertEqual(
            compare_senses(["honey"], ["honey", "sweet"])["verdict"],
            "superset")
        self.assertEqual(
            compare_senses(["honey", "honey"], ["honey"])["verdict"],
            "subset")
        self.assertEqual(
            compare_senses(["wash clothes quickly"],
                           ["wash garments quickly"])["verdict"],
            "reword")
        self.assertEqual(
            compare_senses(["apple"], ["orange"])["verdict"],
            "contradiction")


class CandidateIndexTests(unittest.TestCase):
    def setUp(self):
        self.entries = [
            _entry("alpha", "first", page=1),
            _entry("beta", "second meaning", page=2),
            _entry("zeta", "sixth", page=3, geez="ዘ", entry_id="har:zeta-script"),
        ]
        self.index = CandidateIndex(self.entries)

    def test_parenthesized_spelling_finds_the_plain_entry(self):
        found = self.index.search("(a)lpha", page=9)
        self.assertIn(0, found)

    def test_script_form_finds_an_entry_with_another_latin_spelling(self):
        found = self.index.search("zetaa", page=9, geez="ዘ")
        self.assertIn(2, found)

    def test_same_page_entries_are_candidates_even_with_a_rewritten_headword(self):
        found = self.index.search("gamma", page=2)
        self.assertIn(1, found)

    def test_rank_prefers_the_entry_that_explains_the_sense(self):
        ranked = self.index.rank("beta", ["second meaning"], page=2)
        self.assertEqual(ranked[0]["id"], "har:beta-2")


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.entries = [
            _entry("alpha", "first", page=1),
            _entry("beta", "second meaning", page=2),
        ]
        self.index = CandidateIndex(self.entries)

    def test_absent_headword_with_a_sense_match_is_merged(self):
        record = _record("(a)lpha", ["first"])
        ranked = self.index.rank("(a)lpha", ["first"], page=1)
        result = classify_absent(record, self.entries, ranked, [record])
        self.assertEqual(result["verdict"], "merged_under_variant")
        self.assertEqual(result["matched_entry"]["id"], "har:alpha-1")
        self.assertEqual(result["proposed_correction"]["action"], "add_alias")

    def test_unrelated_headword_is_truly_absent(self):
        record = _record("delta", ["fourth"])
        ranked = self.index.rank("delta", ["fourth"], page=9)
        result = classify_absent(record, self.entries, ranked, [record])
        self.assertEqual(result["verdict"], "truly_absent")
        self.assertIsNone(result["proposed_correction"])

    def test_all_but_the_meaning_is_uncertain(self):
        record = _record("beta", ["second"])
        ranked = self.index.rank("beta", ["second"], page=2)
        result = classify_absent(record, self.entries, ranked, [record])
        self.assertIn(result["verdict"], {"merged_under_variant", "uncertain"})

    def test_sense_mismatch_reports_a_superset(self):
        record = _record("beta", ["second"],
                         status="headword_in_dataset")
        ranked = self.index.rank("beta", ["second"], page=2)
        result = classify_sense_mismatch(record, ranked)
        self.assertEqual(result["verdict"], "superset")
        self.assertIsNone(result["proposed_correction"])

    def test_contradiction_gets_a_page_quoted_correction(self):
        record = _record("beta", ["something else entirely"],
                         status="headword_in_dataset")
        ranked = self.index.rank("beta", ["something else entirely"], page=2)
        result = classify_sense_mismatch(record, ranked)
        self.assertEqual(result["verdict"], "contradiction")
        self.assertEqual(result["proposed_correction"]["action"],
                         "replace_sense")
        self.assertEqual(result["proposed_correction"]["quoted_from_page"],
                         ["something else entirely"])


class BuildReportTests(unittest.TestCase):
    def test_end_to_end_counts_on_a_tiny_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = root / "pages"
            backups = root / "backups"
            pages.mkdir()
            backups.mkdir()
            dataset_path = root / "dataset.json"

            page = {"entries": [
                {"headword": "(a)lpha", "senses": [{"definition": "first"}],
                 "source": {"page": 1}},
                {"headword": "beta", "senses": [
                    {"definition": "second meaning"}],
                 "source": {"page": 1}},
                {"headword": "delta", "senses": [{"definition": "fourth"}],
                 "source": {"page": 1}},
            ]}
            (pages / "page_001.json").write_text(json.dumps(page))
            (backups / "page_001.json").write_text(json.dumps(page))
            dataset_path.write_text(json.dumps({"entries": [
                _entry("alpha", "first", page=1),
                _entry("beta", "second meaning, moreover", page=1),
            ]}))

            report = build_report(backups, pages, dataset_path)

            self.assertEqual(report["summary"]["records"], 3)
            self.assertEqual(
                report["summary"]["absent_headword"]["verdicts"],
                {"merged_under_variant": 1, "truly_absent": 1})
            self.assertEqual(
                report["summary"]["sense_mismatch"]["verdicts"],
                {"superset": 1})

    def test_no_input_produces_an_empty_but_valid_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pages").mkdir()
            (root / "backups").mkdir()
            dataset_path = root / "dataset.json"
            dataset_path.write_text(json.dumps({"entries": []}))
            report = build_report(
                root / "backups", root / "pages", dataset_path)
            self.assertEqual(report["summary"]["records"], 0)
            self.assertEqual(report["absent_headwords"], [])
            self.assertEqual(report["sense_mismatches"], [])


if __name__ == "__main__":
    unittest.main()
