"""Unit tests for harari_ctx.eval_consistency with inline fixtures.

Why inline: the real artifact is 400 verdict pairs, but the merge rule and the
stability arithmetic only need a handful of records to exercise every
strictness transition and the compatible/conflict boundary.
"""
from __future__ import annotations

import unittest

from harari_ctx.eval_consistency import (
    STRICTNESS,
    build_report,
    compare,
    merge_verdicts,
    verdict_class,
)


class VerdictClassTest(unittest.TestCase):
    def test_agree_and_partial_collapse_to_compatible(self):
        self.assertEqual(verdict_class("agree"), "compatible")
        self.assertEqual(verdict_class("partial"), "compatible")

    def test_conflict_and_insufficient_stay_distinct(self):
        self.assertEqual(verdict_class("conflict"), "conflict")
        self.assertEqual(verdict_class("insufficient"), "insufficient")

    def test_unknown_verdict_is_rejected(self):
        with self.assertRaises(ValueError):
            verdict_class("maybe")


class MergeVerdictsTest(unittest.TestCase):
    def test_identical_verdicts_are_stable(self):
        for verdict in STRICTNESS:
            with self.subTest(verdict=verdict):
                self.assertEqual(merge_verdicts(verdict, verdict), (verdict, True))

    def test_conflict_wins_over_partial_and_agree(self):
        self.assertEqual(merge_verdicts("partial", "conflict"), ("conflict", False))
        self.assertEqual(merge_verdicts("conflict", "partial"), ("conflict", False))
        self.assertEqual(merge_verdicts("agree", "conflict"), ("conflict", False))

    def test_partial_wins_over_agree(self):
        self.assertEqual(merge_verdicts("agree", "partial"), ("partial", False))
        self.assertEqual(merge_verdicts("partial", "agree"), ("partial", False))

    def test_insufficient_wins_over_a_bare_agree_or_partial(self):
        self.assertEqual(merge_verdicts("agree", "insufficient"), ("insufficient", False))
        self.assertEqual(merge_verdicts("insufficient", "partial"), ("insufficient", False))

    def test_conflict_wins_over_insufficient(self):
        self.assertEqual(merge_verdicts("insufficient", "conflict"), ("conflict", False))

    def test_merge_is_order_independent(self):
        for first in STRICTNESS:
            for second in STRICTNESS:
                with self.subTest(first=first, second=second):
                    self.assertEqual(
                        merge_verdicts(first, second), merge_verdicts(second, first)
                    )

    def test_unknown_verdict_is_rejected(self):
        with self.assertRaises(ValueError):
            merge_verdicts("agree", "maybe")


def _pass(pair_id: str, source: str, verdict: str, evidence: str = "") -> dict:
    return {
        "pair_id": pair_id,
        "source": source,
        "verdict": verdict,
        "evidence": evidence,
    }


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.pass1 = {
            "p1": _pass("p1", "A", "agree", "first agrees"),
            "p2": _pass("p2", "A", "partial", "first partial"),
            "p3": _pass("p3", "B", "conflict", "first conflict"),
            "p4": _pass("p4", "B", "insufficient", "first insufficient"),
        }
        self.pass2 = {
            "p1": _pass("p1", "A", "partial", "second partial"),
            "p2": _pass("p2", "A", "partial", "second partial"),
            "p3": _pass("p3", "B", "partial", "second partial"),
            "p4": _pass("p4", "B", "agree", "second agrees"),
        }

    def test_exact_and_boundary_agreement_are_counted_separately(self):
        result = compare(self.pass1, self.pass2)
        self.assertEqual(result["stability"]["exact"]["agree"], 1)
        self.assertEqual(result["stability"]["exact"]["flips"], 3)
        # p1 and p2 stay compatible, p3 crosses conflict -> compatible, p4 is
        # excluded from the boundary because insufficient has no side.
        self.assertEqual(result["stability"]["compatible_vs_conflict"]["compared"], 3)
        self.assertEqual(result["stability"]["compatible_vs_conflict"]["agree"], 2)
        self.assertEqual(result["stability"]["compatible_vs_conflict"]["flips"], 1)

    def test_consolidated_keeps_the_stricter_verdict(self):
        result = compare(self.pass1, self.pass2)
        self.assertEqual(result["consolidated"]["counts"]["agree"], 0)
        self.assertEqual(result["consolidated"]["counts"]["partial"], 2)
        self.assertEqual(result["consolidated"]["counts"]["conflict"], 1)
        self.assertEqual(result["consolidated"]["counts"]["insufficient"], 1)
        self.assertEqual(result["labelled"], {"stable": 1, "unstable": 3})

    def test_flips_keep_both_evidences(self):
        result = compare(self.pass1, self.pass2)
        by_id = {flip["pair_id"]: flip for flip in result["flips"]}
        self.assertEqual(set(by_id), {"p1", "p3", "p4"})
        self.assertEqual(by_id["p1"]["pass1"], {"verdict": "agree", "evidence": "first agrees"})
        self.assertEqual(by_id["p1"]["pass2"], {"verdict": "partial", "evidence": "second partial"})
        self.assertEqual(by_id["p1"]["consolidated"], {"verdict": "partial", "stable": False})

    def test_per_source_rates_use_the_consolidated_verdicts(self):
        result = compare(self.pass1, self.pass2)
        source_a = result["by_source"]["A"]
        self.assertEqual(source_a["consolidated"]["counts"]["partial"], 2)
        self.assertEqual(source_a["consolidated"]["compatible_rate"], 1.0)
        source_b = result["by_source"]["B"]
        self.assertEqual(source_b["consolidated"]["counts"]["conflict"], 1)
        self.assertEqual(source_b["consolidated"]["counts"]["insufficient"], 1)
        # One comparable pair in B, and it is a conflict.
        self.assertEqual(source_b["consolidated"]["compatible_rate"], 0.0)
        self.assertEqual(source_b["consolidated"]["conflict_rate"], 1.0)

    def test_missing_pairs_are_reported_not_silently_dropped(self):
        result = compare(self.pass1, {"p1": self.pass2["p1"]})
        self.assertEqual(result["pairs"], 1)
        self.assertEqual(result["missing"]["in_pass1_only"], ["p2", "p3", "p4"])
        self.assertEqual(result["missing"]["in_pass2_only"], [])

    def test_build_report_wraps_meta_and_comparison(self):
        report = build_report(self.pass1, self.pass2, meta={"pass2": "inline"})
        self.assertEqual(report["meta"], {"pass2": "inline"})
        self.assertEqual(report["pairs"], 4)


if __name__ == "__main__":
    unittest.main()
