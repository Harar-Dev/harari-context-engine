"""Load the merged multi-source dataset into one compact, whole-corpus view.

Each entry becomes one line:
    H:headword G:geez A:arabic P:pos D:def1 | def2 S:source

Why compact: the entire dataset (31,756 entries) has to fit in a single
context next to the prompt, so every field we keep has to earn its tokens.
"""
from __future__ import annotations

import json
from pathlib import Path


def load_dataset(path: str | Path) -> list[dict]:
    d = json.loads(Path(path).read_text())
    return d["entries"] if isinstance(d, dict) and "entries" in d else d


def _short_source(e: dict) -> str:
    s = e.get("source") or {}
    label = s.get("label") or s.get("method") or ""
    return label[:36]


def entry_line(e: dict, max_senses: int = 3) -> str:
    parts = [f"H:{e.get('headword', '')}"]
    if e.get("headword_geez"):
        parts.append(f"G:{e['headword_geez']}")
    if e.get("headword_arabic"):
        parts.append(f"A:{e['headword_arabic']}")
    if e.get("part_of_speech"):
        parts.append(f"P:{e['part_of_speech']}")
    senses = [
        (s.get("definition") or "").strip()
        for s in (e.get("senses") or [])[:max_senses]
    ]
    senses = [s for s in senses if s]
    if senses:
        parts.append("D:" + " | ".join(senses))
    src = _short_source(e)
    if src:
        parts.append(f"S:{src}")
    return " ".join(parts)


def build_view(entries: list[dict]) -> str:
    return "\n".join(entry_line(e) for e in entries)


def view_stats(entries: list[dict], view: str) -> dict:
    return {
        "entries": len(entries),
        "chars": len(view),
        "estimated_tokens": len(view) // 4,
        "with_geez": sum(1 for e in entries if e.get("headword_geez")),
        "with_arabic": sum(1 for e in entries if e.get("headword_arabic")),
    }
