"""Unit tests for sense adjudication using inline fixtures.

Why inline and fake: the real run needs a 1.5M-token corpus and the network;
the parser, validator, retry logic and artifact writer are exercised here on
hand-written clusters and a fake complete() so the suite stays hermetic.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.adjudicate import (
    VERDICTS,
    adjudicate,
    build_request,
    extract_json,
    load_flagged_clusters,
    run,
    validate_verdicts,
)

ENTRIES = [
    {"headword": "ṭāhir", "senses": [{"definition": "pure"}], "source": {"label": "src-a"}},
    {"headword": "tahir", "senses": [{"definition": "the pure"}], "source": {"label": "src-b"}},
    {"headword": "gabha", "senses": [{"definition": "first period"}], "source": {"label": "src-a"}},
]

CLUSTERS = [
    {
        "cluster_id": "c001",
        "lexeme": "tahir",
        "headword": "ṭāhir",
        "normalized_gloss": "pure",
        "sources": ["src-a", "src-b"],
        "raw_definitions": ["pure", "the pure"],
        "size": 2,
        "source_count": 2,
        "needs_adjudication": True,
    },
    {
        "cluster_id": "c002",
        "lexeme": "gabha",
        "headword": "gabha",
        "normalized_gloss": "first period",
        "sources": ["src-a", "src-b"],
        "raw_definitions": ["first period", "the first period"],
        "size": 2,
        "source_count": 2,
        "needs_adjudication": True,
    },
]

USAGE = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}


def _reply(verdicts, usage=None):
    return {
        "content": json.dumps({"verdicts": verdicts}),
        "usage": usage or USAGE,
        "seconds": 1.5,
        "model": "fake-savant",
    }


def _entry(headword: str, definitions: list[str], label: str) -> dict:
    return {
        "headword": headword,
        "senses": [{"definition": d} for d in definitions],
        "source": {"label": label},
    }


class FakeComplete:
    """Complete() stand-in that replays canned replies and records prompts."""

    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.kwargs: list[dict] = []

    def __call__(self, prompt: str, **kwargs) -> dict:
        self.prompts.append(prompt)
        self.kwargs.append(kwargs)
        return self.replies.pop(0)


class ExtractJsonTest(unittest.TestCase):
    def test_plain_object(self):
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})

    def test_prose_and_fences_are_stripped(self):
        text = 'Here you go:\n```json\n{"verdicts": []}\n```\nDone.'
        self.assertEqual(extract_json(text), {"verdicts": []})

    def test_outermost_object_survives_braces_in_strings(self):
        text = 'note {"verdicts": [{"evidence": "uses {braces}"}]} tail'
        self.assertEqual(extract_json(text)["verdicts"][0]["evidence"], "uses {braces}")

    def test_no_object_raises(self):
        with self.assertRaises(ValueError):
            extract_json("no json here")


class ValidateVerdictsTest(unittest.TestCase):
    IDS = ["c001", "c002"]

    def test_all_valid(self):
        payload = {
            "verdicts": [
                {"cluster_id": "c001", "verdict": "MERGE", "evidence": "ṭāhir src-a"},
                {"cluster_id": "c002", "verdict": "KEEP", "evidence": "gabha src-b"},
            ]
        }
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["missing"], [])
        self.assertEqual([v["verdict"] for v in result["verdicts"]], ["MERGE", "KEEP"])

    def test_missing_id_is_reported(self):
        payload = {"verdicts": [{"cluster_id": "c001", "verdict": "MERGE", "evidence": "x"}]}
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["missing"], ["c002"])
        self.assertTrue(any("missing" in p for p in result["problems"]))

    def test_duplicate_id_keeps_first(self):
        payload = {
            "verdicts": [
                {"cluster_id": "c001", "verdict": "MERGE", "evidence": "first"},
                {"cluster_id": "c001", "verdict": "SPLIT", "evidence": "second"},
            ]
        }
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["verdicts"][0]["evidence"], "first")
        self.assertEqual(len(result["rejected"]), 1)
        self.assertTrue(any("duplicate" in p for p in result["problems"]))

    def test_unknown_id_is_rejected(self):
        payload = {"verdicts": [{"cluster_id": "c999", "verdict": "MERGE", "evidence": "x"}]}
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["verdicts"], [])
        self.assertTrue(any("unknown" in p for p in result["problems"]))

    def test_bad_verdict_is_rejected(self):
        payload = {"verdicts": [{"cluster_id": "c001", "verdict": "MAYBE", "evidence": "x"}]}
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["verdicts"], [])
        self.assertTrue(any("not in" in p for p in result["problems"]))

    def test_verdict_is_case_and_space_tolerant(self):
        payload = {"verdicts": [{"cluster_id": "c001", "verdict": " merge ", "evidence": "x"}]}
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["verdicts"][0]["verdict"], "MERGE")

    def test_empty_evidence_is_rejected(self):
        payload = {"verdicts": [{"cluster_id": "c001", "verdict": "MERGE", "evidence": "  "}]}
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(result["verdicts"], [])
        self.assertTrue(any("evidence" in p for p in result["problems"]))

    def test_non_object_item_is_rejected(self):
        payload = {"verdicts": ["c001 MERGE"]}
        result = validate_verdicts(payload, self.IDS)
        self.assertEqual(len(result["rejected"]), 1)

    def test_payload_without_verdicts_list(self):
        result = validate_verdicts({"answers": []}, self.IDS)
        self.assertEqual(result["missing"], self.IDS)
        self.assertIn("payload has no 'verdicts' list", result["problems"])


class BuildRequestTest(unittest.TestCase):
    def test_corpus_and_clusters_both_present(self):
        prompt = build_request(CLUSTERS, "H:ṭāhir D:pure S:src-a\nH:gabha D:first period S:src-b")
        self.assertIn("H:ṭāhir D:pure S:src-a", prompt)
        for cluster in CLUSTERS:
            self.assertIn(cluster["cluster_id"], prompt)
        for verdict in VERDICTS:
            self.assertIn(verdict, prompt)
        self.assertIn("Return ONLY this JSON", prompt)

    def test_corpus_is_the_stable_prefix(self):
        prompt = build_request(CLUSTERS, "CORPUS-LINE")
        self.assertTrue(prompt.startswith("CORPUS-LINE\n"))


class AdjudicateTest(unittest.TestCase):
    def test_valid_reply_needs_one_call(self):
        fake = FakeComplete(
            [
                _reply(
                    [
                        {"cluster_id": "c001", "verdict": "MERGE", "evidence": "same gloss"},
                        {"cluster_id": "c002", "verdict": "MERGE", "evidence": "same gloss"},
                    ]
                )
            ]
        )
        outcome = adjudicate(CLUSTERS, ENTRIES, complete_fn=fake)
        self.assertEqual(len(fake.prompts), 1)
        self.assertEqual(len(outcome["verdicts"]), 2)
        self.assertEqual(outcome["missed"], [])
        self.assertEqual(outcome["attempts"][0]["usage"], USAGE)
        self.assertGreater(outcome["prompt_chars"], 0)

    def test_invalid_json_retries_once(self):
        fake = FakeComplete(
            [
                {"content": "not json", "usage": USAGE, "seconds": 1.0, "model": "fake-savant"},
                _reply(
                    [
                        {"cluster_id": "c001", "verdict": "SPLIT", "evidence": "x"},
                        {"cluster_id": "c002", "verdict": "KEEP", "evidence": "y"},
                    ]
                ),
            ]
        )
        outcome = adjudicate(CLUSTERS, ENTRIES, complete_fn=fake)
        self.assertEqual(len(fake.prompts), 2)
        self.assertIn("rejected", fake.prompts[1])
        self.assertEqual(len(outcome["verdicts"]), 2)

    def test_missing_cluster_triggers_retry(self):
        fake = FakeComplete(
            [
                _reply([{"cluster_id": "c001", "verdict": "MERGE", "evidence": "x"}]),
                _reply(
                    [
                        {"cluster_id": "c001", "verdict": "MERGE", "evidence": "x"},
                        {"cluster_id": "c002", "verdict": "MERGE", "evidence": "y"},
                    ]
                ),
            ]
        )
        outcome = adjudicate(CLUSTERS, ENTRIES, complete_fn=fake)
        self.assertEqual(len(fake.prompts), 2)
        self.assertEqual(outcome["missed"], [])

    def test_worse_retry_keeps_best_attempt(self):
        fake = FakeComplete(
            [
                # First attempt: one good verdict, one with a bad verdict word.
                _reply(
                    [
                        {"cluster_id": "c001", "verdict": "MERGE", "evidence": "first"},
                        {"cluster_id": "c002", "verdict": "MAYBE", "evidence": "bad"},
                    ]
                ),
                # Retry is no better (a duplicate leaves one accepted verdict),
                # so the first attempt must not be replaced.
                _reply(
                    [
                        {"cluster_id": "c001", "verdict": "SPLIT", "evidence": "second"},
                        {"cluster_id": "c001", "verdict": "KEEP", "evidence": "duplicate"},
                    ]
                ),
            ]
        )
        outcome = adjudicate(CLUSTERS, ENTRIES, complete_fn=fake)
        self.assertEqual(len(fake.prompts), 2)
        self.assertEqual(outcome["verdicts"][0]["evidence"], "first")
        self.assertEqual(outcome["missed"], ["c002"])

    def test_no_valid_verdicts_raises(self):
        fake = FakeComplete(
            [
                {"content": "junk", "usage": USAGE, "seconds": 1.0, "model": "fake-savant"},
                {"content": "junk again", "usage": USAGE, "seconds": 1.0, "model": "fake-savant"},
            ]
        )
        with self.assertRaises(ValueError):
            adjudicate(CLUSTERS, ENTRIES, complete_fn=fake)
        self.assertEqual(len(fake.prompts), 2)


class LoadFlaggedClustersTest(unittest.TestCase):
    def _write(self, tmp: Path, doc: dict) -> Path:
        path = tmp / "sense_clusters.json"
        path.write_text(json.dumps(doc))
        return path

    def test_flagged_clusters_are_loaded_and_id_sorted(self):
        doc = {
            "stats": {"needs_adjudication": 2},
            "top_clusters": [
                dict(CLUSTERS[1], needs_adjudication=True),
                dict(CLUSTERS[0], needs_adjudication=True),
                {"lexeme": "noise", "needs_adjudication": False},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            clusters = load_flagged_clusters(self._write(Path(tmp), doc))
        self.assertEqual([c["cluster_id"] for c in clusters], ["c001", "c002"])
        self.assertEqual([c["lexeme"] for c in clusters], ["gabha", "tahir"])

    def test_capped_artifact_is_recomputed_from_the_dataset(self):
        entries = [
            _entry("alpha", ["pure"], "src-a"),
            _entry("alpha", ["the pure"], "src-b"),
            _entry("beta", ["big"], "src-a"),
            _entry("beta", ["the big"], "src-b"),
        ]
        doc = {
            "stats": {"needs_adjudication": 2, "clusters": 2},
            # Only one of the two flagged clusters survived the top-N cap.
            "top_clusters": [dict(CLUSTERS[0], needs_adjudication=True)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "dataset.slim.json"
            dataset.write_text(json.dumps({"entries": entries}))
            clusters = load_flagged_clusters(self._write(Path(tmp), doc), dataset)
        self.assertEqual(len(clusters), 2)
        self.assertEqual({c["lexeme"] for c in clusters}, {"alpha", "beta"})

    def test_count_mismatch_raises(self):
        entries = [_entry("alpha", ["pure"], "src-a"), _entry("alpha", ["the pure"], "src-b")]
        doc = {"stats": {"needs_adjudication": 5}, "top_clusters": []}
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "dataset.slim.json"
            dataset.write_text(json.dumps({"entries": entries}))
            with self.assertRaises(ValueError):
                load_flagged_clusters(self._write(Path(tmp), doc), dataset)


class RunTest(unittest.TestCase):
    def test_run_writes_artifact_with_counts_and_misses(self):
        entries = [
            _entry("alpha", ["pure"], "src-a"),
            _entry("alpha", ["the pure"], "src-b"),
            _entry("beta", ["big"], "src-a"),
            _entry("beta", ["the big"], "src-b"),
        ]
        clusters_doc = {"stats": {"needs_adjudication": 2, "clusters": 2}, "top_clusters": []}
        fake = FakeComplete(
            [
                _reply(
                    [
                        {"cluster_id": "c001", "verdict": "MERGE", "evidence": "alpha src-a/src-b"},
                        {"cluster_id": "c002", "verdict": "SPLIT", "evidence": "beta src-a/src-b"},
                    ]
                )
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset = tmp / "dataset.slim.json"
            dataset.write_text(json.dumps({"entries": entries}))
            clusters_path = tmp / "sense_clusters.json"
            clusters_path.write_text(json.dumps(clusters_doc))
            out = tmp / "results" / "sense_adjudication.json"
            report = run(clusters_path, dataset, out, complete_fn=fake)
            saved = json.loads(out.read_text())

        self.assertEqual(saved, report)
        self.assertEqual(saved["counts"], {"MERGE": 1, "SPLIT": 1, "KEEP": 0})
        self.assertEqual(saved["clusters_requested"], 2)
        self.assertEqual(saved["missed_clusters"], [])
        self.assertEqual(saved["corpus_entries"], 4)
        self.assertEqual(saved["usage_totals"]["prompt_tokens"], 100)
        self.assertEqual(len(saved["attempts"]), 1)
        self.assertEqual(saved["verdicts"][0]["lexeme"], "alpha")

    def test_run_records_missed_cluster_after_retry(self):
        entries = [
            _entry("alpha", ["pure"], "src-a"),
            _entry("alpha", ["the pure"], "src-b"),
            _entry("beta", ["big"], "src-a"),
            _entry("beta", ["the big"], "src-b"),
        ]
        clusters_doc = {"stats": {"needs_adjudication": 2, "clusters": 2}, "top_clusters": []}
        fake = FakeComplete(
            [
                _reply([{"cluster_id": "c001", "verdict": "MERGE", "evidence": "x"}]),
                _reply([{"cluster_id": "c001", "verdict": "MERGE", "evidence": "x"}]),
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset = tmp / "dataset.slim.json"
            dataset.write_text(json.dumps({"entries": entries}))
            clusters_path = tmp / "sense_clusters.json"
            clusters_path.write_text(json.dumps(clusters_doc))
            out = tmp / "sense_adjudication.json"
            report = run(clusters_path, dataset, out, complete_fn=fake)

        self.assertEqual(len(report["attempts"]), 2)
        self.assertEqual([m["cluster_id"] for m in report["missed_clusters"]], ["c002"])
        self.assertTrue(report["problems"])


if __name__ == "__main__":
    unittest.main()
