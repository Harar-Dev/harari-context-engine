"""Tests for the sentence-level MT split builder (stdlib unittest).

Fixtures are inline: each test states exactly which rows go in and what the
filter must do, so a failure names the rule, not a data file.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "mt"))

import prepare_sent_data as psd  # noqa: E402


def row(harari: str, parallel: str, lang: str = "am", confidence: str = "high") -> dict:
    return {
        "harari": harari,
        "parallel": parallel,
        "lang": lang,
        "source_file": "test.txt",
        "locator": "lines 1-2",
        "confidence": confidence,
    }


def split_of(splits: dict[str, list[dict]], harari: str) -> str:
    for name, rows in splits.items():
        if any(r["harari"] == harari for r in rows):
            return name
    raise AssertionError(f"{harari!r} not in any split")


class ConfidenceAndLengthTest(unittest.TestCase):
    def test_low_confidence_is_dropped_not_upgraded(self) -> None:
        rows = [row("ሐለስ ሰው", "ሰው ነው", confidence="low"),
                row("ሐለባ ሰው", "ሰው ነው", confidence="medium")]
        kept, dropped = psd.filter_confidence(rows)
        self.assertEqual([r["confidence"] for r in kept], ["medium"])
        self.assertEqual(dropped["confidence:low"], 1)

    def test_length_range_applies_to_each_side(self) -> None:
        rows = [
            row("ሐለስ", "ሰው ነው"),                    # Harari too short
            row("ሐለስ ሰው", "ሰው"),                    # target too short
            row(" ".join(["ሐለስ"] * 41), "ሰው ነው"),   # Harari too long
            row("ሐለስ ሰው", " ".join(["ሰው"] * 41)),   # target too long
            row("ሐለስ ሰው", "ሰው ነው"),                 # kept
        ]
        kept, dropped = psd.filter_length(rows, min_tokens=2, max_tokens=40)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["harari"], "ሐለስ ሰው")
        self.assertEqual(dropped["too_short"], 2)
        self.assertEqual(dropped["too_long"], 2)

    def test_min_tokens_one_keeps_one_word_entries(self) -> None:
        rows = [row("ሐለስ", "ሰው")]
        kept, _ = psd.filter_length(rows, min_tokens=1, max_tokens=40)
        self.assertEqual(len(kept), 1)


class DedupeTest(unittest.TestCase):
    def test_normalized_duplicates_collapse_to_best_confidence(self) -> None:
        rows = [
            row("ሐለስ ሰው", "  ሰው   ነው  ", confidence="medium"),
            row("ሐለስ   ሰው", "ሰው ነው", confidence="high"),
            row("ሐለስ ሰው", "ሰው ነው", confidence="high"),
        ]
        kept = psd.dedupe_rows(rows)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["confidence"], "high")
        self.assertEqual(kept[0]["harari"], "ሐለስ   ሰው")  # first high copy, in place

    def test_different_translation_is_not_a_duplicate(self) -> None:
        rows = [row("ሐለስ ሰው", "ሰው ነው"), row("ሐለስ ሰው", "ሰው አይደለም")]
        self.assertEqual(len(psd.dedupe_rows(rows)), 2)


class ContainmentTest(unittest.TestCase):
    def test_shorter_harari_inside_longer_is_dropped(self) -> None:
        rows = [
            row("አ በ", "short"),
            row("አ በ ገ", "long"),
        ]
        kept = psd.drop_containment(rows)
        self.assertEqual([r["harari"] for r in kept], ["አ በ ገ"])

    def test_non_contiguous_tokens_are_not_containment(self) -> None:
        rows = [row("አ በ", "short"), row("አ ቀ በ", "other")]
        kept = psd.drop_containment(rows)
        self.assertEqual({r["harari"] for r in kept}, {"አ በ", "አ ቀ በ"})

    def test_equal_length_same_harari_is_kept(self) -> None:
        # A second translation of the same length is not "inside" the first;
        # it shares the group, so it cannot leak across splits.
        rows = [row("አ በ", "one"), row("አ በ", "two")]
        self.assertEqual(len(psd.drop_containment(rows)), 2)

    def test_dropping_is_transitive(self) -> None:
        rows = [row("አ", "a"), row("አ በ", "ab"), row("አ በ ገ", "abc")]
        kept = psd.drop_containment(rows)
        self.assertEqual([r["harari"] for r in kept], ["አ በ ገ"])


class GroupingTest(unittest.TestCase):
    def test_first_five_tokens_define_the_group(self) -> None:
        a = row("ሐረር ሰው ነው ጎበዝ ተማሪ አንድ", "one")
        b = row("ሐረር ሰው ነው ጎበዝ ተማሪ ሁለት", "two")
        c = row("ሐረር ሰው ነው ጎበዝ ሌላ ሶስት", "three")
        self.assertEqual(psd.group_key(a), psd.group_key(b))
        self.assertNotEqual(psd.group_key(a), psd.group_key(c))

    def test_near_duplicates_stay_in_one_split(self) -> None:
        rows = [
            row("ሐረር ሰው ነው ጎበዝ ተማሪ አንድ", "one", lang="am"),
            row("ሐረር ሰው ነው ጎበዝ ተማሪ ሁለት", "two", lang="om"),
            row("ወባር ቤት ነው ጎበዝ ተማሪ ሶስት", "three", lang="en"),
        ]
        splits, _ = psd.assign_splits(rows, seed=1729)
        self.assertEqual(split_of(splits, rows[0]["harari"]),
                         split_of(splits, rows[1]["harari"]))

    def test_assignment_is_deterministic(self) -> None:
        rows = [row(f"ቡድን{i} አ በ ገ ደ ተለያይ{i}", f"target {i}") for i in range(20)]
        first, _ = psd.assign_splits(rows, seed=7)
        second, _ = psd.assign_splits(rows, seed=7)
        self.assertEqual(
            {name: [psd.pair_key(r) for r in part] for name, part in first.items()},
            {name: [psd.pair_key(r) for r in part] for name, part in second.items()},
        )


class LeakTest(unittest.TestCase):
    def _splits(self) -> dict[str, list[dict]]:
        rows = [row(f"ቡድን{i} አ በ ገ ደ ተለያይ{i}", f"target {i}") for i in range(40)]
        # A near-duplicate in group 0 with a different target and a longer tail.
        rows.append(row("ቡድን0 አ በ ገ ደ ተለያይ0 ተጨማሪ", "another target"))
        splits, _ = psd.assign_splits(rows, seed=1729)
        return splits

    def test_no_cross_split_duplicates(self) -> None:
        splits = self._splits()
        result = psd.leak_check(splits)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["cross_split_normalized_pairs"], 0)
        self.assertEqual(result["cross_split_normalized_harari"], 0)
        self.assertEqual(result["groups_in_multiple_splits"], 0)

    def test_every_split_gets_groups(self) -> None:
        splits = self._splits()
        for name in ("train", "dev", "eval"):
            self.assertTrue(splits[name], f"{name} is empty")


class BuildTest(unittest.TestCase):
    def test_files_and_manifest_agree(self) -> None:
        rows = [
            row(f"ቡድን{i} አ በ ገ ደ ተለያይ{i}", f"target {i}",
                lang=("am", "om", "en")[i % 3])
            for i in range(20)
        ]
        with tempfile.TemporaryDirectory() as td:
            input_path = Path(td) / "pairs.jsonl"
            input_path.write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                encoding="utf-8",
            )
            out = Path(td) / "out"
            manifest = psd.build(input_path, out, 2, 40, 1729)

            self.assertTrue(manifest["leak_check"]["passed"])
            self.assertEqual(manifest["totals"]["rows"], 20)
            for name in ("train", "dev", "eval"):
                entry = manifest["splits"][name]
                for suffix in ("src", "tgt", "direction"):
                    path = out / f"{name}.{suffix}"
                    lines = path.read_text(encoding="utf-8").splitlines()
                    self.assertEqual(len(lines), entry["rows"])
                    self.assertEqual(entry["files"][suffix]["lines"], entry["rows"])
                directions = (out / f"{name}.direction").read_text(encoding="utf-8").splitlines()
                self.assertTrue(all(d.startswith("har-") for d in directions))
            self.assertTrue((out / "manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
