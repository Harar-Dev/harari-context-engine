"""Shared, read-only helpers for the adoption bundle.

WHY: build_bundle.py and simulate.py must fold headwords and senses the same
way, or the simulation would not be a check of the bundle.  Everything here is
pure (no writes), and the only non-stdlib import is the project's own canonical
fold, harari_ctx.normalize.normalize.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

# The harari project is read-only input.  HARARI_ROOT mirrors the convention
# already used by page_completeness.py and index_gap.py.
HARARI_ROOT = Path(os.environ.get("HARARI_ROOT", "/home/hash/projects/harari"))


def bundle_dir() -> Path:
    return Path(__file__).resolve().parent


def repo_root() -> Path:
    # data/adopt/adoptlib.py -> data/adopt -> data -> <repo>
    return Path(__file__).resolve().parents[2]


def _ensure_repo_on_path() -> None:
    root = str(repo_root())
    if root not in sys.path:
        sys.path.insert(0, root)


_ensure_repo_on_path()
from harari_ctx.normalize import normalize  # noqa: E402  (needs the path above)


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def dump_json(path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
        fh.write("\n")


def _expand_parentheticals(text: str) -> set:
    """Return text with every parenthetical affix both kept and omitted.

    WHY: Leslau writes optional affixes as '(ad)dämäsa'; the printed index and
    the two reads spell the same word with or without them.
    """
    m = re.search(r"\(([^)]*)\)", text)
    if not m:
        return {text}
    out = set()
    for variant in (
        text[: m.start()] + m.group(1) + text[m.end() :],
        text[: m.start()] + text[m.end() :],
    ):
        out |= _expand_parentheticals(variant)
    return out


def headword_forms(headword) -> set:
    """Normalized lookup forms for one headword (comma fields + affixes)."""
    out = set()
    for part in re.split(r",", headword or ""):
        part = part.strip()
        if not part:
            continue
        for variant in _expand_parentheticals(part):
            folded = normalize(variant).strip(" -")
            if folded:
                out.add(folded)
    return out


def sense_norm(text) -> str:
    """Fold a gloss for dedup: quotes and trailing punctuation are noise."""
    text = (text or "").replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = normalize(text)
    return re.sub(r"^['\"\s]+|['\"\s;.,:]+$", "", text)


def entry_sense_key(entry) -> tuple:
    return tuple(
        sense_norm(s.get("definition"))
        for s in entry.get("senses", [])
        if s.get("definition")
    )


def entry_key(entry) -> tuple:
    """The reconciliation key: normalized headword + normalized sense text."""
    return (normalize(entry.get("headword") or ""), entry_sense_key(entry))


def load_index():
    """Printed headword index as page -> [headword, ...] (read-only)."""
    pages = {}
    path = HARARI_ROOT / "headwords" / "headwords_index.txt"
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        page, headword = line.split("|", 1)
        pages.setdefault(int(page), []).append(headword.strip())
    return pages


def matching_index_rows(headword, index_rows) -> list:
    """Index rows whose normalized forms intersect the headword's forms."""
    want = headword_forms(headword)
    return [row for row in index_rows if want & headword_forms(row)]


def load_dataset():
    path = HARARI_ROOT / "dictionary-engine" / "data" / "processed" / "dataset.slim.json"
    return load_json(path)


def dataset_forms(dataset) -> set:
    """All normalized headword forms the dataset already indexes."""
    out = set()
    for entry in dataset.get("entries", []):
        out |= headword_forms(entry.get("headword"))
    return out
