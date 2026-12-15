"""Unit tests for the deterministic sense-merge groundwork (Phase 4)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.lexicon import build_report, normalize_gloss, run


def _entry(headword: str, definitions: list[str], label: str | None = "src-a", method: str | None = None) -> dict:
    source = {"label": label} if label else {"method": method or "vision"}
    return {
        "headword": headword,
        "senses": [{"definition": d} for d in definitions],
        "source": source,
    }


class NormalizeGlossTest(unittest.TestCase):
    def test_case_diacritics_punctuation_and_articles_are_noise(self):
        self.assertEqual(normalize_gloss("The Ṭāhir, pure!"), "tahir pure")

    def test_article_removed_only_as_a_whole_token(self):
        self.assertEqual(normalize_gloss("theory"), "theory")
        self.assertEqual(normalize_gloss("a an the"), "")

    def test_script_is_preserved(self):
        self.assertEqual(normalize_gloss("መታወር"), "መታወር")


class GroupingTest(unittest.TestCase):
    def test_headwords_group_through_normalize(self):
        report = build_report([_entry("ṭāhir", ["pure"]), _entry("tahir", ["pure"])])
        self.assertEqual(report["stats"]["distinct_lexemes"], 1)
        self.assertEqual(report["stats"]["clusters"], 1)

    def test_different_lexemes_never_share_a_cluster(self):
        report = build_report([_entry("ṭāhir", ["pure"]), _entry("ṭayyib", ["pure"])])
        self.assertEqual(report["stats"]["distinct_lexemes"], 2)
        self.assertEqual(report["stats"]["clusters"], 2)
        self.assertEqual(report["stats"]["distinct_senses"], 1)


class ClusteringTest(unittest.TestCase):
    def test_same_gloss_across_sources_merges(self):
        report = build_report(
            [_entry("ṭāhir", ["pure"], "src-a"), _entry("tahir", ["Pure."], "src-b")]
        )
        self.assertEqual(report["stats"]["clusters"], 1)
        cluster = report["top_clusters"][0]
        self.assertEqual(cluster["size"], 2)
        self.assertEqual(cluster["source_count"], 2)
        self.assertFalse(cluster["needs_adjudication"])

    def test_differently_worded_sources_need_adjudication(self):
        report = build_report(
            [_entry("ṭāhir", ["pure"], "src-a"), _entry("tahir", ["the pure"], "src-b")]
        )
        cluster = report["top_clusters"][0]
        self.assertEqual(cluster["size"], 2)
        self.assertTrue(cluster["needs_adjudication"])
        self.assertEqual(report["stats"]["needs_adjudication"], 1)

    def test_single_source_cluster_never_needs_adjudication(self):
        report = build_report([_entry("ṭāhir", ["pure", "Pure."], "src-a")])
        self.assertFalse(report["top_clusters"][0]["needs_adjudication"])

    def test_distinct_glosses_stay_split(self):
        report = build_report([_entry("ṭāhir", ["pure", "clean"])])
        self.assertEqual(report["stats"]["clusters"], 2)
        self.assertEqual(report["stats"]["singleton_clusters"], 2)

    def test_unusable_definitions_are_skipped(self):
        report = build_report([_entry("x", [" ", "the", "..."])])
        self.assertEqual(report["stats"]["sense_records"], 0)
        self.assertEqual(report["stats"]["skipped_sense_records"], 3)
        self.assertEqual(report["stats"]["entries_with_usable_senses"], 0)

    def test_source_falls_back_to_method(self):
        report = build_report([_entry("x", ["y"], None, method="vision")])
        self.assertEqual(report["top_clusters"][0]["sources"], ["vision"])


class TopClustersTest(unittest.TestCase):
    def test_sorted_by_size_and_capped(self):
        entries = [
            _entry("big", ["g"], "s1"),
            _entry("big", ["g"], "s2"),
            _entry("big", ["g"], "s3"),
            _entry("mid", ["h"], "s1"),
            _entry("mid", ["h"], "s2"),
            _entry("small", ["i"], "s1"),
        ]
        report = build_report(entries, top_n=2)
        self.assertEqual([c["lexeme"] for c in report["top_clusters"]], ["big", "mid"])
        self.assertEqual([c["size"] for c in report["top_clusters"]], [3, 2])

    def test_report_is_deterministic(self):
        entries = [_entry("b", ["x"]), _entry("a", ["y"])]
        self.assertEqual(
            json.dumps(build_report(entries)), json.dumps(build_report(entries))
        )


class RunTest(unittest.TestCase):
    def test_run_writes_sense_clusters_json(self):
        entries = [_entry("ṭāhir", ["pure"], "src-a"), _entry("tahir", ["pure"], "src-b")]
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "dataset.slim.json"
            dataset.write_text(json.dumps({"entries": entries}))
            out = Path(tmp) / "results"
            report = run(dataset, out)
            saved = json.loads((out / "sense_clusters.json").read_text())
        self.assertEqual(saved["stats"], report["stats"])
        self.assertEqual(saved["stats"]["entries"], 2)
        self.assertEqual(saved["stats"]["clusters"], 1)
        self.assertEqual(saved["dataset"], str(dataset))


if __name__ == "__main__":
    unittest.main()
