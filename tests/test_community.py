"""Unit tests for harari_ctx.community using inline fixtures.

Why inline: the teaching chat is read-only and lives outside the repository,
and the merged dataset can change; the extraction rules and the cross-check are
exercised on hand-written records so the suite stays hermetic and pins the
logic, not the data.
"""
from __future__ import annotations

import unittest

from harari_ctx.community import (
    INFERRED,
    PHRASES,
    PRONOUNS,
    VERB_FORMS,
    ReferenceIndex,
    attested_records,
    build_forms,
    build_report,
    classify,
    dataset_entries,
    find_spelling_variants,
    form_variants,
    gloss_overlap,
    gloss_tokens,
    grammar_entries,
    variant_key,
)


def _ref(
    form: str,
    gloss: str,
    register: str = "",
    section: str = "pronouns",
    category: str = "",
    source: str = "grammar_reference",
) -> dict:
    return {
        "form": form,
        "gloss": gloss,
        "register": register,
        "section": section,
        "category": category,
        "source": source,
    }


def _index(*entries: dict) -> ReferenceIndex:
    return ReferenceIndex(list(entries))


class VariantKeyTest(unittest.TestCase):
    def test_same_word_under_chat_spelling(self):
        # a/e, x/kh and doubled letters are the documented folds.
        self.assertEqual(variant_key("aan"), variant_key("an"))
        self.assertEqual(variant_key("ezo"), variant_key("azo"))
        self.assertEqual(variant_key("eze"), variant_key("azze"))
        self.assertEqual(variant_key("akhakhu"), variant_key("axāxu"))

    def test_gender_and_pronoun_distinctions_are_not_folded(self):
        # kh vs sh is the masculine/feminine contrast - folding it would merge
        # two real paradigms.
        self.assertNotEqual(variant_key("akhakh"), variant_key("akhash"))
        self.assertNotEqual(variant_key("letkhi"), variant_key("letshi"))
        self.assertNotEqual(variant_key("halkhu"), variant_key("halkhi"))


class GlossTest(unittest.TestCase):
    def test_synonyms_do_not_swap(self):
        # Regression: mapping home->house AND house->home made the two words
        # stop matching each other.
        self.assertEqual(gloss_tokens("home"), gloss_tokens("house"))
        self.assertEqual(gloss_tokens("fine"), gloss_tokens("well"))

    def test_overlap(self):
        self.assertGreater(gloss_overlap("home", "house, room"), 0)
        self.assertGreater(gloss_overlap("food", "throat, food"), 0)
        self.assertGreater(
            gloss_overlap("you (respect, elders)", "you (polite, speaking to someone)"), 0
        )
        self.assertEqual(gloss_overlap("he went", "leave, walk"), 0)


class FormVariantsTest(unittest.TestCase):
    def test_parenthetical_alternates_are_split(self):
        self.assertEqual(form_variants("enach (also inach)"), ["enach", "inach"])
        self.assertEqual(form_variants("atta (also etta)"), ["atta", "etta"])
        self.assertEqual(form_variants("axāxu"), ["axāxu"])


class GrammarEntriesTest(unittest.TestCase):
    def test_alternates_become_searchable_entries(self):
        grammar = {
            "pronouns": [
                {"form": "enach (also inach)", "gloss": "we", "category": "subject"}
            ]
        }
        forms = [entry["form"] for entry in grammar_entries(grammar)]
        self.assertEqual(forms, ["enach", "inach"])

    def test_dataset_entries_join_senses(self):
        entries = [
            {
                "headword": "gār",
                "senses": [{"definition": "house"}, {"definition": "room"}],
            }
        ]
        self.assertEqual(dataset_entries(entries)[0]["gloss"], "house; room")


class ClassifyTest(unittest.TestCase):
    def setUp(self):
        self.reference = _index(
            _ref("letu", "they went", section="verbs"),
            _ref("lēṭa", "leave, walk", section="verbs"),
            _ref("an", "I"),
            _ref("axāxu", "you (polite, speaking to someone)", register="polite"),
            _ref("mecha", "wash", section="verbs"),
            _ref("ḥangūr", "throat, food", section="nouns"),
        )

    def test_exact_match_with_compatible_gloss(self):
        verdict, match, _ = classify("letu", "they went", self.reference)
        self.assertEqual(verdict, "agree")
        self.assertEqual(match["form"], "letu")

    def test_exact_match_with_other_meaning_is_conflict(self):
        verdict, match, _ = classify("leta", "he went", self.reference)
        self.assertEqual(verdict, "conflict")
        self.assertEqual(match["form"], "lēṭa")

    def test_spelling_variant_needs_a_compatible_gloss(self):
        verdict, _, _ = classify("aan", "I", self.reference)
        self.assertEqual(verdict, "agree")
        verdict, _, _ = classify("akhakhu", "you (respect, elders)", self.reference)
        self.assertEqual(verdict, "agree")

    def test_spelling_resemblance_without_gloss_is_new_not_conflict(self):
        # meche 'when' folds onto mecha 'wash', but they are different words.
        verdict, match, _ = classify("meche", "when", self.reference)
        self.assertEqual(verdict, "new")
        self.assertIsNone(match)

    def test_no_match_is_new(self):
        verdict, match, _ = classify("meleta", "to go", self.reference)
        self.assertEqual(verdict, "new")
        self.assertIsNone(match)


class BuildFormsTest(unittest.TestCase):
    def setUp(self):
        self.forms = build_forms(_index(_ref("letu", "they went", section="verbs")))

    def test_four_output_lists(self):
        self.assertEqual(
            list(self.forms), ["pronouns", "verb_forms", "phrases", "inferred_by_model"]
        )

    def test_attested_and_inferred_are_separated(self):
        attested = self.forms["pronouns"] + self.forms["verb_forms"] + self.forms["phrases"]
        self.assertEqual(len(attested), len(PRONOUNS) + len(VERB_FORMS) + len(PHRASES))
        self.assertEqual(len(self.forms["inferred_by_model"]), len(INFERRED))
        self.assertTrue(all(r["evidence"]["speaker_stated"] for r in attested))
        self.assertTrue(all(not r.get("inferred_by_model") for r in attested))
        self.assertTrue(
            all(not r["evidence"]["speaker_stated"] for r in self.forms["inferred_by_model"])
        )
        self.assertTrue(
            all(r["inferred_by_model"] for r in self.forms["inferred_by_model"])
        )

    def test_every_record_has_the_required_fields(self):
        required = {"form", "gloss", "register", "evidence", "cross_check", "confidence"}
        for records in self.forms.values():
            for record in records:
                self.assertTrue(required <= set(record), record)
                self.assertIn(record["cross_check"], {"agree", "new", "conflict"})
                self.assertIn(record["confidence"], {"high", "medium", "low"})
                self.assertTrue(record["evidence"]["quote"])


class SpellingVariantsTest(unittest.TestCase):
    def test_word_level_variants_inside_phrases(self):
        records = [
            {"form": "beleshi"},
            {"form": "hangur balashi"},
            {"form": "rahabesh"},
            {"form": "hangur rahabash"},
            {"form": "halkhu"},
            {"form": "halkhi"},
            {"form": "udakhakh"},
            {"form": "udashakh"},
        ]
        groups = {tuple(item["forms"]) for item in find_spelling_variants(records)}
        self.assertIn(("balashi", "beleshi"), groups)
        self.assertIn(("rahabash", "rahabesh"), groups)
        # kh/sh is a real contrast, so these must not be grouped.
        self.assertNotIn(("halkhi", "halkhu"), groups)
        self.assertNotIn(("udakhakh", "udashakh"), groups)


class BuildReportTest(unittest.TestCase):
    def setUp(self):
        reference = _index(
            _ref("letu", "they went", section="verbs"),
            _ref("lēṭa", "leave, walk", section="verbs"),
            _ref("an", "I"),
        )
        self.forms = build_forms(reference)
        self.report = build_report(self.forms, reference)

    def test_counts_and_agreement_counts(self):
        counts = self.report["counts"]
        self.assertEqual(
            counts["attested_total"], len(PRONOUNS) + len(VERB_FORMS) + len(PHRASES)
        )
        self.assertEqual(counts["inferred_by_model_total"], len(INFERRED))
        check = self.report["cross_check"]["attested"]
        self.assertEqual(
            check["agree"] + check["new"] + check["conflict"], counts["attested_total"]
        )
        self.assertGreaterEqual(check["agree"], 1)

    def test_conflicts_are_listed_with_the_reference(self):
        conflicts = {item["form"]: item for item in self.report["conflicts"]}
        self.assertIn("leta", conflicts)
        self.assertEqual(conflicts["leta"]["matched_form"], "lēṭa")
        self.assertEqual(conflicts["leta"]["matched_gloss"], "leave, walk")

    def test_source_is_provenance_only(self):
        self.assertEqual(self.report["source"]["file"], "gemini-harari-chat-2026-12-15.txt")
        self.assertIn("not copied", self.report["source"]["note"])


class EmbeddedDataTest(unittest.TestCase):
    def test_meleta_paradigm_is_complete(self):
        forms = {record["form"] for record in VERB_FORMS}
        for expected in (
            "meleta",
            "leta",
            "leti",
            "letu",
            "letkhi",
            "letshi",
            "letkhu",
            "letna",
            "alletkhum",
            "alletam",
            "ilitibehalkhu",
            "almeleta",
            "tilitinakhu",
            "tilitumekhu",
        ):
            self.assertIn(expected, forms)

    def test_negation_patterns_are_present(self):
        forms = {record["form"] for record in VERB_FORMS}
        self.assertIn("al-...-m", forms)
        self.assertIn("ti-...", forms)

    def test_honorific_pronoun_is_present(self):
        honorific = [r for r in PRONOUNS if r["form"] == "akhakhu"]
        self.assertEqual(len(honorific), 1)
        self.assertEqual(honorific[0]["register"], "honorific")
        self.assertIn("respect", honorific[0]["gloss"])

    def test_no_duplicate_form_gloss_pairs(self):
        pairs = [(kind, r["form"], r["gloss"]) for kind, r in attested_records()]
        self.assertEqual(len(pairs), len(set(pairs)))


if __name__ == "__main__":
    unittest.main()
