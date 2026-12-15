"""Tests for the normalizer edge cases and the deterministic verifier.

Strings are written with Unicode escapes so the file stays ASCII-safe; each
comment names the character so the intent is still readable.
"""
import unittest

from harari_ctx.normalize import normalize, same_word
from harari_ctx.verify import (
    build_report,
    split_scripts,
    verify_dataset_reconcile,
    verify_global_audit,
)


class NormalizeTest(unittest.TestCase):
    def test_strips_combining_diacritics(self):
        # g + macron + r  ->  gar
        self.assertEqual(normalize("g\u0101r"), "gar")
        # h + dot below, a, c + caron, i  ->  haci
        self.assertEqual(normalize("\u1e25a\u010di"), "haci")

    def test_drops_modifier_letters(self):
        # ko + glottal stop + ot
        self.assertEqual(normalize("ko\u0294ot"), "koot")
        # k + o-macron + modifier apostrophe + ot
        self.assertEqual(normalize("k\u014d\u02bcot"), "koot")

    def test_keeps_ascii_apostrophe(self):
        # only the *modifier* letters are dropped, a plain ' is data
        self.assertEqual(normalize("ko'ot"), "ko'ot")

    def test_parentheses_become_spaces(self):
        # (alt\u00e4')\u0113m\u0101ra  ->  alta' emara
        self.assertEqual(normalize("(alt\u00e4')\u0113m\u0101ra"), "alta' emara")

    def test_whitespace_and_casefold(self):
        self.assertEqual(normalize("  A   B  "), "a b")
        self.assertEqual(normalize(""), "")

    def test_ethiopic_combining_mark_is_stripped(self):
        # ge + gemination mark + r  ->  ge + r
        self.assertEqual(normalize("\u1308\u135e\u122d"), "\u1308\u122d")

    def test_arabic_passes_through(self):
        # arabic is not decomposed or casefolded away
        self.assertEqual(normalize("\u062c\u0627\u0631"), "\u062c\u0627\u0631")

    def test_same_word(self):
        self.assertTrue(same_word("g\u0101r", "gar"))
        self.assertFalse(same_word("g\u0101r", "gor"))


# --- tiny fixture -----------------------------------------------------------
# Page 10 is the dict shape, page 11 the bare-list shape seen in the corpus.
PAGES = [
    {"page": 10, "entries": [
        {"headword": "g\u0101r", "source": {"page": 10}},
        {"headword": "ab\u0101t", "source": {"page": 10}},
    ]},
    [
        {"headword": "ba\u1e93\u0101\u1e25a", "source": {"page": 11}},
        {"headword": "b\u00e4z\u00e4ha", "source": {"page": 11}},
    ],
]

AUDIT = {
    "dangling_refs": [
        {"target": "nope", "from_page": 10},           # not a headword -> confirmed
        {"target": "g\u0101r", "from_page": 10},        # is a headword -> rejected
    ],
    "inconsistent_headwords": [
        {"variants": ["g\u0101r", "gar"], "pages": [10]},                         # equal + on page
        {"variants": ["ba\u1e93\u0101\u1e25a", "b\u00e4z\u00e4ha"], "pages": [11]},  # equal + on page
        {"variants": ["g\u0101r", "gar"], "pages": [99]},                         # equal but off page
        {"variants": ["dil", "dal"], "pages": [10]},                              # not normalizable
    ],
    "cognate_mismatches": [
        {"headword": "g\u0101r", "cognate": "gar"},     # same word modulo diacritics
        {"headword": "missing", "cognate": "x"},        # headword absent
        {"headword": "g\u0101r", "cognate": "gor"},     # differs beyond normalization
    ],
}

# e1/e2 share the latin form but carry different scripts; e3 carries one triple.
ENTRIES = [
    {"id": "e1", "headword": "g\u0101r", "headword_geez": "\u130b\u122d"},
    {"id": "e2", "headword": "gar", "headword_arabic": "\u062c\u0627\u0631"},
    {"id": "e3", "headword": "gari", "headword_geez": "\u1308\u122d",
     "headword_arabic": "\u062c\u0627\u0631"},
]

RECONCILE = {
    "cross_script_conflicts": [
        {"forms": ["gar", "\u130b\u122d", "\u062c\u0627\u0631"], "problem": "split"},
        {"forms": ["gari", "\u1308\u122d", "\u062c\u0627\u0631"], "problem": "consistent"},
        {"forms": ["gar", "\u121d", "\u0645"], "problem": "unattested scripts"},
    ],
    "duplicate_or_split_entries": [
        {"canonical": "g\u0101r", "variants": ["gar"], "verdict": "duplicate"},
        {"canonical": "g\u0101r", "variants": ["nope"], "verdict": "duplicate"},
        {"canonical": "zzz", "variants": ["yyy"], "verdict": "duplicate"},
    ],
    "morphology": {"gender": {"rule": "..."}},
    "data_quality": {"geez_coverage": "..."},
}


class VerifyTest(unittest.TestCase):
    def test_split_scripts(self):
        latin, geez, arabic = split_scripts("i\u1295\u010di")
        self.assertEqual((latin, geez, arabic), ("i\u010di", "\u1295", ""))

    def test_global_audit_verdicts(self):
        records = verify_global_audit(AUDIT, PAGES)
        verdicts = [r["verified"] for r in records]
        self.assertEqual(verdicts, [True, False, True, True, False, "unverified",
                                    True, False, "unverified"])
        for record in records:
            self.assertEqual(set(record), {"claim", "kind", "verified", "evidence"})

    def test_dataset_reconcile_verdicts(self):
        records = verify_dataset_reconcile(RECONCILE, ENTRIES)
        by_kind = {}
        for record in records:
            by_kind.setdefault(record["kind"], []).append(record["verified"])
        self.assertEqual(by_kind["cross_script_conflicts"], [True, False, "unverified"])
        self.assertEqual(by_kind["duplicate_or_split_entries"], [True, "unverified", False])
        # narrative sections are kept but never scored
        self.assertEqual(by_kind["morphology"], ["unverified"])
        self.assertEqual(by_kind["data_quality"], ["unverified"])

    def test_empty_reports(self):
        self.assertEqual(verify_global_audit({}, []), [])
        self.assertEqual(verify_dataset_reconcile({}, []), [])

    def test_build_report_counts_and_precision(self):
        records = verify_global_audit(AUDIT, PAGES)
        report = build_report(records)
        dangling = report["counts"]["dangling_refs"]
        self.assertEqual(dangling["verified"], 1)
        self.assertEqual(dangling["rejected"], 1)
        self.assertEqual(dangling["precision"], 0.5)
        clusters = report["counts"]["inconsistent_headwords"]
        self.assertEqual((clusters["verified"], clusters["rejected"], clusters["unverified"]),
                         (2, 1, 1))
        self.assertEqual(report["overall"]["verified"], 4)
        self.assertEqual(report["overall"]["rejected"], 3)
        self.assertEqual(report["overall"]["unverified"], 2)
        self.assertEqual(report["overall"]["precision"], round(4 / 7, 4))


if __name__ == "__main__":
    unittest.main()
