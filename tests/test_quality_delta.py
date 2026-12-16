"""Tests for the before/after quality measurement (stdlib unittest).

Every fixture is inline and tiny; no test reads the real dataset or calls the
API.  They pin the v2 -> compact-line mapping and the set comparison that
separates the model's noise from a real delta.
"""
from __future__ import annotations

import unittest

from harari_ctx.quality_delta import (
    build_v2_view,
    compare_items,
    compare_reports,
    report_items,
    v2_lexeme_line,
)


def _form(form: str, *, elected: bool = False, status: str = "attested") -> dict:
    item = {"form": form, "status": status, "elected": elected}
    if status == "derived":
        item.pop("elected")
    return item


def _lexeme(**overrides) -> dict:
    base = {
        "headword": "ḥaṭāra",
        "pos": "verb",
        "sources": ["src-a", "src-b"],
        "scripts": {
            "geez": [_form("ሀተረ"), _form("ሐጠረ", elected=True)],
            "arabic": [_form("حاطارا", elected=True)],
        },
        "senses": [
            {"canonical_gloss": "be wide"},
            {"canonical_gloss": "spread"},
            {"canonical_gloss": "be plentiful"},
            {"canonical_gloss": "overflow"},
        ],
    }
    base.update(overrides)
    return base


class AdapterTest(unittest.TestCase):
    def test_every_field_maps_to_the_original_compact_line(self):
        line = v2_lexeme_line(_lexeme())
        self.assertEqual(
            line,
            "H:ḥaṭāra G:ሐጠረ A:حاطارا P:verb "
            "D:be wide | spread | be plentiful S:src-a | src-b",
        )

    def test_senses_are_capped_like_the_original_view(self):
        line = v2_lexeme_line(_lexeme(), max_senses=1)
        self.assertIn("D:be wide", line)
        self.assertNotIn("spread", line)

    def test_elected_form_wins_over_stored_order(self):
        line = v2_lexeme_line(
            _lexeme(scripts={"geez": [_form("first"), _form("second", elected=True)]})
        )
        self.assertIn("G:second", line)
        self.assertNotIn("G:first", line)

    def test_derived_arabic_is_used_when_none_is_attested(self):
        line = v2_lexeme_line(
            _lexeme(scripts={"arabic": [_form("ا", status="derived")]})
        )
        self.assertIn("A:ا", line)

    def test_missing_pos_geez_and_sources_are_omitted(self):
        line = v2_lexeme_line(
            _lexeme(pos=None, sources=[], scripts={}, senses=[])
        )
        self.assertEqual(line, "H:ḥaṭāra")

    def test_view_is_one_line_per_lexeme(self):
        view = build_v2_view([_lexeme(headword="a"), _lexeme(headword="b")])
        self.assertEqual(len(view.splitlines()), 2)
        self.assertTrue(view.startswith("H:a "))
        self.assertIn("\nH:b", view)


def _report(**overrides) -> dict:
    base = {
        "cross_script_conflicts": [
            {"forms": ["gār", "ገ፞ር", "جار"], "problem": "house spellings"},
            {"forms": ["mi", "ሚ", "م"], "problem": "water spellings"},
        ],
        "duplicate_or_split_entries": [
            {"canonical": "dukkān", "variants": ["dukan"], "verdict": "duplicate"},
            {"canonical": "gār", "variants": ["gar"], "verdict": "duplicate"},
        ],
        "morphology": {
            "gender": {"rule": "fem -it", "examples": ["absuma -> absumit"]},
            "plural": {"rules": ["-āč for pronouns"], "examples": ["əňňa -> əňňāč"]},
        },
        "data_quality": {
            "geez_coverage": "missing for corpus entries",
            "worst_sources": ["vision"],
            "recommended_fixes": ["normalize transliteration"],
        },
    }
    base.update(overrides)
    return base


class ReportItemsTest(unittest.TestCase):
    def test_sections_are_flattened_with_stable_keys(self):
        items = report_items(_report())
        self.assertEqual(set(items["cross_script_conflicts"]), {"gar", "mi"})
        self.assertEqual(set(items["duplicate_or_split_entries"]), {"dukkan", "gar"})
        # gender rule + example, plural rule + example
        self.assertEqual(len(items["morphology"]), 4)
        self.assertIn("gender/rule: fem -it", items["morphology"].values())
        # worst_sources + recommended_fixes; geez_coverage is free text, not an item
        self.assertEqual(len(items["data_quality"]), 2)

    def test_invalid_or_missing_report_is_empty(self):
        self.assertEqual(report_items(None)["morphology"], {})
        self.assertEqual(report_items({"morphology": "not a dict"})["morphology"], {})

    def test_matching_folds_case_and_diacritics(self):
        a = report_items(_report(cross_script_conflicts=[{"forms": ["Gār"]}]))
        b = report_items(_report(cross_script_conflicts=[{"forms": ["gar"]}]))
        self.assertEqual(set(a["cross_script_conflicts"]), set(b["cross_script_conflicts"]))


class CompareTest(unittest.TestCase):
    def test_same_new_and_gone_are_exact_sets(self):
        base = {"gar": "gar", "mi": "mi"}
        other = {"gar": "Gār", "isat": "isat"}
        diff = compare_items(base, other)
        self.assertEqual(diff["counts"], {"base": 2, "other": 2, "same": 1, "new": 1, "gone": 1})
        self.assertEqual(diff["same"], ["Gār"])
        self.assertEqual(diff["new"], ["isat"])
        self.assertEqual(diff["gone"], ["mi"])

    def test_noise_and_delta_use_different_baselines(self):
        original = _report()
        # control rephrases one cross-script claim, keeps the rest
        control = _report(
            cross_script_conflicts=[
                {"forms": ["gār", "ገ፞ር", "جار"], "problem": "same, explained differently"},
                {"forms": ["mi", "ሚ", "م"], "problem": "water spellings"},
            ]
        )
        # v2 drops the water conflict but finds a new one
        v2 = _report(
            cross_script_conflicts=[
                {"forms": ["gār", "ገ፞ር", "جار"], "problem": "house spellings"},
                {"forms": ["isat", "iሰት", "سات"], "problem": "fire spellings"},
            ]
        )
        compared = compare_reports(original, control, v2)["sections"]["cross_script_conflicts"]
        self.assertEqual(compared["counts"], {"original": 2, "control": 2, "v2": 2})
        noise = compared["noise_control_vs_original"]["counts"]
        delta = compared["delta_v2_vs_control"]["counts"]
        self.assertEqual((noise["same"], noise["new"], noise["gone"]), (2, 0, 0))
        self.assertEqual((delta["same"], delta["new"], delta["gone"]), (1, 1, 1))
        self.assertIn("isat", compared["delta_v2_vs_control"]["new"])
        self.assertIn("mi", compared["delta_v2_vs_control"]["gone"])


if __name__ == "__main__":
    unittest.main()
