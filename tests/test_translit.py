"""Unit tests for harari_ctx.translit.

Each test is a fixture pair taken from the real spelling zoo: the two forms
must collapse if the scheme merges them, and must stay apart if the Ge'ez
script keeps the contrast.  The report tests use a tiny inline dataset so the
suite stays hermetic and fast.
"""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.translit import (
    ALL_RULES,
    KEPT_DISTINCT,
    VARIANT_GROUPS,
    build_report,
    main,
    to_canonical,
)


class MergeTests(unittest.TestCase):
    """Notation variants: one phoneme, several spellings -> one form."""

    def test_glottal_apostrophe_variants(self):
        forms = ["aǧā'ib", "aǧāʾib", "aǧāʼib", "aǧāʔib", "aǧā’ib"]
        self.assertEqual({to_canonical(f) for f in forms}, {"aǧāʼib"})

    def test_glottal_stop_in_suffix(self):
        self.assertEqual(to_canonical("aḥad su'um"), to_canonical("aḥad suʾum"))

    def test_ayin_is_not_a_glottal_stop(self):
        self.assertNotEqual(to_canonical("aʿad"), to_canonical("aʼad"))

    def test_velar_fricative_variants(self):
        self.assertEqual(to_canonical("sikha"), to_canonical("siḫa"))
        self.assertEqual(to_canonical("sikha"), to_canonical("siẋa"))
        self.assertEqual(to_canonical("sikha"), to_canonical("siχa"))
        self.assertEqual(to_canonical("sikha"), "sixa")

    def test_affricate_variants(self):
        self.assertEqual(to_canonical("awacha"), to_canonical("awača"))
        self.assertEqual(to_canonical("afaca"), to_canonical("afača"))

    def test_combining_dot_survives_plain_c(self):
        # c + combining dot below is the ejective, and stays marked.
        self.assertEqual(to_canonical("c\u0323at"), "č\u0323at")

    def test_sibilant_sh(self):
        self.assertEqual(to_canonical("nushi"), to_canonical("nuši"))

    def test_palatal_nasal_gn(self):
        self.assertEqual(to_canonical("agnabi"), to_canonical("añabi"))
        self.assertEqual(to_canonical("higna"), "hiña")

    def test_ejective_t_comma_below(self):
        self.assertEqual(to_canonical("abulțayni"), to_canonical("abulṭayni"))

    def test_schwa_unicode_forms(self):
        self.assertEqual(to_canonical("kǝt"), to_canonical("kət"))

    def test_labialization_mark(self):
        self.assertEqual(to_canonical("gʷäfa"), to_canonical("gwäfa"))

    def test_j_is_palatal_affricate(self):
        self.assertEqual(to_canonical("ajar"), to_canonical("aǧar"))

    def test_circumflex_is_macron(self):
        self.assertEqual(to_canonical("wâlkibâb"), to_canonical("wālkibāb"))
        self.assertEqual(to_canonical("wîq"), to_canonical("wīq"))


class PreserveTests(unittest.TestCase):
    """Contrasts the Ge'ez script keeps must survive canonicalization."""

    def test_h_vs_h_pharyngeal(self):
        self.assertNotEqual(to_canonical("baḥ"), to_canonical("bah"))
        self.assertNotEqual(to_canonical("-baḥ"), to_canonical("-bah"))

    def test_s_vs_sh(self):
        self.assertNotEqual(to_canonical("bas"), to_canonical("baš"))

    def test_s_vs_s_emphatic(self):
        self.assertNotEqual(to_canonical("bas"), to_canonical("baṣ"))

    def test_s_vs_s_lateral(self):
        self.assertNotEqual(to_canonical("bas"), to_canonical("baś"))

    def test_t_vs_t_ejective(self):
        self.assertNotEqual(to_canonical("angat"), to_canonical("angāṭ"))

    def test_d_vs_d_emphatic(self):
        self.assertNotEqual(to_canonical("bad"), to_canonical("baḍ"))

    def test_k_vs_q(self):
        self.assertNotEqual(to_canonical("kāl"), to_canonical("qāl"))

    def test_g_vs_g_palatal(self):
        self.assertNotEqual(to_canonical("gār"), to_canonical("ǧār"))

    def test_short_vs_long_vowel(self):
        self.assertNotEqual(to_canonical("bari"), to_canonical("bāri"))

    def test_a_vs_a_central(self):
        self.assertNotEqual(to_canonical("bär"), to_canonical("bar"))

    def test_gemination_is_kept(self):
        self.assertNotEqual(to_canonical("dabal"), to_canonical("dabbal"))

    def test_digraph_th_is_not_theta(self):
        self.assertEqual(to_canonical("athadara"), "athadara")

    def test_double_a_is_not_macron(self):
        # aa often spans a morpheme boundary (laay, abiira), so it is kept.
        self.assertEqual(to_canonical("laay"), "laay")

    def test_ny_is_not_palatal_nasal(self):
        self.assertEqual(to_canonical("addinya"), "addinya")


class NormalizeTests(unittest.TestCase):

    def test_case_and_whitespace(self):
        self.assertEqual(to_canonical("  AḤAD   su'um "), "aḥad suʼum")

    def test_nfc_is_applied(self):
        # h + combining dot below -> precomposed ḥ
        self.assertEqual(to_canonical("h\u0323a"), "ḥa")

    def test_empty_and_none(self):
        self.assertEqual(to_canonical(""), "")
        self.assertEqual(to_canonical(None), "")

    def test_non_latin_passthrough(self):
        self.assertEqual(to_canonical("ሀረሪ"), "ሀረሪ")
        self.assertEqual(to_canonical("بحر"), "بحر")

    def test_mixed_script_only_latin_is_folded(self):
        self.assertEqual(to_canonical("aሐድ siḫa"), "aሐድ sixa")

    def test_idempotent(self):
        for form in ["aǧā'ib", "sikha", "c\u0323at", "wâlkibâb", "ሀረሪ"]:
            once = to_canonical(form)
            self.assertEqual(to_canonical(once), once)

    def test_rules_do_not_conflict(self):
        keys = [src for src, _ in ALL_RULES]
        self.assertEqual(len(keys), len(set(keys)))


class ReportTests(unittest.TestCase):

    ENTRIES = [
        {"headword": "sikha", "headword_geez": "ሲኸ"},
        {"headword": "siḫa", "headword_geez": "ሲኸ"},
        {"headword": "baḥ", "headword_geez": "በሕ"},
        {"headword": "bah", "headword_geez": "በህ"},
        {"headword": "ሀረሪ", "headword_geez": "ሀረሪ"},
        {"headword": "bicco", "headword_geez": "ቢጭጮ"},
        {"headword": "biččo", "headword_geez": "ቢ"},
    ]

    def test_counts_and_sections(self):
        report = build_report(self.ENTRIES)
        self.assertEqual(report["entries"], 7)
        all_hw = report["headwords"]["all"]
        self.assertEqual(all_hw["distinct_raw"], 7)
        # sikha/siḫa collapse, bicco/biččo collapse -> 5 canonical forms
        self.assertEqual(all_hw["distinct_canonical"], 5)
        self.assertEqual(all_hw["collapsed"], 2)
        self.assertEqual(report["headwords"]["non_latin"]["headwords"], 1)
        self.assertTrue(report["idempotent"])

    def test_script_consistent_collapse_is_not_suspicious(self):
        report = build_report(self.ENTRIES)
        flagged = {r["canonical"] for r in report["suspicious_collapses"]["capped_examples"]}
        self.assertNotIn("sixa", flagged)  # both forms have Ge'ez ሲኸ

    def test_script_conflict_is_suspicious(self):
        report = build_report(self.ENTRIES)
        flagged = {r["canonical"] for r in report["suspicious_collapses"]["capped_examples"]}
        self.assertIn("biččo", flagged)  # ቢጭጮ vs ቢ
        self.assertEqual(report["suspicious_collapses"]["total"], 1)

    def test_variant_group_stats(self):
        report = build_report(self.ENTRIES)
        groups = {g["id"]: g for g in report["variant_groups"]}
        self.assertEqual(groups["glottal_apostrophe"]["canonical"], "ʼ")
        self.assertEqual(groups["velar_fricative"]["forms_collapsed_alone"], 1)
        self.assertEqual(groups["affricate_c"]["forms_collapsed_alone"], 1)
        for group in report["variant_groups"]:
            self.assertIn("evidence", group)
            self.assertTrue(group["evidence"])

    def test_main_writes_report(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dataset = root / "dataset.json"
            dataset.write_text(json.dumps({"entries": self.ENTRIES}), encoding="utf-8")
            out = root / "results" / "translit_collapse.json"
            with contextlib.redirect_stdout(io.StringIO()):
                code = main(["--dataset", str(dataset), "--out", str(out), "--max-examples", "5"])
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["entries"], 7)
        self.assertEqual(len(report["suspicious_collapses"]["capped_examples"]), 1)

    def test_scheme_tables_are_documented(self):
        for group in VARIANT_GROUPS:
            self.assertTrue(group["evidence"])
            self.assertTrue(group["members"])
            self.assertTrue(group["rules"])
        for group in KEPT_DISTINCT:
            self.assertTrue(group["evidence"])
            self.assertTrue(group["script"])


if __name__ == "__main__":
    unittest.main()
