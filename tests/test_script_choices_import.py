"""Tests for harari_ctx.script_choices_import on small inline fixtures.

Why inline: the real choices file is 1188 records and the lexicon is 41MB, but
the interesting behaviour is the validator handoff and the map/worker merge, so
hand-written records exercise both without external files.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.script_choices_import import (
    WORKER_METHOD,
    assemble_report,
    build_outcome,
    load_choices,
)


def _item(item_id: str, lexeme: str, script: str, candidates: list[str]) -> dict:
    return {
        "id": item_id,
        "lexeme": lexeme,
        "script": script,
        "headwords": [lexeme],
        "candidates": candidates,
        "counts": [1] * len(candidates),
    }


ITEMS = [
    _item("s0001", "ba", "arabic", ["با", "ب"]),
    _item("s0002", "xa", "geez", ["በ", "ብ"]),
]

# One lexeme whose Ge'ez slot the map settles and whose Arabic slot the worker
# answers, plus one lexeme the worker leaves unresolved.
RESOLVED = [
    {
        "lexeme": "ba",
        "headwords": ["ba"],
        "entry_ids": ["e1", "e2"],
        "scripts": {
            "geez": {
                "candidates": [{"form": "በ", "count": 2}, {"form": "ብ", "count": 1}],
                "chosen": "በ",
                "method": "map",
                "confidence": "high",
                "evidence": "'ba' transliterates to it with the TECkit geez map",
            },
            "arabic": {
                "candidates": [{"form": "با", "count": 1}, {"form": "ب", "count": 1}],
                "chosen": None,
                "method": "unresolved",
                "confidence": None,
                "evidence": "",
            },
        },
    },
    {
        "lexeme": "xa",
        "headwords": ["xa"],
        "entry_ids": ["e3", "e4"],
        "scripts": {
            "geez": {
                "candidates": [{"form": "በ", "count": 1}, {"form": "ብ", "count": 1}],
                "chosen": None,
                "method": "unresolved",
                "confidence": None,
                "evidence": "",
            },
            "arabic": {
                "candidates": [{"form": "كا", "count": 1}, {"form": "با", "count": 1}],
                "chosen": None,
                "method": "unresolved",
                "confidence": None,
                "evidence": "",
            },
        },
    },
]

PROVENANCE = {"choices": "fixture.jsonl", "adjudication_method": WORKER_METHOD}


class LoadChoicesTests(unittest.TestCase):
    def test_reads_jsonl_and_skips_blank_lines(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "choices.jsonl"
            path.write_text(
                '{"id": "s0001", "form": "با", "evidence": "corpus"}\n\n'
                '{"id": "s0002", "form": "በ", "evidence": "fidel"}\n',
                encoding="utf-8",
            )
            records = load_choices(path)
        self.assertEqual([r["id"] for r in records], ["s0001", "s0002"])

    def test_bad_line_names_its_line_number(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "choices.jsonl"
            path.write_text('{"id": "s0001"}\nnot json\n', encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_choices(path)
        self.assertIn(":2:", str(ctx.exception))


class OutcomeTests(unittest.TestCase):
    def test_valid_choices_are_accepted(self):
        records = [
            {"id": "s0001", "form": "با", "evidence": "corpus pair"},
            {"id": "s0002", "form": "በ", "evidence": "fidel pattern"},
        ]
        outcome = build_outcome(ITEMS, records, "items", "fixture.jsonl")
        self.assertEqual([c["id"] for c in outcome["choices"]], ["s0001", "s0002"])
        self.assertEqual(outcome["problems"], [])
        self.assertEqual(outcome["missed"], [])
        attempt = outcome["attempts"][0]
        self.assertEqual(attempt["method"], WORKER_METHOD)
        self.assertEqual(attempt["model"], WORKER_METHOD)
        self.assertEqual(attempt["choices_file"], "fixture.jsonl")

    def test_unknown_id_and_bad_form_are_rejected(self):
        records = [
            {"id": "s0001", "form": "با", "evidence": "corpus"},
            {"id": "s0001", "form": "ب", "evidence": "duplicate id"},
            {"id": "s9999", "form": "با", "evidence": "unknown"},
            {"id": "s0002", "form": "not-a-candidate", "evidence": "bad form"},
        ]
        outcome = build_outcome(ITEMS, records)
        self.assertEqual([c["id"] for c in outcome["choices"]], ["s0001"])
        self.assertEqual(len(outcome["rejected"]), 3)
        self.assertEqual(outcome["missed"], ["s0002"])
        self.assertTrue(any("unknown item id" in p for p in outcome["problems"]))
        self.assertTrue(any("candidate list" in p for p in outcome["problems"]))
        self.assertTrue(any("duplicate choice" in p for p in outcome["problems"]))

    def test_missing_evidence_is_rejected(self):
        outcome = build_outcome(ITEMS, [{"id": "s0001", "form": "با", "evidence": " "}])
        self.assertEqual(outcome["choices"], [])
        self.assertTrue(any("missing evidence" in p for p in outcome["problems"]))


class AssembleTests(unittest.TestCase):
    def test_artifact_merges_map_and_worker_methods(self):
        records = [{"id": "s0001", "form": "با", "evidence": "corpus pair በ/با"}]
        report = assemble_report(RESOLVED, ITEMS, records, PROVENANCE)

        # the map slot keeps its decision; the worker slot becomes savant
        self.assertEqual(report["lexemes"]["ba"]["scripts"]["geez"]["method"], "map")
        self.assertEqual(report["lexemes"]["ba"]["scripts"]["geez"]["chosen"], "በ")
        self.assertEqual(report["lexemes"]["ba"]["scripts"]["arabic"]["method"], "savant")
        self.assertEqual(report["lexemes"]["ba"]["scripts"]["arabic"]["chosen"], "با")
        self.assertEqual(report["lexemes"]["ba"]["scripts"]["arabic"]["item_id"], "s0001")
        self.assertEqual(report["stats"]["methods"]["geez"]["map"], 1)
        self.assertEqual(report["stats"]["methods"]["geez"]["unresolved"], 1)
        self.assertEqual(report["stats"]["methods"]["arabic"]["unresolved"], 1)
        self.assertEqual(report["stats"]["methods"]["arabic"]["savant"], 1)
        self.assertEqual(report["stats"]["pre_resolved_conflicts"], {"geez": 1})
        self.assertEqual(report["stats"]["unresolved_conflicts"], {"arabic": 1, "geez": 1})
        self.assertEqual(report["stats"]["lexeme_methods"], {"savant": 1, "unresolved": 1})
        self.assertEqual(report["stats"]["savant_items"], 2)
        self.assertEqual(report["stats"]["savant_answered"], 1)
        self.assertEqual(report["savant"]["attempts"][0]["method"], WORKER_METHOD)

    def test_jsonl_records_shape_is_the_triple_validator_expects(self):
        # the worker file stores objects; the validator also accepts triples
        records = [["s0002", "ብ", "consonant pattern"]]
        report = assemble_report(RESOLVED, ITEMS, records, PROVENANCE)
        self.assertEqual(report["lexemes"]["xa"]["scripts"]["geez"]["chosen"], "ብ")
        self.assertEqual(report["lexemes"]["xa"]["scripts"]["geez"]["method"], "savant")


if __name__ == "__main__":
    unittest.main()
