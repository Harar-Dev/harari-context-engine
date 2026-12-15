"""Tests for the live-dictionary drift comparison (stdlib unittest).

Every fixture is inline: a handful of entries exercises each drift class, so
these tests never touch the network or the real 13 MB dataset.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.live_drift import (
    build_report,
    compare_entries,
    discover_data_url,
    find_data_urls,
    first_definition,
    index_by_id,
    load_local,
    parse_entries,
)


def _entry(eid: str, headword: str, definition: str = "") -> dict:
    """One dataset entry with just the fields the comparison reads."""
    return {
        "id": eid,
        "headword": headword,
        "headword_normalized": headword.lower(),
        "senses": [{"sense_number": 1, "definition": definition}],
    }


class CompareEntriesTest(unittest.TestCase):
    def test_identical_lists_have_no_drift(self):
        live = [_entry("a", "ab", "first"), _entry("b", "cd", "second")]
        local = [_entry("a", "ab", "first"), _entry("b", "cd", "second")]
        out = compare_entries(live, local)
        self.assertEqual(out["counts"]["identical"], 2)
        self.assertEqual(out["counts"]["only_live"], 0)
        self.assertEqual(out["counts"]["only_local"], 0)
        self.assertEqual(out["counts"]["same_id_any_difference"], 0)
        for rows in out["classes"].values():
            self.assertEqual(rows, [])

    def test_only_in_one_side_is_classified_by_id(self):
        out = compare_entries([_entry("a", "ab", "x"), _entry("live", "zz", "y")],
                             [_entry("a", "ab", "x"), _entry("local", "qq", "w")])
        self.assertEqual(out["counts"]["only_live"], 1)
        self.assertEqual(out["counts"]["only_local"], 1)
        self.assertEqual(out["classes"]["only_live"][0]["id"], "live")
        self.assertEqual(out["classes"]["only_live"][0]["headword"], "zz")
        self.assertEqual(out["classes"]["only_local"][0]["id"], "local")

    def test_same_id_different_headword(self):
        out = compare_entries([_entry("a", "old", "same")],
                              [_entry("a", "new", "same")])
        c = out["counts"]
        self.assertEqual((c["headword_changed"], c["definition_changed"]), (1, 0))
        self.assertEqual(c["same_id_any_difference"], 1)
        row = out["classes"]["headword_changed"][0]
        self.assertEqual(row["fields"], ["headword"])
        self.assertEqual(row["live"]["headword"], "old")
        self.assertEqual(row["local"]["headword"], "new")

    def test_same_id_different_definition(self):
        out = compare_entries([_entry("a", "ab", "live gloss")],
                              [_entry("a", "ab", "local gloss")])
        c = out["counts"]
        self.assertEqual((c["headword_changed"], c["definition_changed"]), (0, 1))
        row = out["classes"]["definition_changed"][0]
        self.assertEqual(row["fields"], ["definition"])
        self.assertEqual(row["live"]["definition"], "live gloss")

    def test_both_fields_changed_counts_in_both_classes(self):
        out = compare_entries([_entry("a", "x", "p")], [_entry("a", "y", "q")])
        c = out["counts"]
        self.assertEqual(c["headword_changed"], 1)
        self.assertEqual(c["definition_changed"], 1)
        self.assertEqual(c["same_id_any_difference"], 1)
        self.assertEqual(out["classes"]["headword_changed"][0]["fields"],
                         ["headword", "definition"])

    def test_examples_are_capped_but_counts_are_exact(self):
        live = [_entry(f"e{i}", "h", "live") for i in range(10)]
        local = [_entry(f"e{i}", "h", "local") for i in range(10)]
        out = compare_entries(live, local, cap=3)
        self.assertEqual(out["counts"]["definition_changed"], 10)
        self.assertEqual(len(out["classes"]["definition_changed"]), 3)
        self.assertEqual(out["examples_capped_at"], 3)

    def test_entries_without_id_are_counted_not_compared(self):
        out = compare_entries([{"headword": "x"}, _entry("a", "ab", "d")],
                              [_entry("a", "ab", "d")])
        self.assertEqual(out["counts"]["live_entries_without_id"], 1)
        self.assertEqual(out["counts"]["identical"], 1)

    def test_unicode_headwords_compare_exactly(self):
        out = compare_entries([_entry("a", "(altä')ēmāra", "disobey")],
                              [_entry("a", "(altä')ēmāra", "disobey")])
        self.assertEqual(out["counts"]["identical"], 1)


class HelpersTest(unittest.TestCase):
    def test_first_definition_reads_the_first_sense(self):
        e = {"senses": [{"definition": " one "}, {"definition": "two"}]}
        self.assertEqual(first_definition(e), "one")
        self.assertEqual(first_definition({"senses": []}), "")
        self.assertEqual(first_definition({}), "")

    def test_parse_entries_accepts_object_or_list(self):
        self.assertEqual(parse_entries({"entries": [{"id": "a"}, "junk"]}), [{"id": "a"}])
        self.assertEqual(parse_entries([{"id": "b"}]), [{"id": "b"}])
        self.assertEqual(parse_entries({"entries": []}), [])

    def test_index_by_id_keeps_last_and_counts_missing(self):
        by_id, no_id = index_by_id([{"id": "a", "headword": "x"},
                                    {"id": "a", "headword": "y"},
                                    {"headword": "z"}])
        self.assertEqual(by_id["a"]["headword"], "y")
        self.assertEqual(no_id, 1)

    def test_find_data_urls_deduplicates_in_document_order(self):
        html = ('{"contentUrl": "https://h/data/processed/dataset.slim.json"} '
                '<script src="/assets/x.js"></script> '
                "'/data/processed/dataset.slim.json' '/other.json'")
        self.assertEqual(find_data_urls(html), [
            "https://h/data/processed/dataset.slim.json",
            "/data/processed/dataset.slim.json",
            "/other.json",
        ])

    def test_find_data_urls_ignores_non_json_sources(self):
        self.assertEqual(find_data_urls('<script src="/assets/x.js"></script>'), [])


class DiscoverDataUrlTest(unittest.TestCase):
    def test_html_declaration_wins_without_fetching_js(self):
        html = '{"contentUrl": "https://dictionary.harar.dev/data/processed/dataset.slim.json"}'
        url, fetches = discover_data_url("https://dictionary.harar.dev", html)
        self.assertEqual(url, "https://dictionary.harar.dev/data/processed/dataset.slim.json")
        self.assertEqual(fetches, [])

    def test_relative_endpoint_is_resolved_against_the_base(self):
        html = 'fetch("/data/processed/dataset.slim.json")'
        url, _ = discover_data_url("https://dictionary.harar.dev/", html)
        self.assertEqual(url, "https://dictionary.harar.dev/data/processed/dataset.slim.json")

    def test_no_endpoint_anywhere_returns_none(self):
        url, fetches = discover_data_url("https://dictionary.harar.dev",
                                         "<html><body>nothing</body></html>")
        self.assertIsNone(url)
        self.assertEqual(fetches, [])


class BuildReportTest(unittest.TestCase):
    def test_report_records_sources_and_counts(self):
        payload = {"schema_version": "2.0", "entries": [_entry("a", "ab", "d")]}
        fetches = [{"url": "https://h/data/processed/dataset.slim.json",
                    "status": 200, "fetched_at": "2026-01-01T00:00:00+00:00"}]
        report = build_report(payload, [_entry("a", "ab", "d")],
                              {"path": "local.json", "sha256": "x"},
                              fetches, "https://h/data/processed/dataset.slim.json")
        self.assertEqual(report["source"]["live"]["entries"], 1)
        self.assertEqual(report["source"]["live"]["schema_version"], "2.0")
        self.assertEqual(report["source"]["local"]["entries"], 1)
        self.assertEqual(report["counts"]["identical"], 1)
        self.assertIn("generated_at", report)
        json.dumps(report)  # must be serializable as written to disk


class LoadLocalTest(unittest.TestCase):
    def test_loads_entries_and_file_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dataset.slim.json"
            path.write_text(json.dumps({"entries": [_entry("a", "ab", "d")]}),
                            encoding="utf-8")
            size = path.stat().st_size
            entries, source = load_local(path)
        self.assertEqual(len(entries), 1)
        self.assertEqual(source["path"], str(path))
        self.assertEqual(source["content_length"], size)
        self.assertEqual(len(source["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
