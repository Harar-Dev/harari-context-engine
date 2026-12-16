"""Tests for the whole-context translation core (stdlib unittest, no network).

Every model call is a fake ``complete_fn``: the tests pin what the engine does
with a reply, never what a model would say.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx.translate import (
    ALLOWED_SCRIPTS,
    EVAL_SEED,
    LexiconIndex,
    ParallelIndex,
    TranslationResources,
    assemble_context,
    build_prompt,
    chrf,
    derive_confidence,
    grammar_slice,
    jaccard,
    offline_complete,
    parse_json_object,
    record_suggestion,
    run_eval,
    sample_pairs,
    tokenize,
    translate,
    validate_reply,
)

LEXICON = [
    {
        "id": "har:water",
        "headword": "water",
        "pos": "noun",
        "scripts": {
            "geez": [{"form": "ውሃ", "attested": ["ውሃ"]}],
            "latin": [{"form": "water"}],
        },
        "senses": [
            {"gloss": "water", "normalized_gloss": "water"},
            {"gloss": "wetness", "normalized_gloss": "wetness"},
        ],
    },
    {
        "id": "har:cold",
        "headword": "cold",
        "pos": "adjective",
        "scripts": {"geez": [{"form": "ቀዝሕ"}]},
        "senses": [{"gloss": "cold", "normalized_gloss": "cold"}],
    },
    {
        "id": "har:drink",
        "headword": "drink",
        "pos": "verb",
        "scripts": {"geez": [{"form": "ሰቻ"}]},
        "senses": [{"gloss": "drink", "normalized_gloss": "drink"}],
    },
    {
        "id": "har:house",
        "headword": "house",
        "pos": "noun",
        "scripts": {"geez": [{"form": "ቤት"}]},
        "senses": [{"gloss": "house", "normalized_gloss": "house"}],
    },
]

PAIRS = [
    {"harari": "ውሃ ቀዝሕ", "parallel": "cold water", "lang": "en",
     "source": "fixture", "locator": "1", "confidence": "high"},
    {"harari": "ሰቻ ውሃ", "parallel": "drink water", "lang": "en",
     "source": "fixture", "locator": "2", "confidence": "high"},
    {"harari": "ቤት", "parallel": "house", "lang": "en",
     "source": "fixture", "locator": "3", "confidence": "medium"},
    {"harari": "ውሃ", "parallel": "ውሃ", "lang": "am",
     "source": "fixture", "locator": "4", "confidence": "medium"},
    {"harari": "ውሃ", "parallel": "water", "lang": "en",
     "source": "fixture", "locator": "5", "confidence": "high"},
]

GRAMMAR = {
    "pronouns": [{"form": "an", "gloss": "I"}],
    "verbs": [{"form": "esechakh", "gloss": "I drink", "category": "imperfect"}],
    "nouns": [{"form": "-it / -t", "gloss": "feminine marker", "gender": "f"}],
}


def fixture_resources() -> TranslationResources:
    return TranslationResources(
        LexiconIndex(LEXICON), ParallelIndex(PAIRS), GRAMMAR
    )


def reply(payload: dict) -> dict:
    return {"content": json.dumps(payload, ensure_ascii=False)}


def valid(direction: str = "en-har", **overrides) -> dict:
    payload = {
        "translation": "ውሃ ቀዝሕ" if direction == "en-har" else "cold water",
        "script": "geez" if direction == "en-har" else "latin",
        "back_translation": "cold water",
        "confidence": "high",
        "alternatives": ["ውሃ"],
        "notes": "ok",
        "matched_terms": [
            {"term": "water", "lexeme_id": "har:water", "gloss": "water"}
        ],
    }
    payload.update(overrides)
    return payload


class TokenAndSimilarityTest(unittest.TestCase):
    def test_tokenize_folds_apostrophes_and_case(self) -> None:
        self.assertEqual(tokenize("Water, COLD!"), ["water", "cold"])
        self.assertEqual(tokenize("ba'ara"), tokenize("baʼara"))

    def test_jaccard(self) -> None:
        self.assertEqual(jaccard(["a", "b"], ["b", "a"]), 1.0)
        self.assertEqual(jaccard(["a"], ["b"]), 0.0)
        self.assertAlmostEqual(jaccard(["a", "b"], ["b", "c"]), 1 / 3)
        self.assertEqual(jaccard([], ["b"]), 0.0)

    def test_chrf_bounds(self) -> None:
        self.assertEqual(chrf("same text", "same text"), 1.0)
        self.assertEqual(chrf("abc", "xyz"), 0.0)
        self.assertEqual(chrf("", ""), 1.0)
        self.assertEqual(chrf("abc", ""), 0.0)
        self.assertTrue(0 < chrf("cold water", "cold there") < 1)

    def test_confidence_is_evidence_driven(self) -> None:
        self.assertEqual(derive_confidence(1.0, 0.9, 1.0), "high")
        self.assertEqual(derive_confidence(0.0, 0.0, 0.0), "low")
        self.assertEqual(derive_confidence(0.3, 0.0, 0.0), "medium")
        # Strong term match but a failed round trip cannot be high.
        self.assertNotEqual(derive_confidence(1.0, 0.1, 1.0), "high")


class ContextAssemblyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.res = fixture_resources()

    def test_terms_examples_and_coverage(self) -> None:
        ctx = assemble_context("cold water", "en-har", self.res)
        ids = {t["lexeme_id"] for t in ctx["terms"]}
        self.assertEqual(ids, {"har:water", "har:cold"})
        self.assertEqual(ctx["examples"][0]["harari"], "ውሃ ቀዝሕ")
        self.assertEqual(ctx["examples"][0]["score"], 1.0)
        self.assertEqual(ctx["term_coverage"], 1.0)
        self.assertEqual(ctx["matched_tokens"], ["cold", "water"])

    def test_har_en_matches_harari_spellings_not_glosses(self) -> None:
        ctx = assemble_context("ውሃ", "har-en", self.res)
        self.assertEqual({t["lexeme_id"] for t in ctx["terms"]}, {"har:water"})
        # The nearest example must come from the Harari side.
        self.assertTrue(all(e["lang"] == "en" for e in ctx["examples"]))
        self.assertEqual(ctx["examples"][0]["harari"], "ውሃ")

    def test_gloss_index_only_for_non_harari_input(self) -> None:
        # "wetness" is a gloss but not an attested spelling...
        self.assertIn("har:water", {t["lexeme_id"] for t in assemble_context("wetness", "en-har", self.res)["terms"]})
        # ...so a Harari-direction lookup of it finds nothing.
        self.assertNotIn("har:water", {t["lexeme_id"] for t in assemble_context("wetness", "har-en", self.res)["terms"]})

    def test_grammar_slice_has_pronouns_verbs_and_feminine_note(self) -> None:
        text = grammar_slice(GRAMMAR)
        self.assertIn("an = I", text)
        self.assertIn("esechakh", text)
        self.assertIn("-it / -t", text)

    def test_excluded_pair_is_not_its_own_example(self) -> None:
        ctx = assemble_context("cold water", "en-har", self.res, exclude_pairs={0})
        self.assertNotIn("ውሃ ቀዝሕ", [e["harari"] for e in ctx["examples"]])

    def test_unknown_direction(self) -> None:
        with self.assertRaises(ValueError):
            assemble_context("x", "fr-har", self.res)


class PromptShapeTest(unittest.TestCase):
    def test_prompt_contains_direction_evidence_and_schema(self) -> None:
        res = fixture_resources()
        ctx = assemble_context("cold water", "en-har", res)
        prompt = build_prompt("cold water", "en-har", ctx, script="geez")
        self.assertIn("DIRECTION: en-har", prompt)
        self.assertIn("PREFERRED SCRIPT FOR THE OUTPUT: geez", prompt)
        self.assertIn("LEXICON TERMS", prompt)
        self.assertIn("PARALLEL EXAMPLES", prompt)
        self.assertIn("GRAMMAR", prompt)
        self.assertIn("INPUT (English):\ncold water", prompt)
        for field in ("translation", "script", "back_translation", "confidence",
                      "alternatives", "notes", "matched_terms"):
            self.assertIn(f'"{field}"', prompt)
        self.assertIn("id:har:water", prompt)

    def test_no_match_is_stated_not_hidden(self) -> None:
        res = fixture_resources()
        ctx = assemble_context("zzz", "en-har", res)
        prompt = build_prompt("zzz", "en-har", ctx)
        self.assertIn("(no lexicon term matched)", prompt)
        self.assertIn("(no parallel example shares a token", prompt)


class ValidationTest(unittest.TestCase):
    def test_valid_reply_is_cleaned(self) -> None:
        data = validate_reply(json.dumps(valid()))
        self.assertEqual(data["translation"], "ውሃ ቀዝሕ")
        self.assertEqual(data["matched_terms"][0]["lexeme_id"], "har:water")

    def test_code_fence_is_tolerated(self) -> None:
        raw = "```json\n" + json.dumps(valid()) + "\n```"
        self.assertEqual(parse_json_object(raw)["script"], "geez")

    def test_missing_field_rejected(self) -> None:
        payload = valid()
        del payload["notes"]
        with self.assertRaises(ValueError):
            validate_reply(json.dumps(payload))

    def test_bad_script_and_confidence_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_reply(json.dumps(valid(script="klingon")))
        with self.assertRaises(ValueError):
            validate_reply(json.dumps(valid(confidence="certain")))

    def test_alternatives_are_capped(self) -> None:
        data = validate_reply(json.dumps(valid(alternatives=["a", "b", "c", "d", "e"])))
        self.assertEqual(data["alternatives"], ["a", "b", "c"])

    def test_bad_matched_terms_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_reply(json.dumps(valid(matched_terms=["not an object"])))


class TranslateFlowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.res = fixture_resources()

    def test_roundtrip_is_recorded_and_feeds_confidence(self) -> None:
        calls: list[str] = []

        def fake(prompt: str, *, max_tokens: int = 16000) -> dict:
            calls.append(prompt)
            direction = next(
                line.split(":", 1)[1].strip()
                for line in prompt.splitlines()
                if line.startswith("DIRECTION:")
            )
            return reply(valid(direction))

        result = translate("cold water", "en-har", complete_fn=fake, resources=self.res)
        self.assertEqual(len(calls), 2)
        self.assertIn("DIRECTION: en-har", calls[0])
        self.assertIn("DIRECTION: har-en", calls[1])
        self.assertEqual(result["roundtrip"], 1.0)
        self.assertEqual(result["roundtrip_text"], "cold water")
        self.assertEqual(result["confidence"], "high")
        self.assertEqual(result["model_confidence"], "high")
        self.assertEqual(result["evidence"]["term_coverage"], 1.0)

    def test_retry_once_on_invalid_json(self) -> None:
        calls: list[str] = []

        def fake(prompt: str, *, max_tokens: int = 16000) -> dict:
            calls.append(prompt)
            if len(calls) == 1:
                return {"content": "this is not json"}
            if len(calls) == 2:
                return reply(valid("en-har"))
            return reply(valid("har-en"))

        result = translate("cold water", "en-har", complete_fn=fake, resources=self.res)
        self.assertEqual(len(calls), 3)
        self.assertIn("not valid", calls[1])
        self.assertEqual(result["translation"], "ውሃ ቀዝሕ")

    def test_two_invalid_replies_give_an_honest_empty_result(self) -> None:
        calls: list[str] = []

        def fake(prompt: str, *, max_tokens: int = 16000) -> dict:
            calls.append(prompt)
            return {"content": "nope"}

        result = translate("cold water", "en-har", complete_fn=fake, resources=self.res)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["translation"], "")
        self.assertEqual(result["confidence"], "low")
        self.assertEqual(result["roundtrip"], 0.0)
        self.assertIn("engine error after retry", result["notes"])

    def test_no_invented_translation_when_model_returns_nothing(self) -> None:
        calls: list[str] = []

        def fake(prompt: str, *, max_tokens: int = 16000) -> dict:
            calls.append(prompt)
            return reply(valid("en-har", translation=""))

        result = translate("cold water", "en-har", complete_fn=fake, resources=self.res)
        # No round trip is attempted for an empty translation.
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["translation"], "")
        self.assertEqual(result["confidence"], "low")

    def test_empty_input_never_calls_the_model(self) -> None:
        def fake(prompt: str, *, max_tokens: int = 16000) -> dict:
            raise AssertionError("must not be called")

        result = translate("   ", "en-har", complete_fn=fake, resources=self.res)
        self.assertEqual(result["translation"], "")
        self.assertEqual(result["notes"], "empty input")

    def test_bad_script_rejected_before_the_model(self) -> None:
        def fake(prompt: str, *, max_tokens: int = 16000) -> dict:
            raise AssertionError("must not be called")

        with self.assertRaises(ValueError):
            translate("x", "en-har", script="klingon", complete_fn=fake, resources=self.res)

    def test_unsupported_direction_rejected(self) -> None:
        with self.assertRaises(ValueError):
            translate("x", "fr-har", complete_fn=lambda *a, **k: {}, resources=self.res)


class SuggestionLedgerTest(unittest.TestCase):
    def test_append_and_shape(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "suggestions.jsonl"
            engine = {"translation": "ውሃ", "confidence": "medium"}
            rec = record_suggestion("water", "en-har", engine, "ውሃ ቀዝሕ", "correct", path=path)
            record_suggestion("water", "en-har", engine, "maybe", "suggest", path=path)
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(rows[0]), {"ts", "input", "direction", "engine", "suggestion", "action"})
        self.assertEqual(rows[0]["action"], "correct")
        self.assertEqual(rows[0]["engine"], engine)
        self.assertEqual(rec["suggestion"], "ውሃ ቀዝሕ")
        self.assertTrue(rec["ts"])

    def test_bad_action_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                record_suggestion("water", "en-har", {}, "x", "approve", path=Path(td) / "s.jsonl")


class EvalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.res = fixture_resources()

    def test_sample_is_deterministic_and_seeded(self) -> None:
        a = sample_pairs(self.res.pairs, 2, direction="en-har", seed=EVAL_SEED)
        b = sample_pairs(self.res.pairs, 2, direction="en-har", seed=EVAL_SEED)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 2)
        # Amharic pairs are not eligible for en-har.
        self.assertTrue(all(self.res.pairs.records[i]["lang"] == "en" for i in a))

    def test_sample_returns_record_indices_not_eligible_positions(self) -> None:
        # The only English pair sits at record index 1; a position leak would
        # return index 0 (the Amharic pair) instead.
        pairs = ParallelIndex([
            {"harari": "ውሃ", "parallel": "ውሃ", "lang": "am"},
            {"harari": "ሰቻ", "parallel": "drink", "lang": "en"},
        ])
        self.assertEqual(sample_pairs(pairs, 1, direction="en-har", seed=EVAL_SEED), [1])

    def test_eval_rejects_harari_as_source(self) -> None:
        with self.assertRaises(ValueError):
            sample_pairs(self.res.pairs, 1, direction="har-en")

    def test_eval_artifact_and_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "eval.json"
            report = run_eval(
                2,
                direction="en-har",
                complete_fn=offline_complete,
                resources=self.res,
                out_path=out,
            )
            saved = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(saved["n_run"], 2)
        self.assertEqual(saved["seed"], EVAL_SEED)
        self.assertEqual(saved["mode"], "offline_stub")
        self.assertEqual(saved["direction"], "en-har")
        self.assertIn("roundtrip", saved)
        self.assertIn("reference_lexicon_coverage", saved)
        self.assertIn("headword_hit_rate", saved)
        self.assertEqual(len(saved["rows"]), 2)
        for row in saved["rows"]:
            self.assertGreaterEqual(row["roundtrip"], 0.0)
            self.assertLessEqual(row["roundtrip"], 1.0)
            self.assertGreaterEqual(row["reference_coverage"], 0.0)
        self.assertEqual(report["n_run"], 2)

    def test_offline_stub_reads_the_context_not_the_world(self) -> None:
        res = self.res
        ctx = assemble_context("house", "en-har", res)
        prompt = build_prompt("house", "en-har", ctx)
        out = json.loads(offline_complete(prompt)["content"])
        self.assertEqual(out["translation"], "ቤት")
        self.assertEqual(out["script"], "geez")


if __name__ == "__main__":
    unittest.main()
