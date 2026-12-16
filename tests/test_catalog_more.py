"""Tests for the second catalog batch (stdlib unittest).

All fixtures are inline: the real PDFs live outside this public repo.  The
tests pin the *evidence* each aligner is allowed to use, so a future change
cannot quietly start pairing unrelated blocks.
"""
from __future__ import annotations

import unittest

from harari_ctx.catalog_more import (
    intro_record,
    leslau_records,
    numbered_anchors,
    parse_toc,
    region_records,
    tajwid_records,
    toc_records,
)


LATIN_TOC = [
    "LIHÂDÔT",
    "Bôôt                    iii",
    "Sum                       1",
    "Ishôt                     2",
    "BÔÔT",
    "This is the introduction, page 1.",
]

FIDEL_TOC = [
    "ሊሓዶት",
    "ቦኦ́ ት                    iii",
    "ሱም                       1",
    "ኢሾ́ት                      2",
    "ቦኦ́ ት",
    "ዪ መትዓሪፍ ንታ ፃጅ 1።",
]


class TocTest(unittest.TestCase):
    def test_toc_stops_at_body_heading(self) -> None:
        entries = parse_toc(LATIN_TOC)
        self.assertEqual(entries, ["Bôôt", "Sum", "Ishôt"])

    def test_equal_tocs_pair_by_index(self) -> None:
        records = toc_records(LATIN_TOC, FIDEL_TOC, "x")
        # The content-free "Bôôt" entry is dropped, the two sections remain.
        self.assertEqual([r["parallel"] for r in records], ["Sum", "Ishôt"])
        self.assertEqual([r["harari"] for r in records], ["ሱም", "ኢሾ́ት"])
        self.assertTrue(all(r["confidence"] == "high" for r in records))

    def test_unequal_tocs_are_not_forced(self) -> None:
        self.assertEqual(toc_records(LATIN_TOC, FIDEL_TOC[:3], "x"), [])


class RegionTest(unittest.TestCase):
    LATIN = [
        "BÔÔT",
        "1. SUM",
        "Sum is the first part.",
        "2. ISHÔT",
        "Ishôt is the second part.",
    ]
    FIDEL = [
        "ቦኦ́ ት",
        "1. ሱም",
        "ሱም አሐድ ጩቅቲ።",
        "2. ኢሾ́ት",
        "ኢሾ́ት ከሊእ ጩቅቲ።",
    ]

    def test_anchors_are_numbered_lines(self) -> None:
        self.assertEqual(len(numbered_anchors(self.LATIN)), 2)

    def test_regions_pair_between_matching_anchors(self) -> None:
        records = region_records(self.LATIN, self.FIDEL, "x")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["parallel"], "1. SUM Sum is the first part.")
        self.assertEqual(records[0]["harari"], "1. ሱም ሱም አሐድ ጩቅቲ።")
        self.assertEqual(records[0]["lang"], "translit")

    def test_mismatched_number_stops_the_walk(self) -> None:
        fidel = ["ቦኦ́ ት", "1. ሱም", "ሱም።", "3. ኢሾ́ት", "ኢሾ́ት።"]
        records = region_records(self.LATIN, fidel, "x")
        self.assertEqual(len(records), 1)

    def test_implausible_length_is_dropped(self) -> None:
        filler = ["ወ"] * 30
        fidel = ["ቦኦ́ ት", "1. ሱም", "ሱም።", "2. ኢሾ́ት", "።"] + filler
        records = region_records(self.LATIN, fidel, "x")
        self.assertEqual(len(records), 1)
        self.assertIn("R1", records[0]["locator"])

    def test_intro_is_a_medium_block(self) -> None:
        records = intro_record(self.LATIN, self.FIDEL, "x")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["confidence"], "medium")
        self.assertTrue(records[0]["locator"].endswith("INTRO"))


class LeslauTest(unittest.TestCase):
    def test_form_and_gloss_are_extracted(self) -> None:
        text = "The roots are: dbï «tear»; abdr «famine»."
        records = leslau_records(text)
        self.assertEqual([r["harari"] for r in records], ["dbï", "abdr"])
        self.assertEqual([r["parallel"] for r in records], ["tear", "famine"])
        self.assertTrue(all(r["lang"] == "en" for r in records))

    def test_prose_words_before_the_form_are_stripped(self) -> None:
        records = leslau_records("The root qdr «horn» exists in Harari.")
        self.assertEqual(records[0]["harari"], "qdr")

    def test_main_clause_keeps_a_multiword_form(self) -> None:
        records = leslau_records("Forms: bay baya «ferment»; qitqit bdya «tremble».")
        self.assertEqual(
            [r["harari"] for r in records], ["bay baya", "qitqit bdya"]
        )

    def test_section_heading_is_not_part_of_the_form(self) -> None:
        text = "Harari-Geez-South Ethiopic adu «manure» (Gurage)."
        self.assertEqual(leslau_records(text)[0]["harari"], "adu")

    def test_unbalanced_parenthesis_is_rejected(self) -> None:
        self.assertEqual(leslau_records("r) sdwdrwdr «burning sun»"), [])

    def test_locator_is_the_original_line(self) -> None:
        records = leslau_records("intro line\n\nthe root qdr «horn»\n")
        self.assertEqual(records[0]["locator"], "L3")


class TajwidTest(unittest.TestCase):
    ARABIC = "قَا َل َر ُسو ُل ال َّل ِه: مَنْ قَرَأَ حَرْفًا"
    FIDEL = "ረሱ́ ል (ሰላት ዋ ሰላመት የንበርበዩ) ባዩ ባዩ “ቁራን ዚለመደ።”"

    def test_hadith_with_translation_is_paired(self) -> None:
        records = tajwid_records([self.ARABIC, self.FIDEL])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["lang"], "ar")
        self.assertEqual(records[0]["confidence"], "medium")
        self.assertEqual(records[0]["parallel"], self.ARABIC)

    def test_table_like_arabic_without_markers_is_skipped(self) -> None:
        records = tajwid_records(["ا ْل َح ْر ُف", "ሐርፊ ዩጭባዛል"])
        self.assertEqual(records, [])

    def test_fidel_without_a_hadith_is_skipped(self) -> None:
        records = tajwid_records(["قَا َل", "ሱም አይናች"])
        self.assertEqual(records, [])


if __name__ == "__main__":
    unittest.main()
