"""Tests for the index-gap triage (stdlib unittest).

Every fixture is inline: a handful of entries is enough to exercise the
folds, the book search and each verdict, so these tests never read the real
dataset, the 24 MB index or the 152 page extractions.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.index_gap import (
    _same_edges,
    attestations,
    build_search,
    classify_one,
    find_phrase,
    geez_key,
    likely_variant,
    load_book,
    load_index,
    load_inventory,
    loose,
    parse_geez_index,
    quote_around,
    skeleton,
    squash,
    summarize,
)


def _entry(headword: str, definition: str = "", pos: str | None = None) -> dict:
    """One page-extraction entry with just the fields the module reads."""
    return {
        "headword": headword,
        "headword_geez": None,
        "part_of_speech": pos,
        "senses": [{"definition": definition}] if definition else [{"definition": ""}],
        "etymology": {},
        "derived_forms": [],
        "cross_references": [],
    }


def _dataset_entry(headword: str, definition: str = "", geez: str = "",
                   ident: str | None = None) -> dict:
    return {
        "id": ident or f"har:{headword}",
        "headword": headword,
        "headword_geez": geez or None,
        "part_of_speech": None,
        "senses": [{"definition": definition}],
        "source": {"page": 0},
    }


class Fixtures:
    """Write minimal dataset/page files under a temporary directory."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def dataset(self, entries: list[dict]) -> Path:
        path = self.root / "dataset.json"
        path.write_text(json.dumps({"entries": entries}), encoding="utf-8")
        return path

    def pages(self, pages: dict[int, list[dict]]) -> Path:
        directory = self.root / "dictionary"
        directory.mkdir(exist_ok=True)
        for number, entries in pages.items():
            (directory / f"page_{number:03d}.json").write_text(
                json.dumps({"page": number, "entries": entries}),
                encoding="utf-8")
        return directory

    def index(self, lines: list[str]) -> Path:
        path = self.root / "headwords_index.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def geez_pages(self, texts: dict[int, str]) -> Path:
        directory = self.root / "index_pages"
        directory.mkdir(exist_ok=True)
        for number, text in texts.items():
            (directory / f"page_{number:03d}.txt").write_text(text, encoding="utf-8")
        return directory


class FoldingTest(unittest.TestCase):
    def test_apostrophe_glyphs_are_one_notation(self) -> None:
        self.assertEqual(squash("bō'a"), squash("bō’a"))
        self.assertEqual(squash("bō'a"), squash("bōʾa"))

    def test_schwa_and_ae_survive(self) -> None:
        # Dropping ə merged ərāz with raz in an early version.
        self.assertNotEqual(loose("ərāz"), loose("raz"))
        self.assertIn("æ", loose("æxista"))

    def test_space_is_the_only_difference_in_squash(self) -> None:
        self.assertNotEqual(loose("ad dalaha"), loose("addalaha"))
        self.assertEqual(squash("ad dalaha"), squash("addalaha"))

    def test_canonical_notation_is_unified(self) -> None:
        # x / ḫ / kh are one phoneme in the project's transliteration scheme.
        self.assertEqual(loose("xüläqa"), loose("ḫuläqa"))

    def test_geez_key_drops_whitespace(self) -> None:
        self.assertEqual(geez_key("በ ስሳስ"), geez_key("በስሳስ"))


class VariantEvidenceTest(unittest.TestCase):
    def test_skeleton_keeps_consonants_only(self) -> None:
        self.assertEqual(skeleton("birka"), "brk")
        self.assertEqual(skeleton("birkə"), "brk")

    def test_vowel_only_difference_is_a_variant(self) -> None:
        self.assertTrue(likely_variant("birkə", "birka"))
        self.assertTrue(likely_variant("axxa'", "axxā"))

    def test_suffix_is_not_a_variant(self) -> None:
        # abāda and abadan score 0.91 but are different words.
        self.assertFalse(_same_edges("abāda", "abadan"))
        self.assertFalse(likely_variant("abāda", "abadan"))

    def test_same_skeleton_with_extra_consonant_is_not_proven(self) -> None:
        self.assertFalse(likely_variant("kāŋgi", "kāŋi"))


class IndexLoadingTest(unittest.TestCase):
    def test_comments_blanks_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixtures(Path(tmp))
            path = fx.index([
                "# header",
                "25 | abba",
                "26 | abba",
                "25 | abadan",
                "",
                "no pipe here",
                "27 |  ",
            ])
            rows = load_index(path)
        by_head = {r["headword"]: r for r in rows}
        self.assertEqual(set(by_head), {"abba", "abadan"})
        self.assertEqual(by_head["abba"]["pages"], [25, 26])


class GeezIndexTest(unittest.TestCase):
    def test_only_geez_script_lines_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixtures(Path(tmp))
            directory = fx.geez_pages({
                183: "በረከት baraka 'benediction'\n"
                     "ተማም tāmām, tāmām-be 'all'\n"
                     "خلق xüläqa 'create'\n",
            })
            forms = parse_geez_index(directory)
        self.assertEqual(forms[squash("baraka")], ["በረከት"])
        self.assertEqual(forms[squash("tāmām-be")], ["ተማም"])
        self.assertNotIn(squash("xüläqa"), forms)


class BookSearchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        fx = Fixtures(Path(self.tmp.name))
        pages = fx.pages({
            101: [_entry("kāngi", "an s-shaped hook of iron", "noun")],
            102: [_entry("kačara", "the word kāngi appears here in a note")],
            176: [_entry("kāngi", "index repeats the headword")],
        })
        self.book = load_book(pages)
        self.search = build_search(self.book)

    def test_headword_attestation_has_quote_and_page(self) -> None:
        atts = attestations("kāngi", self.search)
        head = [a for a in atts if a["kind"] == "headword"]
        self.assertEqual({a["page"] for a in head}, {101, 176})
        self.assertIn("s-shaped hook", head[0]["quote"])
        self.assertTrue([a for a in head if a["page"] == 101][0]["dictionary"])

    def test_index_page_is_not_a_dictionary_page(self) -> None:
        atts = attestations("kāngi", self.search)
        on_index = [a for a in atts if a["page"] == 176][0]
        self.assertFalse(on_index["dictionary"])

    def test_running_text_attestation_is_quoted(self) -> None:
        atts = attestations("kāngi", self.search)
        text = [a for a in atts if a["kind"] == "text"]
        # The headword hit short-circuits text search, so ask directly.
        self.assertEqual(text, [])
        span = find_phrase(self.book[102][0]["tokens"], "kāngi")
        self.assertIsNotNone(span)
        quote = quote_around(self.book[102][0]["tokens"], span)
        self.assertIn("kāngi appears here", quote)


class ClassifyTest(unittest.TestCase):
    """One fixture per verdict; the book and the dataset are tiny."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fx = Fixtures(Path(self.tmp.name))
        self.inventory = load_inventory(self.fx.dataset([
            _dataset_entry("addalaha", "be clear", ident="har:addalaha"),
            _dataset_entry("bäšbäš", "a plant", geez="በስሳስ", ident="har:basbas"),
            _dataset_entry("kāŋi", "an s-shaped hook of iron", ident="har:kangi"),
            _dataset_entry("agräñña", "pedestrian", ident="har:agranna"),
            _dataset_entry("murāda", "wish", ident="har:murada"),
        ]))
        self.book = load_book(self.fx.pages({
            48: [_entry("(ad)dälaḥa", "be clear", "verb")],
            101: [_entry("kāngi", "an s-shaped hook of iron", "noun")],
            29: [_entry("agräñña", "pedestrian", "noun")],
        }))
        self.geez = {squash("bassas"): ["በስሳስ"]}

    def classify(self, headword: str, pages: list[int] | None = None) -> dict:
        return classify_one(headword, pages or [1], self.inventory,
                            self.book, self.geez)

    def test_spelling_variant_by_squash(self) -> None:
        row = self.classify("ad dalaha", [48])
        self.assertEqual(row["verdict"], "spelling_variant")
        self.assertEqual(row["matched_entry"]["headword"], "addalaha")
        self.assertEqual(row["matched_via"], "squash")

    def test_spelling_variant_by_geez_script(self) -> None:
        row = self.classify("bassas", [55])
        self.assertEqual(row["verdict"], "spelling_variant")
        self.assertEqual(row["matched_entry"]["headword"], "bäšbäš")
        self.assertEqual(row["matched_via"], "geez")

    def test_truly_missing_needs_a_book_quote(self) -> None:
        row = self.classify("kāŋgi", [101])
        self.assertEqual(row["verdict"], "truly_missing")
        self.assertIn("s-shaped hook", row["quote"])
        self.assertEqual(row["proposed_entry"]["page"], 101)
        self.assertEqual(row["proposed_entry"]["headword"], "kāngi")

    def test_index_error_when_nothing_resembles_it(self) -> None:
        row = self.classify("zzzz", [200])
        self.assertEqual(row["verdict"], "index_error")

    def test_index_error_when_only_a_dataset_near_match_exists(self) -> None:
        row = self.classify("murād", [118])
        self.assertEqual(row["verdict"], "index_error")
        self.assertEqual(row["matched_entry"]["headword"], "murāda")

    def test_uncertain_keeps_candidates(self) -> None:
        row = self.classify("agwānnā", [29])
        self.assertEqual(row["verdict"], "uncertain")
        self.assertEqual(row["book_candidates"][0]["headword"], "agräñña")

    def test_text_only_attestation_cannot_propose_an_entry(self) -> None:
        # A fresh directory: the class fixture already has page 101.
        other = Fixtures(Path(self.tmp.name) / "text_only")
        other.root.mkdir()
        book = load_book(other.pages({
            102: [_entry("kačara", "the word kāngi appears here in a note")],
        }))
        row = classify_one("kāngi", [102], self.inventory, book, {})
        self.assertEqual(row["verdict"], "uncertain")
        self.assertIn("kāngi appears here", row["quote"])
        self.assertIsNone(row["proposed_entry"])

    def test_every_truly_missing_row_quotes_the_book(self) -> None:
        rows = [self.classify("kāŋgi", [101])]
        for row in rows:
            if row["verdict"] == "truly_missing":
                self.assertTrue(row["quote"])
                self.assertTrue(row["proposed_entry"])


class SummaryTest(unittest.TestCase):
    def test_counts_per_verdict_and_confidence(self) -> None:
        rows = [
            {"verdict": "spelling_variant", "confidence": "high"},
            {"verdict": "spelling_variant", "confidence": "medium"},
            {"verdict": "index_error", "confidence": "low"},
        ]
        summary = summarize(rows)
        self.assertEqual(summary["missing"], 3)
        self.assertEqual(summary["verdicts"], {"index_error": 1, "spelling_variant": 2})
        self.assertEqual(summary["confidence"], {"high": 1, "low": 1, "medium": 1})


if __name__ == "__main__":
    unittest.main()
