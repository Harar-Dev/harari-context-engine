"""Tests for sentence-level alignment of the bilingual books (stdlib unittest)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.sentalign import (
    AlignResult,
    Lexicons,
    align_entry_dictionary,
    align_inline_gloss,
    align_quote_blocks,
    align_table_columns,
    classify_text,
    dedupe_records,
    load_existing_pairs,
    make_record,
    read_lines,
)

ROOT = Path(__file__).resolve().parent.parent

# A small inline lexicon: Harari words are exclusive to the Harari list and
# Amharic words to the Amharic one, so each side gets real votes.
LEX = Lexicons(
    harari=frozenset({"ዛልቁት", "በሪቤ", "ሌጥኹ", "ሐሪ", "ዪኹኔል", "ዋሊ", "ሮማ", "በርሊን", "ሑጅጃ"}),
    amharic=frozenset({"ነው", "ሰው", "እና", "የ", "በ", "ነበር"}),
)


class ClassificationTest(unittest.TestCase):
    def test_script_detection(self) -> None:
        self.assertEqual(classify_text("ዛልቁት በሪቤ", LEX)[2], "ethiopic")
        self.assertEqual(classify_text("we have not seen you", LEX)[2], "latin")
        self.assertEqual(classify_text("كتاب", LEX)[2], "arabic")

    def test_harari_and_amharic_are_separated_by_exclusive_votes(self) -> None:
        self.assertEqual(classify_text("ዛልቁት በሪቤ", LEX)[0], "har")
        self.assertEqual(classify_text("ሰው ነው", LEX)[0], "amh")

    def test_shared_words_are_not_evidence(self) -> None:
        # "ሐረሪ" is deliberately absent from both lexicons: a place name alone
        # must not decide the language.
        lang, conf, _script, _scores = classify_text("ሐረሪ", LEX)
        self.assertEqual((lang, conf), ("und", "low"))

    def test_english_needs_function_words(self) -> None:
        self.assertEqual(classify_text("we have not seen you", LEX)[0], "eng")
        self.assertEqual(classify_text("Muhammad Ali", LEX)[0], "und")


def _entry_text(entries: list[tuple[str, str, str]]) -> str:
    blocks = []
    for head, oromo, amharic in entries:
        lines = [head, ""]
        if oromo:
            lines.append(oromo)
        if amharic:
            lines.append(amharic)
        lines.append("")
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


class EntryDictionaryTest(unittest.TestCase):
    @staticmethod
    def _trilingual(n: int = 6):
        return [(f"ሐለስ{'' if i == 0 else ' ቁጥር' + str(i)} (ስ)", "kan jira", "ሰው ነው")
                for i in range(n)]

    def test_trilingual_entry_block_yields_amharic_and_oromo(self) -> None:
        lines = read_lines(_entry_text(self._trilingual()), LEX)
        result = align_entry_dictionary(lines, "dict.txt", LEX)
        self.assertEqual(len(result.records), 12)
        self.assertEqual({r["lang"] for r in result.records}, {"am", "om"})
        self.assertTrue(all(r["confidence"] == "high" for r in result.records))

    def test_headers_and_pos_lines_are_skipped(self):
        entries = self._trilingual()
        # Third entry puts the POS tag on its own line.
        entries[2] = ("ሐለባ", "kan jira", "እና ሰው")
        text = "\n".join([
            "ሐረሪ ሪትማ ባሕሲዋ ቢሳሎት አካዳሚ",
            "ሉሕ / fuula / ገፅ - 1",
            "Create PDF files without this message by purchasing novaPDF printer",
        ]) + "\n" + _entry_text(entries).replace(
            "ሐለባ\n", "ሐለባ\n(ግ)\n", 1)
        result = align_entry_dictionary(read_lines(text, LEX), "dict.txt", LEX)
        self.assertEqual(len(result.records), 12)
        heads = {r["harari"] for r in result.records}
        self.assertIn("ሐለስ", heads)
        self.assertIn("ሐለባ", heads)
        self.assertFalse(any("fuula" in r["parallel"] or "novaPDF" in r["parallel"]
                             for r in result.records))

    def test_monolingual_harari_dictionary_is_not_called_amharic(self) -> None:
        # Harari definitions, no Oromo column: this is not a translation.
        entries = [(f"ዛልቁት በሪቤ{i} (ስ)", "", "ዛልቁት በሪቤ ሌጥኹ") for i in range(6)]
        result = align_entry_dictionary(read_lines(_entry_text(entries), LEX), "h.txt", LEX)
        self.assertEqual(result.records, [])

    def test_identity_pairs_are_removed_by_dedupe(self) -> None:
        entries = self._trilingual()
        entries[0] = ("ሐለስ (ስ)", "kan jira", "ሐለስ")
        result = align_entry_dictionary(read_lines(_entry_text(entries), LEX), "dict.txt", LEX)
        self.assertEqual(len(result.records), 12)
        self.assertEqual(len(dedupe_records(result.records)), 11)


class TableColumnsTest(unittest.TestCase):
    def test_inline_columns_keep_spacing(self) -> None:
        text = "1.  አማንተኺ?    Amantkhi?    How are you?\n"
        result = align_table_columns(read_lines(text), "spoken.txt")
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0]["harari"], "አማንተኺ?")
        self.assertEqual(result.records[0]["parallel"], "How are you?")
        self.assertEqual(result.records[0]["lang"], "en")

    def test_two_line_row_pairs_cell_by_cell(self) -> None:
        text = "Qurarnta    Ruheqinta\nIt is near    It is far\n"
        result = align_table_columns(read_lines(text), "spoken.txt")
        self.assertEqual(len(result.records), 2)
        self.assertEqual(result.records[0]["parallel"], "It is near")
        self.assertEqual(result.records[1]["parallel"], "It is far")

    def test_two_line_row_with_different_cell_counts_is_ambiguous(self) -> None:
        text = "Qurarnta    Ruheqinta    Qura melta\nIt is near    It is far\n"
        result = align_table_columns(read_lines(text), "spoken.txt")
        self.assertEqual(result.records, [])
        self.assertEqual(len(result.ambiguous), 1)

    def test_english_heading_is_not_harari(self) -> None:
        text = "አማን    Reading    English\n"
        result = align_table_columns(read_lines(text), "spoken.txt")
        self.assertEqual(result.records, [])


class QuoteBlockTest(unittest.TestCase):
    def test_block_with_two_anchors_is_kept(self) -> None:
        text = "\n".join([
            "ዛልቁት በሪቤ ሐረር ሌጥኹ",
            "ዋሊ ዪኹኔል በርሊን",
            "ሰው ነው ሐረር ደረሰ",
            "እና በርሊን ነበር",
            "",
        ])
        result = align_quote_blocks(read_lines(text, LEX), "book.txt")
        self.assertEqual(len(result.records), 1)
        record = result.records[0]
        self.assertEqual(record["lang"], "am")
        self.assertEqual(record["confidence"], "low")

    def test_cue_raises_confidence(self) -> None:
        text = "\n".join([
            "ዛልቁት በሪቤ ሮማ ሌጥኹ",
            "ትርጉሙ ሰው ነው ሮማ ደረሰ",
            "",
        ])
        result = align_quote_blocks(read_lines(text, LEX), "book.txt")
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0]["confidence"], "medium")

    def test_no_anchor_and_no_cue_is_ambiguous(self) -> None:
        text = "\n".join([
            "ዛልቁት በሪቤ ሌጥኹ",
            "ሰው ነው ደረሰ",
            "",
        ])
        result = align_quote_blocks(read_lines(text, LEX), "book.txt")
        self.assertEqual(result.records, [])
        self.assertEqual(len(result.ambiguous), 1)

    def test_latin_harari_with_english_anchor(self) -> None:
        text = "\n".join([
            "Inbêem Muhammad alri'enekh",
            "We have not seen Muhammad",
            "",
        ])
        result = align_quote_blocks(read_lines(text, LEX), "book.txt")
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0]["lang"], "en")


class InlineGlossTest(unittest.TestCase):
    def test_quoted_harari_with_amharic_gloss(self) -> None:
        text = "“ዛልቁት በሪቤ” (ሰው ነው)\n"
        result = align_inline_gloss(read_lines(text, LEX), "book.txt", LEX)
        self.assertEqual(len(result.records), 1)
        record = result.records[0]
        self.assertEqual(record["lang"], "am")
        self.assertEqual(record["confidence"], "high")

    def test_pos_label_is_not_a_gloss(self) -> None:
        result = align_inline_gloss(read_lines("ሐለስ (ግ)\n", LEX), "book.txt", LEX)
        self.assertEqual(result.records, [])

    def test_single_english_word_is_not_a_gloss(self) -> None:
        result = align_inline_gloss(read_lines("ዛልቁት በሪቤ (Unique)\n", LEX), "book.txt", LEX)
        self.assertEqual(result.records, [])

    def test_amharic_text_with_harari_equivalent(self) -> None:
        text = "ሰው ነው የሚለው (ዛልቁት በሪቤ)\n"
        result = align_inline_gloss(read_lines(text, LEX), "book.txt", LEX)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0]["lang"], "am")
        self.assertEqual(result.records[0]["harari"], "ዛልቁት በሪቤ")


class DedupeTest(unittest.TestCase):
    def test_duplicates_keep_the_best_confidence(self) -> None:
        records = [
            make_record("ሐለስ", "ሰው ነው", "am", "f", "l1", "medium"),
            make_record("ሐለስ", "ሰው ነው", "am", "f", "l2", "high"),
            make_record("ሐለስ", "ሐለስ", "am", "f", "l3", "high"),
        ]
        out = dedupe_records(records)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["confidence"], "high")

    def test_existing_pairs_index_reads_both_shapes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "existing.jsonl"
            p.write_text("\n".join([
                json.dumps({"harari": "ሐለስ", "parallel": "ሰው", "lang": "am"}),
                json.dumps({"text": "ዛልቁት", "paired_translation": "far", "translation_lang": "eng"}),
            ]) + "\n", encoding="utf-8")
            index = load_existing_pairs([p])
        self.assertIn(("ሐለስ", "ሰው"), index)
        self.assertIn(("ዛልቁት", "far"), index)


class CommittedResultsTest(unittest.TestCase):
    def test_schema_and_report_consistency(self) -> None:
        pairs_path = ROOT / "results" / "sentence_pairs.jsonl"
        report_path = ROOT / "results" / "sentence_report.json"
        if not pairs_path.exists() or not report_path.exists():
            self.skipTest("results not generated")
        rows = [json.loads(l) for l in pairs_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        report = json.loads(report_path.read_text(encoding="utf-8"))
        required = {"harari", "parallel", "lang", "source_file", "locator", "confidence"}
        seen = set()
        for row in rows:
            self.assertEqual(set(row), required)
            self.assertIn(row["lang"], ("en", "am", "om"))
            self.assertIn(row["confidence"], ("high", "medium", "low"))
            self.assertTrue(all(str(row[k]).strip() for k in required))
            self.assertNotEqual(row["harari"], row["parallel"])
            key = (row["harari"].casefold(), row["parallel"].casefold(), row["lang"])
            self.assertNotIn(key, seen)
            seen.add(key)
        self.assertEqual(report["totals"]["pairs"], len(rows))
        counts = {"en": 0, "am": 0, "om": 0}
        for row in rows:
            counts[row["lang"]] += 1
        self.assertEqual(report["totals"]["pairs_by_language"], counts)
        self.assertTrue({r["source_file"] for r in rows} <= set(report["sources"]))
        self.assertTrue(set(report["monolingual_files"]) <= set(report["sources"]))


if __name__ == "__main__":
    unittest.main()
