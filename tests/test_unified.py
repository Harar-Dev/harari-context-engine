"""Unit tests for the unified lexicon (Phase 4), inline fixtures only.

Why hermetic: the real build reads a 31k-entry dataset and two artifacts; every
rule (clustering, verdict handling, canonical-gloss election, provenance,
script/POS conflict flags) is exercised here on hand-written entries so the
suite runs anywhere and pins the exact semantics of each stat.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.unified import (
    build_lexicon,
    canonical_script_form,
    load_verdicts,
    raw_gloss_key,
    run,
)


def _entry(
    entry_id: str,
    headword: str,
    definitions: list[str],
    *,
    label: str = "src-a",
    geez: str | None = None,
    arabic: str | None = None,
    pos: str | None = None,
    sense_pos: list[str | None] | None = None,
) -> dict:
    senses = []
    for i, definition in enumerate(definitions):
        sense = {"definition": definition}
        if sense_pos and i < len(sense_pos) and sense_pos[i]:
            sense["part_of_speech"] = sense_pos[i]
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


def _verdict(cluster_id: str, verdict: str, evidence: str = "fixture evidence") -> dict:
    return {"cluster_id": cluster_id, "verdict": verdict, "evidence": evidence}


class KeyingTest(unittest.TestCase):
    def test_headwords_join_through_normalize(self):
        doc = build_lexicon(
            [_entry("e1", "ṭāhir", ["pure"]), _entry("e2", "tahir", ["clean"], label="src-b")]
        )
        self.assertEqual(list(doc["lexemes"]), ["tahir"])
        self.assertEqual(doc["lexemes"]["tahir"]["headwords"], ["tahir", "ṭāhir"])
        self.assertEqual(doc["stats"]["lexemes"], 1)
        self.assertEqual(doc["stats"]["unified_senses"], 2)

    def test_empty_headword_is_not_a_lexeme(self):
        doc = build_lexicon([_entry("e1", "  ", ["x"]), _entry("e2", "ok", ["y"])])
        self.assertEqual(list(doc["lexemes"]), ["ok"])
        self.assertEqual(doc["stats"]["entries_without_headword"], 1)

    def test_source_falls_back_to_method(self):
        entry = {"id": "e1", "headword": "x", "senses": [{"definition": "y"}], "source": {"method": "vision"}}
        doc = build_lexicon([entry])
        self.assertEqual(doc["lexemes"]["x"]["sources"], ["vision"])


class SenseMergeTest(unittest.TestCase):
    def test_same_normalized_gloss_merges_with_provenance(self):
        doc = build_lexicon(
            [_entry("e1", "tahir", ["pure"]), _entry("e2", "ṭāhir", ["Pure."], label="src-b")]
        )
        senses = doc["lexemes"]["tahir"]["senses"]
        self.assertEqual(len(senses), 1)
        sense = senses[0]
        self.assertEqual(sense["sense_id"], "s1")
        self.assertEqual(sense["normalized_gloss"], "pure")
        self.assertEqual(sense["member_count"], 2)
        self.assertEqual(sense["sources"], ["src-a", "src-b"])
        self.assertEqual(sense["entry_ids"], ["e1", "e2"])
        variants = {v["gloss"]: v for v in sense["variants"]}
        self.assertEqual(variants["pure"]["entry_ids"], ["e1"])
        self.assertEqual(variants["Pure."]["entry_ids"], ["e2"])

    def test_different_normalized_glosses_stay_split(self):
        doc = build_lexicon([_entry("e1", "x", ["pure", "clean"])])
        self.assertEqual(len(doc["lexemes"]["x"]["senses"]), 2)
        self.assertEqual(doc["stats"]["clusters_merged"], 0)

    def test_unusable_definition_is_skipped(self):
        doc = build_lexicon([_entry("e1", "x", [" ", "the", "pure"])])
        self.assertEqual(len(doc["lexemes"]["x"]["senses"]), 1)
        self.assertEqual(doc["stats"]["sense_records"], 1)
        self.assertEqual(doc["stats"]["sense_records_skipped"], 2)


class CanonicalGlossTest(unittest.TestCase):
    def test_most_frequent_exact_wording_wins(self):
        doc = build_lexicon(
            [
                _entry("e1", "x", ["pure"]),
                _entry("e2", "x", ["pure"], label="src-b"),
                _entry("e3", "x", ["Pure."], label="src-c"),
            ]
        )
        self.assertEqual(doc["lexemes"]["x"]["senses"][0]["canonical_gloss"], "pure")

    def test_tie_goes_to_most_sources_then_shortest(self):
        doc = build_lexicon(
            [
                _entry("e1", "x", ["the pure"]),
                _entry("e2", "x", ["pure"], label="src-b"),
            ]
        )
        self.assertEqual(doc["lexemes"]["x"]["senses"][0]["canonical_gloss"], "pure")

    def test_source_tie_break_beats_length(self):
        doc = build_lexicon(
            [
                _entry("e1", "x", ["pure"], label="src-a"),
                _entry("e2", "x", ["pure"], label="src-a"),
                _entry("e3", "x", ["the pure"], label="src-b"),
                _entry("e4", "x", ["the pure"], label="src-c"),
            ]
        )
        self.assertEqual(
            doc["lexemes"]["x"]["senses"][0]["canonical_gloss"], "the pure"
        )


class VerdictTest(unittest.TestCase):
    def _cluster_entries(self):
        return [
            _entry("e1", "x", ["the pure"]),
            _entry("e2", "x", ["pure"], label="src-b"),
        ]

    def test_merge_verdict_is_recorded(self):
        doc = build_lexicon(
            self._cluster_entries(),
            {("x", "pure"): _verdict("c001", "MERGE", "both gloss pure")},
        )
        sense = doc["lexemes"]["x"]["senses"][0]
        self.assertEqual(sense["adjudication"]["verdict"], "MERGE")
        self.assertEqual(sense["adjudication"]["cluster_id"], "c001")
        self.assertEqual(sense["adjudication"]["evidence"], "both gloss pure")
        self.assertEqual(doc["stats"]["adjudicated_merges"], 1)
        self.assertEqual(doc["stats"]["adjudicated_clusters"], 1)

    def test_split_verdict_separates_wordings(self):
        doc = build_lexicon(
            self._cluster_entries(),
            {("x", "pure"): _verdict("c002", "SPLIT")},
        )
        senses = doc["lexemes"]["x"]["senses"]
        self.assertEqual(len(senses), 2)
        self.assertEqual({s["member_count"] for s in senses}, {1})
        self.assertTrue(all(s["adjudication"]["verdict"] == "SPLIT" for s in senses))
        self.assertEqual(doc["stats"]["adjudicated_splits"], 1)
        self.assertEqual(doc["stats"]["clusters_merged"], 0)

    def test_keep_verdict_leaves_cluster_whole(self):
        doc = build_lexicon(
            self._cluster_entries(),
            {("x", "pure"): _verdict("c003", "KEEP")},
        )
        senses = doc["lexemes"]["x"]["senses"]
        self.assertEqual(len(senses), 1)
        self.assertEqual(senses[0]["adjudication"]["verdict"], "KEEP")
        self.assertEqual(doc["stats"]["adjudicated_keeps"], 1)

    def test_unmatched_verdict_becomes_a_problem(self):
        doc = build_lexicon(
            [_entry("e1", "x", ["pure"])],
            {("nope", "nothing"): _verdict("c009", "MERGE")},
        )
        self.assertEqual(doc["stats"]["adjudicated_clusters"], 0)
        self.assertEqual(doc["stats"]["adjudication_unmatched"], 1)
        self.assertEqual(len(doc["problems"]), 1)
        self.assertIn("nope", doc["problems"][0])

    def test_load_verdicts_rejects_unknown_verdict_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"verdicts": [{"lexeme": "x", "normalized_gloss": "y", "verdict": "MAYBE"}]}))
            with self.assertRaises(ValueError):
                load_verdicts(bad)
            dup = Path(tmp) / "dup.json"
            dup.write_text(
                json.dumps(
                    {
                        "verdicts": [
                            {"lexeme": "x", "normalized_gloss": "y", "verdict": "MERGE", "evidence": "a"},
                            {"lexeme": "x", "normalized_gloss": "y", "verdict": "MERGE", "evidence": "b"},
                        ]
                    }
                )
            )
            with self.assertRaises(ValueError):
                load_verdicts(dup)

    def test_raw_gloss_key_keeps_articles(self):
        self.assertNotEqual(raw_gloss_key("the pure"), raw_gloss_key("pure"))
        self.assertEqual(raw_gloss_key("Pure!"), raw_gloss_key("pure"))


class PosConflictTest(unittest.TestCase):
    def test_entry_level_pos_conflict(self):
        doc = build_lexicon(
            [
                _entry("e1", "x", ["a"], pos="noun"),
                _entry("e2", "x", ["b"], pos="verb", label="src-b"),
            ]
        )
        record = doc["lexemes"]["x"]
        self.assertEqual(record["pos"], ["noun", "verb"])
        self.assertTrue(record["pos_conflict"])
        self.assertEqual(doc["stats"]["lexemes_with_pos_conflict"], 1)
        self.assertEqual(doc["stats"]["top_conflicts"]["pos"][0]["lexeme"], "x")

    def test_sense_level_pos_is_counted(self):
        doc = build_lexicon(
            [
                _entry("e1", "x", ["a"], sense_pos=["noun"]),
                _entry("e2", "x", ["b"], sense_pos=["verb"], label="src-b"),
            ]
        )
        self.assertEqual(doc["lexemes"]["x"]["pos"], ["noun", "verb"])
        self.assertTrue(doc["lexemes"]["x"]["pos_conflict"])

    def test_same_pos_is_not_a_conflict(self):
        doc = build_lexicon(
            [_entry("e1", "x", ["a"], pos="noun"), _entry("e2", "x", ["b"], pos="Noun", label="src-b")]
        )
        self.assertEqual(doc["lexemes"]["x"]["pos"], ["noun"])
        self.assertFalse(doc["lexemes"]["x"]["pos_conflict"])


class ScriptConflictTest(unittest.TestCase):
    def test_geez_disagreement_is_a_conflict(self):
        doc = build_lexicon(
            [
                _entry("e1", "bah", ["a"], geez="በሕ"),
                _entry("e2", "bah", ["b"], geez="በህ", label="src-b"),
            ]
        )
        record = doc["lexemes"]["bah"]
        self.assertTrue(record["script_conflict"])
        self.assertEqual(len(record["scripts"]["geez"]), 2)
        self.assertEqual(doc["stats"]["lexemes_with_script_conflict"], 1)
        self.assertEqual(doc["stats"]["lexemes_with_geez_conflict"], 1)
        self.assertEqual(doc["stats"]["top_conflicts"]["script"][0]["lexeme"], "bah")

    def test_arabic_disagreement_is_a_conflict(self):
        doc = build_lexicon(
            [
                _entry("e1", "bah", ["a"], arabic="باح"),
                _entry("e2", "bah", ["b"], arabic="باه", label="src-b"),
            ]
        )
        self.assertTrue(doc["lexemes"]["bah"]["script_conflict"])
        self.assertEqual(doc["stats"]["lexemes_with_arabic_conflict"], 1)

    def test_latin_spelling_variants_are_not_a_conflict(self):
        doc = build_lexicon(
            [_entry("e1", "ṭāhir", ["a"]), _entry("e2", "tahir", ["b"], label="src-b")]
        )
        record = doc["lexemes"]["tahir"]
        self.assertEqual(len(record["scripts"]["latin"]), 2)
        self.assertFalse(record["script_conflict"])

    def test_same_form_with_noise_is_one_form(self):
        doc = build_lexicon(
            [
                _entry("e1", "bah", ["a"], geez="በሕ"),
                _entry("e2", "bah", ["b"], geez=" በሕ ", label="src-b"),
            ]
        )
        self.assertEqual(len(doc["lexemes"]["bah"]["scripts"]["geez"]), 1)
        self.assertFalse(doc["lexemes"]["bah"]["script_conflict"])

    def test_unusable_script_field_is_dropped_and_counted(self):
        doc = build_lexicon([_entry("e1", "a", ["x"], geez="ā")])
        self.assertEqual(doc["lexemes"]["a"]["scripts"]["geez"], [])
        self.assertEqual(doc["stats"]["script_forms_dropped"]["geez"], 1)

    def test_canonical_script_form_keeps_only_letters(self):
        # bracketed variants are dropped, word boundaries inside a form survive
        self.assertEqual(canonical_script_form("ሉቁጥ (ሙጀንነስ)", "geez"), "ሉቁጥ")
        self.assertEqual(canonical_script_form("ቤ ሁሉፍ", "geez"), "ቤ ሁሉፍ")
        # comma/slash alternatives keep the first variant
        self.assertEqual(canonical_script_form("ላቃ , ላቂ ኻና", "geez"), "ላቃ")
        self.assertEqual(canonical_script_form("بــاه", "arabic"), "باه")
        self.assertEqual(canonical_script_form("ā", "geez"), "")


class EntryAccountingTest(unittest.TestCase):
    def test_entry_without_usable_sense_is_counted_and_kept(self):
        doc = build_lexicon([_entry("e1", "x", [" "]), _entry("e2", "y", ["ok"])])
        self.assertEqual(doc["stats"]["entries_without_senses"], 1)
        self.assertEqual(doc["lexemes"]["x"]["senses"], [])
        self.assertEqual(doc["lexemes"]["x"]["entry_ids"], ["e1"])

    def test_empty_sense_list_is_counted_separately(self):
        doc = build_lexicon([_entry("e1", "x", [])])
        self.assertEqual(doc["stats"]["entries_with_empty_sense_list"], 1)
        self.assertEqual(doc["stats"]["entries_without_senses"], 1)


class StatsTest(unittest.TestCase):
    def _entries(self):
        return [
            _entry("e1", "a", ["x", "y"]),
            _entry("e2", "a", ["X."], label="src-b"),
            _entry("e3", "b", ["x"], label="src-c"),
            _entry("e4", "c", [" "], label="src-d"),
        ]

    def test_counts_are_derivable(self):
        doc = build_lexicon(self._entries())
        stats = doc["stats"]
        self.assertEqual(stats["entries"], 4)
        self.assertEqual(stats["lexemes"], 3)
        # x, y, X. and x -> four records; X. normalizes to x
        self.assertEqual(stats["sense_records"], 4)
        self.assertEqual(stats["normalized_clusters"], 3)
        self.assertEqual(stats["unified_senses"], 3)
        self.assertEqual(stats["clusters_merged"], 1)
        self.assertEqual(stats["sense_records_merged"], 1)
        self.assertEqual(stats["entries_without_senses"], 1)

    def test_build_is_deterministic(self):
        self.assertEqual(
            json.dumps(build_lexicon(self._entries())),
            json.dumps(build_lexicon(self._entries())),
        )


class RunTest(unittest.TestCase):
    def test_run_writes_lexicon_v1_json(self):
        entries = [
            _entry("e1", "bah", ["pure"], geez="በሕ", pos="noun"),
            _entry("e2", "bah", ["Pure."], geez="በህ", pos="verb", label="src-b"),
        ]
        adjudication = {
            "generated_by": "harari_ctx.adjudicate",
            "verdicts": [
                {
                    "cluster_id": "c001",
                    "lexeme": "bah",
                    "normalized_gloss": "pure",
                    "verdict": "MERGE",
                    "evidence": "fixture",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "dataset.slim.json"
            dataset.write_text(json.dumps({"entries": entries}))
            adjudication_path = Path(tmp) / "sense_adjudication.json"
            adjudication_path.write_text(json.dumps(adjudication))
            out = Path(tmp) / "results" / "lexicon_v1.json"
            doc = run(dataset, adjudication_path, out)
            saved = json.loads(out.read_text())

        self.assertEqual(saved["stats"], doc["stats"])
        self.assertEqual(saved["dataset"], str(dataset))
        self.assertEqual(saved["adjudication_source"], str(adjudication_path))
        self.assertEqual(saved["schema_version"], "lexicon.v1")
        self.assertEqual(saved["stats"]["adjudicated_merges"], 1)
        self.assertEqual(saved["stats"]["lexemes_with_pos_conflict"], 1)
        self.assertEqual(saved["stats"]["lexemes_with_script_conflict"], 1)


if __name__ == "__main__":
    unittest.main()
