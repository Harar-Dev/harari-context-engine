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
    infer_pos,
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

    def test_multi_pos_filter_matches_each_class_by_word_boundary(self):
        noun_slice = "noun,adjective,pronoun,numeral"
        self.assertTrue(matches_pos({"part_of_speech": "noun"}, noun_slice))
        self.assertTrue(matches_pos({"part_of_speech": "pronoun"}, noun_slice))
        self.assertTrue(matches_pos({"part_of_speech": "numeral"}, noun_slice))
        self.assertFalse(matches_pos({"part_of_speech": "verb"}, noun_slice))
        # "noun" must not match "pronoun" by substring.
        self.assertFalse(matches_pos({"part_of_speech": "pronoun"}, "noun"))

    def test_unmarked_only_uses_inferred_pos(self):
        self.assertFalse(matches_pos({"part_of_speech": None}, "noun"))
        self.assertTrue(matches_pos({"part_of_speech": None}, "noun", "noun"))
        self.assertFalse(matches_pos({"part_of_speech": None}, "noun", "verb"))
        # A declared class is never overridden by an inference.
        self.assertFalse(matches_pos({"part_of_speech": "verb"}, "noun", "noun"))


class InferPosTest(unittest.TestCase):
    def test_explicit_label_in_short_gloss(self):
        e = entry("u1", "x", None, "bird (n.)")
        self.assertEqual(infer_pos(e, MorphContext([e], GRAMMAR)), "noun")

    def test_etymology_prose_is_not_a_class_label(self):
        # Long definitions quote other words' labels; they must not decide the
        # class of the entry they belong to.
        e = entry("u2", "y", None,
                  "cold (n.); bärdi 'cold' (n.); bäräd 'cold, cool' (adj.); "
                  "from Semitic *barada 'be cold', also seen in Amharic, "
                  "Tigrinya and Argobba forms")
        self.assertIsNone(infer_pos(e, MorphContext([e], GRAMMAR)))

    def test_plural_of_gloss_borrows_the_base_class(self):
        entries = [entry("u3", "shops", None, "plural of shop"),
                   entry("u4", "shop", "noun", "shop")]
        ctx = MorphContext(entries, GRAMMAR)
        self.assertEqual(infer_pos(entries[0], ctx), "noun")


class NounSliceRulesTest(unittest.TestCase):
    def test_plural_lexical_record_sets_plural_and_singular(self):
        grammar = {"nouns": [{
            "form": "dukanach", "gloss": "shops (pl. of dukan)",
            "category": "plural-lexical",
            "evidence": {"source": "Breakdown", "locator": "p. 21"},
            "confidence": "medium",
        }]}
        entries = [entry("n1", "dukanach", "noun", "shops"),
                   entry("n2", "dukan", "noun", "shop")]
        ctx = MorphContext(entries, grammar)
        r = annotate_entry(entries[0], ctx)
        self.assertEqual(r["number"], "pl")
        self.assertIn("grammar_reference[nouns]", r["evidence"])
        # The singular is only marked because its plural counterpart exists.
        self.assertEqual(annotate_entry(entries[1], ctx)["number"], "sg")

    def test_respectful_address_term_becomes_honorific(self):
        grammar = {"honorifics": [{
            "form": "ināy", "gloss": "respectable lady, matron",
            "category": "address-term", "register": "respectful",
            "evidence": {"source": "Leslau 1963", "locator": "entry 'ināy'"},
            "confidence": "high",
        }]}
        e = entry("h1", "ināy", "noun", "respectable lady")
        r = annotate_entry(e, MorphContext([e], grammar))
        self.assertEqual(r["register"], "honorific")
        self.assertEqual(r["confidence"], "high")

    def test_usage_note_feminine_is_evidence(self):
        e = {"id": "p1", "headword": "yatta", "part_of_speech": "pronoun",
             "senses": [{"definition": "that", "usage_notes": "feminine form"}]}
        r = annotate_entry(e, MorphContext([e], GRAMMAR))
        self.assertEqual(r["gender"], "fem")
        self.assertIn("usage_note", r["evidence"])

    def test_usage_note_mentioning_politeness_is_not_a_label(self):
        # The note talks about a *different* entry's politeness, so it says
        # nothing about this one's register.
        e = {"id": "p2", "headword": "balla", "part_of_speech": "adjective",
             "senses": [{"definition": "fool",
                         "usage_notes": "is used as abuse; for a polite "
                                        "expression, see in zalela"}]}
        r = annotate_entry(e, MorphContext([e], GRAMMAR))
        self.assertIsNone(r["register"])

    def test_noun_gloss_subject_does_not_report_gender(self):
        # 'he is a teacher' is not agreement morphology of the noun.
        e = entry("n3", "x", "noun", "he is a teacher")
        r = annotate_entry(e, MorphContext([e], GRAMMAR))
        self.assertIsNone(r["gender"])
        self.assertIsNone(r["number"])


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

    def test_unmarked_entries_join_only_by_explicit_label(self):
        entries = [
            entry("u1", "birdy", None, "bird (n.)"),
            entry("u2", "runn", None, "run (v.)"),
            entry("u3", "plain", None, "unexplained"),
            entry("v1", "sabara", "verb", "he broke"),
        ]
        self.dataset.write_text(json.dumps({"entries": entries}))
        summary = run(self.dataset, self.grammar, self.out,
                      pos_filter="noun", include_unmarked=True)
        self.assertEqual(summary["written"], 1)
        self.assertEqual(summary["unmarked_inferred"], 1)
        records = load_records(self.out / "morph_annotations.jsonl")
        self.assertEqual([r["id"] for r in records], ["u1"])

    def test_later_slice_does_not_reprocess_earlier_ids(self):
        run(self.dataset, self.grammar, self.out, pos_filter="verb")
        first = load_records(self.out / "morph_annotations.jsonl")
        self.assertEqual([r["id"] for r in first], ["s1"])

        run(self.dataset, self.grammar, self.out,
            pos_filter="noun,pronoun", include_unmarked=True)
        ids = [r["id"] for r in load_records(self.out / "morph_annotations.jsonl")]
        self.assertEqual(sorted(ids), ["a1", "d1", "g1", "g2", "s1"])
        self.assertEqual(len(ids), len(set(ids)))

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
