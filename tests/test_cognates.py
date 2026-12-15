"""Tests for cross-language cognate linking (stdlib unittest).

Every fixture is inline: the tests never depend on the read-only external
sources, only on the committed result files (and those are skipped if absent).
"""
from __future__ import annotations

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from harari_ctx.cognates import (
    LANG_NAMES,
    RELATIONS,
    TARGET_LANGS,
    build_cognates,
    canonical_skeleton,
    consonant_skeleton,
    etymology_links,
    group_entries,
    language_code,
    skeleton_agreement,
    write_outputs,
)

ROOT = Path(__file__).resolve().parent.parent


def _entry(headword, senses=(), etymology=None, geez=None, eid=None, page=1):
    return {
        "id": eid or "har:" + headword,
        "headword": headword,
        "headword_normalized": headword.strip("-").lower(),
        "headword_geez": geez,
        "senses": [{"definition": s} for s in senses],
        "etymology": etymology or {},
        "source": {"page": page},
    }


def _cognates(*forms, family="Ethiopic"):
    return {"cognates": [{"language_family": family, "forms": [
        {"language": label, "word": word, "meaning": meaning}
        for label, word, meaning in forms
    ]}]}


class LanguageLabelTest(unittest.TestCase):
    def test_aliases(self) -> None:
        self.assertEqual(language_code("Ar."), "ar")
        self.assertEqual(language_code("Arabic"), "ar")
        self.assertEqual(language_code("G."), "gez")
        self.assertEqual(language_code("Ethiopic"), "gez")
        self.assertEqual(language_code("Amh."), "am")
        self.assertEqual(language_code("Tna."), "ti")
        self.assertEqual(language_code("Ga."), "om")
        self.assertEqual(language_code("Galla"), "om")

    def test_tigre_is_not_tigrinya(self) -> None:
        # Te./Tigre is a different language; folding it into ti would be wrong.
        self.assertIsNone(language_code("Te."))
        self.assertIsNone(language_code("Tigre"))

    def test_family_and_unknown_labels_are_not_languages(self) -> None:
        # A. is a Gurage language in Leslau, not Arabic.
        for label in ("A.", "Semitic", "Cushitic", "", None):
            self.assertIsNone(language_code(label))


class SkeletonTest(unittest.TestCase):
    def test_vowels_dropped(self) -> None:
        self.assertEqual(consonant_skeleton("bärädä"), "brd")
        self.assertEqual(consonant_skeleton("abār"), "br")

    def test_emphatics_kept_distinct(self) -> None:
        self.assertEqual(consonant_skeleton("ṭ"), "T")
        self.assertNotEqual(consonant_skeleton("ṭ"), consonant_skeleton("t"))

    def test_glottal_written_forms_unify(self) -> None:
        self.assertEqual(consonant_skeleton("ʾabra"), consonant_skeleton("ʼabra"))
        self.assertEqual(consonant_skeleton("ʻadā"), consonant_skeleton("ʿadā"))

    def test_laryngeals_dropped_for_comparison(self) -> None:
        self.assertEqual(canonical_skeleton("ʔbr"), canonical_skeleton("br"))
        self.assertEqual(canonical_skeleton("ʕbr"), canonical_skeleton("br"))
        self.assertTrue(canonical_skeleton("ʔbr"))

    def test_known_correspondences(self) -> None:
        self.assertEqual(canonical_skeleton("x"), canonical_skeleton("k"))
        self.assertEqual(canonical_skeleton("S"), canonical_skeleton("s"))

    def test_agreement_grades(self) -> None:
        same = skeleton_agreement("abār", "abār")
        self.assertEqual(same["confidence"], "high")
        self.assertEqual(same["display_root"], "br")
        # The canonical class folds r to l, but the displayed root keeps r.
        cross = skeleton_agreement("abar", "ʾabra")
        self.assertEqual(cross["display_root"], "br")
        self.assertIn("laryngeals dropped", cross["notes"])

    def test_no_shared_consonant_is_low(self) -> None:
        result = skeleton_agreement("kal", "dbt")
        self.assertEqual(result["confidence"], "low")
        self.assertIn("no shared consonant", " ".join(result["notes"]))


class EtymologyLinkTest(unittest.TestCase):
    def test_groups_and_dedupes_alias_citations(self) -> None:
        entries = [
            _entry("abār", ["famine", "hunger"],
                   _cognates(("Ga.", "abār", "famine"),
                             ("Galla", "abār", "famine"), family="Cushitic")),
            _entry("abār", ["famine"], _cognates(("G.", "ʾabra", "be dry"))),
        ]
        groups = group_entries(entries)
        self.assertEqual(len(groups), 1)
        counters = Counter()
        links = etymology_links("abār", next(iter(groups.values())), counters)
        om = [r for r in links if r["lang"] == "om"]
        self.assertEqual(len(om), 1, "Ga. and Galla are the same citation")
        self.assertEqual(om[0]["relation"], "cognate")
        self.assertEqual(counters["duplicate_citation"], 1)
        self.assertTrue(any(r["lang"] == "gez" for r in links))

    def test_loanword_source_becomes_loanword(self) -> None:
        entries = [_entry("bila", ["without"], {
            "loanword_source": {"language": "Ar.", "word": "bila"},
            "notes": "from Ar. bila",
        })]
        links = etymology_links("bila", entries, Counter())
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["lang"], "ar")
        self.assertEqual(links[0]["relation"], "loanword")
        self.assertIn("ar->har", links[0]["evidence"])

    def test_same_form_cited_as_cognate_and_loan_prefers_loanword(self) -> None:
        etymology = _cognates(("Ar.", "ʿāda", "custom"))
        etymology["loanword_source"] = {"language": "Ar.", "word": "ʿāda"}
        links = etymology_links("āda", [_entry("āda", ["custom"], etymology)],
                                Counter())
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["relation"], "loanword")

    def test_hedged_source_caps_confidence(self) -> None:
        entries = [_entry("abōya", ["afterbirth"], {
            "loanword_source": {"language": "Ga.", "word": "wobbuati"},
            "notes": "probably from Ga. wobbuati.",
        })]
        links = etymology_links("abōya", entries, Counter())
        self.assertEqual(links[0]["lang"], "om")
        self.assertNotEqual(links[0]["confidence"], "high")
        self.assertIn("source hedges", links[0]["evidence"])

    def test_placeholder_citation_is_rejected(self) -> None:
        entries = [_entry("bāri' āča", ["x"], {
            "loanword_source": {"language": "Ar.", "word": ""},
        })]
        links = etymology_links("bāri' āča", entries, Counter())
        self.assertEqual(links[0]["relation"], "rejected")
        self.assertIn("placeholder", links[0]["evidence"])

    def test_other_languages_are_not_links(self) -> None:
        entries = [_entry("ab", ["father"], _cognates(
            ("Som.", "aabbe", "father"), ("Te.", "ab", "father")))]
        counters = Counter()
        links = etymology_links("ab", entries, counters)
        self.assertEqual(links, [])
        self.assertIn("label:Som.", counters)
        self.assertIn("label:Te.", counters)


class TranslationLinkTest(unittest.TestCase):
    def _dataset(self):
        return {"entries": [
            _entry("halaba", ["a kind of tree"], geez="ሐለባ", eid="har:halaba"),
        ]}

    def test_translation_equivalent_identity_and_morpheme_rejects(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dataset = Path(td) / "dataset.json"
            parallel = Path(td) / "parallel.jsonl"
            dataset.write_text(json.dumps(self._dataset(), ensure_ascii=False),
                               encoding="utf-8")
            rows = [
                {"harari": "ሐለባ", "parallel": "አለበ", "lang": "am",
                 "source": "test", "locator": "line 1"},
                {"harari": "ሐለባ", "parallel": "ሐለባ", "lang": "am",
                 "source": "test", "locator": "line 2"},
                {"harari": "ሐለባ", "parallel": "ስ", "lang": "am",
                 "source": "test", "locator": "line 3"},
            ]
            parallel.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8")
            links, _ = build_cognates(dataset, parallel, None)
        by_relation = {}
        for record in links:
            by_relation.setdefault(record["relation"], []).append(record)
        self.assertEqual(len(by_relation["translation_equivalent"]), 1)
        self.assertEqual(by_relation["translation_equivalent"][0]["parallel"], "አለበ")
        self.assertEqual(by_relation["translation_equivalent"][0]["root"], "")
        reasons = " ".join(r["evidence"] for r in by_relation["rejected"])
        self.assertIn("identical form", reasons)
        self.assertIn("single-syllable", reasons)

    def test_etymology_link_suppresses_translation_for_same_language(self) -> None:
        data = self._dataset()
        data["entries"][0]["etymology"] = _cognates(("Amh.", "አለበ", None))
        with tempfile.TemporaryDirectory() as td:
            dataset = Path(td) / "dataset.json"
            parallel = Path(td) / "parallel.jsonl"
            dataset.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            parallel.write_text(json.dumps(
                {"harari": "ሐለባ", "parallel": "አለበ", "lang": "am",
                 "source": "test", "locator": "line 1"}, ensure_ascii=False) + "\n",
                encoding="utf-8")
            links, _ = build_cognates(dataset, parallel, None)
        self.assertFalse(any(r["relation"] == "translation_equivalent" for r in links))
        self.assertTrue(any(r["relation"] == "cognate" and r["lang"] == "am"
                            for r in links))


class OutputTest(unittest.TestCase):
    def test_write_outputs_schema(self) -> None:
        entries = [_entry("bila", ["without"], {
            "loanword_source": {"language": "Ar.", "word": "bila"}})]
        with tempfile.TemporaryDirectory() as td:
            dataset = Path(td) / "dataset.json"
            dataset.write_text(json.dumps({"entries": entries}, ensure_ascii=False),
                               encoding="utf-8")
            links, report = build_cognates(dataset, None, None)
            links_path, report_path = write_outputs(links, report, Path(td) / "out")
            rows = [json.loads(line) for line in
                    links_path.read_text(encoding="utf-8").splitlines() if line]
            written_report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(rows)
        for record in rows:
            self.assertEqual(set(record), {"harari", "parallel", "lang",
                                           "relation", "root", "evidence",
                                           "confidence"})
            self.assertIn(record["lang"], TARGET_LANGS)
            self.assertIn(record["relation"], RELATIONS)
            self.assertIn(record["confidence"], {"high", "medium", "low"})
        self.assertEqual(written_report["entries_total"], 1)
        self.assertEqual(written_report["counts"]["by_relation"]["loanword"], 1)


class CommittedResultsTest(unittest.TestCase):
    def test_schema_and_report_consistency(self) -> None:
        links_path = ROOT / "results" / "cognate_links.jsonl"
        report_path = ROOT / "results" / "cognate_report.json"
        if not links_path.exists() or not report_path.exists():
            self.skipTest("results not generated")
        rows = [json.loads(line) for line in
                links_path.read_text(encoding="utf-8").splitlines() if line]
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), report["links_total"])
        for record in rows:
            self.assertEqual(set(record), {"harari", "parallel", "lang",
                                           "relation", "root", "evidence",
                                           "confidence"})
            self.assertIn(record["lang"], TARGET_LANGS)
            self.assertIn(record["relation"], RELATIONS)
            self.assertIn(record["confidence"], {"high", "medium", "low"})
            self.assertTrue(record["harari"])
            self.assertTrue(record["evidence"])
            if record["relation"] in ("cognate", "loanword"):
                self.assertTrue(record["root"], "etymology links carry a root")
        for lang in TARGET_LANGS:
            self.assertIn(lang, LANG_NAMES)
        self.assertGreater(report["coverage"]["lexemes_with_any_link"], 0)


if __name__ == "__main__":
    unittest.main()
