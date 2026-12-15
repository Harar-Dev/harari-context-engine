"""Tests for deterministic parallel alignment (stdlib unittest)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.parallel import (
    align_dataset,
    align_quraseh,
    build_parallel_corpus,
)

ROOT = Path(__file__).resolve().parent.parent


class QurasehAlignmentTest(unittest.TestCase):
    def test_entry_blocks(self) -> None:
        text = "\n".join([
            "ሐለስ (ስ)",
            " weellisoonni dhalaa isaan gidduu teessu",
            " ዘፋኝ ሴት",
            "",
            "ሐለባ (ግ)",
            " elme",
            " አለበ",
            "",
        ])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "q.txt"
            p.write_text(text, encoding="utf-8")
            records, stats = align_quraseh(p)
        self.assertEqual(len(records), 2)
        self.assertEqual({r["lang"] for r in records}, {"am"})
        self.assertEqual(records[0]["harari"], "ሐለስ")
        self.assertEqual(records[0]["parallel"], "ዘፋኝ ሴት")
        self.assertEqual(stats["extracted_pairs"], {"am": 2})

    def test_amharic_gloss_ending_in_parentheses_is_not_a_headword(self) -> None:
        text = "\n".join([
            "አማን (ተ.ግ)",
            " 1.nagaya",
            " 1.አማን  (ደህናነት)  2.(ግ)",
            " ደህና ሁን",
            "",
            "አማና (ስ)",
            " amaanaa",
            " አደራ",
            "",
        ])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "q.txt"
            p.write_text(text, encoding="utf-8")
            records, _ = align_quraseh(p)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["parallel"], "1.አማን (ደህናነት) 2.(ግ) ደህና ሁን")

    def test_identity_pair_dropped(self) -> None:
        text = "\n".join([
            "ሐኪም (ስ)",
            " hakiima",
            " ሐኪም",
            "",
        ])
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "q.txt"
            p.write_text(text, encoding="utf-8")
            records, stats = align_quraseh(p)
        self.assertEqual(records, [])
        self.assertEqual(stats["dropped"]["identity_pair"], 1)


class DatasetAlignmentTest(unittest.TestCase):
    def test_language_from_source_family_and_examples(self) -> None:
        data = {"entries": [
            {
                "id": "har:am", "headword": "gārā abāt",
                "source": {"label": "Harari-Amharic dictionary (test)"},
                "senses": [{"definition": "ግቢ"}],
            },
            {
                "id": "har:en", "headword": "bäräda",
                "source": {"label": "Gey Sinan Harari dictionary (test)"},
                "senses": [{"definition": "be cold; G. ብርድ bärädä"}],
            },
            {
                "id": "har:ex", "headword": "de",
                "source": {"label": "Gey Sinan Harari dictionary (test)"},
                "senses": [{"definition": "place",
                            "examples": [{"text": "āyde", "translation": "where?"}]}],
            },
            {
                "id": "har:id", "headword": "ሐኪም",
                "source": {"label": "Gey Sinan Harari dictionary (test)"},
                "senses": [{"definition": "ሐኪም"}],
            },
        ]}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.json"
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            records, stats = align_dataset(p)
        langs = {(r["harari"], r["parallel"]): r["lang"] for r in records}
        self.assertEqual(langs[("gārā abāt", "ግቢ")], "am")
        # Ethiopic inside an English/Leslau definition must not flip it to Amharic.
        self.assertEqual(langs[("bäräda", "be cold; G. ብርድ bärädä")], "en")
        self.assertEqual(langs[("āyde", "where?")], "en")
        self.assertNotIn(("ሐኪም", "ሐኪም"), langs)
        self.assertEqual(stats["dropped"]["identity_pair"], 1)


class CommittedResultsTest(unittest.TestCase):
    def test_schema_and_report_consistency(self) -> None:
        corpus = ROOT / "results" / "parallel_corpus.jsonl"
        report_path = ROOT / "results" / "parallel_report.json"
        if not corpus.exists() or not report_path.exists():
            self.skipTest("results not generated")
        rows = [json.loads(l) for l in corpus.read_text(encoding="utf-8").splitlines() if l.strip()]
        report = json.loads(report_path.read_text(encoding="utf-8"))
        required = {"harari", "parallel", "lang", "source", "locator", "confidence"}
        seen = set()
        for r in rows:
            self.assertEqual(set(r), required)
            self.assertIn(r["lang"], ("en", "am"))
            self.assertIn(r["confidence"], ("high", "medium", "low"))
            self.assertTrue(all(str(r[k]).strip() for k in required))
            self.assertNotEqual(r["harari"], r["parallel"])
            k = (r["harari"].casefold(), r["parallel"].casefold(), r["lang"])
            self.assertNotIn(k, seen)
            seen.add(k)
        self.assertEqual(report["total_pairs"], len(rows))
        counts = {"en": 0, "am": 0}
        for r in rows:
            counts[r["lang"]] += 1
        self.assertEqual(report["per_language"], counts)
        self.assertEqual(set(report["per_source"]), {r["source"] for r in rows})


if __name__ == "__main__":
    unittest.main()
