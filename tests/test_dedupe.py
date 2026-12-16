"""Tests for the near-duplicate ladder and the phonemic guard.

Inline fixtures only: the ladder and the guard are pure string functions, so
these run without the derived dataset.  They pin the two things that must not
regress: what each level is allowed to fold, and that no merge proposal ever
crosses a contrast phonology.py lists as phonemic.
"""
from __future__ import annotations

import unittest
from itertools import combinations

from harari_ctx.dedupe import (
    CONTRASTS,
    LADDER,
    build_report,
    e0,
    e1,
    e2,
    e3,
    fold_apostrophes,
    ladder_report,
    length_notation_differs,
    notation_gap,
    phonemic_conflicts,
    phonemic_guard,
)
from harari_ctx.normalize import normalize
from harari_ctx.phonology import GEMINATION, VOWEL_LENGTH


def _lexeme(headword, gloss, geez=None, sources=("src-a",), entries=1):
    return {
        "headword": headword,
        "lexeme": normalize(headword),
        "sources": list(sources),
        "entry_count": entries,
        "pos": None,
        "senses": [{"canonical_gloss": gloss}],
        "scripts": {
            "latin": [{"form": headword}],
            "geez": [{"form": geez}] if geez else [],
            "arabic": [],
        },
    }


class LadderTest(unittest.TestCase):
    def test_e0_is_the_given_normalize(self):
        self.assertEqual(e0("Ṭāhir"), normalize("Ṭāhir"))
        self.assertEqual(e0("Ṭāhir"), "tahir")

    def test_e1_folds_apostrophe_notation_only(self):
        forms = ["qur'ān", "qurʾān", "qur’ān", "qurʔān"]
        self.assertEqual({e1(f) for f in forms}, {"quran"})
        # the fold itself never touches ʿ (ayin): only glottal notation is in it
        self.assertEqual(fold_apostrophes("saʿd"), "saʿd")
        self.assertEqual(fold_apostrophes("sa'd"), "sad")
        # E0 is what removes ʿ, which is why the guard compares raw spellings
        self.assertEqual(e0("saʿd"), "sad")

    def test_e2_folds_length_notation(self):
        self.assertEqual(e2("arbiin"), e2("arbīn"))
        self.assertEqual(e2("arbiin"), "arbin")
        # macron folding is a no-op after E0: it already stripped the marks
        self.assertEqual(e2("qur'ān"), e1("qur'ān"))

    def test_e3_folds_gemination_and_hyphens(self):
        self.assertEqual(e3("alla"), e3("ala"))
        self.assertEqual(e3("-m"), e3("m"))
        # vowels are never geminated: a doubled vowel is length, folded at E2
        self.assertEqual(e2("alā"), e2("ala"))

    def test_levels_are_idempotent_and_nested(self):
        for headword in ["harbānño", "qur'ān", "alla", "-qada", "baʾara"]:
            for fold in (e0, e1, e2, e3):
                self.assertEqual(fold(fold(headword)), fold(headword))
        # a coarser level never splits what a finer one joined
        for a, b in [("alla", "ala"), ("arbiin", "arbīn"), ("qur'ān", "qurʾān")]:
            if e2(a) == e2(b):
                self.assertEqual(e3(a), e3(b))

    def test_ladder_counts(self):
        lexemes = [
            {"headword": "qur'an"}, {"headword": "quran"},
            {"headword": "alla"}, {"headword": "ala"},
        ]
        counts = ladder_report(lexemes)
        self.assertEqual(counts["E0"]["clusters"], 4)
        self.assertTrue(counts["E0"]["identity_partition"])
        self.assertEqual(counts["E1"]["clusters"], 3)
        self.assertEqual(counts["E2"]["clusters"], 3)
        self.assertEqual(counts["E3"]["clusters"], 2)
        self.assertEqual(counts["E3"]["multi_member_clusters"], 2)

    def test_only_e0_and_e1_license_merges(self):
        licensed = [lvl["id"] for lvl in LADDER if lvl["merge_licensed"]]
        self.assertEqual(licensed, ["E0", "E1"])


class PhonemicGuardTest(unittest.TestCase):
    def test_guard_is_built_from_phonology(self):
        guard = phonemic_guard()
        ids = [c["id"] for c in CONTRASTS]
        self.assertIn("h_vs_h_pharyngeal", ids)
        self.assertIn("s_vs_sh", ids)
        self.assertIn("gemination", ids)
        self.assertIn("short_vs_long_vowel", ids)
        self.assertTrue(guard["gemination_phonemic"])
        self.assertTrue(guard["vowel_length_phonemic"])
        self.assertEqual(guard["merge_licensed_levels"], ["E0", "E1"])
        self.assertTrue(GEMINATION["phonemic"])
        self.assertTrue(VOWEL_LENGTH["phonemic"])

    def test_h_and_h_pharyngeal_are_a_conflict(self):
        self.assertEqual(phonemic_conflicts("har", "ḥar"), ["h_vs_h_pharyngeal"])

    def test_s_and_sh_are_a_conflict(self):
        self.assertEqual(phonemic_conflicts("sar", "šar"), ["s_vs_sh"])

    def test_glottal_and_ayin_are_a_conflict(self):
        self.assertEqual(
            phonemic_conflicts("arba'in", "arbaʿīn"), ["glottal_vs_pharyngeal"]
        )

    def test_gemination_is_a_conflict(self):
        self.assertIn("gemination", phonemic_conflicts("ala", "alla"))

    def test_apostrophe_notation_alone_is_not_a_conflict(self):
        self.assertEqual(phonemic_conflicts("ba'ara", "baʾara"), [])
        self.assertEqual(phonemic_conflicts("qini", "qini'"), [])
        self.assertFalse(notation_gap("ba'ara", "baʾara"))

    def test_length_is_detected_separately(self):
        self.assertEqual(phonemic_conflicts("harban", "harbān"), [])
        self.assertTrue(length_notation_differs("harban", "harbān"))
        self.assertFalse(length_notation_differs("harban", "harban"))

    def test_identical_forms_have_no_conflict(self):
        self.assertEqual(phonemic_conflicts("buna", "buna"), [])

    def test_multi_contrast_pair_still_reports_the_ones_it_can_see(self):
        # h/ḥ and length at once: the script has to arbitrate, so both show up
        self.assertEqual(
            phonemic_conflicts("haya'am", "ḥayāʾām"), ["h_vs_h_pharyngeal"]
        )
        self.assertTrue(length_notation_differs("haya'am", "ḥayāʾām"))


class VerdictTest(unittest.TestCase):
    def _report(self, lexemes):
        return build_report(lexemes)

    def test_apostrophe_variant_with_shared_script_is_a_proposal(self):
        report = self._report([
            _lexeme("ba'ara", "ox; bull", geez="በአረ"),
            _lexeme("baʾara", "ox, bull", geez="በአረ"),
        ])
        node = report["clusters"][0]
        self.assertEqual(node["verdict"], "true_duplicate")
        self.assertEqual(len(report["proposals"]), 1)
        proposal = report["proposals"][0]
        self.assertIn(proposal["surviving_headword"], proposal["headwords"])

    def test_homograph_is_kept(self):
        report = self._report([
            _lexeme("bāri", "gate, door", geez="በሪ"),
            _lexeme("bāri’", "acquit"),
        ])
        node = report["clusters"][0]
        self.assertEqual(node["verdict"], "homograph")
        self.assertEqual(report["proposals"], [])

    def test_gemination_pair_with_same_gloss_is_a_variant(self):
        report = self._report([
            _lexeme("harbānño", "hare", geez="ሀርበንኞ"),
            _lexeme("harbāño", "hare", geez="ሀርበኞ"),
        ])
        node = report["clusters"][0]
        self.assertEqual(node["verdict"], "variant")
        self.assertEqual(report["proposals"], [])

    def test_gemination_minimal_pair_is_a_homograph(self):
        report = self._report([
            _lexeme("ala", "cane of sorghum", geez="ለ"),
            _lexeme("alla", "God", geez="ልለ"),
        ])
        self.assertEqual(report["clusters"][0]["verdict"], "homograph")

    def test_length_only_pair_is_never_merged(self):
        report = self._report([
            _lexeme("arbiin", "forty", sources=("src-a",)),
            _lexeme("arbīn", "forty", sources=("src-a",)),
        ])
        node = report["clusters"][0]
        self.assertEqual(node["level"], "E2")
        self.assertEqual(node["verdict"], "variant")
        self.assertEqual(report["proposals"], [])

    def test_h_pharyngeal_pair_is_never_merged(self):
        report = self._report([
            _lexeme("haya'am", "respectful, humble", geez="ሀየአም"),
            _lexeme("ḥayāʾām", "respectful", geez="ሐየአም"),
        ])
        node = report["clusters"][0]
        self.assertEqual(node["verdict"], "variant")
        self.assertIn("h_vs_h_pharyngeal", node["evidence"]["phonemic_conflicts"])
        self.assertEqual(report["proposals"], [])

    def test_hyphen_only_pair_is_merged(self):
        report = self._report([
            _lexeme("kullu", "all", geez="ኩልሉ", sources=("src-a",)),
            _lexeme("kullu-", "all", geez="ኩልሉ", sources=("src-b",), entries=2),
        ])
        node = report["clusters"][0]
        self.assertEqual(node["verdict"], "true_duplicate")
        self.assertEqual(len(report["proposals"]), 1)

    def test_no_proposal_crosses_a_phonemic_contrast(self):
        lexemes = [
            _lexeme("ba'ara", "ox; bull", geez="በአረ"),
            _lexeme("baʾara", "ox, bull", geez="በአረ"),
            _lexeme("haya'am", "respectful", geez="ሀየአም"),
            _lexeme("ḥayāʾām", "respectful", geez="ሐየአም"),
            _lexeme("kullu", "all", geez="ኩልሉ"),
            _lexeme("kullu-", "all", geez="ኩልሉ"),
        ]
        report = self._report(lexemes)
        self.assertGreater(len(report["proposals"]), 0)
        for proposal in report["proposals"]:
            for a, b in combinations(proposal["headwords"], 2):
                self.assertEqual(phonemic_conflicts(a, b), [], (a, b))
                self.assertFalse(notation_gap(a, b), (a, b))

    def test_model_findings_are_mapped_not_trusted(self):
        delta = {
            "sections": {
                "duplicate_or_split_entries": {
                    "delta_v2_vs_control": {"new": ["ba'ara", "nothing-here"]}
                }
            }
        }
        report = build_report(
            [
                _lexeme("ba'ara", "ox; bull", geez="በአረ"),
                _lexeme("baʾara", "ox, bull", geez="በአረ"),
            ],
            quality_delta=delta,
        )
        findings = {f["finding"]: f for f in report["model_findings"]}
        self.assertEqual(findings["ba'ara"]["status"], "in_cluster")
        self.assertEqual(findings["nothing-here"]["status"], "not_joined")


if __name__ == "__main__":
    unittest.main()
