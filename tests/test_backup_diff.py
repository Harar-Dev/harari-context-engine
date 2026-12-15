"""Tests for the backup diff (stdlib unittest).

Every fixture is inline.  A handful of entries is enough to exercise the
multiset pairing and each dataset verdict, so the tests never read the real
backup directory or the 31,756-entry dataset.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.backup_diff import (
    DatasetIndex,
    build_report,
    classify,
    compare_page,
    entry_key,
    page_number,
)


def _entry(headword: str, definition: str, pos: str = "noun") -> dict:
    """One page entry with just the fields the module reads."""
    return {
        "headword": headword,
        "part_of_speech": pos,
        "senses": [{"definition": definition}],
    }


def _dataset_entry(headword: str, definition: str, page: int) -> dict:
    return {
        "id": f"har:{headword}-{page}",
        "headword": headword,
        "senses": [{"definition": definition}],
        "source": {"page": page},
    }


class EntryKeyTests(unittest.TestCase):
    def test_diacritics_and_punctuation_do_not_split_the_key(self):
        a = _entry("absum zālāśo", "uncircumcised, lit. 'he whom one did not circumcise'")
        b = _entry("absum zalaso", "uncircumcised, lit. 'he whom one did not circumcise'")
        self.assertEqual(entry_key(a), entry_key(b))

    def test_different_sense_text_is_a_different_key(self):
        self.assertNotEqual(
            entry_key(_entry("ada", "pass")),
            entry_key(_entry("ada", "custom")))

    def test_page_number_from_filename(self):
        self.assertEqual(page_number(Path("page_026.json")), 26)
        with self.assertRaises(ValueError):
            page_number(Path("not_a_page.json"))


class DatasetIndexTests(unittest.TestCase):
    def setUp(self):
        self.index = DatasetIndex([
            _dataset_entry("ada", "pass", 26),
            _dataset_entry("faraka", "can, be able", 72),
        ])

    def test_same_page(self):
        key = entry_key(_entry("ada", "pass"))
        self.assertEqual(self.index.status(key, 26), "in_dataset_same_page")

    def test_other_page(self):
        key = entry_key(_entry("faraka", "can, be able"))
        self.assertEqual(self.index.status(key, 26), "in_dataset_other_page")

    def test_headword_with_different_sense(self):
        key = entry_key(_entry("ada", "custom"))
        self.assertEqual(self.index.status(key, 26), "headword_in_dataset")

    def test_absent(self):
        key = entry_key(_entry("kāngi", "an s-shaped hook of iron"))
        self.assertEqual(self.index.status(key, 99), "headword_absent")

    def test_class_names(self):
        self.assertEqual(
            classify("in_backup_only", "in_dataset_other_page"),
            "in_backup_only_and_dataset")
        self.assertEqual(
            classify("in_backup_only", "headword_absent"),
            "in_backup_only_not_in_dataset")
        self.assertEqual(
            classify("in_both", "headword_in_dataset"),
            "in_both_headword_in_dataset")


class ComparePageTests(unittest.TestCase):
    def setUp(self):
        self.dataset = DatasetIndex([
            _dataset_entry("ada", "pass", 26),
            _dataset_entry("abbay", "elder sister", 26),
        ])

    def test_backup_pair_current_and_leftovers(self):
        backup = [
            _entry("ada", "pass"),                # in both
            _entry("lost", "only the backup has this"),  # backup only
        ]
        current = [
            _entry("ada", "pass"),
            _entry("added", "only the current has this"),  # current only
        ]
        records = compare_page(26, backup, current, self.dataset)
        by_headword = {r["headword"]: r for r in records}
        self.assertEqual(by_headword["ada"]["presence"], "in_both")
        self.assertEqual(by_headword["ada"]["dataset_status"], "in_dataset_same_page")
        self.assertEqual(by_headword["lost"]["presence"], "in_backup_only")
        self.assertEqual(by_headword["lost"]["classification"],
                         "in_backup_only_not_in_dataset")
        self.assertEqual(by_headword["added"]["presence"], "in_current_only")

    def test_duplicate_headwords_are_paired_by_multiset(self):
        backup = [_entry("ada", "pass")]
        current = [_entry("ada", "pass"), _entry("ada", "pass")]
        records = compare_page(26, backup, current, self.dataset)
        self.assertEqual(
            [r["presence"] for r in records], ["in_both", "in_current_only"])

    def test_backup_duplicate_without_current_twin_is_backup_only(self):
        backup = [_entry("ada", "pass"), _entry("ada", "pass")]
        current = [_entry("ada", "pass")]
        records = compare_page(26, backup, current, self.dataset)
        self.assertEqual(
            [r["presence"] for r in records],
            ["in_both", "in_backup_only"])

    def test_quote_keeps_the_backup_wording(self):
        backup = [_entry("qurān āča", "recite well the Koran or the lesson")]
        records = compare_page(26, backup, [], self.dataset)
        quote = records[0]["quote"]
        self.assertEqual(quote["headword"], "qurān āča")
        self.assertEqual(quote["senses"], ["recite well the Koran or the lesson"])


class BuildReportTests(unittest.TestCase):
    def _write(self, root: Path, backups: dict[int, list], pages: dict[int, list],
               dataset: list) -> tuple[Path, Path, Path]:
        backup_dir = root / "backups"
        page_dir = root / "dictionary"
        backup_dir.mkdir()
        page_dir.mkdir()
        for number, entries in backups.items():
            (backup_dir / f"page_{number:03d}.json").write_text(
                json.dumps({"entries": entries}), encoding="utf-8")
        for number, entries in pages.items():
            (page_dir / f"page_{number:03d}.json").write_text(
                json.dumps({"entries": entries}), encoding="utf-8")
        dataset_path = root / "dataset.json"
        dataset_path.write_text(
            json.dumps({"entries": dataset}), encoding="utf-8")
        return backup_dir, page_dir, dataset_path

    def test_counts_and_examples_are_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backups = {
                26: [_entry("lost1", "a"), _entry("lost2", "b"),
                     _entry("lost3", "c"), _entry("lost4", "d")],
                27: [_entry("ada", "pass")],
            }
            pages = {
                26: [],
                27: [_entry("ada", "pass")],
            }
            dataset = [_dataset_entry("ada", "pass", 27)]
            backup_dir, page_dir, dataset_path = self._write(
                root, backups, pages, dataset)
            report = build_report(backup_dir, page_dir, dataset_path, limit=2)

            summary = report["summary"]
            self.assertEqual(summary["pages"], 2)
            self.assertEqual(summary["backup_entries"], 5)
            self.assertEqual(summary["presence_counts"]["in_backup_only"], 4)
            self.assertEqual(summary["presence_counts"]["in_both"], 1)
            self.assertEqual(summary["in_backup_only_absent_from_dataset"], 4)
            self.assertEqual(len(summary["in_backup_only_examples"]), 2)

            page26 = report["pages"][0]
            self.assertEqual(page26["in_backup_only"], 4)
            self.assertEqual(len(page26["in_backup_only_examples"]), 2)
            self.assertEqual(len(page26["in_backup_only_absent_examples"]), 2)

    def test_missing_current_page_keeps_backup_entries_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup_dir, page_dir, dataset_path = self._write(
                root, {26: [_entry("ada", "pass")]}, {}, [])
            report = build_report(backup_dir, page_dir, dataset_path)
            self.assertEqual(
                report["summary"]["presence_counts"]["in_backup_only"], 1)


if __name__ == "__main__":
    unittest.main()
