"""Tests for the reproducibility classification used by the audit.

WHY: the audit's conclusions are only as trustworthy as the rule that assigns a
status. Keeping the rule pure and testing it with inline fixtures means a future
session can change the audit without silently changing what "identical",
"same_modulo_timestamp" or "not_reproducible_offline" mean.
"""
from __future__ import annotations

import json
import unittest

# Fields that hold a run time rather than pipeline content. They are ignored
# when asking whether two artifacts differ only by a timestamp.
TIMESTAMP_KEYS = {
    "timestamp", "time", "date", "generated_at", "created_at",
    "updated_at", "updated", "run_at",
}


def _strip_timestamps(value):
    if isinstance(value, dict):
        return {
            key: _strip_timestamps(item)
            for key, item in value.items()
            if key.lower() not in TIMESTAMP_KEYS
        }
    if isinstance(value, list):
        return [_strip_timestamps(item) for item in value]
    return value


def _same_modulo_timestamp(committed: bytes, regenerated: bytes) -> bool:
    """True when the only JSON differences are timestamp-keyed fields."""
    try:
        return _strip_timestamps(json.loads(committed)) == _strip_timestamps(
            json.loads(regenerated)
        )
    except Exception:
        pass
    try:
        left = [json.loads(line) for line in committed.decode().splitlines() if line.strip()]
        right = [json.loads(line) for line in regenerated.decode().splitlines() if line.strip()]
        return _strip_timestamps(left) == _strip_timestamps(right)
    except Exception:
        return False


def classify(
    committed: bytes | None,
    regenerated: bytes | None,
    *,
    generator: str | None,
    blocker: str | None = None,
) -> str:
    """Return the audit status for one artifact.

    A missing generator is a property of the artifact, and an external blocker
    is a property of the environment, so both are decided before comparing
    bytes: equal bytes would otherwise hide that nothing in the repo can
    regenerate the file.
    """
    if not generator:
        return "no_generator"
    if blocker:
        return "not_reproducible_offline"
    if committed is None or regenerated is None:
        return "different"
    if committed == regenerated:
        return "identical"
    if _same_modulo_timestamp(committed, regenerated):
        return "same_modulo_timestamp"
    return "different"


class ClassifyTests(unittest.TestCase):
    def test_no_generator(self):
        self.assertEqual(
            classify(b"x", b"x", generator=None),
            "no_generator",
        )

    def test_blocker_wins_over_equal_bytes(self):
        self.assertEqual(
            classify(b"x", b"x", generator="mod:main", blocker="needs API"),
            "not_reproducible_offline",
        )

    def test_identical(self):
        payload = b'{"a": 1}\n'
        self.assertEqual(classify(payload, payload, generator="mod:main"), "identical")

    def test_same_modulo_timestamp_json(self):
        committed = json.dumps({"counts": {"x": 2}, "timestamp": "2026-01-01T00:00Z"}).encode()
        regenerated = json.dumps({"counts": {"x": 2}, "timestamp": "2026-02-02T00:00Z"}).encode()
        self.assertEqual(
            classify(committed, regenerated, generator="mod:main"),
            "same_modulo_timestamp",
        )

    def test_same_modulo_timestamp_nested(self):
        committed = json.dumps({"run": {"created_at": "old", "n": 7}}).encode()
        regenerated = json.dumps({"run": {"created_at": "new", "n": 7}}).encode()
        self.assertEqual(
            classify(committed, regenerated, generator="mod:main"),
            "same_modulo_timestamp",
        )

    def test_same_modulo_timestamp_jsonl(self):
        committed = b'{"id": 1, "date": "old"}\n{"id": 2}\n'
        regenerated = b'{"id": 1, "date": "new"}\n{"id": 2}\n'
        self.assertEqual(
            classify(committed, regenerated, generator="mod:main"),
            "same_modulo_timestamp",
        )

    def test_different_payload(self):
        committed = json.dumps({"counts": {"x": 2}}).encode()
        regenerated = json.dumps({"counts": {"x": 3}}).encode()
        self.assertEqual(classify(committed, regenerated, generator="mod:main"), "different")

    def test_different_when_regeneration_missing(self):
        self.assertEqual(
            classify(b"x", None, generator="mod:main"),
            "different",
        )

    def test_non_json_difference_is_not_a_timestamp(self):
        self.assertEqual(
            classify(b"line one\n", b"line two\n", generator="mod:main"),
            "different",
        )


if __name__ == "__main__":
    unittest.main()
