"""Tests for the lexicon import shaping (stdlib unittest, inline fixtures).

Why inline fixtures: the real export is 19k records and the point here is the
mapping contract (export field -> table column), not the data.  No test opens a
database; the live path is opt-in by design and is not exercised in CI.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import import_lexicon as imp  # noqa: E402

FLAGGED = {
    "id": "-x",
    "headword": "-x",
    "headword_elected": "-x",
    "headwords": ["-x"],
    "entry_count": 2,
    "sources": ["Gey Sinan", "vision"],
    "pos": None,
    "pos_status": "flagged",
    "script_conflict": True,
    "scripts": {
        "latin": [
            {
                "form": "-x",
                "status": "attested",
                "count": 2,
                "attested": ["-x"],
                "sources": ["Gey Sinan", "vision"],
                "entry_ids": ["har:x", "har:x-b858f5"],
                "elected": True,
            }
        ],
        "geez": [
            {
                "form": "ጥ",
                "status": "attested",
                "count": 2,
                "attested": ["ጥ"],
                "sources": ["Gey Sinan", "vision"],
                "entry_ids": ["har:x", "har:x-b858f5"],
                "elected": True,
            },
            {
                "form": "ጢ",
                "status": "attested",
                "count": 1,
                "attested": ["ጢ"],
                "sources": ["vision"],
                "entry_ids": ["har:x-b858f5"],
                "elected": False,
            },
        ],
        "arabic": [
            {
                "form": "ك",
                "status": "derived",
                "confidence": "high",
                "method": "arabic_derivation",
                "from_geez": ["ከ"],
                "min_share": 0.9,
                "min_support": 5,
            }
        ],
    },
    "senses": [
        {
            "sense_id": "s1",
            "gloss": "as to",
            "normalized_gloss": "as to",
            "member_count": 2,
            "sources": ["Gey Sinan"],
            "entry_ids": ["har:x"],
            "variants": [
                {"gloss": "as to", "count": 2, "sources": ["Gey Sinan"], "entry_ids": ["har:x"]}
            ],
            "adjudication": {"cluster_id": "c001", "verdict": "MERGE", "evidence": "same"},
        }
    ],
    "concordance": {"count": 3, "lines": 2, "sources": {"example_bank": 1}, "match": "exact"},
    "lemma_children": [{"form": "-xo", "relation": "plural", "confidence": 0.8}],
}

SIMPLE = {
    "id": "gān",
    "headword": "*gān",
    "headword_elected": "*gān",
    "headwords": ["*gān"],
    "entry_count": 1,
    "sources": ["vision"],
    "pos": "noun",
    "pos_status": "single",
    "script_conflict": False,
    "scripts": {"latin": []},
    "senses": [],
    "concordance": None,
    "lemma_children": [],
}


class ShapeLexemeTest(unittest.TestCase):
    def test_maps_scalar_fields_and_enums(self):
        row = imp.shape_lexeme(FLAGGED, "b1")
        self.assertEqual(row["id"], "-x")
        self.assertEqual(row["pos_status"], "FLAGGED")
        self.assertIsNone(row["pos"])
        self.assertTrue(row["script_conflict"])
        self.assertEqual(row["import_batch_id"], "b1")
        self.assertEqual(row["sources"], ["Gey Sinan", "vision"])

    def test_none_pos_status_maps_to_none_enum(self):
        row = imp.shape_lexeme({**SIMPLE, "pos_status": "none", "pos": None}, "b1")
        self.assertEqual(row["pos_status"], "NONE")


class ShapeSensesTest(unittest.TestCase):
    def test_variants_and_adjudication_are_preserved(self):
        (sense,) = imp.shape_senses(FLAGGED)
        self.assertEqual(sense["lexeme_id"], "-x")
        self.assertEqual(sense["sense_id"], "s1")
        self.assertEqual(sense["variants"][0]["gloss"], "as to")
        self.assertEqual(sense["adjudication"]["verdict"], "MERGE")

    def test_missing_adjudication_is_none(self):
        record = {**FLAGGED, "senses": [{**FLAGGED["senses"][0], "adjudication": None}]}
        self.assertIsNone(imp.shape_senses(record)[0]["adjudication"])


class ShapeFormsTest(unittest.TestCase):
    def test_attested_form_keeps_count_and_provenance(self):
        forms = imp.shape_forms(FLAGGED)
        latin = next(f for f in forms if f["script"] == "LATIN" and f["form"] == "-x")
        self.assertEqual(latin["status"], "ATTESTED")
        self.assertEqual(latin["attestation_count"], 2)
        self.assertTrue(latin["elected"])
        self.assertEqual(latin["entry_ids"], ["har:x", "har:x-b858f5"])
        self.assertIsNone(latin["confidence"])

    def test_derived_form_keeps_derivation_fields_and_no_count(self):
        forms = imp.shape_forms(FLAGGED)
        arabic = next(f for f in forms if f["script"] == "ARABIC")
        self.assertEqual(arabic["status"], "DERIVED")
        self.assertEqual(arabic["attestation_count"], 0)
        self.assertEqual(arabic["confidence"], "high")
        self.assertEqual(arabic["method"], "arabic_derivation")
        self.assertEqual(arabic["from_geez"], ["ከ"])
        self.assertEqual(arabic["min_support"], 5)
        self.assertFalse(arabic["elected"])


class ReviewTaskTest(unittest.TestCase):
    def test_flagged_pos_and_script_conflict_both_queue(self):
        tasks = imp.review_tasks(FLAGGED)
        self.assertEqual([t["kind"] for t in tasks], ["POS_CONFLICT", "SCRIPT_CONFLICT"])
        pos = tasks[0]
        self.assertEqual(pos["priority"], imp.PRIORITY["POS_CONFLICT"])
        self.assertIn("senses", pos["payload"])
        script = tasks[1]
        self.assertEqual(len(script["payload"]["forms"]["geez"]), 2)

    def test_none_pos_is_not_a_conflict(self):
        record = {**SIMPLE, "pos_status": "none", "pos": None}
        self.assertEqual(imp.review_tasks(record), [])

    def test_fingerprint_is_stable_across_batches(self):
        a = imp.review_tasks(FLAGGED)
        b = imp.review_tasks({**FLAGGED, "id": "-x"})
        self.assertEqual([t["fingerprint"] for t in a], [t["fingerprint"] for t in b])
        self.assertNotEqual(a[0]["fingerprint"], a[1]["fingerprint"])

    def test_fingerprint_changes_with_subject(self):
        self.assertNotEqual(
            imp.fingerprint("POS_CONFLICT", "a"),
            imp.fingerprint("POS_CONFLICT", "b"),
        )


class SummaryTest(unittest.TestCase):
    def test_counts_cover_every_shaped_child(self):
        rows = [imp.shape_record(FLAGGED, "b1"), imp.shape_record(SIMPLE, "b1")]
        counts = imp.summarize(rows)
        self.assertEqual(counts["lexemes"], 2)
        self.assertEqual(counts["senses"], 1)
        self.assertEqual(counts["forms_attested"], 3)
        self.assertEqual(counts["forms_derived"], 1)
        self.assertEqual(counts["tasks_pos_conflict"], 1)
        self.assertEqual(counts["tasks_script_conflict"], 1)


class CliTest(unittest.TestCase):
    def _write(self, records):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
        for rec in records:
            tmp.write(json.dumps(rec, ensure_ascii=False) + "\n")
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_dry_run_prints_counts_and_never_connects(self):
        path = self._write([FLAGGED, SIMPLE])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = imp.main(["--input", str(path), "--dry-run", "--samples", "1"])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("lexemes              2", text)
        self.assertIn("tasks_script_conflict 1", text)
        self.assertIn("nothing connected", text)
        self.assertIn("sample 1", text)

    def test_no_dsn_is_a_dry_run_by_default(self):
        path = self._write([SIMPLE])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            imp.main(["--input", str(path), "--samples", "0"])
        self.assertIn("no --dsn; nothing connected", out.getvalue())

    def test_dsn_without_apply_stays_dry(self):
        path = self._write([SIMPLE])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            imp.main(["--input", str(path), "--dsn", "postgresql://u:p@localhost/db", "--samples", "0"])
        self.assertIn("without --apply", out.getvalue())

    def test_out_writes_one_line_per_lexeme(self):
        path = self._write([FLAGGED, SIMPLE])
        with tempfile.TemporaryDirectory() as td:
            out_path = Path(td) / "rows.jsonl"
            with contextlib.redirect_stdout(io.StringIO()):
                imp.main(["--input", str(path), "--dry-run", "--samples", "0", "--out", str(out_path)])
            lines = out_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["lexeme"]["id"], "-x")

    def test_batch_id_is_deterministic(self):
        path = self._write([SIMPLE])
        digest = imp.sha256_file(path)
        self.assertEqual(imp.batch_id_for(digest), imp.batch_id_for(digest))
        self.assertTrue(imp.batch_id_for(digest).startswith("lexicon-"))


if __name__ == "__main__":
    unittest.main()
