"""Inline fixtures for the lexicon v2 merge criteria and invariants.

No dataset is loaded: every test builds the smallest record that exercises
one rule, so a failure names the rule rather than a row of the corpus.
"""
from __future__ import annotations

import unittest

from harari_ctx.lexicon_v2 import (
    build,
    check_invariants,
    decide_proposal,
    elect_pos,
    elect_survivor,
    notation_only,
    pos_compatible,
)


def lexeme(key, *, pos=None, tags=(), entries=1, sources=None, headword=None, gloss="thing"):
    sources = sources if sources is not None else [f"src-{key}"]
    return {
        "lexeme": key,
        "headword": headword if headword is not None else key,
        "headwords": [headword if headword is not None else key],
        "entry_count": entries,
        "entries": [
            {"id": f"{key}-e{i}", "headword": headword or key, "source": sources[i % len(sources)]}
            for i in range(entries)
        ],
        "sources": sources,
        "pos": pos,
        "pos_candidates": [{"tag": tag, "entries": 1} for tag in tags],
        "script_conflict": False,
        "scripts": {"latin": [], "geez": [], "arabic": []},
        "senses": [
            {
                "sense_id": "s1",
                "canonical_gloss": gloss,
                "normalized_gloss": gloss,
                "member_count": entries,
                "sources": sources,
                "entry_ids": [f"{key}-e{i}" for i in range(entries)],
                "variants": [
                    {
                        "gloss": gloss,
                        "count": entries,
                        "sources": sources,
                        "entry_ids": [f"{key}-e{i}" for i in range(entries)],
                    }
                ],
            }
        ],
    }


def cluster(cid, members, *, verdict="true_duplicate", causes=("E1:apostrophe",), length=0, conflicts=None, veto=False, gloss="connected"):
    return {
        "cluster_id": cid,
        "level": "E1",
        "members": [{"lexeme": m["lexeme"], "headword": m["headword"]} for m in members],
        "evidence": {
            "join_causes": {cause: 1 for cause in causes},
            "phonemic_conflicts": conflicts or {},
            "pairs_with_length_difference": length,
            "phonemic_veto": veto,
            "veto_reasons": ["unlicensed_join_level"] if veto else [],
            "gloss_state": gloss,
        },
        "verdict": verdict,
    }


def proposal(cid, headwords):
    return {"cluster_id": cid, "level": "E1", "headwords": headwords}


class MergeCriteriaTest(unittest.TestCase):
    def decide(self, members, **cluster_kw):
        lexemes = {m["lexeme"]: m for m in members}
        return decide_proposal(
            proposal("c1", [m["headword"] for m in members]),
            cluster("c1", members, **cluster_kw),
            lexemes,
        )

    def test_apostrophe_notation_with_agreeing_pos_is_applied(self):
        a = lexeme("aba", pos="noun")
        b = lexeme("ab'a", pos="noun")
        decision = self.decide([a, b], causes=("E1:apostrophe",))
        self.assertTrue(decision["apply"], decision["reasons"])

    def test_hyphen_notation_is_applied(self):
        a = lexeme("kafata", pos="verb", entries=2)
        b = lexeme("kafata-", pos="verb")
        decision = self.decide([a, b], causes=("E3:hyphen",))
        self.assertTrue(decision["apply"], decision["reasons"])

    def test_homograph_is_never_merged(self):
        a = lexeme("ala", pos="noun")
        b = lexeme("alla", pos="noun")
        decision = self.decide([a, b], verdict="homograph", causes=("E3:gemination-or-other",))
        self.assertFalse(decision["apply"])
        self.assertTrue(any("homograph" in r for r in decision["reasons"]))

    def test_gemination_is_not_notation(self):
        a = lexeme("ala", pos="noun")
        b = lexeme("alla", pos="noun")
        decision = self.decide([a, b], causes=("E3:gemination-or-other",))
        self.assertFalse(decision["apply"])

    def test_vowel_length_is_refused_because_it_is_phonemic(self):
        a = lexeme("qura", pos="noun")
        b = lexeme("qura'", pos="noun")
        decision = self.decide([a, b], length=1)
        self.assertFalse(decision["apply"])
        self.assertTrue(any("vowel length" in r for r in decision["reasons"]))

    def test_disjoint_pos_refuses_the_merge(self):
        a = lexeme("-m", pos="suffix")
        b = lexeme("m", pos="particle")
        decision = self.decide([a, b], causes=("E3:hyphen",))
        self.assertFalse(decision["apply"])
        self.assertTrue(any("POS conflict" in r for r in decision["reasons"]))

    def test_pos_subset_is_compatible(self):
        self.assertTrue(pos_compatible({"noun"}, {"noun", "verb"}))
        self.assertTrue(pos_compatible(set(), {"noun"}))
        self.assertFalse(pos_compatible({"noun"}, {"verb"}))

    def test_missing_pos_does_not_block_a_merge(self):
        a = lexeme("ax", pos=None)
        b = lexeme("ax'", pos="adjective")
        decision = self.decide([a, b])
        self.assertTrue(decision["apply"], decision["reasons"])

    def test_notation_only_rejects_a_veto(self):
        ok, reasons = notation_only(
            {
                "join_causes": {"E1:apostrophe": 1},
                "phonemic_veto": True,
                "veto_reasons": ["unlicensed_join_level"],
            }
        )
        self.assertFalse(ok)
        self.assertTrue(reasons)


class SurvivorTest(unittest.TestCase):
    def test_most_entries_wins(self):
        a = lexeme("a", entries=1)
        b = lexeme("b", entries=3)
        survivor, reason = elect_survivor([a, b])
        self.assertEqual(survivor["lexeme"], "b")
        self.assertIn("most entries", reason)

    def test_most_sources_breaks_an_entry_tie(self):
        a = lexeme("a", entries=2, sources=["s1", "s2"])
        b = lexeme("b", entries=2, sources=["s1"])
        survivor, reason = elect_survivor([a, b])
        self.assertEqual(survivor["lexeme"], "a")
        self.assertIn("most sources", reason)

    def test_shortest_breaks_a_source_tie(self):
        a = lexeme("long-name", entries=1, sources=["s1"])
        b = lexeme("short", entries=1, sources=["s1"])
        survivor, reason = elect_survivor([a, b])
        self.assertEqual(survivor["lexeme"], "short")
        self.assertEqual(reason, "shortest spelling")

    def test_string_order_is_the_last_resort(self):
        a = lexeme("zz", entries=1, sources=["s1"])
        b = lexeme("aa", entries=1, sources=["s1"])
        survivor, reason = elect_survivor([a, b])
        self.assertEqual(survivor["lexeme"], "aa")
        self.assertEqual(reason, "string order")


class PosElectionTest(unittest.TestCase):
    def test_single_class(self):
        election = elect_pos({"noun"}, {"noun": 2})
        self.assertEqual(election["primary"], "noun")
        self.assertEqual(election["alternates"], [])
        self.assertEqual(election["basis"], "single")

    def test_majority_elects_primary_and_keeps_the_rest(self):
        election = elect_pos({"noun", "verb"}, {"noun": 2, "verb": 1})
        self.assertEqual(election["primary"], "noun")
        self.assertEqual(election["alternates"], ["verb"])
        self.assertEqual(election["basis"], "entry_majority")

    def test_tie_uses_taxonomy_order_but_keeps_both(self):
        election = elect_pos({"suffix", "particle"}, {"suffix": 1, "particle": 1})
        self.assertEqual(election["primary"], "particle")
        self.assertEqual(election["alternates"], ["suffix"])
        self.assertEqual(election["basis"], "taxonomy_tie")

    def test_no_pos(self):
        election = elect_pos(set())
        self.assertIsNone(election["primary"])
        self.assertEqual(election["alternates"], [])
        self.assertEqual(election["basis"], "none")


class InvariantsTest(unittest.TestCase):
    def artifact(self):
        survivor = lexeme("a", pos=["noun", "verb"], tags=("noun", "verb"), entries=2)
        survivor["merge"] = {"merged_from": ["b"]}
        return {
            "lexemes": {"a": survivor, "c": lexeme("c", pos="verb")},
            "merged": {"b": {"merged_into": "a", "pos": "noun"}},
        }

    def test_sound_artifact(self):
        result = check_invariants({"a", "b", "c"}, self.artifact(), entries_total=3)
        self.assertTrue(result["ok"], result["problems"])

    def test_missing_merged_id_is_reported(self):
        artifact = self.artifact()
        del artifact["merged"]["b"]
        result = check_invariants({"a", "b", "c"}, artifact, entries_total=3)
        self.assertFalse(result["ok"])
        self.assertTrue(any("merged_from b" in p for p in result["problems"]))

    def test_duplicate_entry_is_reported(self):
        artifact = self.artifact()
        artifact["lexemes"]["c"]["entries"].append({"id": "a-e0"})
        result = check_invariants({"a", "b", "c"}, artifact, entries_total=4)
        self.assertFalse(result["ok"])
        self.assertTrue(any("entry a-e0" in p for p in result["problems"]))

    def test_count_mismatch_is_reported(self):
        result = check_invariants({"a", "b", "c", "d"}, self.artifact(), entries_total=3)
        self.assertFalse(result["ok"])
        self.assertTrue(any("lexemes lost" in p for p in result["problems"]))


class BuildTest(unittest.TestCase):
    def fixtures(self):
        dataset = {
            "schema_version": "dataset.v2",
            "stats": {"entries": 3},
            "lexemes": [
                lexeme("a", pos="noun", tags=("noun",), gloss="dog"),
                lexeme("b", pos="noun", tags=("noun",), gloss="dog"),
                lexeme("c", pos="verb", tags=("verb",), gloss="run"),
            ],
        }
        v1 = {"schema_version": "lexicon.v1", "lexemes": {"a": {}, "b": {}, "c": {}}}
        dedupe = {
            "schema_version": "dedupe.v2",
            "clusters": [cluster("c1", dataset["lexemes"][:2])],
            "proposals": [proposal("c1", ["a", "b"])],
        }
        typos = {
            "schema_version": "gloss_typos.v1",
            "typos": [
                {
                    "token": "dgo",
                    "suggestion": "dog",
                    "distance": 1,
                    "references": ["a dgo barked"],
                    "entry_ids": ["a-e0"],
                }
            ],
        }
        return dataset, v1, dedupe, typos

    def test_build_merges_and_partitions_every_lexeme(self):
        dataset, v1, dedupe, typos = self.fixtures()
        artifact, diff = build(dataset, v1, dedupe, typos, None)
        self.assertTrue(artifact["invariants"]["ok"], artifact["invariants"]["problems"])
        self.assertEqual(set(artifact["lexemes"]), {"a", "c"})
        self.assertEqual(artifact["merged"]["b"]["merged_into"], "a")
        self.assertEqual(artifact["stats"]["merged_lexemes"], 1)
        self.assertEqual(artifact["stats"]["entries"], 3)
        self.assertEqual(len(diff["merges"]), 1)

    def test_typos_are_proposed_not_applied(self):
        dataset, v1, dedupe, typos = self.fixtures()
        artifact, diff = build(dataset, v1, dedupe, typos, None)
        self.assertEqual(artifact["lexemes"]["a"]["senses"][0]["canonical_gloss"], "dog")
        typo = diff["typo_proposals"][0]
        self.assertEqual(typo["original"], "dgo")
        self.assertEqual(typo["suggestion"], "dog")
        self.assertEqual(typo["context"], ["a dgo barked"])
        self.assertEqual(typo["entry_ids"], ["a-e0"])
        self.assertEqual(typo["lexemes"][0]["lexeme"], "a")


if __name__ == "__main__":
    unittest.main()
