"""Unit tests for the export projections (inline fixtures, no real artifacts)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.exports import (
    EVAL_PERCENT,
    assign_split,
    build_api,
    build_jsonld,
    build_records,
    lookup,
    split_records,
)


def _sense(gloss, sources=("src-a",), entry_ids=("e:1",), variants=None, adjudication=None):
    sense = {
        "sense_id": "s1",
        "canonical_gloss": gloss,
        "normalized_gloss": gloss.lower(),
        "member_count": len(sources),
        "sources": list(sources),
        "entry_ids": list(entry_ids),
        "variants": variants
        if variants is not None
        else [{"gloss": gloss, "count": 1, "sources": list(sources), "entry_ids": list(entry_ids)}],
    }
    if adjudication:
        sense["adjudication"] = adjudication
    return sense


def _attested(form, script_sources=("src-a",), entry_ids=("e:1",), elected=True):
    return {
        "form": form,
        "status": "attested",
        "count": 1,
        "attested": [form],
        "sources": list(script_sources),
        "entry_ids": list(entry_ids),
        "elected": elected,
    }


def _derived(form):
    return {
        "form": form,
        "status": "derived",
        "confidence": "high",
        "method": "arabic_derivation",
        "from_geez": ["ሐ"],
        "min_share": 0.9,
        "min_support": 5,
    }


def _lexeme(key, headword, senses, scripts=None, pos="noun"):
    return {
        "lexeme": key,
        "headword": headword,
        "headword_canonical": headword,
        "headwords": [headword],
        "entry_count": 1,
        "sources": ["src-a"],
        "entries": [{"id": "e:1", "headword": headword, "source": "src-a"}],
        "pos": pos,
        "pos_status": "single" if pos else "none",
        "pos_candidates": [],
        "script_conflict": False,
        "scripts": scripts or {"latin": [_attested(headword)]},
        "senses": senses,
    }


def _dataset():
    return {
        "schema_version": "dataset.v2",
        "stats": {"entries": 2, "lexemes": 2, "pos": {"single": 2}},
        "lexemes": [
            _lexeme(
                "tahir",
                "ṭāhir",
                [_sense("pure", adjudication={"cluster_id": "c1", "verdict": "MERGE", "evidence": "same"})],
                scripts={
                    "latin": [_attested("ṭāhir")],
                    "geez": [_attested("ሐ")],
                    "arabic": [_derived("ا")],
                },
            ),
            _lexeme("bota", "ቦታ", [_sense("place", entry_ids=("e:2",))]),
        ],
    }


class RecordShapeTest(unittest.TestCase):
    def setUp(self):
        concordance = {
            "tahir": {"count": 7, "lines": 5, "sources": {"corpus": 7}, "match": "exact"}
        }
        links = [
            {
                "entry_id": "har:tahiri",
                "headword": "-tahiri",
                "base_headword": "ṭāhir",
                "base_id": "tahir",
                "relation": "adjective",
                "evidence": "derived form",
                "confidence": "high",
            },
            {
                "surface": "-zo",
                "base_id": "tahir",
                "relation": "possessive",
                "evidence": "affix",
                "confidence": "medium",
                "token_count": 12,
            },
        ]
        self.records = build_records(_dataset(), concordance, links)
        self.by_id = {record["id"]: record for record in self.records}

    def test_one_record_per_lexeme_and_required_fields(self):
        self.assertEqual(len(self.records), 2)
        record = self.by_id["tahir"]
        for key in (
            "id",
            "headword",
            "headword_elected",
            "pos",
            "scripts",
            "senses",
            "concordance",
            "lemma_children",
        ):
            self.assertIn(key, record)
        self.assertEqual(record["headword"], "ṭāhir")
        self.assertEqual(record["pos"], "noun")

    def test_script_forms_are_marked_attested_or_derived(self):
        scripts = self.by_id["tahir"]["scripts"]
        self.assertEqual(scripts["latin"][0]["status"], "attested")
        self.assertEqual(scripts["latin"][0]["entry_ids"], ["e:1"])
        self.assertEqual(scripts["arabic"][0]["status"], "derived")
        self.assertEqual(scripts["arabic"][0]["method"], "arabic_derivation")
        self.assertNotIn("sources", scripts["arabic"][0])

    def test_senses_keep_provenance_and_adjudication(self):
        sense = self.by_id["tahir"]["senses"][0]
        self.assertEqual(sense["gloss"], "pure")
        self.assertEqual(sense["sources"], ["src-a"])
        self.assertEqual(sense["entry_ids"], ["e:1"])
        self.assertEqual(sense["variants"][0]["gloss"], "pure")
        self.assertEqual(sense["adjudication"]["verdict"], "MERGE")

    def test_concordance_count_is_joined(self):
        self.assertEqual(self.by_id["tahir"]["concordance"]["count"], 7)
        self.assertIsNone(self.by_id["bota"]["concordance"])

    def test_lemma_children_attach_to_the_base_and_stay_sorted(self):
        children = self.by_id["tahir"]["lemma_children"]
        self.assertEqual([child["form"] for child in children], ["-tahiri", "-zo"])
        self.assertEqual(children[1]["token_count"], 12)
        self.assertEqual(self.by_id["bota"]["lemma_children"], [])


class SplitTest(unittest.TestCase):
    def test_assignment_is_deterministic_and_order_free(self):
        ids = [f"lexeme-{i}" for i in range(2000)]
        first = {i: assign_split(i) for i in ids}
        second = {i: assign_split(i) for i in reversed(ids)}
        self.assertEqual(first, second)
        self.assertEqual(assign_split("tahir"), assign_split("tahir"))

    def test_split_partitions_lexemes_with_senses_only(self):
        records = build_records(_dataset())
        records.append({"id": "empty", "senses": [], "scripts": {}, "lemma_children": []})
        splits = split_records(records)
        ids = [record["id"] for rows in splits.values() for record in rows]
        self.assertCountEqual(ids, ["tahir", "bota"])
        self.assertNotIn("empty", ids)

    def test_eval_fraction_is_near_the_configured_percent(self):
        records = [{"id": f"x-{i}", "senses": [{}]} for i in range(4000)]
        splits = split_records(records)
        fraction = 100 * len(splits["eval"]) / len(records)
        self.assertLess(abs(fraction - EVAL_PERCENT), 2)


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.records = build_records(_dataset())

    def test_lookup_is_normalized(self):
        for word in ("ṭāhir", "tahir", "TAHIR", "  Tahir "):
            self.assertEqual([r["id"] for r in lookup(self.records, word)], ["tahir"], word)

    def test_lookup_matches_a_script_form(self):
        self.assertEqual([r["id"] for r in lookup(self.records, "ሐ")], ["tahir"])

    def test_lookup_unknown_returns_empty(self):
        self.assertEqual(lookup(self.records, "no-such-word"), [])


class JsonLdTest(unittest.TestCase):
    def setUp(self):
        self.doc = build_jsonld(build_records(_dataset()))
        self.parsed = json.loads(json.dumps(self.doc))

    def test_document_has_context_and_graph(self):
        self.assertIn("@context", self.parsed)
        self.assertIn("@graph", self.parsed)
        self.assertEqual(len(self.parsed["@graph"]), 2)

    def test_every_entry_has_required_keys_and_unique_id(self):
        ids = set()
        for entry in self.parsed["@graph"]:
            for key in ("@id", "@type", "name", "sense"):
                self.assertIn(key, entry)
            self.assertEqual(entry["@type"], "Entry")
            self.assertNotIn(entry["@id"], ids)
            ids.add(entry["@id"])

    def test_every_sense_has_required_keys(self):
        for entry in self.parsed["@graph"]:
            for sense in entry["sense"]:
                for key in ("@id", "@type", "name"):
                    self.assertIn(key, sense)
                self.assertEqual(sense["@type"], "Sense")
                self.assertTrue(sense["@id"].startswith(entry["@id"] + "#"))

    def test_context_documents_entry_and_sense_terms(self):
        context = self.parsed["@context"]
        for term in ("Entry", "Sense", "name", "sense", "partOfSpeech"):
            self.assertIn(term, context)


class ApiTest(unittest.TestCase):
    def test_chunks_index_and_server_are_written(self):
        records = build_records(_dataset())
        with tempfile.TemporaryDirectory() as tmp:
            index = build_api(records, tmp)
            out = Path(tmp)
            self.assertTrue((out / "serve.py").exists())
            self.assertEqual(index["lexemes"], 2)
            self.assertEqual(sum(chunk["count"] for chunk in index["chunks"]), 2)
            for chunk in index["chunks"]:
                payload = json.loads((out / chunk["file"]).read_text())
                self.assertEqual(payload["count"], chunk["count"])
            chunk = json.loads((out / index["chunks"][0]["file"]).read_text())
            self.assertEqual(len(chunk["lexemes"]), chunk["count"])


if __name__ == "__main__":
    unittest.main()
