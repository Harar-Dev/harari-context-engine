"""Unit tests for the write-back layer (Phase 5), inline fixtures only.

Why hermetic: the real build reads a 41 MB lexicon, the 31k-entry dataset and
the Arabic derivation artifact.  Every rule (headword election, POS majority,
attested vs derived script forms, entry accounting, invariants) is exercised
here on hand-written entries and tables so the suite runs anywhere and pins
the exact semantics of each diff number.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.unified import build_lexicon
from harari_ctx.writeback import (
    ArabicPredictor,
    build_derived,
    check_invariants,
    elect_headword,
    elect_pos,
    run,
    source_rank,
)

LESLAU = "Leslau 1963, Harari dictionary (index section)"
RITMA = "Harari Ritma Academy trilingual dictionary, 2002 EC"
GEY_SINAN = "Gey Sinan Harari dictionary (rmzi/gey-sinan, GitHub)"


def _entry(
    entry_id: str,
    headword: str,
    definitions: tuple[str, ...] = ("gloss",),
    *,
    label: str = "src-a",
    geez: str | None = None,
    arabic: str | None = None,
    pos: str | None = None,
    sense_pos: tuple[str | None, ...] = (),
) -> dict:
    senses = []
    for index, definition in enumerate(definitions):
        sense = {"definition": definition}
        if index < len(sense_pos) and sense_pos[index]:
            sense["part_of_speech"] = sense_pos[index]
        senses.append(sense)
    entry = {
        "id": entry_id,
        "headword": headword,
        "senses": senses,
        "source": {"label": label},
    }
    if geez is not None:
        entry["headword_geez"] = geez
    if arabic is not None:
        entry["headword_arabic"] = arabic
    if pos:
        entry["part_of_speech"] = pos
    return entry


def _lexicon(entries: list[dict]) -> dict:
    return build_lexicon(entries)


def _arabic_report(
    *,
    ha_share: float = 0.95,
    ha_count: int = 10,
    la_count: int = 2,
    vowel_share: float = 0.5,
    vowel_count: int = 10,
    coverage: dict | None = None,
) -> dict:
    report = {
        "tables": {
            "geez_consonants": {
                "ሀ": {
                    "total": ha_count,
                    "correspondences": [
                        {"arabic": "ه", "count": ha_count, "share": ha_share}
                    ],
                },
                "ለ": {
                    "total": la_count,
                    "correspondences": [{"arabic": "ل", "count": la_count, "share": 0.9}],
                },
            },
            "vowel_orders": {
                "0 (ä)": {
                    "total": vowel_count,
                    "correspondences": [
                        {"arabic": "ا", "count": vowel_count, "share": vowel_share}
                    ],
                }
            },
        }
    }
    if coverage is not None:
        report["coverage"] = coverage
    return report


def _build(entries, entries_for_index=None, arabic=None):
    return build_derived(
        _lexicon(entries),
        entries if entries_for_index is None else entries_for_index,
        arabic if arabic is not None else _arabic_report(),
    )


class SourceRankTest(unittest.TestCase):
    def test_priority_order_is_documented_and_stable(self):
        self.assertLess(source_rank(LESLAU), source_rank(RITMA))
        self.assertLess(source_rank(RITMA), source_rank(GEY_SINAN))
        self.assertLess(source_rank(GEY_SINAN), source_rank("vision"))
        self.assertEqual(source_rank("something no one listed"), source_rank("unknown"))


class HeadwordElectionTest(unittest.TestCase):
    def _attestation(self, rows):
        return {headword: {"entries": n, "sources": set(sources)} for headword, n, sources in rows}

    def test_most_sources_beats_most_entries(self):
        attestation = self._attestation(
            [
                ("tahir", 3, {RITMA}),
                ("tāhir", 2, {LESLAU, GEY_SINAN}),
            ]
        )
        election = elect_headword(attestation)
        self.assertEqual(election["headword"], "tāhir")
        self.assertEqual(election["deciding_criterion"], "sources")
        self.assertEqual([c["headword"] for c in election["candidates"]], ["tāhir", "tahir"])

    def test_source_priority_breaks_a_source_tie(self):
        attestation = self._attestation(
            [("tahir", 1, {GEY_SINAN}), ("ṭāhir", 1, {LESLAU})]
        )
        election = elect_headword(attestation)
        self.assertEqual(election["headword"], "ṭāhir")
        self.assertEqual(election["deciding_criterion"], "source_priority")

    def test_entries_break_a_priority_tie(self):
        attestation = self._attestation(
            [("tahir", 2, {"src-a"}), ("ṭāhir", 1, {"src-a"})]
        )
        election = elect_headword(attestation)
        self.assertEqual(election["headword"], "tahir")
        self.assertEqual(election["deciding_criterion"], "entries")

    def test_canonical_transliteration_breaks_the_last_tie(self):
        # Both spellings normalize to the same lexeme key and canonicalize to
        # "tāhir"; raw string order would prefer "tâhir" (â < ā), so only the
        # already-canonical rule can elect "tāhir".
        attestation = self._attestation([("tâhir", 1, {"src-a"}), ("tāhir", 1, {"src-a"})])
        election = elect_headword(attestation)
        self.assertEqual(election["headword"], "tāhir")
        self.assertEqual(election["deciding_criterion"], "transliteration")

    def test_single_headword_has_no_deciding_criterion(self):
        election = elect_headword({"x": {"entries": 1, "sources": {"src-a"}}})
        self.assertEqual(election["headword"], "x")
        self.assertIsNone(election["deciding_criterion"])

    def test_empty_attestation_is_an_error(self):
        with self.assertRaises(ValueError):
            elect_headword({})

    def test_build_reports_a_changed_headword(self):
        dataset, diff = _build(
            [_entry("e1", "tahir", label=GEY_SINAN), _entry("e2", "ṭāhir", label=LESLAU)]
        )
        record = dataset["lexemes"][0]
        self.assertEqual(record["headword"], "ṭāhir")
        self.assertEqual(diff["summary"]["headwords_changed"], 1)
        self.assertEqual(diff["examples"]["headwords_changed"][0]["plurality"], "tahir")


class PosElectionTest(unittest.TestCase):
    def test_single_tag(self):
        result = elect_pos([{"noun"}])
        self.assertEqual(result["status"], "single")
        self.assertEqual(result["pos"], "noun")

    def test_strict_majority_resolves(self):
        result = elect_pos([{"noun"}, {"noun"}, {"verb"}])
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["pos"], "noun")

    def test_tie_is_flagged_and_no_tag_is_elected(self):
        result = elect_pos([{"noun"}, {"verb"}])
        self.assertEqual(result["status"], "flagged")
        self.assertIsNone(result["pos"])
        self.assertEqual([c["tag"] for c in result["candidates"]], ["noun", "verb"])

    def test_one_entry_with_two_tags_is_a_conflict_not_a_majority(self):
        result = elect_pos([{"noun", "verb"}])
        self.assertEqual(result["status"], "flagged")
        self.assertIsNone(result["pos"])

    def test_no_tags(self):
        result = elect_pos([set(), set()])
        self.assertEqual(result["status"], "none")
        self.assertIsNone(result["pos"])


class ArabicPredictorTest(unittest.TestCase):
    def test_high_confidence(self):
        proposal = ArabicPredictor.from_report(_arabic_report()).predict("ሀ")
        self.assertEqual(proposal.text, "ه")
        self.assertEqual(proposal.confidence, "high")
        self.assertEqual(proposal.min_share, 0.95)
        self.assertEqual(proposal.min_support, 10)

    def test_low_support_is_only_medium(self):
        proposal = ArabicPredictor.from_report(_arabic_report(la_count=2)).predict("ለ")
        self.assertEqual(proposal.confidence, "medium")
        self.assertEqual(proposal.min_support, 2)

    def test_weak_share_is_low(self):
        proposal = ArabicPredictor.from_report(_arabic_report(ha_share=0.5)).predict("ሀ")
        self.assertEqual(proposal.confidence, "low")

    def test_unattested_syllable_is_a_miss(self):
        proposal = ArabicPredictor.from_report(_arabic_report()).predict("ሰ")
        self.assertEqual(proposal.text, "")
        self.assertEqual(proposal.confidence, "low")
        self.assertEqual(proposal.misses, ("ሰ",))

    def test_vowel_mater_needs_the_probability_threshold(self):
        weak = ArabicPredictor.from_report(_arabic_report(vowel_share=0.5)).predict("ሀ")
        strong = ArabicPredictor.from_report(_arabic_report(vowel_share=0.95)).predict("ሀ")
        self.assertEqual(weak.text, "ه")
        self.assertEqual(strong.text, "ها")


class ScriptFormsTest(unittest.TestCase):
    def test_attested_forms_keep_provenance_and_elect_one(self):
        dataset, _ = _build(
            [
                _entry("e1", "bah", geez="በሕ", label="src-a"),
                _entry("e2", "bah", geez="በሕ", label="src-b"),
                _entry("e3", "bah", geez="በህ", label="src-c"),
            ]
        )
        forms = dataset["lexemes"][0]["scripts"]["geez"]
        self.assertEqual(len(forms), 2)
        self.assertTrue(all(form["status"] == "attested" for form in forms))
        self.assertEqual(forms[0]["form"], "በሕ")
        self.assertTrue(forms[0]["elected"])
        self.assertFalse(forms[1]["elected"])
        self.assertEqual(forms[0]["entry_ids"], ["e1", "e2"])

    def test_geez_conflict_resolved_only_on_a_majority(self):
        dataset, diff = _build(
            [
                _entry("e1", "bah", geez="በሕ"),
                _entry("e2", "bah", geez="በሕ"),
                _entry("e3", "bah", geez="በህ"),
            ]
        )
        self.assertTrue(dataset["lexemes"][0]["script_conflict"])
        self.assertEqual(diff["summary"]["script_conflicts"]["geez"], 1)
        self.assertEqual(diff["summary"]["script_conflicts_resolved"]["geez"], 1)
        self.assertEqual(diff["summary"]["script_conflicts_flagged"]["geez"], 0)

    def test_geez_conflict_without_majority_is_flagged_but_kept(self):
        dataset, diff = _build(
            [_entry("e1", "bah", geez="በሕ"), _entry("e2", "bah", geez="በህ", label="src-b")]
        )
        record = dataset["lexemes"][0]
        self.assertTrue(record["script_conflict"])
        self.assertEqual(len(record["scripts"]["geez"]), 2)
        self.assertEqual(diff["summary"]["script_conflicts_flagged"]["geez"], 1)

    def test_latin_variants_are_not_a_conflict(self):
        dataset, diff = _build(
            [_entry("e1", "ṭāhir"), _entry("e2", "tahir", label="src-b")]
        )
        record = dataset["lexemes"][0]
        self.assertFalse(record["script_conflict"])
        self.assertEqual(len(record["scripts"]["latin"]), 2)
        self.assertEqual(diff["summary"]["script_conflicts"]["latin"], 0)

    def test_high_confidence_arabic_is_attached_when_missing(self):
        dataset, diff = _build([_entry("e1", "ha", geez="ሀ")])
        forms = dataset["lexemes"][0]["scripts"]["arabic"]
        self.assertEqual(len(forms), 1)
        self.assertEqual(forms[0]["form"], "ه")
        self.assertEqual(forms[0]["status"], "derived")
        self.assertEqual(forms[0]["confidence"], "high")
        self.assertEqual(forms[0]["from_geez"], ["ሀ"])
        self.assertEqual(diff["summary"]["script_forms_added"]["high"], 1)

    def test_medium_and_low_proposals_are_rejected(self):
        dataset, diff = _build([_entry("e1", "la", geez="ለ"), _entry("e2", "sa", geez="ሰ")])
        for record in dataset["lexemes"]:
            self.assertEqual(record["scripts"]["arabic"], [])
        self.assertEqual(diff["summary"]["script_forms_added"]["high"], 0)
        self.assertEqual(diff["summary"]["script_forms_rejected"]["medium"], 1)
        self.assertEqual(diff["summary"]["script_forms_rejected"]["low"], 1)

    def test_attested_arabic_is_never_competed_with(self):
        dataset, _ = _build([_entry("e1", "ha", geez="ሀ", arabic="باح")])
        forms = dataset["lexemes"][0]["scripts"]["arabic"]
        self.assertEqual(len(forms), 1)
        self.assertEqual(forms[0]["status"], "attested")
        self.assertEqual(forms[0]["form"], "باح")


class EntryAccountingTest(unittest.TestCase):
    def test_every_entry_id_lands_exactly_once(self):
        entries = [
            _entry("e1", "a", label="src-a"),
            _entry("e2", "a", label="src-b"),
            _entry("e3", "b", label="src-c"),
        ]
        dataset, diff = _build(entries)
        ids = [entry["id"] for record in dataset["lexemes"] for entry in record["entries"]]
        self.assertEqual(sorted(ids), ["e1", "e2", "e3"])
        self.assertEqual(diff["summary"]["entries_dropped"], 0)
        self.assertEqual(diff["summary"]["entries_split"], 0)
        self.assertEqual(diff["summary"]["entries_duplicated"], 0)
        self.assertEqual(dataset["stats"]["entries"], 3)

    def test_senses_are_carried_with_provenance(self):
        dataset, _ = _build(
            [_entry("e1", "x", ("pure",), label="src-a"), _entry("e2", "x", ("Pure.",), label="src-b")]
        )
        sense = dataset["lexemes"][0]["senses"][0]
        self.assertEqual(sense["entry_ids"], ["e1", "e2"])
        self.assertEqual({v["gloss"] for v in sense["variants"]}, {"pure", "Pure."})

    def test_invariants_pass_on_a_real_build(self):
        entries = [_entry("e1", "a"), _entry("e2", "a", label="src-b"), _entry("e3", "b")]
        dataset, _ = _build(entries)
        checks = check_invariants(dataset, {entry["id"] for entry in entries})
        self.assertTrue(all(check["ok"] for check in checks), checks)

    def test_missing_entry_is_detected_as_dropped(self):
        entries = [_entry("e1", "a"), _entry("e2", "b", label="src-b")]
        lexicon = _lexicon(entries)
        dropped_lexeme = lexicon["lexemes"].pop("b")
        dataset, diff = build_derived(lexicon, entries, _arabic_report())
        self.assertEqual(dropped_lexeme["entry_ids"], ["e2"])
        self.assertEqual(diff["summary"]["entries_dropped"], 1)
        self.assertEqual(diff["entry_accounting"]["dropped"], ["e2"])
        checks = {check["name"]: check for check in check_invariants(dataset, {"e1", "e2"})}
        self.assertFalse(checks["entry_ids_covered"]["ok"])
        self.assertIn("missing=1", checks["entry_ids_covered"]["detail"])

    def test_duplicate_entry_id_is_detected(self):
        entries = [_entry("e1", "a"), _entry("e2", "b", label="src-b")]
        dataset, _ = _build(entries)
        dataset["lexemes"][1]["entries"].append({"id": "e1", "headword": "a", "source": "src-a"})
        checks = {check["name"]: check for check in check_invariants(dataset, {"e1", "e2"})}
        self.assertFalse(checks["entry_ids_unique"]["ok"])

    def test_stray_sense_entry_id_is_detected(self):
        entries = [_entry("e1", "a")]
        dataset, _ = _build(entries)
        dataset["lexemes"][0]["senses"][0]["entry_ids"].append("e9")
        checks = {check["name"]: check for check in check_invariants(dataset, {"e1"})}
        self.assertFalse(checks["sense_entry_ids_belong_to_lexeme"]["ok"])

    def test_count_mismatch_is_detected(self):
        entries = [_entry("e1", "a")]
        dataset, _ = _build(entries)
        dataset["stats"]["entries"] = 2
        checks = {check["name"]: check for check in check_invariants(dataset, {"e1"})}
        self.assertFalse(checks["counts_reconcile"]["ok"])


class DeterminismTest(unittest.TestCase):
    def test_build_is_deterministic(self):
        entries = [
            _entry("e1", "tâhir", geez="ሀ", label=LESLAU),
            _entry("e2", "tāhir", geez="ለ", label=GEY_SINAN),
            _entry("e3", "bah", geez="በሕ", label=RITMA, pos="noun"),
            _entry("e4", "bah", geez="በህ", label="src-d", pos="verb"),
        ]
        first = json.dumps(_build(entries))
        second = json.dumps(_build(entries))
        self.assertEqual(first, second)


class RunTest(unittest.TestCase):
    def test_run_writes_both_artifacts_and_never_touches_the_source(self):
        entries = [
            _entry("e1", "ha", ("x",), geez="ሀ", label=LESLAU),
            _entry("e2", "ha", ("y",), geez="ሀ", label=GEY_SINAN, pos="noun"),
        ]
        lexicon = _lexicon(entries)
        arabic = _arabic_report(coverage={"mappable": 2, "high": 2, "low": 0})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset_path = root / "dataset.slim.json"
            dataset_path.write_text(json.dumps({"entries": entries}, ensure_ascii=False))
            before = hashlib.sha256(dataset_path.read_bytes()).hexdigest()

            lexicon_path = root / "lexicon_v1.json"
            lexicon_path.write_text(json.dumps(lexicon, ensure_ascii=False))
            arabic_path = root / "arabic_derivation.json"
            arabic_path.write_text(json.dumps(arabic, ensure_ascii=False))

            out = root / "derived" / "dataset_v2.json"
            diff_path = root / "writeback_diff.json"
            dataset, diff = run(
                lexicon_path, dataset_path, arabic_path, out, diff_path, maps_dir=root / "maps"
            )
            saved_dataset = json.loads(out.read_text())
            saved_diff = json.loads(diff_path.read_text())
            after = hashlib.sha256(dataset_path.read_bytes()).hexdigest()

        self.assertEqual(before, after)
        self.assertEqual(saved_dataset["schema_version"], "dataset.v2")
        self.assertEqual(saved_dataset["derived_from"]["source_dataset"], str(dataset_path))
        self.assertEqual(saved_diff["inputs"]["lexicon"], str(lexicon_path))
        self.assertTrue(saved_diff["invariants"]["ok"])
        self.assertEqual(saved_dataset["stats"], dataset["stats"])
        self.assertEqual(saved_diff["summary"]["entries_dropped"], 0)

    def test_run_refuses_to_write_when_an_entry_id_is_lost(self):
        entries = [_entry("e1", "a"), _entry("e2", "b", label="src-b")]
        lexicon = _lexicon(entries)
        lexicon["lexemes"].pop("b")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset_path = root / "dataset.slim.json"
            dataset_path.write_text(json.dumps({"entries": entries}))
            lexicon_path = root / "lexicon_v1.json"
            lexicon_path.write_text(json.dumps(lexicon))
            arabic_path = root / "arabic_derivation.json"
            arabic_path.write_text(json.dumps(_arabic_report()))
            out = root / "dataset_v2.json"
            diff_path = root / "diff.json"
            with self.assertRaises(RuntimeError):
                run(lexicon_path, dataset_path, arabic_path, out, diff_path, maps_dir=root / "maps")
            self.assertFalse(out.exists())
            self.assertFalse(diff_path.exists())


if __name__ == "__main__":
    unittest.main()
