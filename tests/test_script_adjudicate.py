"""Unit tests for harari_ctx.script_adjudicate using small inline fixtures.

Why inline: the real lexicon is 41MB and the real resources live outside the
repo, so the loader, pre-resolution, prompt, validator and retry loop are
exercised on hand-written fixtures and a fake completion function - no network
and no external files.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from harari_ctx.script_adjudicate import (
    ArabicDerivation,
    adjudicate,
    build_items,
    build_prompt,
    extract_json,
    load_conflicts,
    pre_resolve,
    run,
    skeleton,
    validate_choices,
)
from harari_ctx.scripts import ARAB_MAP_NAME, ETHI_MAP_NAME, build_mapping

# Small TECkit fixtures: "ba" and "h" are the only fully mappable words, which
# is enough to exercise the longest-match map pre-resolution for both scripts.
ETHI_MAP = "\n".join(
    [
        "; TECkit fixture",
        "U+0062 U+0061\t<>\tU+1260",
        "U+0062\t<>\tU+1265",
        "U+0068\t<>\tU+1210",
        "U+0067\t<>\tU+1308",
    ]
) + "\n"
ARAB_MAP = "\n".join(
    [
        "; TECkit fixture",
        "U+0068\t<>\tU+0647",
    ]
) + "\n"

# Four conflicting lexemes, each covering one decision path:
# ba  - Ge'ez resolved by the map, Arabic skeleton matches two candidates;
# xa  - nothing resolves, both scripts go to the model;
# ga  - one Ge'ez candidate, Arabic skeleton resolves through it;
# h   - both scripts resolved by their TECkit maps.
LEXICON = {
    "schema_version": "test",
    "stats": {"lexemes_with_script_conflict": 4},
    "lexemes": {
        "ba": {
            "headwords": ["ba"],
            "entry_ids": ["e1", "e2"],
            "script_conflict": True,
            "scripts": {
                "geez": [
                    {"form": "በ", "count": 2, "sources": ["srcA"], "entry_ids": ["e1"]},
                    {"form": "ብ", "count": 1, "sources": ["srcB"], "entry_ids": ["e2"]},
                ],
                "arabic": [
                    {"form": "با", "count": 2, "sources": ["srcA"], "entry_ids": ["e1"]},
                    {"form": "ب", "count": 1, "sources": ["srcB"], "entry_ids": ["e2"]},
                ],
            },
        },
        "ga": {
            "headwords": ["ga"],
            "entry_ids": ["e3"],
            "script_conflict": True,
            "scripts": {
                "geez": [
                    {"form": "ገ", "count": 1, "sources": ["srcA"], "entry_ids": ["e3"]},
                ],
                "arabic": [
                    {"form": "جا", "count": 1, "sources": ["srcA"], "entry_ids": ["e3"]},
                    {"form": "قا", "count": 1, "sources": ["srcB"], "entry_ids": ["e4"]},
                ],
            },
        },
        "h": {
            "headwords": ["h"],
            "entry_ids": ["e5", "e6"],
            "script_conflict": True,
            "scripts": {
                "geez": [
                    {"form": "ሀ", "count": 1, "sources": ["srcA"], "entry_ids": ["e5"]},
                    {"form": "ሐ", "count": 1, "sources": ["srcB"], "entry_ids": ["e6"]},
                ],
                "arabic": [
                    {"form": "ه", "count": 1, "sources": ["srcA"], "entry_ids": ["e5"]},
                    {"form": "ح", "count": 1, "sources": ["srcB"], "entry_ids": ["e6"]},
                ],
            },
        },
        "xa": {
            "headwords": ["xa"],
            "entry_ids": ["e7", "e8"],
            "script_conflict": True,
            "scripts": {
                "geez": [
                    {"form": "በ", "count": 1, "sources": ["srcA"], "entry_ids": ["e7"]},
                    {"form": "ብ", "count": 1, "sources": ["srcB"], "entry_ids": ["e8"]},
                ],
                "arabic": [
                    {"form": "كا", "count": 1, "sources": ["srcA"], "entry_ids": ["e7"]},
                    {"form": "با", "count": 1, "sources": ["srcB"], "entry_ids": ["e8"]},
                ],
            },
        },
        "quiet": {
            "headwords": ["quiet"],
            "script_conflict": False,
            "scripts": {"geez": [], "arabic": []},
        },
    },
}

DERIVATION = {
    "tables": {
        "geez_consonants": {
            "በ": {"total": 10, "correspondences": [{"arabic": "ب", "count": 10, "share": 0.99}]},
            "ገ": {"total": 10, "correspondences": [{"arabic": "ج", "count": 10, "share": 0.99}]},
            "ሀ": {"total": 10, "correspondences": [{"arabic": "ه", "count": 10, "share": 0.99}]},
            "ዘ": {"total": 5, "correspondences": [{"arabic": "ز", "count": 5, "share": 0.5}]},
        }
    }
}

GRAMMAR = {"meta": {"title": "test grammar"}, "pronouns": [{"form": "an", "gloss": "I"}]}

DATASET = [
    {"id": "e1", "headword": "ba", "headword_geez": "በ", "headword_arabic": "با",
     "senses": [{"definition": "father"}]},
    {"id": "e7", "headword": "xa", "headword_geez": "በ",
     "senses": [{"definition": "thing"}]},
]


def _write_fixtures(root: Path) -> dict:
    maps = root / "maps"
    maps.mkdir()
    (maps / ETHI_MAP_NAME).write_text(ETHI_MAP, encoding="utf-8")
    (maps / ARAB_MAP_NAME).write_text(ARAB_MAP, encoding="utf-8")
    files = {
        "lexicon": root / "lexicon.json",
        "dataset": root / "dataset.json",
        "derivation": root / "derivation.json",
        "grammar": root / "grammar.json",
    }
    files["lexicon"].write_text(json.dumps(LEXICON, ensure_ascii=False), encoding="utf-8")
    files["dataset"].write_text(json.dumps({"entries": DATASET}, ensure_ascii=False), encoding="utf-8")
    files["derivation"].write_text(json.dumps(DERIVATION, ensure_ascii=False), encoding="utf-8")
    files["grammar"].write_text(json.dumps(GRAMMAR, ensure_ascii=False), encoding="utf-8")
    files["maps"] = maps
    return files


def _mapping(maps_dir: Path):
    return build_mapping(maps_dir / ETHI_MAP_NAME, maps_dir / ARAB_MAP_NAME)[0]


class _TempMaps:
    """Context manager giving a configured ScriptMapping inside a temp dir."""

    def __enter__(self):
        self._td = tempfile.TemporaryDirectory()
        root = Path(self._td.name)
        maps = root / "maps"
        maps.mkdir()
        (maps / ETHI_MAP_NAME).write_text(ETHI_MAP, encoding="utf-8")
        (maps / ARAB_MAP_NAME).write_text(ARAB_MAP, encoding="utf-8")
        return _mapping(maps)

    def __exit__(self, *exc):
        self._td.cleanup()


def _mapping_in_tempdir():
    return _TempMaps()


def load_conflicts_ok():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "lexicon.json"
        path.write_text(json.dumps(LEXICON, ensure_ascii=False), encoding="utf-8")
        return load_conflicts(path)


class LoadTests(unittest.TestCase):
    def test_keeps_only_conflicting_lexemes_with_all_candidates(self):
        conflicts = load_conflicts_ok()
        self.assertEqual([c["lexeme"] for c in conflicts], ["ba", "ga", "h", "xa"])
        ba = conflicts[0]
        self.assertEqual(ba["headwords"], ["ba"])
        self.assertEqual(
            [c["form"] for c in ba["scripts"]["geez"]], ["በ", "ብ"]
        )
        self.assertEqual(ba["scripts"]["geez"][0]["count"], 2)
        self.assertEqual(ba["scripts"]["geez"][0]["sources"], ["srcA"])
        self.assertEqual(ba["scripts"]["geez"][0]["entry_ids"], ["e1"])

    def test_stats_mismatch_is_an_error(self):
        bad = dict(LEXICON, stats={"lexemes_with_script_conflict": 99})
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "lexicon.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_conflicts(path)


class PreResolveTests(unittest.TestCase):
    def test_map_and_skeleton_decisions(self):
        with _mapping_in_tempdir() as mapping:
            conflicts = load_conflicts_ok()
            resolved = pre_resolve(conflicts, mapping, ArabicDerivation(DERIVATION["tables"]))
        by_name = {c["lexeme"]: c for c in resolved}

        ba = by_name["ba"]["scripts"]
        self.assertEqual(ba["geez"]["chosen"], "በ")
        self.assertEqual(ba["geez"]["method"], "map")
        self.assertEqual(ba["geez"]["confidence"], "high")
        # Both Arabic candidates share the consonant skeleton, so no guess.
        self.assertIsNone(ba["arabic"]["chosen"])
        self.assertEqual(ba["arabic"]["method"], "unresolved")

        ga = by_name["ga"]["scripts"]
        self.assertEqual(ga["geez"]["confidence"], "single")
        self.assertEqual(ga["arabic"]["chosen"], "جا")
        self.assertEqual(ga["arabic"]["confidence"], "medium")

        h = by_name["h"]["scripts"]
        self.assertEqual(h["geez"]["chosen"], "ሐ")  # U+1210 in the map fixture
        self.assertEqual(h["arabic"]["chosen"], "ه")

        xa = by_name["xa"]["scripts"]
        self.assertIsNone(xa["geez"]["chosen"])
        self.assertIsNone(xa["arabic"]["chosen"])

    def test_skeleton_drops_matres_lectionis(self):
        self.assertEqual(skeleton("داليل"), skeleton("دالل"))
        self.assertEqual(skeleton("با"), "ب")

    def test_low_share_consonance_is_not_deterministic(self):
        derivation = ArabicDerivation(DERIVATION["tables"])
        self.assertIsNone(derivation.consonant_skeleton("ዘ"))  # share 0.5 < 0.85
        self.assertEqual(derivation.consonant_skeleton("ገ"), "ج")


class ItemTests(unittest.TestCase):
    def test_only_ambiguous_slots_become_items(self):
        with _mapping_in_tempdir() as mapping:
            resolved = pre_resolve(
                load_conflicts_ok(), mapping, ArabicDerivation(DERIVATION["tables"])
            )
        items = build_items(resolved)
        self.assertEqual(
            [(i["lexeme"], i["script"]) for i in items],
            [("ba", "arabic"), ("xa", "geez"), ("xa", "arabic")],
        )
        self.assertEqual([i["id"] for i in items], ["s0001", "s0002", "s0003"])
        self.assertEqual(items[0]["candidates"], ["با", "ب"])
        self.assertEqual(items[0]["counts"], [2, 1])
        self.assertEqual(items[0]["geez_fixed"], "በ")

    def test_prompt_starts_with_corpus_and_carries_grammar_and_items(self):
        items = [{"id": "s0001", "lexeme": "ba", "script": "arabic",
                  "headwords": ["ba"], "candidates": ["با", "ب"], "counts": [2, 1]}]
        view = "H:ba G:በ A:با D:father S:srcA"
        prompt = build_prompt(items, view, GRAMMAR)
        self.assertTrue(prompt.startswith(view))
        self.assertIn("GRAMMAR REFERENCE", prompt)
        self.assertIn("test grammar", prompt)
        self.assertIn('"id": "s0001"', prompt)
        self.assertIn("there are 1 items", prompt)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {"id": "s0001", "candidates": ["با", "ب"]},
            {"id": "s0002", "candidates": ["በ", "ብ"]},
            {"id": "s0003", "candidates": ["كا", "با"]},
        ]

    def test_accepts_valid_and_rejects_bad_records(self):
        payload = {
            "choices": [
                ["s0001", "با", "srcA"],
                ["s0001", "ب", "duplicate"],
                ["s9999", "x", "unknown"],
                {"id": "s0002", "form": "በ", "evidence": "map"},
                ["s0003", "not-a-candidate", "bad form"],
            ]
        }
        result = validate_choices(payload, self.items)
        self.assertEqual([c["id"] for c in result["choices"]], ["s0001", "s0002"])
        self.assertEqual(result["missing"], ["s0003"])
        self.assertEqual(len(result["rejected"]), 3)
        self.assertTrue(any("duplicate" in p for p in result["problems"]))
        self.assertTrue(any("unknown item id" in p for p in result["problems"]))
        self.assertTrue(any("candidate list" in p for p in result["problems"]))

    def test_malformed_record_is_rejected(self):
        result = validate_choices({"choices": [["s0001", "با"], 7]}, self.items)
        self.assertEqual(result["choices"], [])
        self.assertEqual(result["missing"], ["s0001", "s0002", "s0003"])
        self.assertEqual(len(result["rejected"]), 2)

    def test_payload_without_choices_is_all_missing(self):
        result = validate_choices({"verdicts": []}, self.items)
        self.assertEqual(result["missing"], ["s0001", "s0002", "s0003"])
        self.assertEqual(result["problems"], ["payload has no 'choices' list"])

    def test_extract_json_takes_outermost_object(self):
        text = 'prose ```json\n{"choices": [["s0001", "با", "a{b}"]]}\n``` end'
        payload = extract_json(text)
        self.assertEqual(payload["choices"][0][0], "s0001")


class AdjudicateTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {"id": "s0001", "candidates": ["با", "ب"]},
            {"id": "s0002", "candidates": ["በ", "ብ"]},
        ]
        self.prompts = []

    def _reply(self, choices):
        return {
            "content": json.dumps({"choices": choices}),
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "seconds": 0.1,
            "model": "fake-savant",
        }

    def test_retries_once_after_invalid_json(self):
        replies = [
            {"content": "no json here", "usage": {}, "seconds": 0.1, "model": "fake"},
            self._reply(
                [
                    {"id": "s0001", "form": "با", "evidence": "srcA"},
                    {"id": "s0002", "form": "በ", "evidence": "srcB"},
                ]
            ),
        ]

        def fake(prompt, **kwargs):
            self.prompts.append(prompt)
            return replies[len(self.prompts) - 1]

        outcome = adjudicate(self.items, "PROMPT", complete_fn=fake)
        self.assertEqual(len(outcome["attempts"]), 2)
        self.assertEqual(len(outcome["choices"]), 2)
        self.assertEqual(outcome["problems"], [])
        # The retry keeps the prefix byte-identical and appends the rejection.
        self.assertTrue(self.prompts[1].startswith("PROMPT"))
        self.assertIn("invalid JSON", self.prompts[1])
        self.assertEqual(outcome["prompt_sha256"], hashlib.sha256(b"PROMPT").hexdigest())

    def test_keeps_the_best_attempt_not_the_last(self):
        replies = [
            self._reply([{"id": "s0001", "form": "با", "evidence": "srcA"}]),
            {"content": "still not json", "usage": {}, "seconds": 0.1, "model": "fake"},
        ]

        def fake(prompt, **kwargs):
            return replies.pop(0)

        outcome = adjudicate(self.items, "PROMPT", complete_fn=fake)
        self.assertEqual(len(outcome["attempts"]), 2)
        self.assertEqual([c["id"] for c in outcome["choices"]], ["s0001"])
        self.assertEqual(outcome["missed"], ["s0002"])

    def test_no_valid_reply_leaves_everything_missing(self):
        def fake(prompt, **kwargs):
            return {"content": "nope", "usage": {}, "seconds": 0.1, "model": "fake"}

        outcome = adjudicate(self.items, "PROMPT", complete_fn=fake)
        self.assertEqual(outcome["choices"], [])
        self.assertEqual(outcome["missed"], ["s0001", "s0002"])
        self.assertTrue(outcome["problems"])


class RunTests(unittest.TestCase):
    def test_end_to_end_writes_the_artifact(self):
        choices = [
            ["s0001", "با", "srcA corpus"],
            ["s0002", "በ", "headword"],
            ["s0003", "كا", "corpus"],
        ]

        def fake(prompt, **kwargs):
            return {
                "content": json.dumps({"choices": choices}),
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                    "completion_tokens_details": {"reasoning_tokens": 4},
                    "prompt_tokens_details": {"cached_tokens": 0},
                },
                "seconds": 1.5,
                "model": "fake-savant",
            }

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = _write_fixtures(root)
            out = root / "out.json"
            report = run(
                files["lexicon"],
                files["dataset"],
                files["derivation"],
                files["grammar"],
                files["maps"],
                out,
                complete_fn=fake,
            )
            saved = json.loads(out.read_text(encoding="utf-8"))

        self.assertEqual(saved["stats"]["lexemes"], 4)
        self.assertEqual(saved["stats"]["savant_items"], 3)
        self.assertEqual(saved["stats"]["savant_answered"], 3)
        self.assertEqual(saved["stats"]["pre_resolved_conflicts"]["geez"], 2)  # ba, h
        self.assertEqual(saved["stats"]["pre_resolved_conflicts"]["arabic"], 2)  # ga, h
        self.assertEqual(saved["stats"]["unresolved_conflicts"], {})
        self.assertEqual(
            saved["stats"]["lexeme_methods"], {"map": 2, "savant": 2}
        )
        ba = saved["lexemes"]["ba"]["scripts"]
        self.assertEqual(ba["geez"]["chosen"], "በ")
        self.assertEqual(ba["geez"]["method"], "map")
        self.assertEqual(ba["arabic"]["chosen"], "با")
        self.assertEqual(ba["arabic"]["method"], "savant")
        self.assertEqual(saved["lexemes"]["ga"]["method"], "map")
        self.assertEqual(saved["savant"]["usage_totals"]["prompt_tokens"], 100)
        self.assertEqual(saved["savant"]["usage_totals"]["reasoning_tokens"], 4)
        self.assertEqual(report["inputs"]["corpus_entries"], 2)

    def test_batch_size_splits_requests_and_merges_choices(self):
        # 3 items, batch_size=2 -> [s0001, s0002] then [s0003]
        replies = [
            [["s0001", "با", "srcA corpus"], ["s0002", "በ", "headword"]],
            [["s0003", "كا", "corpus"]],
        ]
        prompts: list[str] = []

        def fake(prompt, **kwargs):
            prompts.append(prompt)
            return {
                "content": json.dumps({"choices": replies[len(prompts) - 1]}),
                "usage": {},
                "seconds": 0.1,
                "model": "fake-savant",
            }

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = _write_fixtures(root)
            report = run(
                files["lexicon"],
                files["dataset"],
                files["derivation"],
                files["grammar"],
                files["maps"],
                root / "out.json",
                complete_fn=fake,
                batch_size=2,
            )

        # two requests, and the corpus prefix is shared, so only the item tail
        # is new to the prompt cache after the first request
        self.assertEqual(len(prompts), 2)
        shared = os.path.commonprefix(prompts)
        self.assertGreater(len(shared), min(len(p) for p in prompts) // 2)
        self.assertEqual(report["stats"]["savant_answered"], 3)
        self.assertEqual(report["stats"]["lexeme_methods"], {"map": 2, "savant": 2})

    def test_unresolved_slots_stay_unresolved_when_model_fails(self):
        def fake(prompt, **kwargs):
            return {"content": "no json", "usage": {}, "seconds": 0.1, "model": "fake"}

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = _write_fixtures(root)
            report = run(
                files["lexicon"],
                files["dataset"],
                files["derivation"],
                files["grammar"],
                files["maps"],
                root / "out.json",
                complete_fn=fake,
            )
        self.assertEqual(report["stats"]["unresolved_conflicts"]["geez"], 1)  # xa
        self.assertEqual(report["stats"]["unresolved_conflicts"]["arabic"], 2)  # ba, xa
        self.assertEqual(report["stats"]["lexeme_methods"], {"map": 2, "unresolved": 2})


if __name__ == "__main__":
    unittest.main()
