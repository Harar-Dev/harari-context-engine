"""Tests for catalog extraction and structural alignment (stdlib unittest).

All fixtures are inline: the real catalog lives outside this public repo, so
the helpers must be testable without it.
"""
from __future__ import annotations

import unittest

from harari_ctx.catalog import (
    align_adjacent_blocks,
    align_by_anchor,
    align_equal_blocks,
    align_two_column_table,
    cap_examples,
    html_to_text,
    latin_style,
    script_profile,
    summarize_records,
    tag_line,
)


class ScriptTaggingTest(unittest.TestCase):
    def test_fidel_line_wins_over_stray_latin(self) -> None:
        self.assertEqual(tag_line("ሒብሪ ዋ ጊርጋቦት ቲሪዮዉ World"), "fidel")

    def test_latin_plain(self) -> None:
        self.assertEqual(tag_line("Yisachi yisachi z-aytif ?"), "latin_plain")

    def test_latin_academic(self) -> None:
        self.assertEqual(latin_style("Aw ḫaš yanbarlašā"), "latin_academic")
        self.assertEqual(tag_line("Aw ḫaš yanbarlašā"), "latin_academic")

    def test_arabic_line(self) -> None:
        self.assertEqual(tag_line("رحمت زالخ ملؤ اللو"), "arabic")

    def test_empty_line_has_no_tag(self) -> None:
        self.assertIsNone(tag_line("   "))

    def test_script_profile(self) -> None:
        profile = script_profile("ሒብሪ\nYisachi\n\nرحمت")
        self.assertEqual(profile["lines"], 4)
        self.assertEqual(profile["nonempty_lines"], 3)
        self.assertEqual(set(profile["scripts"]), {"fidel", "latin", "arabic"})


class AdjacentBlockTest(unittest.TestCase):
    def test_pairs_fidel_run_with_following_latin_run(self) -> None:
        lines = [
            "1. ዚሕጠኝማ አሲር ዘይኹን ?",
            "   Zihtagh ma assir zaykhun ?",
            "",
            "2. ዪሰቺ ዪሰቺ ዘይጢፍ ?",
            "   Yisachi yisachi z-aytif ?",
        ]
        records = align_adjacent_blocks(lines)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["parallel"], "Zihtagh ma assir zaykhun ?")
        self.assertEqual(records[0]["confidence"], "high")
        self.assertEqual(records[1]["locator"].split("-")[0], "L4")

    def test_long_latin_run_is_not_a_translation(self) -> None:
        lines = ["ሒብሪ", "one", "two", "three", "four"]
        self.assertEqual(align_adjacent_blocks(lines), [])

    def test_fidel_without_latin_is_dropped(self) -> None:
        self.assertEqual(align_adjacent_blocks(["ሒብሪ", "ሒብሪ"]), [])


class TableTest(unittest.TestCase):
    def test_wrapped_right_cell_is_joined(self) -> None:
        lines = [
            "Aye Fatuma Liji        Oh the son of my mother,",
            "                       Fatuma",
            "Tay Rahan qutti        an aroma of rahan flowers",
        ]
        rows = align_two_column_table(lines)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["right"], "Oh the son of my mother, Fatuma")
        self.assertEqual(rows[1]["left"], "Tay Rahan qutti")


class BlockTest(unittest.TestCase):
    def test_equal_blocks_pair_line_by_line(self) -> None:
        records = align_equal_blocks(["a", "b"], ["A", "B"], "en", "p1")
        self.assertEqual([r["parallel"] for r in records], ["A", "B"])

    def test_unequal_blocks_are_not_forced(self) -> None:
        self.assertEqual(align_equal_blocks(["a", "b"], ["A"], "en", "p1"), [])

    def test_anchor_groups_require_equal_counts(self) -> None:
        self.assertEqual(len(align_by_anchor(["a", "b"], ["A", "B"], "en", "k")), 2)
        self.assertEqual(align_by_anchor(["a", "b"], ["A"], "en", "k"), [])


class HtmlTest(unittest.TestCase):
    def test_only_main_content_is_kept(self) -> None:
        html = (
            "<html><body><nav>menu</nav>"
            '<div class="sqs-html-content"><p>First <em>line</em></p>'
            "<p>رحمت زالخ</p><p>Transliteration:</p></div>"
            "<footer>footer</footer></body></html>"
        )
        text = html_to_text(html)
        self.assertIn("First line", text)
        self.assertIn("رحمت زالخ", text)
        self.assertNotIn("menu", text)
        self.assertNotIn("footer", text)


class ReportTest(unittest.TestCase):
    def test_summaries_count_languages_and_confidence(self) -> None:
        records = [
            {"lang": "en", "confidence": "high"},
            {"lang": "en", "confidence": "medium"},
            {"lang": "de", "confidence": "high"},
        ]
        summary = summarize_records(records)
        self.assertEqual(summary["pairs_aligned"], {"de": 1, "en": 2})
        self.assertEqual(summary["confidence"], {"high": 2, "medium": 1})

    def test_examples_are_capped_and_cover_each_language(self) -> None:
        records = [{"lang": "translit", "confidence": "high"}] * 10 + [
            {"lang": "en", "confidence": "high"},
        ]
        examples = cap_examples(records, cap=5)
        self.assertEqual(len(examples), 5)
        self.assertIn("en", {e["lang"] for e in examples})


if __name__ == "__main__":
    unittest.main()
