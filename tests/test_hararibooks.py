"""Unit tests for harari_ctx.hararibooks.

All fixtures are inline: small lexicons and short lines that exercise the
script split, the Harari/Amharic margin, the Latin markers, the document
prior, the pairing rule, dedupe and the record cap.  No test touches the real
archive or runs pdftotext, so the suite is hermetic and fast.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from harari_ctx.hararibooks import (
    AMHARIC_MARKERS,
    ARABIC,
    ETHIOPIC,
    HARARI_MARKERS,
    LATIN,
    Classification,
    Lexicons,
    apply_prior,
    cap_records,
    classify_arabic,
    classify_ethiopic,
    classify_latin,
    classify_line,
    clean_text,
    collect_sources,
    compute_file_prior,
    dedupe_key,
    dedupe_records,
    detect_script,
    filter_isolated,
    has_text_layer,
    is_layout_noise,
    iter_lines,
    match_text_source,
    mine_source,
    pair_lines,
    script_counts,
    TextSource,
)

H = {"ሐረሪ", "ጌይ", "ባይቲ", "ዚት", "ኡስጡ"}
A = {"ነው", "ግን", "መንግስት", "ሰው", "ናት"}


def _line(no: int, page: int, text: str, lang: str, conf: str = "high",
          scores: dict | None = None) -> tuple:
    return (no, page, text, Classification(lang, conf, ETHIOPIC, scores or {}))


class ScriptTests(unittest.TestCase):
    def test_dominant_scripts(self):
        self.assertEqual(detect_script("ሐረሪ ጌይ ባይቲ"), ETHIOPIC)
        self.assertEqual(detect_script("Harari language"), LATIN)
        self.assertEqual(detect_script("بسم الله"), ARABIC)

    def test_no_letters_is_none(self):
        self.assertEqual(detect_script("123 .... ---"), "none")

    def test_mixed_script_uses_bulk(self):
        # 10 Ethiopic letters against 4 Latin letters.
        self.assertEqual(detect_script("ሐረሪ ጌይ ባይቲ text"), ETHIOPIC)
        self.assertEqual(detect_script("English words here ጌይ"), LATIN)

    def test_script_counts(self):
        counts = script_counts("ሐረሪ abc")
        self.assertEqual(counts[ETHIOPIC], 3)
        self.assertEqual(counts[LATIN], 3)
        self.assertEqual(counts[ARABIC], 0)


class CleanTextTests(unittest.TestCase):
    def test_whitespace_and_form_feed(self):
        self.assertEqual(clean_text("  a\t b \f c  "), "a b c")

    def test_nfc(self):
        # e + combining acute normalizes to one precomposed letter.
        self.assertEqual(clean_text("e\u0301"), "\u00e9")

    def test_layout_noise(self):
        self.assertTrue(is_layout_noise("3. ኑሪያ አህመድ ................ 5"))
        self.assertFalse(is_layout_noise("ሐረሪ ጌይ ባይቲ"))
        self.assertEqual(classify_line("1.2 ፎቶ .......... 12", Lexicons()).lang, "none")


class IterLinesTests(unittest.TestCase):
    def test_line_numbers_and_pages(self):
        rows = list(iter_lines("a\nb\f\nc"))
        self.assertEqual([r[0] for r in rows], [1, 2, 3])
        self.assertEqual([r[2] for r in rows], [1, 1, 2])


class EthiopicTests(unittest.TestCase):
    def test_harari_line(self):
        cls = classify_ethiopic("ሐረሪ ጌይ ባይቲ ዚት", H, A)
        self.assertEqual(cls.lang, "har")
        self.assertIn(cls.confidence, ("high", "medium"))

    def test_amharic_line(self):
        cls = classify_ethiopic("መንግስት ሰው ነው ግን", H, A)
        self.assertEqual(cls.lang, "amh")

    def test_unknown_line_is_uncertain_not_forced(self):
        cls = classify_ethiopic("ልልል ልል", H, A)
        self.assertEqual(cls.lang, "eth_uncertain")
        self.assertEqual(cls.confidence, "low")

    def test_place_name_marker_alone_cannot_decide(self):
        # "ሀረሪ" is a marker and one lexicon hit, but not two real votes.
        cls = classify_ethiopic("ሀረሪ ህዝብ", {"ሀረሪ"}, set())
        self.assertEqual(cls.lang, "eth_uncertain")

    def test_shared_word_votes_for_neither(self):
        cls = classify_ethiopic("ሐረሪ", {"ሐረሪ"}, {"ሐረሪ"})
        self.assertEqual(cls.lang, "eth_uncertain")

    def test_suffix_finds_known_stem(self):
        cls = classify_ethiopic("ባይቲዞ ጌይ", {"ባይቲ", "ጌይ"}, set())
        self.assertEqual(cls.lang, "har")

    def test_markers_are_overridable(self):
        cls = classify_ethiopic(
            "ሐረሪ ጌይ", {"ሐረሪ", "ጌይ"}, set(),
            harari_markers={"ሐረሪ": 5}, amharic_markers={},
        )
        self.assertEqual(cls.lang, "har")


class LatinTests(unittest.TestCase):
    def test_english(self):
        cls = classify_latin("The history of the city and its people")
        self.assertEqual(cls.lang, "eng")

    def test_oromo(self):
        cls = classify_latin("Seenaa Hararii fi Harar kan jira bara guddaa")
        self.assertEqual(cls.lang, "oro")

    def test_harari_transliteration(self):
        cls = classify_latin("wâ zâ bê zô yitrakhabu")
        self.assertEqual(cls.lang, "har")

    def test_other_script_text_is_not_forced(self):
        cls = classify_latin("Xyzzy plugh foobar")
        self.assertEqual(cls.lang, "lat_other")
        self.assertEqual(cls.confidence, "low")

    def test_arabic_script(self):
        self.assertEqual(classify_arabic("بسم الله الرحمن").lang, "ara")

    def test_classify_line_dispatches_by_script(self):
        lex = Lexicons()
        self.assertEqual(classify_line("بسم الله", lex).lang, "ara")
        self.assertEqual(classify_line("the and of in", lex).lang, "eng")
        self.assertEqual(classify_line("ሐረሪ ጌይ", Lexicons(harari_fidel={"ሐረሪ", "ጌይ"})).lang, "har")


class PriorTests(unittest.TestCase):
    def test_clear_harari_document(self):
        rows = [Classification("har", "high", ETHIOPIC, {})] * 60
        rows += [Classification("amh", "high", ETHIOPIC, {})] * 2
        self.assertEqual(compute_file_prior(rows), "har")

    def test_bilingual_document_gets_no_prior(self):
        rows = [Classification("har", "high", ETHIOPIC, {})] * 60
        rows += [Classification("amh", "high", ETHIOPIC, {})] * 60
        self.assertIsNone(compute_file_prior(rows))

    def test_promote_only_without_contrary_evidence(self):
        clean = Classification("eth_uncertain", "low", ETHIOPIC,
                               {"harari": 1, "amharic": 0})
        mixed = Classification("eth_uncertain", "low", ETHIOPIC,
                               {"harari": 1, "amharic": 1})
        self.assertEqual(apply_prior(clean, "har").lang, "har")
        self.assertEqual(apply_prior(mixed, "har").lang, "eth_uncertain")

    def test_demote_weak_harari_in_amharic_document(self):
        weak = Classification("har", "medium", ETHIOPIC, {"lexical_harari": 2})
        strong = Classification("har", "medium", ETHIOPIC, {"lexical_harari": 4})
        self.assertEqual(apply_prior(weak, "amh").lang, "eth_uncertain")
        self.assertEqual(apply_prior(strong, "amh").lang, "har")

    def test_isolated_line_filtered_from_amharic_document(self):
        lines = [
            _line(1, 1, "ሐረሪ ጌይ", "har", "medium", {"lexical_harari": 2}),
            _line(2, 1, "መንግስት ሰው", "amh"),
            _line(3, 1, "መንግስት ሰው", "amh"),
            _line(4, 1, "ሐረሪ ባይቲ", "har", "medium", {"lexical_harari": 2}),
            _line(5, 1, "ሐረሪ ዚት", "har", "medium", {"lexical_harari": 2}),
        ]
        filtered = filter_isolated(lines, "amh")
        self.assertEqual(filtered[0][3].lang, "eth_uncertain")  # isolated
        self.assertEqual(filtered[3][3].lang, "har")            # in a run

    def test_no_filter_without_amharic_prior(self):
        lines = [_line(1, 1, "ሐረሪ ጌይ", "har", "medium", {"lexical_harari": 2})]
        self.assertEqual(filter_isolated(lines, None)[0][3].lang, "har")


class PairingTests(unittest.TestCase):
    def test_next_line_is_paired(self):
        lines = [_line(1, 1, "ሐረሪ ጌይ ባይቲ", "har"),
                 _line(2, 1, "መንግስት ሰው ነው", "amh")]
        self.assertEqual(pair_lines(lines), {1: ("መንግስት ሰው ነው", "amh")})

    def test_previous_line_is_paired(self):
        lines = [_line(1, 1, "መንግስት ሰው ነው", "amh"),
                 _line(2, 1, "ሐረሪ ጌይ ባይቲ", "har")]
        self.assertEqual(pair_lines(lines), {2: ("መንግስት ሰው ነው", "amh")})

    def test_blank_line_breaks_adjacency(self):
        lines = [_line(1, 1, "ሐረሪ ጌይ ባይቲ", "har"),
                 _line(2, 1, "", "none"),
                 _line(3, 1, "መንግስት ሰው ነው", "amh")]
        self.assertEqual(pair_lines(lines), {})

    def test_page_break_breaks_adjacency(self):
        lines = [_line(1, 1, "ሐረሪ ጌይ ባይቲ", "har"),
                 _line(2, 2, "መንግስት ሰው ነው", "amh")]
        self.assertEqual(pair_lines(lines), {})

    def test_verse_number_is_not_a_translation(self):
        lines = [_line(1, 1, "ሐረሪ ጌይ ባይቲ", "har"),
                 _line(2, 1, "٣٠ ﰸ", "ara")]
        self.assertEqual(pair_lines(lines), {})

    def test_same_language_is_not_a_pair(self):
        lines = [_line(1, 1, "ሐረሪ ጌይ ባይቲ", "har"),
                 _line(2, 1, "ሐረሪ ዚት", "har")]
        self.assertEqual(pair_lines(lines), {})

    def test_next_line_preferred_over_previous(self):
        lines = [_line(1, 1, "መንግስት ሰው ነው", "amh"),
                 _line(2, 1, "ሐረሪ ጌይ ባይቲ", "har"),
                 _line(3, 1, "the history of the city", "eng")]
        self.assertEqual(pair_lines(lines)[2], ("the history of the city", "eng"))


class DedupeCapTests(unittest.TestCase):
    def test_dedupe_ethiopic(self):
        records = [{"text": "ሐረሪ ጌይ", "lang": "har"},
                   {"text": "ሐረሪ  ጌይ", "lang": "har"}]
        unique, duplicates = dedupe_records(records)
        self.assertEqual(len(unique), 1)
        self.assertEqual(duplicates, 1)

    def test_latin_diacritics_are_not_merged(self):
        self.assertNotEqual(dedupe_key("zâl", "har"), dedupe_key("zal", "har"))
        self.assertEqual(dedupe_key("Zâl", "har"), dedupe_key("zâl", "har"))

    def test_cap_prefers_high_confidence_then_restores_order(self):
        records = [
            {"text": "a", "source_file": "x", "line": 1, "_confidence": "medium"},
            {"text": "b", "source_file": "y", "line": 2, "_confidence": "high"},
            {"text": "c", "source_file": "z", "line": 3, "_confidence": "medium"},
        ]
        kept, dropped = cap_records(records, cap=2)
        self.assertEqual(dropped, 1)
        # high-confidence "b" survives; source order puts "a" (x) before "b" (y)
        self.assertEqual([r["text"] for r in kept], ["a", "b"])
        self.assertTrue(all("_confidence" not in r for r in kept))


class InventoryTests(unittest.TestCase):
    def test_match_text_source_layouts(self):
        self.assertEqual(match_text_source("4M9j5n", {"4M9j5n.txt"}),
                         "4M9j5n.txt")
        self.assertEqual(match_text_source("Du8kEu.pdf", {"Du8kEu.pdf.txt"}),
                         "Du8kEu.pdf.txt")
        self.assertIsNone(match_text_source("missing.pdf", {"other.txt"}))

    def test_has_text_layer_threshold(self):
        self.assertTrue(has_text_layer("word " * 300))
        self.assertFalse(has_text_layer("cover"))

    def test_collect_sources_without_pdf_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "text").mkdir()
            (root / "files").mkdir()
            (root / "text" / "a.txt").write_text("hello", encoding="utf-8")
            (root / "files" / "a").write_bytes(b"%PDF-1.4 fake")
            (root / "files" / "b.pdf").write_bytes(b"%PDF-1.4 fake")
            sources, inventory = collect_sources(root, extract=False)
        self.assertEqual([s.rel for s in sources], ["text/a.txt"])
        self.assertEqual(len(inventory), 2)
        by_path = {i["path"]: i for i in inventory}
        self.assertTrue(by_path["files/a"]["extractable"])
        self.assertIsNone(by_path["files/b.pdf"]["extractable"])

    def test_collect_sources_with_fake_pdf_reader(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "text").mkdir()
            (root / "files").mkdir()
            (root / "files" / "b.pdf").write_bytes(b"%PDF-1.4 fake")
            sources, _ = collect_sources(
                root, extract=True,
                pdf_reader=lambda p: ("word " * 300, None),
            )
        self.assertEqual([s.rel for s in sources], ["files/b.pdf"])


class MineSourceTests(unittest.TestCase):
    def test_record_schema_provenance_and_pair(self):
        text = "\n".join([
            "ሐረሪ ጌይ ባይቲ ዚት",
            "መንግስት ሰው ነው ግን",
        ])
        source = TextSource("text/demo.txt", text, "text_dump")
        records, stats = mine_source(source, Lexicons(harari_fidel=H, amharic_fidel=A))
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(set(record) - {"_confidence"}, {
            "text", "lang", "source_file", "line",
            "paired_translation", "translation_lang",
        })
        self.assertEqual(record["lang"], "har")
        self.assertEqual(record["source_file"], "text/demo.txt")
        self.assertEqual(record["line"], 1)
        self.assertEqual(record["translation_lang"], "amh")
        self.assertEqual(stats["pairs"], 1)


if __name__ == "__main__":
    unittest.main()
