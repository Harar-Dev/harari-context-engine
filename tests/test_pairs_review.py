"""Tests for the machine-flagged parallel-pair review (stdlib unittest).

Every fixture is inline: a few lexicon entries and a handful of source rows
exercise each verdict, so the tests never read the real 243 KB flag file or
the 14 MB dataset.  The one integration test writes a miniature input tree to
a temporary directory and checks the whole report end to end.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.pairs_review import (
    VERDICTS,
    Lexicon,
    SourceIndex,
    build_report,
    group_by_reason,
    is_placeholder,
    review_pair,
    script,
    target_language,
    unique_pairs,
)


def _entry(headword: str, definition: str, source: str = "fixture") -> dict:
    return {
        "headword": headword,
        "senses": [{"definition": definition}],
        "source": {"label": source},
    }


def _pair(flags: list[str], harari: str, translation: str,
          language_pair: str = "har-en", seed: str | None = None) -> dict:
    record = {
        "file": "parallels.jsonl",
        "flags": flags,
        "type": "PARALLEL",
        "harariText": harari,
        "translation": translation,
        "languagePair": language_pair,
        "title": "fixture",
        "sourceKind": "book",
        "sourceRef": "fixture source, p1",
        "isOriginal": False,
        "meta": None,
        "seedKey": seed or f"par:{language_pair}:{harari}:{translation}",
    }
    return unique_pairs([record])[0]


class HelperTest(unittest.TestCase):
    def test_target_language(self) -> None:
        self.assertEqual(target_language("har-am"), "am")
        self.assertEqual(target_language("har-en"), "en")
        self.assertEqual(target_language(""), "")

    def test_placeholder(self) -> None:
        for text in ("?", "????????", "...", "-", "  "):
            self.assertTrue(is_placeholder(text), text)
        for text in ("dry", "ሲዲ (CD)", "yes"):
            self.assertFalse(is_placeholder(text), text)

    def test_script(self) -> None:
        self.assertEqual(script("ሐለስ"), "ethiopic")
        self.assertEqual(script("dry"), "latin")
        self.assertEqual(script("ሲዲ (CD)"), "mixed")
        self.assertEqual(script("??"), "none")

    def test_unique_pairs_merges_copies_and_flags(self) -> None:
        a = dict(file="parallels.jsonl", flags=["identical sides"],
                 seedKey="k1", harariText="x", translation="x", languagePair="har-am")
        b = dict(file="parallels_trilingual.jsonl", flags=["identical sides"],
                 seedKey="k1", harariText="x", translation="x", languagePair="har-am")
        c = dict(file="parallels.jsonl", flags=["placeholder translation", "har-en translation has no Latin"],
                 seedKey="k2", harariText="y", translation="?", languagePair="har-en")
        pairs = unique_pairs([a, b, c])
        self.assertEqual([p["seed_key"] for p in pairs], ["k1", "k2"])
        self.assertEqual(len(pairs[0]["records"]), 2)
        self.assertEqual(pairs[1]["flags"], ["placeholder translation", "har-en translation has no Latin"])

    def test_group_by_reason_counts_each_reason(self) -> None:
        pairs = [
            _pair(["identical sides"], "x", "x", "har-am", seed="k1"),
            _pair(["placeholder translation", "har-en translation has no Latin"],
                  "y", "?", "har-en", seed="k2"),
        ]
        groups = group_by_reason(pairs)
        self.assertEqual(groups["identical sides"], ["k1"])
        self.assertEqual(groups["placeholder translation"], ["k2"])
        self.assertEqual(groups["har-en translation has no Latin"], ["k2"])


class VerdictTest(unittest.TestCase):
    def setUp(self) -> None:
        self.lexicon = Lexicon([
            _entry("ሐኪም", "ሐኪም"),
            _entry("durriq", "dry"),
            _entry("i", "yes"),
            _entry("የዙሪ", "የሚበትን"),
        ])
        self.sources = SourceIndex()

    def review(self, pair: dict, corpus_pairs=None) -> dict:
        return review_pair(pair, self.lexicon, self.sources, corpus_pairs)

    def test_identical_sides_are_dropped_as_identity(self) -> None:
        item = self.review(_pair(["identical sides"], "ሐኪም", "ሐኪም", "har-am"))
        self.assertEqual(item["verdict"], "drop")
        self.assertIn("identity", item["tags"])
        self.assertTrue(any("same string" in e for e in item["evidence"]))
        self.assertIsNone(item["fix"])

    def test_no_vowel_with_y_is_a_false_positive(self) -> None:
        item = self.review(_pair(["translation has no vowel"], "durriq", "dry"))
        self.assertEqual(item["verdict"], "keep")
        self.assertIn("false-positive", item["tags"])
        self.assertTrue(any("'y' is a vowel" in e for e in item["evidence"]))

    def test_no_vowel_with_ethiopic_is_a_false_positive(self) -> None:
        item = self.review(_pair(["translation has no vowel"], "ሐምበል",
                                 "ምንጣፍ; nአምጣ አስቲ", "har-am"))
        self.assertEqual(item["verdict"], "keep")
        self.assertTrue(any("Ethiopic" in e for e in item["evidence"]))

    def test_single_char_attested_word_is_kept(self) -> None:
        item = self.review(_pair(["single-char Harari side"], "i", "yes"))
        self.assertEqual(item["verdict"], "keep")
        self.assertIn("false-positive", item["tags"])

    def test_single_char_unattested_is_uncertain(self) -> None:
        item = self.review(_pair(["single-char Harari side"], "q", "yes"))
        self.assertEqual(item["verdict"], "uncertain")

    def test_placeholder_without_counterpart_is_dropped(self) -> None:
        item = self.review(_pair(["placeholder translation"], "የጪሂ", "????????"))
        self.assertEqual(item["verdict"], "drop")
        self.assertIn("placeholder", item["tags"])
        self.assertIsNone(item["fix"])

    def test_placeholder_with_counterpart_is_fixed_to_the_real_gloss(self) -> None:
        self.sources.add("foo", "bar", "en", "parallels.jsonl", 7, "fixture, p2")
        item = self.review(_pair(["placeholder translation"], "foo", "????????"))
        self.assertEqual(item["verdict"], "fix")
        self.assertEqual(item["fix"]["side"], "translation")
        self.assertEqual(item["fix"]["from"], "????????")
        self.assertEqual(item["fix"]["to"], "bar")
        self.assertEqual(item["fix"]["language"], "en")

    def test_placeholder_never_fixes_to_another_placeholder(self) -> None:
        self.sources.add("foo", "????????", "en", "parallels.jsonl", 7)
        item = self.review(_pair(["placeholder translation"], "foo", "????????"))
        self.assertEqual(item["verdict"], "drop")
        self.assertIsNone(item["fix"])

    def test_har_en_translation_in_ethiopic_is_fixed_from_english_counterpart(self) -> None:
        self.sources.add("foo", "bar", "en", "parallels.jsonl", 9, "fixture, p3")
        item = self.review(_pair(["har-en translation has no Latin"], "foo", "አማርኛ"))
        self.assertEqual(item["verdict"], "fix")
        self.assertEqual(item["fix"]["to"], "bar")

    def test_har_en_translation_in_ethiopic_without_counterpart_is_dropped(self) -> None:
        item = self.review(_pair(["har-en translation has no Latin"], "foo", "አማርኛ"))
        self.assertEqual(item["verdict"], "drop")

    def test_review_schema(self) -> None:
        item = self.review(_pair(["translation has no vowel"], "durriq", "dry"))
        required = {"pair_id", "seed_key", "flags", "language_pair", "harari",
                    "translation", "source_ref", "files", "positions", "record",
                    "verdict", "tags", "evidence", "fix"}
        self.assertEqual(set(item), required)
        self.assertIn(item["verdict"], VERDICTS)
        self.assertIsInstance(item["evidence"], list)
        self.assertTrue(all(isinstance(e, str) and e for e in item["evidence"]))


class ReportTest(unittest.TestCase):
    def _fixture_tree(self, root: Path) -> dict:
        flags = root / "flags.jsonl"
        records = [
            {
                "file": "parallels.jsonl", "flags": ["translation has no vowel"],
                "harariText": "durriq", "translation": "dry",
                "languagePair": "har-en", "sourceRef": "fixture, p1",
                "meta": None, "seedKey": "k1",
            },
            {
                "file": "parallels.jsonl", "flags": ["placeholder translation"],
                "harariText": "foo", "translation": "????????",
                "languagePair": "har-en", "sourceRef": "fixture, p2",
                "meta": None, "seedKey": "k2",
            },
            {
                "file": "parallels_trilingual.jsonl", "flags": ["placeholder translation"],
                "harariText": "foo", "translation": "????????",
                "languagePair": "har-en", "sourceRef": "fixture, p2",
                "meta": None, "seedKey": "k2",
            },
        ]
        flags.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
                         encoding="utf-8")
        dataset = root / "dataset.json"
        dataset.write_text(json.dumps({"entries": [
            _entry("durriq", "dry"),
            _entry("foo", "bar"),
        ]}, ensure_ascii=False), encoding="utf-8")
        sources = root / "sources"
        (sources / "seeds").mkdir(parents=True)
        (sources / "seeds" / "parallels.jsonl").write_text(
            "\n".join([
                json.dumps({"harariText": "durriq", "translation": "dry",
                            "languagePair": "har-en", "seedKey": "k1"}),
                json.dumps({"harariText": "foo", "translation": "bar",
                            "languagePair": "har-en", "seedKey": "k3"}),
            ]) + "\n", encoding="utf-8")
        return {"flags": flags, "dataset": dataset, "sources": sources}

    def test_end_to_end_counts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = self._fixture_tree(root)
            report = build_report(
                paths["flags"], paths["dataset"], paths["sources"],
                root / "missing_corpus.jsonl")
        counts = report["counts"]
        self.assertEqual(counts["input_rows"], 3)
        self.assertEqual(counts["unique_pairs"], 2)
        self.assertEqual(counts["by_reason"]["translation has no vowel"], 1)
        self.assertEqual(counts["by_reason"]["placeholder translation"], 1)
        self.assertEqual(counts["by_verdict"], {"fix": 1, "keep": 1})
        self.assertEqual(counts["by_reason_verdict"]["placeholder translation"], {"fix": 1})
        self.assertEqual(len(report["pairs"]), counts["unique_pairs"])

    def test_committed_results_are_consistent(self) -> None:
        path = Path(__file__).resolve().parent.parent / "results" / "pairs_review.json"
        if not path.exists():
            self.skipTest("results not generated")
        report = json.loads(path.read_text(encoding="utf-8"))
        counts = report["counts"]
        pairs = report["pairs"]
        self.assertEqual(counts["unique_pairs"], len(pairs))
        self.assertEqual(sum(counts["by_verdict"].values()), len(pairs))
        self.assertEqual([p["pair_id"] for p in pairs],
                         [f"p{n:04d}" for n in range(1, len(pairs) + 1)])
        for pair in pairs:
            self.assertIn(pair["verdict"], VERDICTS)
            self.assertTrue(pair["evidence"])
            if pair["verdict"] == "fix":
                self.assertIsNotNone(pair["fix"])
                self.assertNotEqual(pair["fix"]["to"], pair["fix"]["from"])


if __name__ == "__main__":
    unittest.main()
