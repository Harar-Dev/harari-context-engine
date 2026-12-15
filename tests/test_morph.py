"""Tests for the resumable morphology annotation pass."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.morph import (
    MorphContext,
    annotate_entry,
    build_report,
    load_records,
    load_state,
    matches_pos,
    run,
)

GRAMMAR = {
    "meta": {},
    "pronouns": [
        {
            "form": "an",
            "gloss": "I",
            "category": "subject",
            "person": "1",
            "number": "sg",
            "evidence": {"source": "Breakdown", "locator": "p. 90"},
            "confidence": "high",
        }
    ],
    "verbs": [
        {
            "form": "sabara",
            "lemma": "sabara 'break'",
            "gloss": "he broke",
            "category": "perfect",
            "person": "3",
            "gender": "m",
            "number": "sg",
            "evidence": {"source": "Breakdown", "locator": "p. 72"},
            "confidence": "high",
        },
        {
            "form": "yasbar",
            "lemma": "sabara 'break'",
            "gloss": "let him break",
            "category": "jussive",
            "person": "3",
            "gender": "m",
            "number": "sg",
            "evidence": {"source": "Breakdown", "locator": "p. 30"},
            "confidence": "high",
        },
    ],
    "nouns": [
        {
            "form": "-it / -t",
            "gloss": "feminine marker on nouns",
            "category": "gender-suffix",
            "gender": "f",
            "evidence": {"source": "Breakdown", "locator": "p. 4"},
            "confidence": "medium",
        },
        {
            "form": "-āč (-ach)",
            "gloss": "plural suffix",
            "category": "plural-suffix",
            "evidence": {"source": "Breakdown", "locator": "p. 4"},
            "confidence": "high",
        },
    ],
    "honorifics": [
        {
            "form": "axāxu",
            "gloss": "you (polite)",
            "category": "polite-pronoun",
            "register": "polite/deferential",
            "evidence": {"source": "Leslau 1963", "locator": "p. 31"},
            "confidence": "high",
        }
    ],
}


def entry(id_, headword, pos=None, *definitions):
    e = {"id": id_, "headword": headword}
    if pos:
        e["part_of_speech"] = pos
    if definitions:
        e["senses"] = [{"definition": d} for d in definitions]
    return e


class AnnotateEntryTest(unittest.TestCase):
    def setUp(self):
        self.entries = [
            entry("1", "sabara", "verb", "he broke"),
            entry("2", "yasbar", "verb", "let him break"),
            entry("3", "axāxu", "pronoun", "you (polite)"),
            entry("4", "askakahti", "noun", "cackle (fem.)"),
            entry("5", "gidirit", "noun", "a small female animal"),
            entry("6", "gidir", "noun", "a male animal"),
            entry("7", "dukanach", "noun", "shops"),
            entry("8", "dukan", "noun", "shop"),
            entry("9", "zzz", "verb", "unexplained thing"),
        ]
        self.ctx = MorphContext(self.entries, GRAMMAR)

    def get(self, id_):
        e = next(x for x in self.entries if x["id"] == id_)
        return annotate_entry(e, self.ctx)

    def test_grammar_reference_gives_high_confidence(self):
        r = self.get("1")
        self.assertEqual((r["gender"], r["number"], r["tam"]),
                         ("masc", "sg", "perfect"))
        self.assertEqual(r["confidence"], "high")
        self.assertIn("grammar_reference[verbs]", r["evidence"])

    def test_jussive_from_grammar(self):
        r = self.get("2")
        self.assertEqual(r["tam"], "jussive")

    def test_register_from_honorific_reference(self):
        r = self.get("3")
        self.assertEqual(r["register"], "polite")

    def test_gloss_label_gender(self):
        r = self.get("4")
        self.assertEqual(r["gender"], "fem")
        self.assertIn("gloss_label", r["evidence"])

    def test_feminine_it_suffix_and_related_base(self):
        r = self.get("5")
        self.assertEqual(r["gender"], "fem")
        self.assertIn("form_suffix", r["evidence"])

    def test_masculine_from_feminine_counterpart(self):
        r = self.get("6")
        self.assertEqual(r["gender"], "masc")
        self.assertIn("related_entry", r["evidence"])

    def test_plural_suffix_and_singular_counterpart(self):
        self.assertEqual(self.get("7")["number"], "pl")
        self.assertEqual(self.get("8")["number"], "sg")

    def test_no_evidence_is_null_not_a_guess(self):
        r = self.get("9")
        for f in ("gender", "number", "register", "tam"):
            self.assertIsNone(r[f])
        self.assertEqual(r["confidence"], "low")
        self.assertIn("no morphological evidence", r["evidence"])

    def test_conflicting_equal_confidence_evidence_stays_null(self):
        grammar = {
            "verbs": [
                {"form": "yyy", "gloss": "x", "category": "perfect",
                 "gender": "m", "number": "sg",
                 "evidence": {}, "confidence": "high"},
                {"form": "yyy", "gloss": "y", "category": "imperfect",
                 "gender": "f", "number": "pl",
                 "evidence": {}, "confidence": "high"},
            ]
        }
        ctx = MorphContext([entry("x", "yyy", "verb", "x")], grammar)
        r = annotate_entry(entry("x", "yyy", "verb", "x"), ctx)
        self.assertIsNone(r["gender"])
        self.assertIsNone(r["number"])
        self.assertIn("conflict", r["evidence"])


class PosSliceTest(unittest.TestCase):
    def test_verb_does_not_match_adverb(self):
        self.assertTrue(matches_pos({"part_of_speech": "verb"}, "verb"))
        self.assertFalse(matches_pos({"part_of_speech": "adverb"}, "verb"))
        self.assertTrue(matches_pos({"part_of_speech": None}, None))


class ResumableRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.dataset = self.dir / "dataset.json"
        self.grammar = self.dir / "grammar.json"
        entries = [
            entry("a1", "axāxu", "pronoun", "you (polite)"),
            entry("d1", "dukanach", "noun", "shops"),
            entry("g1", "gidirit", "noun", "female animal"),
            entry("g2", "gidir", "noun", "male animal"),
            entry("s1", "sabara", "verb", "he broke"),
        ]
        self.dataset.write_text(json.dumps({"entries": entries}))
        self.grammar.write_text(json.dumps(GRAMMAR))
        self.out = self.dir / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def test_resume_is_append_only_and_has_no_duplicates(self):
        first = run(self.dataset, self.grammar, self.out, pos_filter=None,
                    max_letters=1)
        self.assertEqual(first["written"], 1)
        self.assertEqual(first["next_letter"], "D")
        first_lines = (self.out / "morph_annotations.jsonl").read_text().splitlines()
        self.assertEqual(len(first_lines), 1)

        second = run(self.dataset, self.grammar, self.out, pos_filter=None)
        self.assertEqual(second["written"], 4)
        self.assertIsNone(second["next_letter"])

        lines = (self.out / "morph_annotations.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[0], first_lines[0])  # earlier record untouched
        ids = [json.loads(line)["id"] for line in lines]
        self.assertEqual(sorted(ids), ["a1", "d1", "g1", "g2", "s1"])
        self.assertEqual(len(ids), len(set(ids)))

        state = load_state(self.out / "morph_state.json")
        self.assertEqual(sorted(state["processed_ids"]),
                         ["a1", "d1", "g1", "g2", "s1"])
        self.assertIsNone(state["next_letter"])

        # A third run has nothing left to do.
        third = run(self.dataset, self.grammar, self.out, pos_filter=None)
        self.assertEqual(third["written"], 0)

    def test_report_counts_match_records(self):
        run(self.dataset, self.grammar, self.out, pos_filter=None)
        records = load_records(self.out / "morph_annotations.jsonl")
        entries = json.loads(self.dataset.read_text())["entries"]
        state = load_state(self.out / "morph_state.json")
        report = build_report(entries, records, state)
        self.assertEqual(report["entries_processed"], 5)
        total_gender = sum(report["field_counts"]["gender"].values())
        self.assertEqual(total_gender, 5)
        self.assertEqual(sum(report["confidence"].values()), 5)
        self.assertEqual(report["pending"]["entries"], 0)
        self.assertIn("grammar_reference", report["evidence_rules"])


if __name__ == "__main__":
    unittest.main()
