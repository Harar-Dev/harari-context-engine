#!/usr/bin/env python3
"""Build leak-free SENTENCE-level MT splits from the aligned sentence pairs.

Why this exists: the first MT split (``data/mt``) was built from dictionary
word/gloss pairs, so the model mostly learned lexicon lookup.  ``results/
sentence_pairs.jsonl`` now holds sentence pairs recovered by the structural
aligner (see ``docs/sentence_alignment.md``); this script turns them into the
same ``src``/``tgt``/``direction`` format, with a group-aware split so a
sentence and its near-duplicates never land on different sides of train/dev/
eval.

Nothing is translated or repaired here.  Every filter only *drops* rows and
every count is written to ``manifest.json``:

1. confidence: keep ``high`` and ``medium``; ``low`` is dropped, never upgraded
2. length: 2-40 whitespace tokens on EACH side (``--min-tokens``/``--max-tokens``)
3. exact duplicate: normalized ``(harari, parallel)`` pairs collapse to the
   best-confidence copy
4. containment: a pair whose normalized Harari side is a contiguous token
   subsequence of a longer kept pair is dropped (near-duplicate, not a second
   translation)
5. split: 90/5/5 by GROUP, where a group is the normalized first 5 tokens of
   the Harari side.  Groups are ordered by ``sha256("<seed>\\0<group>")`` and
   sliced dev, eval, train; the default seed is 1729.

The length floor is the point of the exercise.  15,286 of the high+medium rows
have a one-token Harari side - a dictionary headword - which is exactly the
word-level data this split replaces.  A one-word Harari form *can* be a
sentence (the language is agglutinative), so ``--min-tokens 1`` is available,
but then the split is no longer sentence-level and the manifest says so.

Input row (read-only)::

    {"harari": "...", "parallel": "...", "lang": "en|am|om",
     "source_file": "...", "locator": "...", "confidence": "high|medium|low"}

Output layout under ``--out`` (default ``data/mt_sent``)::

    train.src train.tgt train.direction
    dev.src   dev.tgt   dev.direction
    eval.src  eval.tgt  eval.direction
    manifest.json

``src`` is always Harari; ``tgt`` is the translation; ``direction`` is
``har-en`` / ``har-am`` / ``har-om``.  The script is stdlib-only and
deterministic: same input, same seed, same bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harari_ctx.normalize import normalize  # noqa: E402
from harari_ctx.translit import to_canonical  # noqa: E402

DEFAULT_INPUT = ROOT / "results" / "sentence_pairs.jsonl"
DEFAULT_OUT = ROOT / "data" / "mt_sent"
DEFAULT_MIN_TOKENS = 2
DEFAULT_MAX_TOKENS = 40
DEFAULT_SEED = 1729

SPLITS = ("train", "dev", "eval")
SPLIT_WEIGHTS = {"train": 90, "dev": 5, "eval": 5}
GROUP_TOKENS = 5
CONFIDENCE_KEEP = ("high", "medium")
CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}
DIRECTIONS = {"en": "har-en", "am": "har-am", "om": "har-om"}

_ETHIOPIC = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]")
_LATIN = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]")
_INVISIBLE = dict.fromkeys(
    map(ord, "\u200b\u200c\u200d\u2060\ufeff\u200e\u200f"), None
)


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def clean_text(text: str) -> str:
    """NFC, no invisible/control noise, single spaces.  Never rewrites words."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.translate(_INVISIBLE)
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch) not in ("Cc", "Cf") or ch in "\n\t"
    )
    return " ".join(text.split())


def script_of(text: str) -> str:
    """Dominant script of a Harari side: ethiopic, latin, mixed or other."""
    ethiopic = len(_ETHIOPIC.findall(text))
    latin = len(_LATIN.findall(text))
    if ethiopic and latin:
        return "mixed"
    if ethiopic:
        return "ethiopic"
    if latin:
        return "latin"
    return "other"


def token_count(text: str) -> int:
    return len(text.split())


def direction_of(row: dict) -> str:
    return DIRECTIONS[row["lang"]]


# ---------------------------------------------------------------------------
# Normalization used for matching only (never for the emitted text)
# ---------------------------------------------------------------------------

def norm_harari(text: str) -> str:
    """Canonical Harari form for duplicate/group matching.

    ``to_canonical`` first unifies the notation variants of Latin Harari
    (x/kh/h, ch/c, sh/s, ...) without touching Ge'ez; ``normalize`` then
    strips diacritics, casefolds and collapses whitespace.  The text written to
    the files is untouched - this key is only for comparisons.
    """
    return normalize(to_canonical(text))


def norm_target(text: str) -> str:
    return normalize(text)


def pair_key(row: dict) -> tuple[str, str]:
    return (norm_harari(row["harari"]), norm_target(row["parallel"]))


def harari_tokens(row: dict) -> tuple[str, ...]:
    return tuple(norm_harari(row["harari"]).split())


def group_key(row: dict) -> str:
    """Group = normalized first N Harari tokens (near-duplicates together)."""
    return " ".join(harari_tokens(row)[:GROUP_TOKENS])


# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

def filter_confidence(rows: list[dict], keep: tuple[str, ...] = CONFIDENCE_KEEP):
    """Keep only the requested confidence tiers.  Low is dropped, not upgraded."""
    kept: list[dict] = []
    dropped: Counter = Counter()
    for row in rows:
        confidence = row.get("confidence", "")
        if confidence not in keep:
            dropped[f"confidence:{confidence or 'missing'}"] += 1
            continue
        kept.append(row)
    return kept, dropped


def filter_length(rows: list[dict], min_tokens: int, max_tokens: int,
                  directions: dict[str, str] = DIRECTIONS):
    """Drop rows outside the token range, on either side.

    ``directions`` is injectable so v2 can add a target language without
    changing v1's accepted set.
    """
    kept: list[dict] = []
    dropped: Counter = Counter()
    for row in rows:
        harari = clean_text(row.get("harari", ""))
        parallel = clean_text(row.get("parallel", ""))
        if not harari or not parallel:
            dropped["empty_side"] += 1
            continue
        if row.get("lang") not in directions:
            dropped[f"unsupported_language:{row.get('lang', '')}"] += 1
            continue
        n_harari = token_count(harari)
        n_parallel = token_count(parallel)
        if n_harari < min_tokens or n_parallel < min_tokens:
            dropped["too_short"] += 1
            continue
        if n_harari > max_tokens or n_parallel > max_tokens:
            dropped["too_long"] += 1
            continue
        out = dict(row)
        out["harari"] = harari
        out["parallel"] = parallel
        kept.append(out)
    return kept, dropped


def dedupe_rows(rows: list[dict]) -> list[dict]:
    """Collapse normalized (harari, parallel) duplicates, keeping best confidence.

    The first occurrence fixes the position; a later higher-confidence copy
    replaces the row in place.  Ties keep the first.
    """
    kept: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for row in rows:
        key = pair_key(row)
        old = kept.get(key)
        if old is None:
            kept[key] = row
            order.append(key)
        elif CONFIDENCE_ORDER[row["confidence"]] < CONFIDENCE_ORDER[old["confidence"]]:
            kept[key] = row
    return [kept[key] for key in order]


def _contains(sequence: tuple[str, ...], subsequence: tuple[str, ...]) -> bool:
    """True when ``subsequence`` occurs contiguously inside ``sequence``."""
    width = len(subsequence)
    if width == 0 or width > len(sequence):
        return False
    return any(
        sequence[i:i + width] == subsequence
        for i in range(len(sequence) - width + 1)
    )


def drop_containment(rows: list[dict]) -> list[dict]:
    """Drop a pair whose Harari side sits inside a longer kept Harari side.

    Longest first, so the decision is against the pair that survives.  Equal
    lengths are not containment (a second translation of the same Harari text
    is kept; it shares the group and therefore the split).  Token-level, not
    character-level: ``a b`` is not inside ``a x b``.
    """
    ordered = sorted(
        enumerate(rows),
        key=lambda item: (
            -len(harari_tokens(item[1])),
            harari_tokens(item[1]),
            pair_key(item[1]),
            item[0],
        ),
    )
    index: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    kept: list[tuple[int, dict]] = []
    for position, row in ordered:
        tokens = harari_tokens(row)
        contained = any(
            len(sequence) > len(tokens) and _contains(sequence, tokens)
            for sequence in index.get(tokens[0], ())
        )
        if contained:
            continue
        kept.append((position, row))
        index[tokens[0]].append(tokens)
    # Restore input order so the output is stable and easy to diff.
    return [row for _, row in sorted(kept, key=lambda item: item[0])]


# ---------------------------------------------------------------------------
# Group-aware split
# ---------------------------------------------------------------------------

def _round_half_up(value: float) -> int:
    return int(value + 0.5)


def group_order_key(group: str, seed: int) -> str:
    """Stable pseudo-random order key for one group."""
    return hashlib.sha256(f"{seed}\0{group}".encode("utf-8")).hexdigest()


def group_split_targets(group_count: int) -> dict[str, int]:
    """Number of groups per split.  Dev/eval get >= 1 group when possible."""
    if group_count < 3:
        return {"train": group_count, "dev": 0, "eval": 0}
    n_dev = max(1, _round_half_up(group_count * SPLIT_WEIGHTS["dev"] / 100))
    n_eval = max(1, _round_half_up(group_count * SPLIT_WEIGHTS["eval"] / 100))
    while n_dev + n_eval > group_count - 1:
        if n_dev >= n_eval and n_dev > 1:
            n_dev -= 1
        elif n_eval > 1:
            n_eval -= 1
        else:
            break
    return {"train": group_count - n_dev - n_eval, "dev": n_dev, "eval": n_eval}


def assign_splits(rows: list[dict], seed: int = DEFAULT_SEED):
    """Assign whole groups to train/dev/eval.  Returns (splits, group counts)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[group_key(row)].append(row)
    ordered = sorted(groups, key=lambda group: group_order_key(group, seed))
    targets = group_split_targets(len(ordered))

    n_dev = targets["dev"]
    n_eval = targets["eval"]
    dev_groups = set(ordered[:n_dev])
    eval_groups = set(ordered[n_dev:n_dev + n_eval])

    splits: dict[str, list[dict]] = {split: [] for split in SPLITS}
    for row in rows:
        group = group_key(row)
        if group in dev_groups:
            splits["dev"].append(row)
        elif group in eval_groups:
            splits["eval"].append(row)
        else:
            splits["train"].append(row)
    return splits, targets


def leak_check(splits: dict[str, list[dict]]) -> dict:
    """Prove no normalized duplicate straddles two splits.

    Three views: the full normalized (harari, parallel) pair, the normalized
    Harari side alone, and the group key.  All must be disjoint across splits.
    """
    pair_sets = {name: {pair_key(row) for row in rows} for name, rows in splits.items()}
    harari_sets = {name: {norm_harari(row["harari"]) for row in rows} for name, rows in splits.items()}
    group_sets = {name: {group_key(row) for row in rows} for name, rows in splits.items()}

    def cross(sets: dict[str, set]) -> int:
        names = list(sets)
        total = 0
        for i, left in enumerate(names):
            for right in names[i + 1:]:
                total += len(sets[left] & sets[right])
        return total

    pairs = cross(pair_sets)
    harari = cross(harari_sets)
    groups = cross(group_sets)
    return {
        "cross_split_normalized_pairs": pairs,
        "cross_split_normalized_harari": harari,
        "groups_in_multiple_splits": groups,
        "passed": pairs == 0 and harari == 0 and groups == 0,
    }


# ---------------------------------------------------------------------------
# I/O and manifest
# ---------------------------------------------------------------------------

def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    bad = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    if bad:
        print(f"warning: skipped {bad} malformed line(s) in {path}", file=sys.stderr)
    return rows


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            handle.write(line + "\n")


def _counts(rows: list[dict], field) -> dict:
    return dict(sorted(Counter(field(row) for row in rows).items()))


def _write_split(out: Path, name: str, rows: list[dict]) -> dict:
    sources = [row["harari"] for row in rows]
    targets = [row["parallel"] for row in rows]
    directions = [direction_of(row) for row in rows]
    files = {}
    for suffix, lines in (("src", sources), ("tgt", targets), ("direction", directions)):
        path = out / f"{name}.{suffix}"
        _write_lines(path, lines)
        files[suffix] = {"name": path.name, "lines": len(lines), "sha256": _sha256(path)}
    return {
        "rows": len(rows),
        "groups": len({group_key(row) for row in rows}),
        "by_language": _counts(rows, lambda row: row["lang"]),
        "by_direction": _counts(rows, direction_of),
        "by_confidence": _counts(rows, lambda row: row["confidence"]),
        "by_source_script": _counts(rows, lambda row: script_of(row["harari"])),
        "files": files,
    }


def build(input_path: Path, out_dir: Path, min_tokens: int, max_tokens: int,
          seed: int) -> dict:
    rows = load_jsonl(input_path)
    pipeline: list[dict] = []

    def record(step: str, kept: list[dict], dropped: Counter | None = None) -> None:
        entry = {
            "step": step,
            "rows": len(kept),
            "by_language": _counts(kept, lambda row: row.get("lang", "")),
        }
        if dropped:
            entry["dropped"] = dict(sorted(dropped.items()))
        pipeline.append(entry)

    record("input", rows)

    confident, dropped = filter_confidence(rows)
    record("confidence", confident, dropped)

    in_range, dropped = filter_length(confident, min_tokens, max_tokens)
    record("length", in_range, dropped)

    deduped = dedupe_rows(in_range)
    record("dedupe", deduped, Counter({"duplicate_pair": len(in_range) - len(deduped)}))

    contained = drop_containment(deduped)
    record("containment", contained, Counter({"contained_harari": len(deduped) - len(contained)}))

    splits, group_targets = assign_splits(contained, seed)
    leaks = leak_check(splits)

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_splits = {
        name: _write_split(out_dir, name, splits[name]) for name in SPLITS
    }

    all_rows = [row for name in SPLITS for row in splits[name]]
    manifest = {
        "version": 1,
        "generated_by": "scripts/mt/prepare_sent_data.py",
        "source": {
            "path": str(input_path.relative_to(ROOT)) if input_path.is_relative_to(ROOT) else str(input_path),
            "rows": len(rows),
        },
        "normalization": (
            "output: NFC, remove zero-width/control characters, collapse whitespace; "
            "matching: harari_ctx.normalize.normalize(to_canonical(text)) for Harari, "
            "normalize(text) for the translation"
        ),
        "rules": {
            "confidence": list(CONFIDENCE_KEEP),
            "length_tokens": {
                "min": min_tokens,
                "max": max_tokens,
                "counted_on": "whitespace tokens, each side, after cleaning",
                "why": (
                    "the floor removes one-token dictionary headwords so this is a "
                    "sentence split; raise --min-tokens 1 to keep them"
                ),
            },
            "dedupe": "normalized (harari, parallel); keep the highest confidence copy",
            "containment": (
                "drop a pair whose normalized Harari token sequence is a contiguous "
                "subsequence of a longer kept pair"
            ),
            "group_key": f"normalized first {GROUP_TOKENS} Harari tokens",
            "split": {
                "ratios": SPLIT_WEIGHTS,
                "seed": seed,
                "method": (
                    "groups ordered by sha256('<seed>\\0<group>'); dev then eval then "
                    "train; dev/eval get at least one group when there are >= 3"
                ),
            },
        },
        "pipeline": pipeline,
        "splits": manifest_splits,
        "group_targets": group_targets,
        "totals": {
            "rows": len(all_rows),
            "groups": len({group_key(row) for row in all_rows}),
            "by_language": _counts(all_rows, lambda row: row["lang"]),
            "by_direction": _counts(all_rows, direction_of),
            "by_confidence": _counts(all_rows, lambda row: row["confidence"]),
            "by_source_script": _counts(all_rows, lambda row: script_of(row["harari"])),
        },
        "leak_check": leaks,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--min-tokens", type=int, default=DEFAULT_MIN_TOKENS)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)

    if args.min_tokens < 1 or args.max_tokens < args.min_tokens:
        parser.error("need 1 <= --min-tokens <= --max-tokens")

    manifest = build(args.input, args.out, args.min_tokens, args.max_tokens, args.seed)
    print(
        f"wrote {args.out}: {manifest['totals']['rows']} rows "
        f"({', '.join(f'{k} {v}' for k, v in manifest['totals']['by_direction'].items())}), "
        f"leak check {'passed' if manifest['leak_check']['passed'] else 'FAILED'}",
        file=sys.stderr,
    )
    return 0 if manifest["leak_check"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
