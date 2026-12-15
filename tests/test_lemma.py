"""Tests for lemmatization (stdlib unittest).

Every fixture is inline: the extractors and the decision only need a small
lexeme index, so these tests never read the real 31k-entry dataset.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.lemma import (
    RELATIONS,
    BaseIndex,
    Decision,
    _relation_from_text,
    _shape_rules,
    build,
    build_derived_map,
    build_grammar_index,
    decide,
    female_gloss_cue,
    gloss_evidence,
    shape_evidence,
    write_outputs,
)
from harari_ctx.normalize import normalize


def _lexeme(headword: str, gloss: str = "") -> dict:
    return {
        "headwords": [headword],
        "entry_ids": [f"har:{normalize(headword)}"],
        "senses": [{"canonical_gloss": gloss}] if gloss else [],
    }


LEXEMES = {
    normalize(hw): _lexeme(hw, gloss)
    for hw, gloss in [
        ("aḥ", "sister"),
        ("absum", "circumcision"),
        ("bäqa", "be enough"),
        ("bäka", "cry"),
        ("bēsa", "be enough"),
        ("mäśa", "rub"),
        ("gär", "house"),
        ("garab", "direction"),
        ("fat", "pole"),
        ("axax", "you"),
        ("hara", "?"),
        ("ad", "threshing field"),
        ("yi", "this"),
    ]
}


def _entry(headword: str, *, eid: str | None = None, gloss: str = "", pos: str = "") -> dict:
    return {
        "id": eid or f"har:{normalize(headword).replace(' ', '-')}",
        "headword": headword,
        "part_of_speech": pos or None,
        "senses": [{"definition": gloss}] if gloss else [],
    }


class GlossPatternTest(unittest.TestCase):
    def test_plural_of_names_a_base(self):
        ev = gloss_evidence(_entry("ya'āč", gloss="'those'; pl. of ya'"))
        self.assertEqual([(e.relation, e.base_headword) for e in ev], [("plural", "ya'")])

    def test_feminine_and_causative_patterns(self):
        ev = gloss_evidence(
            _entry("x", gloss="fem. of gär; causative of bäqa")
        )
        self.assertEqual(
            {(e.relation, e.base_headword) for e in ev},
            {("feminine", "gär"), ("causative", "bäqa")},
        )

    def test_form_of_captures_a_word_but_stays_other(self):
        ev = gloss_evidence(_entry("abba", gloss="form of address to the father"))
        self.assertEqual(ev[0].base_headword, "address")
        self.assertEqual(ev[0].relation, "other")

    def test_no_pattern_no_evidence(self):
        self.assertEqual(gloss_evidence(_entry("x", gloss="a big house")), [])

    def test_female_gloss_cue(self):
        self.assertIsNotNone(female_gloss_cue(_entry("x", gloss="grandchild (female)")))
        self.assertIsNone(female_gloss_cue(_entry("x", gloss="rope, cord")))


class ShapeTest(unittest.TestCase):
    def setUp(self):
        self.index = BaseIndex(LEXEMES)

    def test_it_suffix_finds_an_existing_base(self):
        hits = _shape_rules(_entry("absumit"), self.index)
        self.assertIn(("-it", "absum"), {(h["rule"], h["base_key"]) for h in hits})

    def test_t_suffix_is_recorded_for_the_report_but_never_used(self):
        entry = _entry("ḥarat")
        hits = _shape_rules(entry, self.index)
        self.assertIn("-t", {h["rule"] for h in hits})
        # shape_evidence deliberately drops -t: it has too many counter-examples.
        self.assertNotIn("-t", {e.detail.split(";")[0] for e in shape_evidence(entry, self.index)})

    def test_plural_suffix_finds_an_existing_base(self):
        hits = _shape_rules(_entry("axāxāč"), self.index)
        self.assertIn(("-ac", "axax"), {(h["rule"], h["base_key"]) for h in hits})

    def test_parenthetical_a_is_not_a_causative_prefix(self):
        # '(a)bōʾara' normalizes to 'a boara': the a is optional material.
        hits = _shape_rules(_entry("(a)bōʾara", pos="verb"), self.index)
        self.assertNotIn("a-", {h["rule"] for h in hits})

    def test_glued_a_on_a_verb_is_a_causative_shape(self):
        hits = _shape_rules(_entry("abesa", pos="verb"), self.index)
        self.assertIn("a-", {h["rule"] for h in hits})

    def test_shape_does_not_invent_a_base(self):
        hits = _shape_rules(_entry("zzzit"), self.index)
        self.assertNotIn("-it", {h["rule"] for h in hits})


class BaseIndexTest(unittest.TestCase):
    def test_loose_parentheses_and_apostrophes_find_a_lexeme(self):
        index = BaseIndex(LEXEMES)
        self.assertEqual(index.lookup("(a)ḥ"), normalize("aḥ"))
        self.assertIsNone(index.lookup("ya'"))
        self.assertIsNone(index.lookup("midfa'"))

    def test_exact_key_wins(self):
        index = BaseIndex(LEXEMES)
        self.assertEqual(index.lookup("gär"), normalize("gär"))


class RelationTest(unittest.TestCase):
    def test_text_keywords(self):
        self.assertEqual(_relation_from_text("plural"), "plural")
        self.assertEqual(_relation_from_text("that woman! (feminine form)"), "feminine")
        self.assertEqual(_relation_from_text("causative: make ripe"), "causative")
        self.assertEqual(_relation_from_text("metathesized form"), "variant")
        self.assertIsNone(_relation_from_text("a kind of bread"))

    def test_all_relations_are_declared(self):
        self.assertEqual(len(RELATIONS), len(set(RELATIONS)))
        self.assertIn("other", RELATIONS)


class DecideTest(unittest.TestCase):
    def setUp(self):
        self.index = BaseIndex(LEXEMES)

    def test_typed_derived_form_links_with_high_confidence(self):
        entries = [
            _entry("aḥ", eid="har:ah"),
            _entry("əḥit", eid="har:ehit", gloss="younger sister"),
        ]
        entries[0]["derived_forms"] = [{"form": "əḥit", "type": "feminine"}]
        derived = build_derived_map(entries)
        decision = decide(entries[1], self.index, derived)
        self.assertEqual(decision.status, "linked")
        self.assertEqual(decision.relation, "feminine")
        self.assertEqual(decision.base_id, normalize("aḥ"))
        self.assertEqual(decision.confidence, "high")

    def test_shape_alone_does_not_link_a_counterexample(self):
        decision = decide(_entry("fāṭit", gloss="rope, cord"), self.index)
        self.assertEqual(decision.status, "unlinked")
        self.assertIn("shape only", decision.reason)

    def test_grammar_feature_confirms_the_it_shape(self):
        grammar = {
            "nouns": [
                {
                    "form": "absumit",
                    "gloss": "grandchild (female)",
                    "category": "gender-lexical",
                    "gender": "f",
                    "evidence": {"source": "dataset", "locator": "entry absumit"},
                    "confidence": "medium",
                }
            ]
        }
        gindex = build_grammar_index(grammar)
        decision = decide(
            _entry("absumit", gloss="grandchild (female)"), self.index,
            grammar_index=gindex,
        )
        self.assertEqual(decision.status, "linked")
        self.assertEqual(decision.relation, "feminine")
        self.assertEqual(decision.confidence, "medium")

    def test_two_equally_good_bases_are_ambiguous(self):
        entries = [
            _entry("bäqa", eid="har:baqa"),
            _entry("bäka", eid="har:baka"),
            _entry("abäqa", eid="har:abaqa"),
        ]
        entries[0]["derived_forms"] = [{"form": "abäqa"}]
        entries[1]["derived_forms"] = [{"form": "abäqa"}]
        derived = build_derived_map(entries)
        decision = decide(entries[2], self.index, derived)
        self.assertEqual(decision.status, "ambiguous")
        self.assertEqual(
            {c["base_id"] for c in decision.candidates},
            {normalize("bäqa"), normalize("bäka")},
        )

    def test_self_listing_is_not_a_base(self):
        entries = [
            _entry("mämāśtima", eid="har:mamastima"),
            _entry("mäśa", eid="har:masa"),
            _entry("mämāśtima", eid="har:mamastima-2"),
        ]
        entries[0]["derived_forms"] = [{"form": "mämāśtima"}]
        entries[1]["derived_forms"] = [{"form": "mämāśtima"}]
        derived = build_derived_map(entries)
        decision = decide(entries[2], self.index, derived)
        self.assertEqual(decision.status, "linked")
        self.assertEqual(decision.base_id, normalize("mäśa"))

    def test_base_outside_the_inventory_stays_unlinked(self):
        decision = decide(_entry("madāfa", gloss="'cannon'; pl. of midfa'"), self.index)
        self.assertEqual(decision.status, "unlinked")
        self.assertIn("not a lexeme", decision.reason)

    def test_cross_reference_alone_does_not_link(self):
        entry = _entry("abba", gloss="elder brother")
        entry["cross_references"] = [{"type": "see", "target": "aḥ"}]
        decision = decide(entry, self.index)
        self.assertEqual(decision.status, "unlinked")
        self.assertIn("cross-reference only", decision.reason)


class SchemaTest(unittest.TestCase):
    def test_link_record_has_exactly_the_documented_fields(self):
        record = Decision(
            entry_id="har:x",
            headword="x",
            status="linked",
            base_headword="y",
            base_id="y",
            relation="variant",
            evidence="why",
            confidence="medium",
        ).link_record()
        self.assertEqual(
            set(record),
            {"entry_id", "headword", "base_headword", "base_id",
             "relation", "evidence", "confidence"},
        )
        self.assertIn(record["relation"], RELATIONS)
        self.assertIn(record["confidence"], {"high", "medium", "low"})

    def test_write_outputs_only_writes_links(self):
        decisions = [
            Decision("har:a", "a", "linked", "b", "b", "other", "why", "medium"),
            Decision("har:c", "c", "unlinked", reason="nothing"),
        ]
        report = {"counts": {"links": 1}}
        with tempfile.TemporaryDirectory() as tmp:
            links = Path(tmp) / "links.jsonl"
            rep = Path(tmp) / "report.json"
            write_outputs(decisions, report, links, rep)
            rows = [json.loads(line) for line in links.read_text().splitlines()]
            self.assertEqual([r["entry_id"] for r in rows], ["har:a"])
            self.assertEqual(json.loads(rep.read_text()), report)


class BuildTest(unittest.TestCase):
    def test_report_counts_match_the_links(self):
        entries = [
            _entry("aḥ", eid="har:ah"),
            _entry("əḥit", eid="har:ehit", gloss="younger sister"),
        ]
        entries[0]["derived_forms"] = [{"form": "əḥit", "type": "feminine"}]
        decisions, report = build(entries, LEXEMES)
        linked = [d for d in decisions if d.status == "linked"]
        self.assertEqual(report["counts"]["links"], len(linked))
        self.assertEqual(
            sum(report["counts"]["by_relation"].values()), len(linked)
        )
        self.assertEqual(
            sum(report["counts"]["by_confidence"].values()), len(linked)
        )


if __name__ == "__main__":
    unittest.main()
