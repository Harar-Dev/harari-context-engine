"""Unit tests for cross-source evaluation using inline fixtures.

Why inline and hermetic: the real run needs the 31k-entry merged dataset and
the Leslau page extractions; pairing, sampling, validation and the artifact
writer are pure functions, so they are exercised here on hand-written entries.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.evaluate import (
    VERDICTS,
    build_candidates,
    build_sample,
    entry_forms,
    entry_gloss,
    is_leslau_source,
    load_page_entries,
    load_verdicts,
    run_record,
    sample_pairs,
    summarize,
    validate_verdicts,
)


def _entry(entry_id, headword, definitions, label=None, method=None, **extra):
    entry = {
        "id": entry_id,
        "headword": headword,
        "senses": [{"definition": d} for d in definitions],
        "source": {"label": label, "method": method or ("imported" if label else "vision"), "page": 0},
    }
    entry.update(extra)
    return entry


LESLAU = [
    _entry("har:les-tahir", "ṭāhir", ["pure"], "Leslau 1963, Harari dictionary (index section)"),
    # A page extracted Leslau entry whose label is the raw dictionary line.
    _entry("har:les-gabha", "gabha", ["first period"], "gabha 'first period';", method="ocr+vision", headword_geez="ገብሐ"),
]

SOURCES = [
    _entry("har:gey-tahir", "tahir", ["the pure"], "Gey Sinan Harari dictionary"),
    _entry("har:rit-gabha", "ገብሐ", ["first period"], "Harari Ritma Academy trilingual dictionary"),
    _entry("har:gey-gabha", "gabha", ["first period"], "Gey Sinan Harari dictionary"),
    _entry("har:unrelated", "zzz", ["nothing"], "Glosbe English-Harari dictionary"),
]

ENTRIES = LESLAU + SOURCES


class SourceClassificationTest(unittest.TestCase):
    def test_label_none_and_leslau_label_are_leslau(self):
        self.assertTrue(is_leslau_source(_entry("a", "x", ["y"])))
        self.assertTrue(is_leslau_source(LESLAU[0]))

    def test_page_extraction_with_raw_label_is_leslau(self):
        self.assertTrue(is_leslau_source(LESLAU[1]))

    def test_imported_source_with_label_is_not_leslau(self):
        for entry in SOURCES:
            self.assertFalse(is_leslau_source(entry))


class FormsAndGlossTest(unittest.TestCase):
    def test_forms_are_normalized_and_deduplicated(self):
        entry = _entry(
            "har:x",
            "Ṭāhir",
            ["pure"],
            "src",
            headword_geez="ጣሒር",
            headword_arabic="طاهر",
        )
        forms = entry_forms(entry)
        self.assertEqual(forms[0], {"field": "headword", "form": "tahir"})
        self.assertEqual([f["field"] for f in forms], ["headword", "headword_geez", "headword_arabic"])

        same = _entry("har:y", "tahir", ["pure"], "src", headword_geez="tahir")
        self.assertEqual([f["field"] for f in entry_forms(same)], ["headword"])

    def test_gloss_joins_senses_and_caps(self):
        entry = _entry("har:x", "x", ["one", "two", "three", "four", "five"], "src")
        self.assertEqual(entry_gloss(entry), "one | two | three | four")
        self.assertEqual(entry_gloss(entry, max_senses=2), "one | two")


class CandidatesTest(unittest.TestCase):
    def test_pairs_by_headword_and_by_script_variant(self):
        candidates = build_candidates(ENTRIES)
        pairs = {(c["source_id"], c["leslau_id"]) for c in candidates}
        self.assertIn(("har:gey-tahir", "har:les-tahir"), pairs)
        # Ritma stores the Ge'ez headword; the Leslau entry carries it as a variant.
        self.assertIn(("har:rit-gabha", "har:les-gabha"), pairs)
        self.assertNotIn("har:unrelated", {c["source_id"] for c in candidates})

    def test_one_pair_per_entry_pair_even_with_two_matching_forms(self):
        entries = LESLAU + [
            _entry("har:both", "gabha", ["first period"], "Gey Sinan", headword_geez="ገብሐ")
        ]
        candidates = build_candidates(entries)
        both = [c for c in candidates if c["source_id"] == "har:both"]
        self.assertEqual(len(both), 1)

    def test_candidates_are_sorted_deterministically(self):
        first = [c["pair_id"] for c in build_candidates(ENTRIES)]
        second = [c["pair_id"] for c in build_candidates(list(reversed(ENTRIES)))]
        self.assertEqual(first, sorted(first))
        self.assertEqual(first, second)


class SamplingTest(unittest.TestCase):
    def _candidates(self, n_per_source=10):
        out = []
        for source in ("src-a", "src-b", "src-c"):
            for i in range(n_per_source):
                out.append({"pair_id": f"{source}-{i:02d}", "source": source})
        return out

    def test_same_seed_same_ids_and_input_not_mutated(self):
        candidates = self._candidates()
        before = [dict(c) for c in candidates]
        first = [c["pair_id"] for c in sample_pairs(candidates, seed=7, cap=12)]
        second = [c["pair_id"] for c in sample_pairs(candidates, seed=7, cap=12)]
        self.assertEqual(first, second)
        self.assertEqual(candidates, before)

    def test_cap_and_source_balance(self):
        picked = sample_pairs(self._candidates(), seed=7, cap=12)
        self.assertEqual(len(picked), 12)
        counts = {}
        for pair in picked:
            counts[pair["source"]] = counts.get(pair["source"], 0) + 1
        # Round-robin: every source gets a turn before any source gets a fourth.
        self.assertEqual(set(counts.values()), {4})

    def test_different_seed_changes_the_sample(self):
        a = [c["pair_id"] for c in sample_pairs(self._candidates(), seed=1, cap=12)]
        b = [c["pair_id"] for c in sample_pairs(self._candidates(), seed=2, cap=12)]
        self.assertNotEqual(a, b)

    def test_cap_larger_than_pool_returns_pool(self):
        picked = sample_pairs(self._candidates(n_per_source=2), seed=7, cap=100)
        self.assertEqual(len(picked), 6)

    def test_output_is_sorted_by_pair_id(self):
        picked = sample_pairs(self._candidates(), seed=7, cap=12)
        self.assertEqual([p["pair_id"] for p in picked], sorted(p["pair_id"] for p in picked))


class BuildSampleTest(unittest.TestCase):
    def test_pairs_carry_both_glosses_and_the_page_authority(self):
        pages = [
            {"headword": "gabha", "senses": [{"definition": "first period"}], "source": {"page": 27}, "_page_id": "page_027:2"}
        ]
        pairs, candidates = build_sample(ENTRIES, pages=pages, seed=7, cap=2)
        self.assertEqual(candidates, len(build_candidates(ENTRIES)))
        self.assertEqual(len(pairs), 2)
        gabha = next(p for p in pairs if p["leslau_id"] == "har:les-gabha")
        self.assertEqual(gabha["leslau_gloss"], "first period")
        self.assertEqual(gabha["authority_gloss"], "first period")
        self.assertEqual(gabha["authority_id"], "page_027:2")

    def test_pages_directory_accepts_object_and_list_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "page_001.json").write_text(json.dumps({"page": 1, "entries": [{"headword": "a"}]}))
            (tmp / "page_002.json").write_text(json.dumps([{"headword": "b"}]))
            (tmp / "page_003.json").write_text(json.dumps({"entries": [{"headword": "c"}]}))
            pages = load_page_entries(tmp)
        self.assertEqual([p["headword"] for p in pages], ["a", "b", "c"])

    def test_missing_pages_directory_is_not_an_error(self):
        self.assertEqual(load_page_entries("/nonexistent/pages"), [])


class ValidateVerdictsTest(unittest.TestCase):
    PAIRS = [{"pair_id": "p1"}, {"pair_id": "p2"}]

    def test_all_valid_in_pair_order(self):
        payload = [
            {"pair_id": "p2", "verdict": "Conflict", "evidence": "b"},
            {"pair_id": "p1", "verdict": "agree", "evidence": "a"},
        ]
        result = validate_verdicts(self.PAIRS, payload)
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["missing"], [])
        self.assertEqual([v["pair_id"] for v in result["verdicts"]], ["p1", "p2"])
        self.assertEqual(result["verdicts"][0]["verdict"], "agree")
        self.assertEqual(result["verdicts"][1]["verdict"], "conflict")

    def test_missing_pair_is_reported(self):
        result = validate_verdicts(self.PAIRS, [{"pair_id": "p1", "verdict": "agree", "evidence": "a"}])
        self.assertEqual(result["missing"], ["p2"])
        self.assertTrue(any("missing" in p for p in result["problems"]))

    def test_duplicate_keeps_first(self):
        result = validate_verdicts(
            self.PAIRS,
            [
                {"pair_id": "p1", "verdict": "agree", "evidence": "first"},
                {"pair_id": "p1", "verdict": "conflict", "evidence": "second"},
            ],
        )
        self.assertEqual(result["verdicts"][0]["evidence"], "first")
        self.assertEqual(len(result["rejected"]), 1)

    def test_unknown_bad_verdict_and_empty_evidence_are_rejected(self):
        result = validate_verdicts(
            self.PAIRS,
            [
                {"pair_id": "p9", "verdict": "agree", "evidence": "x"},
                {"pair_id": "p1", "verdict": "maybe", "evidence": "x"},
                {"pair_id": "p2", "verdict": "agree", "evidence": "  "},
            ],
        )
        self.assertEqual(result["verdicts"], [])
        self.assertEqual(result["missing"], ["p1", "p2"])
        self.assertEqual(len(result["rejected"]), 3)

    def test_non_object_and_missing_list(self):
        self.assertEqual(len(validate_verdicts(self.PAIRS, ["p1 agree"])["rejected"]), 1)
        result = validate_verdicts(self.PAIRS, {"answers": []})
        self.assertEqual(result["missing"], ["p1", "p2"])
        self.assertIn("payload has no verdict list", result["problems"])


class LoadVerdictsTest(unittest.TestCase):
    def test_jsonl_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            lines = tmp / "v.jsonl"
            lines.write_text(
                '{"pair_id": "p1", "verdict": "agree", "evidence": "a"}\n'
                "\n"
                '{"pair_id": "p2", "verdict": "partial", "evidence": "b"}\n'
            )
            doc = tmp / "v.json"
            doc.write_text(json.dumps({"verdicts": [{"pair_id": "p1", "verdict": "agree", "evidence": "a"}]}))
            self.assertEqual([v["pair_id"] for v in load_verdicts(lines)], ["p1", "p2"])
            self.assertEqual([v["pair_id"] for v in load_verdicts(doc)], ["p1"])

    def test_bad_jsonl_line_names_the_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "v.jsonl"
            path.write_text('{"ok": 1}\nnot json\n')
            with self.assertRaises(ValueError) as ctx:
                load_verdicts(path)
        self.assertIn(":2:", str(ctx.exception))


class SummarizeTest(unittest.TestCase):
    PAIRS = [
        {"pair_id": "p1", "source": "src-a", "source_headword": "a", "leslau_headword": "a", "source_gloss": "x", "leslau_gloss": "y"},
        {"pair_id": "p2", "source": "src-a", "source_headword": "b", "leslau_headword": "b", "source_gloss": "x", "leslau_gloss": "y"},
        {"pair_id": "p3", "source": "src-b", "source_headword": "c", "leslau_headword": "c", "source_gloss": "x", "leslau_gloss": "y"},
    ]

    def _summary(self, verdicts, cap=10):
        return summarize(
            self.PAIRS,
            verdicts,
            dataset_path="dataset.json",
            seed=1,
            cap=400,
            candidates=3,
            conflict_cap=cap,
        )

    def test_counts_and_rates(self):
        summary = self._summary(
            [
                {"pair_id": "p1", "verdict": "agree", "evidence": "e1"},
                {"pair_id": "p2", "verdict": "partial", "evidence": "e2"},
                {"pair_id": "p3", "verdict": "conflict", "evidence": "e3"},
            ]
        )
        self.assertEqual(summary["verdicts"], {"agree": 1, "partial": 1, "conflict": 1, "insufficient": 0})
        a = summary["per_source"]["src-a"]
        self.assertEqual(a["pairs"], 2)
        self.assertEqual(a["agree_rate"], 0.5)
        self.assertEqual(a["compatible_rate"], 1.0)
        self.assertEqual(a["conflict_rate"], 0.0)
        b = summary["per_source"]["src-b"]
        self.assertEqual(b["conflict_rate"], 1.0)
        self.assertEqual(b["compatible_rate"], 0.0)

    def test_sample_ids_and_conflict_examples_are_capped(self):
        verdicts = [
            {"pair_id": "p1", "verdict": "conflict", "evidence": "e1"},
            {"pair_id": "p2", "verdict": "conflict", "evidence": "e2"},
            {"pair_id": "p3", "verdict": "conflict", "evidence": "e3"},
        ]
        summary = self._summary(verdicts, cap=2)
        self.assertEqual(summary["sample"]["pair_ids"], ["p1", "p2", "p3"])
        self.assertEqual(summary["sample"]["selected"], 3)
        self.assertEqual([c["pair_id"] for c in summary["conflict_examples"]], ["p1", "p2"])
        self.assertEqual(summary["conflict_examples"][0]["evidence"], "e1")


class RunRecordTest(unittest.TestCase):
    def test_end_to_end_writes_jsonl_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset = tmp / "dataset.json"
            dataset.write_text(json.dumps({"entries": ENTRIES}))
            pages = tmp / "pages"
            pages.mkdir()
            (pages / "page_027.json").write_text(
                json.dumps({"page": 27, "entries": [{"headword": "gabha", "senses": [{"definition": "first period"}]}]})
            )
            pairs, _ = build_sample(ENTRIES, pages=load_page_entries(pages), seed=7, cap=2)
            verdicts = tmp / "verdicts.jsonl"
            verdicts.write_text(
                "\n".join(
                    json.dumps({"pair_id": p["pair_id"], "verdict": "agree", "evidence": "same gloss"})
                    for p in pairs
                )
                + "\n"
            )
            jsonl = tmp / "results" / "eval.jsonl"
            js = tmp / "results" / "eval.json"
            summary = run_record(
                verdicts,
                dataset,
                pages,
                seed=7,
                cap=2,
                jsonl_path=jsonl,
                json_path=js,
            )
            lines = [json.loads(line) for line in jsonl.read_text().splitlines()]
            saved = json.loads(js.read_text())

        self.assertEqual(len(lines), 2)
        self.assertEqual(saved, summary)
        self.assertEqual(saved["sample"]["selected"], 2)
        self.assertEqual(saved["verdicts"]["agree"], 2)
        for line in lines:
            self.assertIn("source_gloss", line)
            self.assertIn("leslau_gloss", line)
            self.assertIn("evidence", line)

    def test_missing_verdict_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset = tmp / "dataset.json"
            dataset.write_text(json.dumps({"entries": ENTRIES}))
            verdicts = tmp / "verdicts.jsonl"
            verdicts.write_text("")
            jsonl = tmp / "eval.jsonl"
            with self.assertRaises(ValueError):
                run_record(verdicts, dataset, None, seed=7, cap=2, jsonl_path=jsonl, json_path=tmp / "eval.json")
            self.assertFalse(jsonl.exists())

    def test_all_four_verdict_words_are_documented(self):
        self.assertEqual(VERDICTS, ("agree", "partial", "conflict", "insufficient"))


if __name__ == "__main__":
    unittest.main()
