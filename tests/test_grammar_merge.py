"""Tests for harari_ctx.grammar_merge using inline fixtures.

Why inline: the merge reads a 36k-line parallel corpus and the v1 reference can
change; the classification rules are pinned here on tiny hand-written records so
the suite stays hermetic and a failure points at the logic, not the data.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.grammar_merge import (
    CorpusIndex,
    cell_variants,
    merge_reference,
    render_markdown,
    variant_kinds,
    write_outputs,
)

PHONOLOGY = {
    "consonants": [{"id": "x", "latin": ["x", "ḫ", "kh"]}],
    "vowels": [{"id": "a"}, {"id": "e"}],
    "gemination": {"phonemic": True},
    "vowel_length": {"phonemic": True},
}


def _cell(
    form: str,
    gloss: str,
    source: str = "grammar A",
    locator: str = "p. 1",
    register: str = "",
) -> dict:
    cell = {
        "form": form,
        "gloss": gloss,
        "category": "fixture",
        "evidence": {"source": source, "locator": locator},
        "confidence": "high",
    }
    if register:
        cell["register"] = register
    return cell


def _v1(pronouns=None, verbs=None, honorifics=None) -> dict:
    return {
        "meta": {"title": "fixture"},
        "pronouns": pronouns or [],
        "verbs": verbs or [],
        "nouns": [],
        "honorifics": honorifics or [],
    }


def _rec(form: str, gloss: str, quote: str = "", register: str = "neutral") -> dict:
    return {
        "form": form,
        "gloss": gloss,
        "register": register,
        "evidence": {"quote": quote or f"{form} - {gloss}", "speaker_stated": True},
        "confidence": "high",
    }


def _community(pronouns=None, verbs=None, phrases=None) -> dict:
    return {
        "pronouns": pronouns or [],
        "verb_forms": verbs or [],
        "phrases": phrases or [],
        "inferred_by_model": [],
    }


class CellVariantTest(unittest.TestCase):
    def test_alternates_are_unpacked(self):
        self.assertEqual(
            cell_variants("enach (also inach)"), ["inach", "enach"]
        )
        self.assertEqual(cell_variants("-it / -t"), ["-it", "-t"])
        self.assertEqual(cell_variants("-āč (-ach)"), ["-ach", "-āč"])

    def test_variant_kinds_follow_phonology(self):
        self.assertIn("transliteration-x", variant_kinds("axāxu", "akhakhu"))
        self.assertIn("vowel-length", variant_kinds("an", "aan"))
        self.assertIn("vowel-quality", variant_kinds("azo", "ezo"))
        self.assertIn("gemination", variant_kinds("azze", "eze"))


class MergeStatusTest(unittest.TestCase):
    def test_confirmed_keeps_v1_evidence(self):
        # Why: a new source must never replace the v1 cell silently.
        v1 = _v1(pronouns=[_cell("an", "I", locator="v1 p. 1")])
        v2 = merge_reference(
            v1,
            _community(pronouns=[_rec("an", "I", "I - an")]),
            phonology=PHONOLOGY,
        )
        cell = v2["pronouns"][0]
        self.assertEqual(cell["status"], "confirmed")
        self.assertEqual(cell["form"], "an")
        self.assertEqual(cell["gloss"], "I")
        self.assertEqual(cell["evidence"]["locator"], "v1 p. 1")
        self.assertEqual(cell["sources"][0]["role"], "v1")
        self.assertEqual(cell["sources"][1]["source"], "community_forms")

    def test_variant_records_spelling_and_phonology_caveat(self):
        v1 = _v1(pronouns=[_cell("azo", "he")])
        v2 = merge_reference(
            v1,
            _community(pronouns=[_rec("ezo", "he")]),
            phonology=PHONOLOGY,
        )
        cell = v2["pronouns"][0]
        self.assertEqual(cell["status"], "variant")
        self.assertEqual(cell["variant"]["kinds"], ["vowel-quality"])
        self.assertIn("distinct vowels", cell["variant"]["note"])

    def test_conflict_keeps_both_glosses(self):
        v1 = _v1(pronouns=[_cell("an", "I")])
        v2 = merge_reference(
            v1,
            _community(pronouns=[_rec("an", "there is")]),
            phonology=PHONOLOGY,
        )
        cell = v2["pronouns"][0]
        self.assertEqual(cell["status"], "conflict")
        self.assertEqual(cell["conflict"]["v1"]["gloss"], "I")
        self.assertEqual(cell["conflict"]["new"][0]["gloss"], "there is")

    def test_new_cell_is_appended_after_v1(self):
        v1 = _v1(pronouns=[_cell("an", "I")])
        v2 = merge_reference(
            v1,
            _community(verbs=[_rec("letna", "we went")]),
            phonology=PHONOLOGY,
        )
        self.assertEqual(len(v2["verbs"]), 1)
        new = v2["verbs"][0]
        self.assertEqual(new["form"], "letna")
        self.assertEqual(new["status"], "new")
        self.assertEqual(new["sources"][0]["classification"], "new")

    def test_two_new_glosses_for_one_form_conflict(self):
        # Why: "I went" and "you pl. went" share "went", so plain overlap would
        # merge them; the person difference must be kept as a conflict.
        v1 = _v1()
        v2 = merge_reference(
            v1,
            _community(
                verbs=[
                    _rec("letkhu", "I went"),
                    _rec("letkhu", "you (pl.) went"),
                ]
            ),
            phonology=PHONOLOGY,
        )
        self.assertEqual(len(v2["verbs"]), 1)
        cell = v2["verbs"][0]
        self.assertEqual(cell["status"], "conflict")
        self.assertIsNone(cell["conflict"]["v1"])
        self.assertEqual(len(cell["conflict"]["new"]), 2)

    def test_phrase_is_not_a_paradigm_cell(self):
        v1 = _v1()
        v2 = merge_reference(
            v1,
            _community(phrases=[_rec("hello", "greeting")]),
            phonology=PHONOLOGY,
        )
        self.assertEqual(v2["verbs"], [])
        self.assertEqual(v2["summary"]["evidence"]["community_forms"]["unplaced"], {"phrases": 1})


class CorpusMergeTest(unittest.TestCase):
    def test_homograph_token_is_ambiguous_not_confirmed(self):
        # halkhu is both 1sg and 2pl in v1; one token cannot confirm either.
        v1 = _v1(
            verbs=[
                _cell("halkhu", "I am (present)"),
                _cell("halkhu", "you are (pl., present)"),
            ]
        )
        corpus = [{"source": "asas_primer", "text": "halkhu", "locator": "L1"}]
        v2 = merge_reference(v1, _community(), corpus, PHONOLOGY)
        for cell in v2["verbs"]:
            self.assertEqual(cell["status"], "unchanged")
            self.assertEqual(
                cell["sources"][1]["classification"], "ambiguous"
            )

    def test_unique_token_confirms_form(self):
        v1 = _v1(verbs=[_cell("sabara", "he broke")])
        corpus = [{"source": "asas_primer", "text": "sabara", "locator": "L2"}]
        v2 = merge_reference(v1, _community(), corpus, PHONOLOGY)
        cell = v2["verbs"][0]
        self.assertEqual(cell["status"], "confirmed")
        self.assertEqual(cell["sources"][1]["occurrences"], 1)
        self.assertFalse(cell["sources"][1]["gloss_checked"])

    def test_short_and_affix_forms_are_not_corpus_matched(self):
        v1 = _v1(pronouns=[_cell("ta", "he is"), _cell("-kha", "your")])
        corpus = [{"source": "asas_primer", "text": "ta kitabkha", "locator": "L3"}]
        v2 = merge_reference(v1, _community(), corpus, PHONOLOGY)
        self.assertEqual([c["status"] for c in v2["pronouns"]], ["unchanged", "unchanged"])


class SummaryAndRenderTest(unittest.TestCase):
    def test_counts_sum_to_total(self):
        v1 = _v1(pronouns=[_cell("an", "I"), _cell("azo", "he")])
        v2 = merge_reference(
            v1,
            _community(
                pronouns=[_rec("an", "I"), _rec("ezo", "he")],
                verbs=[_rec("letna", "we went")],
            ),
            phonology=PHONOLOGY,
        )
        summary = v2["summary"]
        self.assertEqual(sum(summary["counts"].values()), summary["total_cells"])
        self.assertEqual(summary["counts"]["confirmed"], 1)
        self.assertEqual(summary["counts"]["variant"], 1)
        self.assertEqual(summary["counts"]["new"], 1)

    def test_markdown_reports_both_conflict_forms(self):
        v1 = _v1(pronouns=[_cell("an", "I")])
        v2 = merge_reference(
            v1,
            _community(pronouns=[_rec("an", "there is")]),
            phonology=PHONOLOGY,
        )
        text = render_markdown(v2)
        self.assertIn("## Conflicts", text)
        self.assertIn("there is", text)
        self.assertIn("I", text)

    def test_write_outputs(self):
        v1 = _v1(pronouns=[_cell("an", "I")])
        v2 = merge_reference(v1, _community(), phonology=PHONOLOGY)
        with tempfile.TemporaryDirectory() as tmp:
            json_path = Path(tmp) / "out.json"
            md_path = Path(tmp) / "out.md"
            write_outputs(v2, json_path, md_path)
            self.assertEqual(json.loads(json_path.read_text())["summary"]["v1_cells"], 1)
            self.assertTrue(md_path.read_text().startswith("# Harari grammar reference"))


class CorpusIndexTest(unittest.TestCase):
    def test_latin_only_tokens_are_indexed(self):
        index = CorpusIndex(
            [
                {
                    "source": "riddles",
                    "text": "ሐልኹ halkhu",
                    "locator": "L9",
                }
            ]
        )
        self.assertIn("riddles", index.lookup_word("halkhu"))
        self.assertEqual(index.lookup_word("ሐልኹ"), {})


if __name__ == "__main__":
    unittest.main()
