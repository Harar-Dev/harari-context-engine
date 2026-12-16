#!/usr/bin/env python3
"""Build Harari MT training files from the parallel splits.

Why this exists: the Harari project already has leak-free parallel splits
(train/dev/eval). This script turns them into plain text src/tgt files that a
seq2seq trainer can consume, plus a manifest so every count is auditable.

Input rows look like::

    {"harariText": "...", "translation": "...", "languagePair": "har-am", ...}

Only Harari-to-X directions are emitted. The default is har-en and har-am
(the directions the product serves); pass ``--directions har-en,har-am,har-om``
to include Oromo. Harari is always the source side.

Output layout under ``--out`` (default ``data/mt``)::

    train.src train.tgt train.direction
    dev.src   dev.tgt   dev.direction
    eval.src  eval.tgt  eval.direction
    manifest.json

The ``.direction`` sidecar keeps the combined files usable for multilingual
training and per-direction scoring without embedding a language token in the
text itself.

Normalisation is deliberately light: NFC, remove zero-width/control noise,
collapse whitespace. ``harari_ctx.normalize.normalize`` is built for headword
*matching* (it strips diacritics and casefolds), which would destroy information
a translation model needs; it is only used here to drop pairs whose two sides
are the same after matching.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harari_ctx.normalize import normalize  # noqa: E402

DEFAULT_SPLITS = Path("/home/hash/projects/harari/external_sources/splits")
DEFAULT_FALLBACK = ROOT / "results" / "parallel_corpus.jsonl"
DEFAULT_OUT = ROOT / "data" / "mt"
SPLITS = ("train", "dev", "eval")
DEFAULT_DIRECTIONS = ("har-en", "har-am")

_ETHIOPIC = re.compile(r"[\u1200-\u137F]")
_LATIN = re.compile(r"[A-Za-z]")
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u200e\u200f"), None)


def clean_text(text: str) -> str:
    """Light, lossless-ish cleanup shared by both sides.

    NFC keeps Ethiopic syllables composed. Invisible characters come from PDF
    extraction and would otherwise become fake n-grams. Whitespace collapse
    matters because the book sources wrap glosses across lines.
    """
    text = unicodedata.normalize("NFC", text or "")
    text = text.translate(_INVISIBLE)
    # Drop remaining control characters but keep normal punctuation.
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf") or ch in "\n\t")
    return " ".join(text.split())


def script_of(text: str) -> str:
    """Classify a Harari string as ethiopic, latin, mixed or other.

    WHY it matters: har-en rows mix Ge'ez-script Harari with Latin
    transliteration, which is a different input distribution for one model.
    The manifest records the split so the mismatch is visible, not hidden.
    """
    ethiopic = len(_ETHIOPIC.findall(text))
    latin = len(_LATIN.findall(text))
    if ethiopic and latin:
        return "mixed"
    if ethiopic:
        return "ethiopic"
    if latin:
        return "latin"
    return "other"


def _load_jsonl(path: Path):
    """Yield parsed rows, skipping blank lines and counting bad JSON."""
    bad = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                bad += 1
    if bad:
        print(f"warning: skipped {bad} malformed line(s) in {path}", file=sys.stderr)


def _pair_from_row(row: dict) -> tuple[str, str, str] | None:
    """Extract (source, target, direction) from a split row or fallback row."""
    if "harariText" in row and "translation" in row:
        source, target = row["harariText"], row["translation"]
        direction = row.get("languagePair", "")
    elif "harari" in row and "parallel" in row:
        source, target = row["harari"], row["parallel"]
        lang = row.get("lang", "")
        direction = f"har-{lang}" if lang else ""
    else:
        return None
    if not direction.startswith("har-"):
        return None
    return source, target, direction


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Always end with a newline, even for an empty split, so line counts are
    # unambiguous (an empty file means zero rows).
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            handle.write(line + "\n")


def build(args: argparse.Namespace) -> dict:
    """Read the source, write the files, return the manifest."""
    directions = tuple(d.strip() for d in args.directions.split(",") if d.strip())
    unknown = [d for d in directions if not re.fullmatch(r"har-(en|am|om)", d)]
    if unknown:
        raise SystemExit(f"unsupported direction(s): {', '.join(unknown)}")

    splits_dir = Path(args.splits_dir)
    source_kind = "splits"
    source_report: dict = {}
    rows_by_split: dict[str, list[dict]] = {split: [] for split in SPLITS}

    if (splits_dir / "train.jsonl").exists():
        for split in SPLITS:
            path = splits_dir / f"{split}.jsonl"
            if path.exists():
                rows_by_split[split] = list(_load_jsonl(path))
        report_path = splits_dir / "report.json"
        if report_path.exists():
            source_report = json.loads(report_path.read_text(encoding="utf-8"))
    elif Path(args.fallback).exists():
        # Last resort: the in-repo parallel corpus has no leak-free split, so
        # everything goes to train and dev/eval stay empty. Training can still
        # run; honest evaluation needs the real splits.
        source_kind = "fallback"
        print(
            f"warning: {splits_dir} has no train.jsonl; using {args.fallback} as train only",
            file=sys.stderr,
        )
        rows_by_split["train"] = list(_load_jsonl(Path(args.fallback)))
    else:
        raise SystemExit(f"no splits at {splits_dir} and no fallback at {args.fallback}")

    dropped = Counter()
    seen_fallback_keys: set[tuple[str, str, str]] = set()
    manifest_splits: dict[str, dict] = {}

    for split in SPLITS:
        sources: list[str] = []
        targets: list[str] = []
        split_directions: list[str] = []
        by_direction: Counter = Counter()
        by_script: Counter = Counter()

        for row in rows_by_split[split]:
            pair = _pair_from_row(row)
            if pair is None:
                dropped["missing_fields"] += 1
                continue
            source, target, direction = pair
            if direction not in directions:
                dropped[f"direction:{direction}"] += 1
                continue
            source = clean_text(source)
            target = clean_text(target)
            if not source or not target:
                dropped["empty_side"] += 1
                continue
            if normalize(source) == normalize(target):
                dropped["identity_pair"] += 1
                continue
            if source_kind == "fallback":
                key = (normalize(source), normalize(target), direction)
                if key in seen_fallback_keys:
                    dropped["duplicate_fallback"] += 1
                    continue
                seen_fallback_keys.add(key)

            sources.append(source)
            targets.append(target)
            split_directions.append(direction)
            by_direction[direction] += 1
            by_script[script_of(source)] += 1

        out = Path(args.out)
        files = {}
        for suffix, lines in (("src", sources), ("tgt", targets), ("direction", split_directions)):
            path = out / f"{split}.{suffix}"
            _write_lines(path, lines)
            files[suffix] = {"name": path.name, "lines": len(lines), "sha256": _sha256(path)}

        manifest_splits[split] = {
            "rows": len(sources),
            "by_direction": dict(sorted(by_direction.items())),
            "by_source_script": dict(sorted(by_script.items())),
            "files": files,
        }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = {
        "version": 1,
        "generated_by": "scripts/mt/prepare_data.py",
        "source": {
            "kind": source_kind,
            "input_counts": {
                key: source_report.get(key)
                for key in ("input", "train", "dev", "eval", "rejected")
                if key in source_report
            },
        },
        "directions": list(directions),
        "normalization": "NFC; remove zero-width/control characters; collapse whitespace",
        "splits": manifest_splits,
        "totals": {
            "rows": sum(s["rows"] for s in manifest_splits.values()),
            "by_direction": dict(sorted(
                sum(
                    (Counter(s["by_direction"]) for s in manifest_splits.values()),
                    Counter(),
                ).items()
            )),
        },
        "dropped": dict(sorted(dropped.items())),
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--splits-dir", default=str(DEFAULT_SPLITS),
                        help="directory with train/dev/eval/rejected.jsonl")
    parser.add_argument("--fallback", default=str(DEFAULT_FALLBACK),
                        help="parallel corpus used only when the splits are absent")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="output directory")
    parser.add_argument("--directions", default=",".join(DEFAULT_DIRECTIONS),
                        help="comma-separated har-X directions (default: har-en,har-am)")
    args = parser.parse_args(argv)

    manifest = build(args)
    totals = manifest["totals"]
    print(f"wrote {totals['rows']} pairs to {args.out}")
    for split, info in manifest["splits"].items():
        counts = ", ".join(f"{k}={v}" for k, v in info["by_direction"].items()) or "none"
        print(f"  {split:5s} {info['rows']:6d}  ({counts})")
    if manifest["dropped"]:
        print("  dropped: " + ", ".join(f"{k}={v}" for k, v in manifest["dropped"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
