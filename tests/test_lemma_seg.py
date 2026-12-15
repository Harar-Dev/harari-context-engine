"""Tests for segmentation-evidence lemmatization (stdlib unittest).

Every fixture is inline: the module only needs a few lexemes, an affix
inventory and a handful of tokens, so these tests never read the 42 MB
lexicon or the corpus.
"""
from __future__ import annotations

import unittest

from harari_ctx.concordance import LexemeIndex
from harari_ctx.lemma_seg import (
    analyze_token,
    build_lemma_seg,
    homograph_risk,
    inventory_from_report,
    link_relation,
    merge_links,
    relation_candidates,
    resolve_base,
)
from harari_ctx.segmentation import Segmenter


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _lexeme(key: str, geez: str | None = None, latin: str | None = None) -> dict:
    scripts: dict[str, list[dict]] = {}
    if latin:
        scripts["latin"] = [{"form": latin, "count": 1}]
    if geez:
        scripts["geez"] = [{"form": geez, "count": 1}]
    return {"headwords": [key], "scripts": scripts}


LEXICON = {
    "hara": _lexeme("hara", geez="ሀራ", latin="hara"),
    "mosa": _lexeme("mosa", geez="ሞሻ", latin="mosa"),
    "betti": _lexeme("betti", geez="ቤት"),
    "rabe": _lexeme("rabe", geez="ራቤ"),
    "saga": _lexeme("saga", geez="ሰጣ"),
    "saga-b": _lexeme("saga-b", geez="ሰጣ"),
}


def _affix(
    form: str,
    kind: str = "suffix",
    script: str = "geez",
    confidence: str = "high",
    gloss: str = "no grammar label; productive by corpus recurrence",
    hint: str | None = None,
    base_types: int = 10,
    parts: list[str] | None = None,
    evidence: list[dict] | None = None,
) -> dict:
    return {
        "id": f"{kind[:3]}-{script}-{form}",
        "kind": kind,
        "script": script,
        "form": form,
        "latin_hint": hint if hint is not None else form,
        "gloss": gloss,
        "confidence": confidence,
        "usable_as_rule": confidence != "low",
        "grammar_link": None,
        "standalone_lexemes": [],
        "parts": parts or [],
        "evidence": evidence
        or [{"kind": "corpus_recurrence", "detail": "fixture", "counts": {}}],
        "stats": {
            "tokens": 10,
            "base_types": base_types,
            "attested_base_types": base_types,
            "attested_share": 1.0,
            "top_base_share": 0.1,
            "top_bases": [],
        },
    }


AFFIXES = [
    _affix("ቤ", hint="be"),
    _affix("ች", gloss="plural suffix on nouns and pronouns", hint="ch"),
    _affix("ያች", gloss="plural allomorph after a vowel", hint="yach"),
    _affix("ማ", gloss="converb marker ('and then', same subject)", hint="ma"),
    _affix("ም", gloss="negative suffix (-m)", hint="m"),
    _affix("ው", hint="w"),
    _affix("ቲ", hint="ti"),
    _affix("ዚ", kind="prefix", hint="zi"),
    _affix("አል", kind="prefix", gloss="negative prefix (al-...-m circumfix)", hint="al"),
    _affix("ሽ", confidence="low", hint="sh"),
]

SEGMENTATION = {"affix_inventory": {"affixes": AFFIXES}}

SOURCES = [
    (
        "test",
        [
            "ሀራቤ",
            "ሀራያች",
            "ዚሀራ",
            "አልሀራ",
            "ሀራማ",
            "ሀራም",
            "ሞሻች",
            "ሀራው",
            "ሀራሽ",
            "ሀራላ",
            "ሰጣቤ",
        ],
    )
]

EXISTING = [
    {
        "entry_id": "har:dup",
        "headword": "ሀራቤ",
        "base_headword": "hara",
        "base_id": "hara",
        "relation": "other",
        "evidence": "fixture",
        "confidence": "medium",
    }
]

COUNTS = {"hara": 10, "mosa": 10}


def _by_key(report: dict) -> dict:
    inventory = inventory_from_report(report)
    return {(a.kind, a.script, a.form): a for a in inventory.affixes}


# ---------------------------------------------------------------------------
# Relation of an affix / a chain
# ---------------------------------------------------------------------------


class RelationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.by_key = _by_key(SEGMENTATION)

    def _candidates(self, form: str, kind: str = "suffix") -> tuple[str, ...]:
        affix = self.by_key[(kind, "geez", form)]
        return relation_candidates(affix, self.by_key)

    def test_gloss_names_the_relation(self) -> None:
        self.assertEqual(self._candidates("ች"), ("plural",))
        self.assertEqual(self._candidates("ማ"), ("converb",))
        self.assertEqual(self._candidates("ም"), ("negative",))

    def test_form_hint_names_the_relation_when_the_gloss_is_empty(self) -> None:
        # ቤ / ዚ have no grammar label in the fixture, only their documented form.
        self.assertEqual(self._candidates("ቤ"), ("possessive",))
        self.assertEqual(self._candidates("ዚ", kind="prefix"), ("relative",))

    def test_unknown_affix_is_other(self) -> None:
        self.assertEqual(self._candidates("ቲ"), ("other",))

    def test_composite_inherits_its_parts(self) -> None:
        report = {
            "affix_inventory": {
                "affixes": [
                    _affix("ች", hint="ch"),
                    _affix("ቤ", hint="be"),
                    _affix("ችቤ", gloss="composite: ች + ቤ", hint="chbe", parts=["ች", "ቤ"]),
                ]
            }
        }
        by_key = _by_key(report)
        composite = by_key[("suffix", "geez", "ችቤ")]
        self.assertEqual(relation_candidates(composite, by_key), ("plural", "possessive"))

    def test_chain_relation_uses_the_documented_priority(self) -> None:
        plural = self.by_key[("suffix", "geez", "ች")]
        negative = self.by_key[("suffix", "geez", "ም")]
        relation, candidates = link_relation([plural, negative], self.by_key)
        self.assertEqual(relation, "negative")
        self.assertEqual(candidates, ("plural", "negative"))

    def test_homograph_risk_flags_only_unlabelled_one_letter_morphs(self) -> None:
        self.assertTrue(homograph_risk(self.by_key[("suffix", "geez", "ው")], self.by_key))
        self.assertFalse(homograph_risk(self.by_key[("suffix", "geez", "ቤ")], self.by_key))
        self.assertFalse(homograph_risk(self.by_key[("suffix", "geez", "ም")], self.by_key))


# ---------------------------------------------------------------------------
# Segmentation of one token and base resolution
# ---------------------------------------------------------------------------


class AnalyzeTokenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.inventory = inventory_from_report(SEGMENTATION)
        self.index = LexemeIndex(LEXICON)
        self.segmenter = Segmenter(frozenset(self.index.exact), self.inventory)

    def test_longest_base_wins(self) -> None:
        index = LexemeIndex({**LEXICON, "harabe": _lexeme("harabe", geez="ሀራቤ")})
        segmenter = Segmenter(frozenset(index.exact), self.inventory)
        analyses = analyze_token("ሀራቤ", segmenter)
        self.assertEqual(analyses[0][0].base, "ሀራቤ")
        self.assertEqual(analyses[0][0].parts, ())

    def test_two_bases_of_the_same_length_are_both_returned(self) -> None:
        report = {
            "affix_inventory": {
                "affixes": [
                    _affix("ቤ", hint="be"),
                    _affix("ሀ", kind="prefix", hint="ha", base_types=10),
                ]
            }
        }
        segmenter = Segmenter(frozenset(self.index.exact), inventory_from_report(report))
        analyses = analyze_token("ሀራቤ", segmenter)
        self.assertEqual({analysis.base for analysis, _rank in analyses}, {"ሀራ", "ራቤ"})

    def test_no_known_affix_means_no_analysis(self) -> None:
        self.assertEqual(analyze_token("ሀራላ", self.segmenter), [])

    def test_resolve_base_prefers_the_direct_key(self) -> None:
        self.assertEqual(resolve_base("hara", self.index), ("hara", ("hara",)))

    def test_resolve_base_accepts_one_candidate(self) -> None:
        self.assertEqual(resolve_base("ሀራ", self.index), ("hara", ("hara",)))

    def test_resolve_base_refuses_a_homograph(self) -> None:
        base_id, candidates = resolve_base("ሰጣ", self.index)
        self.assertIsNone(base_id)
        self.assertEqual(candidates, ("saga", "saga-b"))


# ---------------------------------------------------------------------------
# Merge with curated links
# ---------------------------------------------------------------------------


class MergeTest(unittest.TestCase):
    def test_duplicate_is_skipped_and_conflict_is_reported(self) -> None:
        existing = [
            {"headword": "ሀራቤ", "base_id": "hara"},
            {"headword": "ሞሻች", "base_id": "other"},
        ]
        new = [
            {"surface": "ሀራቤ", "base_id": "hara", "token_count": 5},
            {"surface": "ሞሻች", "base_id": "mosa", "token_count": 4},
            {"surface": "ሀራያች", "base_id": "hara", "token_count": 3},
        ]
        merged, conflicts, surface_bases = merge_links(existing, new)
        self.assertEqual([link["surface"] for link in merged], ["ሀራያች"])
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["new_base_id"], "mosa")
        self.assertEqual(conflicts[0]["existing_base_ids"], ["other"])
        self.assertEqual(surface_bases["ሀራቤ"], {"hara"})

    def test_existing_records_are_not_modified(self) -> None:
        existing = [{"headword": "x", "base_id": "b", "confidence": "high"}]
        snapshot = [dict(record) for record in existing]
        merge_links(existing, [{"surface": "x", "base_id": "b", "token_count": 1}])
        self.assertEqual(existing, snapshot)


# ---------------------------------------------------------------------------
# The whole pipeline on inline data
# ---------------------------------------------------------------------------


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self.links, self.report = build_lemma_seg(
            lexemes=LEXICON,
            existing_links=EXISTING,
            segmentation=SEGMENTATION,
            sources=SOURCES,
            concordance_counts=COUNTS,
        )
        self.new = self.links[1:]

    def test_every_base_is_a_lexicon_lexeme(self) -> None:
        for link in self.new:
            self.assertIn(link["base_id"], LEXICON)

    def test_links_have_the_required_fields(self) -> None:
        for link in self.new:
            for field in ("surface", "base_headword", "base_id", "affixes", "relation", "evidence", "confidence"):
                self.assertIn(field, link)

    def test_suffix_and_prefix_links(self) -> None:
        by_surface = {link["surface"]: link for link in self.new}
        self.assertEqual(by_surface["ሀራያች"]["base_id"], "hara")
        self.assertEqual(by_surface["ሀራያች"]["relation"], "plural")
        self.assertEqual(by_surface["ዚሀራ"]["relation"], "relative")
        self.assertEqual(by_surface["አልሀራ"]["relation"], "negative")
        self.assertEqual(by_surface["ሀራማ"]["relation"], "converb")
        self.assertEqual(by_surface["ሞሻች"]["relation"], "plural")

    def test_relations_are_counted(self) -> None:
        self.assertEqual(
            self.report["new_links_by_relation"],
            {"converb": 1, "negative": 2, "other": 1, "plural": 2, "relative": 1},
        )

    def test_summary_counts(self) -> None:
        summary = self.report["summary"]
        self.assertEqual(summary["existing_links"], 1)
        self.assertEqual(summary["new_links"], 7)
        self.assertEqual(summary["merged_links"], 8)
        self.assertEqual(summary["tokens_explained"], 7)
        self.assertEqual(summary["ambiguous_types"], 1)
        self.assertEqual(summary["unsegmented_types"], 2)  # ሀራሽ (low affix), ሀራላ (no affix)

    def test_existing_pair_appears_once(self) -> None:
        pairs = [(link.get("headword") or link.get("surface"), link["base_id"]) for link in self.links]
        self.assertEqual(pairs.count(("ሀራቤ", "hara")), 1)

    def test_homograph_affix_is_suspicious_and_medium(self) -> None:
        by_surface = {link["surface"]: link for link in self.new}
        self.assertEqual(by_surface["ሀራው"]["confidence"], "medium")
        flagged = {item["surface"] for item in self.report["suspicious"]["examples"]}
        self.assertIn("ሀራው", flagged)

    def test_rare_base_is_suspicious(self) -> None:
        links, report = build_lemma_seg(
            lexemes=LEXICON,
            existing_links=[],
            segmentation=SEGMENTATION,
            sources=[("test", ["ሀራቤ"])],
            concordance_counts={},  # hara is unattested here
        )
        self.assertEqual(len(links), 1)
        reasons = report["suspicious"]["examples"][0]["reasons"]
        self.assertIn("base attested rarely (0)", reasons)

    def test_ambiguous_base_produces_no_link(self) -> None:
        surfaces = {item["surface"] for item in self.report["ambiguous"]["examples"]}
        self.assertIn("ሰጣቤ", surfaces)
        self.assertNotIn("ሰጣቤ", {link["surface"] for link in self.new})

    def test_low_confidence_affix_is_not_a_rule(self) -> None:
        self.assertNotIn("ሀራሽ", {link["surface"] for link in self.new})


if __name__ == "__main__":
    unittest.main()
