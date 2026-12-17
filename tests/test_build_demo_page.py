"""Unit tests for the demo-page generator.

WHY inline sentinel fixtures: the point of the page is that its numbers come
from artifacts, not from the template.  Feeding fake artifacts with obvious
values (54,321 lexemes, 12,345 pairs, chrF 23.4567) lets us assert both that the
sentinels are injected and that the real numbers are absent - which a test
against the real artifacts could not distinguish from hard-coding.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harari_ctx import build_demo_page as demo


def _write(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class DemoPageTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.paths = {
            "retrieval": _write(
                root / "retrieval_eval.json",
                {"scores": {"ALL": {"top1": 0.876, "top5": 0.987}}},
            ),
            "mt_narrow": _write(
                root / "mt_run1_eval.json",
                {"overall": {"chrf": 12.3456}, "sentences": 111},
            ),
            "mt_wide": _write(
                root / "mt_run2_wide_eval.json",
                {"overall": {"chrf": 23.4567}, "sentences": 111},
            ),
            "master_parallel": _write(
                root / "master_parallel_report.json", {"totals": {"unique_pairs": 12345}}
            ),
            "lexicon": _write(root / "lexicon_v1.json", {"stats": {"lexemes": 54321}}),
            "translate_eval": _write(
                root / "translate_eval.json",
                {
                    "direction": "en-har",
                    "rows": [
                        {
                            "input": "friend",
                            "output": "dägi",
                            "reference": "ዳጊ",
                            "confidence": "high",
                        },
                        {
                            "input": "empty",
                            "output": "",
                            "reference": "ክሳስ",
                            "confidence": "low",
                        },
                        {
                            "input": "water",
                            "output": "ውሃ",
                            "reference": "ውሃ",
                            "confidence": "medium",
                        },
                        {
                            "input": "house",
                            "output": "ገር",
                            "reference": "ገር",
                            "confidence": "high",
                        },
                    ],
                },
            ),
        }

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _examples(self) -> dict:
        return {
            "note": "saved outputs",
            "examples": [
                {
                    "direction": "en-har",
                    "input": "friend",
                    "output": "dägi",
                    "reference": "ዳጊ",
                    "confidence": "high",
                    "provenance": "saved",
                    "source": "results/translate_eval.json",
                },
                {
                    "direction": "har-en",
                    "input": "ውሃ",
                    "output": "water",
                    "reference": "",
                    "confidence": "medium",
                    "provenance": "engine",
                    "source": "harari_ctx.translate",
                },
            ],
        }

    def test_build_figures_formats_artifact_values(self) -> None:
        figures = demo.build_figures(self.paths)
        self.assertEqual(
            figures,
            {
                "lexemes": "54,321",
                "parallel_pairs": "12,345",
                "retrieval_top1": "87.6",
                "retrieval_top5": "98.7",
                "mt_narrow_chrf": "12.3456",
                "mt_wide_chrf": "23.4567",
                "mt_eval_rows": "111",
            },
        )

    def test_percent_and_chrf_formatting_is_not_padded(self) -> None:
        self.assertEqual(demo._percent(1.0), "100")
        self.assertEqual(demo._percent(0.9813), "98.1")
        self.assertEqual(demo._chrf(7.5), "7.5")
        self.assertEqual(demo._chrf(5.0), "5")

    def test_render_page_injects_figures_from_artifacts(self) -> None:
        html = demo.render_page(demo.build_figures(self.paths), self._examples())
        for expected in ("54,321", "12,345", "87.6", "98.7", "12.3456", "23.4567", "111"):
            with self.subTest(expected=expected):
                self.assertIn(expected, html)

    def test_no_invented_numbers(self) -> None:
        html = demo.render_page(demo.build_figures(self.paths), self._examples())
        for real in ("19,131", "36,604", "98.1", "5.2423", "7.5698"):
            with self.subTest(real=real):
                self.assertNotIn(real, html)

    def test_template_holds_no_real_statistic(self) -> None:
        for real in ("19,131", "36,604", "5.2423", "7.5698"):
            with self.subTest(real=real):
                self.assertNotIn(real, demo._HTML_TEMPLATE)

    def test_example_cards_render_values_and_provenance(self) -> None:
        html = demo.render_page(demo.build_figures(self.paths), self._examples())
        self.assertIn('<p class="ex-in">friend</p>', html)
        self.assertIn('<p class="ex-out harari">dägi</p>', html)
        self.assertIn('<span class="harari">ዳጊ</span>', html)
        self.assertIn('data-provenance="saved"', html)
        self.assertIn('data-provenance="engine"', html)
        self.assertIn("offline stub, no model called", html)
        self.assertEqual(html.count('class="example"'), 2)

    def test_example_text_is_escaped(self) -> None:
        card = demo.render_example(
            {"input": "<b>x</b>", "output": "a & b", "reference": "", "direction": "en-har"}
        )
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", card)
        self.assertIn("a &amp; b", card)
        self.assertNotIn("<b>x</b>", card)

    def test_collect_examples_reuses_saved_rows_without_key(self) -> None:
        document = demo.collect_examples(self.paths, api_key=None)
        self.assertEqual(document["provenance"], "saved")
        self.assertEqual(document["source_artifact"], "results/translate_eval.json")
        self.assertEqual(
            [e["input"] for e in document["examples"]], ["friend", "water", "house"]
        )
        self.assertTrue(all(e["provenance"] == "saved" for e in document["examples"]))

    def test_collect_examples_calls_engine_when_key_is_set(self) -> None:
        calls: list[tuple[str, str]] = []

        def fake_translate(text: str, direction: str) -> dict:
            calls.append((text, direction))
            return {"translation": f"T:{text}", "confidence": "high", "model_confidence": "low"}

        document = demo.collect_examples(
            self.paths, api_key="test-key", translate_fn=fake_translate
        )
        self.assertEqual(document["provenance"], "engine")
        self.assertEqual(document["source_artifact"], "harari_ctx.translate")
        self.assertEqual(len(calls), demo.ENGINE_LIMIT)
        self.assertEqual(document["examples"][0]["output"], "T:friend")
        self.assertTrue(all(e["provenance"] == "engine" for e in document["examples"]))

    def test_collect_examples_falls_back_when_engine_returns_nothing(self) -> None:
        document = demo.collect_examples(
            self.paths,
            api_key="test-key",
            translate_fn=lambda text, direction: {"translation": ""},
        )
        self.assertEqual(document["provenance"], "saved")

    def test_fill_template_rejects_unfilled_placeholder(self) -> None:
        with self.assertRaises(ValueError):
            demo.fill_template("<p>{{a}} {{b}}</p>", {"a": "x"})


if __name__ == "__main__":
    unittest.main()
