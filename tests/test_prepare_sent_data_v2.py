"""Tests for the v2 sentence MT split builder (stdlib unittest).

Fixtures are inline: each test states which master rows go in and what the
mapping, language filter or comparison must do, so a failure names the rule,
not a data file.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "mt"))

import prepare_sent_data_v2 as psd2  # noqa: E402


def master_row(
    harari: str,
    parallel: str,
    lang: str = "am",
    confidence: str = "high",
    origin: str = "results/parallel_corpus.jsonl",
    script_style: str = "fidel",
    origins: list[dict] | None = None,
) -> dict:
    return {
        "harari": harari,
        "parallel": parallel,
        "lang": lang,
        "origin": origin,
        "locator": "lines 1-2",
        "confidence": confidence,
        "script_style": script_style,
        "harari_norm": "stale-key",
        "origins": origins if origins is not None else [
            {"origin": origin, "locator": "lines 1-2", "confidence": confidence}
        ],
    }


class MasterRowMappingTest(unittest.TestCase):
    def test_master_fields_are_mapped_and_provenance_survives(self) -> None:
        origins = [{"origin": "results/example_bank.jsonl", "locator": "entry 3"}]
        mapped = psd2.map_master_row(master_row(
            "  ሐለስ   ሰው ", "  target   text ", lang="AM", origin="results/example_bank.jsonl",
            script_style="latin_plain", origins=origins,
        ))
        self.assertEqual(mapped["harari"], "ሐለስ ሰው")
        self.assertEqual(mapped["parallel"], "target text")
        self.assertEqual(mapped["lang"], "am")
        self.assertEqual(mapped["origin"], "results/example_bank.jsonl")
        self.assertEqual(mapped["script_style"], "latin_plain")
        self.assertEqual(mapped["origins"], origins)
        self.assertIsNot(mapped["origins"], origins)  # copied, not aliased

    def test_missing_script_style_is_derived_from_text(self) -> None:
        mapped = psd2.map_master_row(master_row("ሐለስ ሰው", "target", script_style=""))
        self.assertEqual(mapped["script_style"], "ethiopic")

    def test_matching_key_is_recomputed_not_trusted(self) -> None:
        mapped = psd2.map_master_row(master_row("ሐለስ ሰው", "target"))
        self.assertNotIn("harari_norm", mapped)

    def test_origin_family_groups_catalog_and_known_sources(self) -> None:
        self.assertEqual(psd2.origin_family("catalog_2026/aligned/x.jsonl"), "catalog")
        self.assertEqual(psd2.origin_family("results/example_bank.jsonl"), "example_bank")
        self.assertEqual(psd2.origin_family("results/parallel_corpus.jsonl"), "parallel_corpus")
        self.assertEqual(psd2.origin_family(""), "unknown")


class LanguageFilterTest(unittest.TestCase):
    def test_only_translation_targets_are_kept(self) -> None:
        rows = [
            master_row("ሀ ለ", "one", lang="en"),
            master_row("ሀ ለ", "two", lang="am"),
            master_row("ሀ ለ", "three", lang="om"),
            master_row("ሀ ለ", "vier", lang="de"),
            master_row("ሀ ለ", "ሀ ለ", lang="other", confidence="high"),
            master_row("ሀ ለ", "???", lang="unknown"),
            master_row("ሀ ለ", "عربي", lang="ar"),
            master_row("ሀ ለ", "no label", lang=""),
        ]
        kept, dropped = psd2.filter_language(rows)
        self.assertEqual([row["lang"] for row in kept], ["en", "am", "om", "de"])
        self.assertEqual(dropped["language:other"], 1)
        self.assertEqual(dropped["language:unknown"], 1)
        self.assertEqual(dropped["language:ar"], 1)
        self.assertEqual(dropped["language:missing"], 1)

    def test_translit_pair_is_not_promoted_by_confidence(self) -> None:
        rows = [master_row("ሀ ለ", "ha le", lang="other", confidence="high")]
        kept, _ = psd2.filter_language(rows)
        self.assertEqual(kept, [])

    def test_german_has_a_direction(self) -> None:
        self.assertEqual(psd2.direction_of({"lang": "de"}), "har-de")


class BuildFromMasterTest(unittest.TestCase):
    def _rows(self) -> list[dict]:
        languages = ("en", "am", "om", "de")
        rows = []
        for index in range(20):
            rows.append(master_row(
                f"ቡድን{index} አ በ",
                f"target {index}",
                lang=languages[index % len(languages)],
                origin=("catalog_2026/aligned/book.jsonl" if index < 4
                        else "results/parallel_corpus.jsonl"),
                script_style=("latin_plain" if index % 2 else "fidel"),
            ))
        rows.append(master_row("ሌላ ቡድን አ በ", "ha le", lang="other"))
        rows.append(master_row("ጨለማ ቡድን አ በ", "???", lang="unknown"))
        return rows

    def _write_input(self, directory: Path) -> Path:
        path = directory / "master.jsonl"
        path.write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in self._rows()) + "\n",
            encoding="utf-8",
        )
        return path

    def test_language_filter_and_tag_breakdowns_reach_the_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            input_path = self._write_input(root)
            manifest = psd2.build(input_path, root / "out", 2, 40, 1729)

            self.assertTrue(manifest["leak_check"]["passed"], manifest["leak_check"])
            self.assertEqual(manifest["source"]["rows"], 22)
            self.assertEqual(manifest["totals"]["rows"], 20)
            self.assertEqual(manifest["totals"]["by_language"],
                             {"am": 5, "de": 5, "en": 5, "om": 5})
            self.assertEqual(manifest["totals"]["by_direction"]["har-de"], 5)
            self.assertEqual(manifest["totals"]["by_origin"]["catalog_2026/aligned/book.jsonl"], 4)
            self.assertEqual(manifest["totals"]["by_origin_family"]["parallel_corpus"], 16)
            self.assertEqual(manifest["totals"]["by_script_style"],
                             {"fidel": 10, "latin_plain": 10})
            language_step = next(
                step for step in manifest["pipeline"] if step["step"] == "language"
            )
            self.assertEqual(language_step["dropped"],
                             {"language:other": 1, "language:unknown": 1})

            for name in ("train", "dev", "eval"):
                entry = manifest["splits"][name]
                for suffix in ("src", "tgt", "direction"):
                    path = root / "out" / f"{name}.{suffix}"
                    self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()),
                                     entry["rows"])

    def test_report_compares_v1_rows_and_attributes_new_rows_to_origins(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            input_path = self._write_input(root)
            old = root / "old"
            old.mkdir()
            # v1 knew the first six pairs, all in train.
            old_rows = [
                {"harari": f"ቡድን{index} አ በ", "parallel": f"target {index}"}
                for index in range(6)
            ]
            for name in ("train", "dev", "eval"):
                chosen = old_rows if name == "train" else []
                (old / f"{name}.src").write_text(
                    "".join(row["harari"] + "\n" for row in chosen), encoding="utf-8")
                (old / f"{name}.tgt").write_text(
                    "".join(row["parallel"] + "\n" for row in chosen), encoding="utf-8")
            old_manifest = {
                "splits": {"train": {"rows": 6}, "dev": {"rows": 0}, "eval": {"rows": 0}},
                "totals": {"rows": 6, "by_language": {"am": 6}},
                "leak_check": {"passed": True},
                "source": {"path": "results/sentence_pairs_tagged_v2.jsonl", "rows": 6},
            }
            (old / "manifest.json").write_text(json.dumps(old_manifest), encoding="utf-8")

            report_path = root / "report.json"
            psd2.build(input_path, root / "out", 2, 40, 1729,
                       report_path=report_path, old_dir=old)
            report = json.loads(report_path.read_text(encoding="utf-8"))

            self.assertEqual(report["rows_per_split"]["total"]["before"], 6)
            self.assertEqual(report["rows_per_split"]["total"]["after"], 20)
            self.assertEqual(report["rows_per_split"]["total"]["new_rows"], 14)
            self.assertEqual(report["rows_per_split"]["total"]["removed_rows"], 0)
            self.assertEqual(sum(report["new_rows_by_origin"].values()), 14)
            self.assertEqual(report["language_distribution"]["before"], {"am": 6})
            self.assertEqual(report["language_distribution"]["after"],
                             {"am": 5, "de": 5, "en": 5, "om": 5})
            self.assertTrue(report["leak_check"]["after"]["passed"])


if __name__ == "__main__":
    unittest.main()
