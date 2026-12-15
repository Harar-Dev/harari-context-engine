"""Cross-source agreement evaluation with Leslau as the reference authority.

Why: eight sources describe the same Harari lexicon, but each words a gloss
its own way. Before senses from different sources can be merged (Phase 7) we
need to know how often they actually agree. This module pairs a non-Leslau
entry with the Leslau entry for the same normalized headword, records a model
judge's verdict for every pair, and reports per-source agreement rates.

The pairing is deterministic (sorted candidates, seeded sample), so the exact
sample can be rebuilt from the seed and cap stored in the summary. Judging is
NOT done by this code: the verdicts are authored in the agent's reasoning over
the whole corpus and passed back in, because a string heuristic cannot decide
whether "funnel" and "a tube for pouring" are the same sense.
"""
from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from .dataset import load_dataset
from .normalize import normalize

DATA_ROOT = Path("/home/hash/projects/harari")
DEFAULT_DATASET = DATA_ROOT / "dictionary-engine" / "data" / "processed" / "dataset.slim.json"
DEFAULT_PAGES = DATA_ROOT / "extracted" / "dictionary"
DEFAULT_SEED = 1963
DEFAULT_CAP = 400
DEFAULT_JSONL = "results/cross_source_eval.jsonl"
DEFAULT_JSON = "results/cross_source_eval.json"

VERDICTS = ("agree", "partial", "conflict", "insufficient")
MAX_SENSES = 4
MAX_CONFLICT_EXAMPLES = 10

# Headword fields used to bridge scripts: most non-Leslau sources store the
# Ethiopic headword while Leslau's main entry is Latin transliteration.
_FORM_FIELDS = ("headword", "headword_geez", "headword_arabic")


def source_label(entry: dict) -> str:
    """Human-readable source name, falling back to the extraction method."""
    src = entry.get("source") or {}
    return (src.get("label") or src.get("method") or "unknown").strip()


def is_leslau_source(entry: dict) -> bool:
    """Whether an entry belongs to Leslau's dictionary.

    Why a method check as well as a label check: many Leslau entries in the
    merged dataset carry the original dictionary line as their ``label``
    instead of a source name. Those entries are page extractions
    (vision/ocr+vision); every non-Leslau source was imported, so the method
    separates them without hard-coding 200 malformed labels.
    """
    src = entry.get("source") or {}
    label = (src.get("label") or "").strip()
    if not label or "leslau" in label.casefold():
        return True
    return src.get("method") in ("vision", "ocr+vision")


def entry_forms(entry: dict) -> list[dict]:
    """Normalized spellings an entry can be matched under, with their field.

    Duplicates are dropped because the same string in two fields is still one
    key; field order is kept so the primary headword wins over script variants.
    """
    forms: list[dict] = []
    seen: set[str] = set()
    for field in _FORM_FIELDS:
        value = (entry.get(field) or "").strip()
        if not value:
            continue
        form = normalize(value)
        if form and form not in seen:
            seen.add(form)
            forms.append({"field": field, "form": form})
    return forms


def entry_gloss(entry: dict, max_senses: int = MAX_SENSES) -> str:
    """First few sense definitions, joined so a gloss can be quoted in evidence."""
    senses = []
    for sense in (entry.get("senses") or [])[:max_senses]:
        definition = (sense.get("definition") or "").strip()
        if definition:
            senses.append(definition)
    return " | ".join(senses)


def _sort_key(entry: dict) -> tuple[str, str]:
    return ((entry.get("headword") or ""), (entry.get("id") or ""))


def build_leslau_index(entries: list[dict]) -> dict[str, list[dict]]:
    """Map every normalized Leslau spelling to the entries that use it.

    Buckets are sorted so choosing the first match is deterministic across
    runs and machines.
    """
    index: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        if not is_leslau_source(entry):
            continue
        for form in entry_forms(entry):
            index[form["form"]].append(entry)
    for bucket in index.values():
        bucket.sort(key=_sort_key)
    return dict(index)


def build_candidates(entries: list[dict]) -> list[dict]:
    """All non-Leslau entry / Leslau entry pairs sharing a normalized form.

    One pair per (source entry, Leslau entry): a pair matched through both its
    Latin and Ge'ez spellings is still the same comparison and must not get
    two verdicts.
    """
    index = build_leslau_index(entries)
    candidates: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        if is_leslau_source(entry):
            continue
        for form in entry_forms(entry):
            # A script variant of a one-character form is too weak a bridge
            # (a stray "a" matches half the affixes); the primary headword is
            # still allowed at any length.
            if form["field"] != "headword" and len(form["form"]) < 2:
                continue
            for leslau in index.get(form["form"], []):
                key = (entry.get("id") or "", leslau.get("id") or "")
                if not key[0] or not key[1] or key in seen:
                    continue
                seen.add(key)
                candidates.append(
                    {
                        "pair_id": f"{key[0]}~{key[1]}",
                        "source_id": key[0],
                        "leslau_id": key[1],
                        "source": source_label(entry),
                        "matched_field": form["field"],
                        "matched_form": form["form"],
                    }
                )
    candidates.sort(key=lambda c: (c["matched_form"], c["source_id"], c["leslau_id"]))
    return candidates


def sample_pairs(candidates: list[dict], *, seed: int = DEFAULT_SEED, cap: int = DEFAULT_CAP) -> list[dict]:
    """Seeded, source-balanced sample of candidate pairs.

    Why round-robin instead of a plain draw: Gey Sinan alone supplies most
    matches, so a uniform sample would leave the smaller sources with a
    handful of pairs and their agreement rates would be noise. Sources take
    turns until the cap is reached; leftover slots go to the largest source.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    for candidate in candidates:
        groups[candidate["source"]].append(candidate)

    rng = random.Random(seed)
    queues: list[list[dict]] = []
    for label in sorted(groups):
        queue = sorted(groups[label], key=lambda c: c["pair_id"])
        rng.shuffle(queue)
        queues.append(queue)

    picked: list[dict] = []
    while len(picked) < cap and any(queues):
        for queue in queues:
            if queue and len(picked) < cap:
                picked.append(queue.pop())
    picked.sort(key=lambda c: c["pair_id"])
    return picked


def load_page_entries(pages_dir: str | Path | None) -> list[dict]:
    """Load the Leslau page extractions used as the independent authority.

    Some page files are a bare list, others wrap the entries in an object, so
    both shapes are accepted. A missing directory means no authority check
    rather than a crash: pairing still works from the merged dataset alone.
    """
    if not pages_dir:
        return []
    root = Path(pages_dir)
    if not root.is_dir():
        return []
    pages: list[dict] = []
    for path in sorted(root.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        entries = doc if isinstance(doc, list) else doc.get("entries") or []
        for i, entry in enumerate(entries):
            if isinstance(entry, dict) and entry.get("headword"):
                pages.append(dict(entry, _page_id=f"{path.stem}:{i}"))
    return pages


def build_authority_index(pages: list[dict]) -> dict[str, list[dict]]:
    """Normalized page headword -> page entries, for checking the Leslau gloss."""
    index: dict[str, list[dict]] = defaultdict(list)
    for entry in pages:
        form = normalize(entry.get("headword") or "")
        if form:
            index[form].append(entry)
    for bucket in index.values():
        bucket.sort(key=lambda e: (e.get("_page_id") or ""))
    return dict(index)


def _authority_gloss(leslau: dict, authority: dict[str, list[dict]]) -> dict:
    """The page-extraction gloss for a Leslau entry, when one exists.

    Why match on the headword and not the page: the merged dataset stores the
    printed page number while the extraction files are named by PDF page, so
    the two numbers differ by an offset that is not safe to assume. The
    headword is the stable key; the extraction's own page is kept alongside it
    so a reader can verify the citation.
    """
    form = normalize(leslau.get("headword") or "")
    matches = authority.get(form) or []
    if not matches:
        return {}
    page = (leslau.get("source") or {}).get("page")
    same_page = [m for m in matches if (m.get("source") or {}).get("page") == page]
    chosen = (same_page or matches)[0]
    return {
        "leslau_page": page,
        "authority_id": chosen.get("_page_id"),
        "authority_page": (chosen.get("source") or {}).get("page"),
        "authority_gloss": entry_gloss(chosen),
    }


def build_sample(
    entries: list[dict],
    *,
    pages: list[dict] | None = None,
    seed: int = DEFAULT_SEED,
    cap: int = DEFAULT_CAP,
) -> tuple[list[dict], int]:
    """Build the judged pairs and return them with the candidate count."""
    candidates = build_candidates(entries)
    picked = sample_pairs(candidates, seed=seed, cap=cap)
    by_id = {entry.get("id"): entry for entry in entries}
    authority = build_authority_index(pages or [])
    pairs: list[dict] = []
    for candidate in picked:
        source = by_id[candidate["source_id"]]
        leslau = by_id[candidate["leslau_id"]]
        record = {
            "pair_id": candidate["pair_id"],
            "source": candidate["source"],
            "source_id": candidate["source_id"],
            "leslau_id": candidate["leslau_id"],
            "source_headword": source.get("headword") or "",
            "leslau_headword": leslau.get("headword") or "",
            "matched_field": candidate["matched_field"],
            "matched_form": candidate["matched_form"],
            "source_gloss": entry_gloss(source),
            "leslau_gloss": entry_gloss(leslau),
        }
        record.update(_authority_gloss(leslau, authority))
        pairs.append(record)
    return pairs, len(candidates)


def validate_verdicts(pairs: list[dict], payload) -> dict:
    """Keep only well-formed verdicts and report every pair that was missed.

    Why not fail on the first bad record: one malformed line must not throw
    away the other verdicts, and the artifact has to name the rejected ones.
    """
    expected = [pair["pair_id"] for pair in pairs]
    expected_set = set(expected)
    if isinstance(payload, dict):
        payload = payload.get("verdicts")
    problems: list[str] = []
    accepted: dict[str, dict] = {}
    rejected: list = []

    if not isinstance(payload, list):
        return {
            "verdicts": [],
            "missing": expected,
            "rejected": [],
            "problems": ["payload has no verdict list"],
        }

    for item in payload:
        if not isinstance(item, dict):
            rejected.append(item)
            problems.append(f"verdict is not an object: {item!r}"[:200])
            continue
        pair_id = item.get("pair_id")
        verdict = item.get("verdict")
        if isinstance(verdict, str):
            verdict = verdict.strip().lower()
        evidence = item.get("evidence")
        if pair_id not in expected_set:
            rejected.append(item)
            problems.append(f"unknown pair_id: {pair_id!r}")
        elif pair_id in accepted:
            rejected.append(item)
            problems.append(f"duplicate verdict for {pair_id}")
        elif verdict not in VERDICTS:
            rejected.append(item)
            problems.append(f"{pair_id}: verdict {verdict!r} not in {VERDICTS}")
        elif not isinstance(evidence, str) or not evidence.strip():
            rejected.append(item)
            problems.append(f"{pair_id}: missing evidence")
        else:
            accepted[pair_id] = {
                "pair_id": pair_id,
                "verdict": verdict,
                "evidence": evidence.strip(),
            }

    missing = [pair_id for pair_id in expected if pair_id not in accepted]
    if missing:
        problems.append(f"missing verdicts for {len(missing)} pair(s): {', '.join(missing[:10])}")
    return {
        "verdicts": [accepted[pair_id] for pair_id in expected if pair_id in accepted],
        "missing": missing,
        "rejected": rejected,
        "problems": problems,
    }


def load_verdicts(path: str | Path) -> list[dict]:
    """Read verdicts from JSONL (one object per line) or a JSON list/document."""
    text = Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".jsonl"):
        records = []
        for number, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
        return records
    doc = json.loads(text)
    if isinstance(doc, dict):
        return doc.get("verdicts") or []
    return doc


def summarize(
    pairs: list[dict],
    verdicts: list[dict],
    *,
    dataset_path: str | Path,
    seed: int,
    cap: int,
    candidates: int,
    conflict_cap: int = MAX_CONFLICT_EXAMPLES,
) -> dict:
    """Aggregate verdicts into per-source rates and capped conflict examples.

    ``agree_rate`` is strict same-sense agreement; ``compatible_rate`` also
    counts partial (broader/narrower) glosses, because Phase 7 may merge those
    while it must never merge a conflict.
    """
    by_id = {pair["pair_id"]: pair for pair in pairs}
    counts = {verdict: 0 for verdict in VERDICTS}
    per_source: dict[str, dict] = {}
    conflicts: list[dict] = []

    for verdict in verdicts:
        pair = by_id[verdict["pair_id"]]
        counts[verdict["verdict"]] += 1
        bucket = per_source.setdefault(
            pair["source"],
            {"pairs": 0, "counts": {v: 0 for v in VERDICTS}},
        )
        bucket["pairs"] += 1
        bucket["counts"][verdict["verdict"]] += 1
        if verdict["verdict"] == "conflict" and len(conflicts) < conflict_cap:
            conflicts.append(
                {
                    "pair_id": pair["pair_id"],
                    "source": pair["source"],
                    "source_headword": pair["source_headword"],
                    "leslau_headword": pair["leslau_headword"],
                    "source_gloss": pair["source_gloss"],
                    "leslau_gloss": pair["leslau_gloss"],
                    "evidence": verdict["evidence"],
                }
            )

    for bucket in per_source.values():
        n = bucket["pairs"]
        bucket["agree_rate"] = round(bucket["counts"]["agree"] / n, 4) if n else 0.0
        bucket["compatible_rate"] = (
            round((bucket["counts"]["agree"] + bucket["counts"]["partial"]) / n, 4) if n else 0.0
        )
        bucket["conflict_rate"] = round(bucket["counts"]["conflict"] / n, 4) if n else 0.0
        bucket["insufficient_rate"] = round(bucket["counts"]["insufficient"] / n, 4) if n else 0.0

    return {
        "generated_by": "harari_ctx.evaluate",
        "dataset": str(dataset_path),
        "sample": {
            "seed": seed,
            "cap": cap,
            "candidates": candidates,
            "selected": len(pairs),
            "pair_ids": [pair["pair_id"] for pair in pairs],
        },
        "verdicts": counts,
        "per_source": {label: per_source[label] for label in sorted(per_source)},
        "conflict_examples": conflicts,
        "verdict_definitions": {
            "agree": "same sense, worded differently",
            "partial": "broader/narrower gloss or only some senses overlap",
            "conflict": "different sense, no overlap",
            "insufficient": "cannot be judged from the available glosses",
        },
    }


def run_sample(
    dataset_path: str | Path = DEFAULT_DATASET,
    pages_dir: str | Path | None = DEFAULT_PAGES,
    *,
    seed: int = DEFAULT_SEED,
    cap: int = DEFAULT_CAP,
) -> list[dict]:
    entries = load_dataset(dataset_path)
    pages = load_page_entries(pages_dir)
    pairs, _ = build_sample(entries, pages=pages, seed=seed, cap=cap)
    return pairs


def run_record(
    verdicts_path: str | Path,
    dataset_path: str | Path = DEFAULT_DATASET,
    pages_dir: str | Path | None = DEFAULT_PAGES,
    *,
    seed: int = DEFAULT_SEED,
    cap: int = DEFAULT_CAP,
    jsonl_path: str | Path = DEFAULT_JSONL,
    json_path: str | Path = DEFAULT_JSON,
) -> dict:
    """Rebuild the sample, join the authored verdicts and write both artifacts.

    Why rebuild instead of trusting a saved pair list: the sample is a pure
    function of (dataset, seed, cap), so a verdict can only be recorded if it
    belongs to the sample those parameters actually produce.
    """
    entries = load_dataset(dataset_path)
    pages = load_page_entries(pages_dir)
    pairs, candidates = build_sample(entries, pages=pages, seed=seed, cap=cap)
    result = validate_verdicts(pairs, load_verdicts(verdicts_path))
    if result["missing"]:
        raise ValueError("; ".join(result["problems"]))

    by_id = {pair["pair_id"]: pair for pair in pairs}
    lines = []
    for verdict in result["verdicts"]:
        lines.append({**by_id[verdict["pair_id"]], **verdict})

    summary = summarize(
        pairs,
        result["verdicts"],
        dataset_path=dataset_path,
        seed=seed,
        cap=cap,
        candidates=candidates,
    )
    jsonl = Path(jsonl_path)
    js = Path(json_path)
    jsonl.parent.mkdir(parents=True, exist_ok=True)
    js.parent.mkdir(parents=True, exist_ok=True)
    jsonl.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in lines) + "\n",
        encoding="utf-8",
    )
    js.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.evaluate",
        description="Cross-source agreement evaluation against Leslau.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sample = sub.add_parser("sample", help="print the deterministic pair sample")
    sample.add_argument("--dataset", default=str(DEFAULT_DATASET))
    sample.add_argument("--pages", default=str(DEFAULT_PAGES))
    sample.add_argument("--seed", type=int, default=DEFAULT_SEED)
    sample.add_argument("--cap", type=int, default=DEFAULT_CAP)
    sample.add_argument("--out", default=None, help="JSONL path (stdout when omitted)")

    record = sub.add_parser("record", help="record authored verdicts and write the artifacts")
    record.add_argument("--verdicts", required=True)
    record.add_argument("--dataset", default=str(DEFAULT_DATASET))
    record.add_argument("--pages", default=str(DEFAULT_PAGES))
    record.add_argument("--seed", type=int, default=DEFAULT_SEED)
    record.add_argument("--cap", type=int, default=DEFAULT_CAP)
    record.add_argument("--jsonl", default=DEFAULT_JSONL)
    record.add_argument("--json", default=DEFAULT_JSON)

    args = parser.parse_args(argv)
    if args.cmd == "sample":
        pairs = run_sample(args.dataset, args.pages, seed=args.seed, cap=args.cap)
        text = "\n".join(json.dumps(pair, ensure_ascii=False) for pair in pairs) + "\n"
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            print(f"wrote {len(pairs)} pairs to {out}")
        else:
            print(text, end="")
        return 0

    summary = run_record(
        args.verdicts,
        args.dataset,
        args.pages,
        seed=args.seed,
        cap=args.cap,
        jsonl_path=args.jsonl,
        json_path=args.json,
    )
    print(f"pairs={summary['sample']['selected']} verdicts={summary['verdicts']}")
    for label, bucket in summary["per_source"].items():
        print(
            f"  {label}: n={bucket['pairs']} agree={bucket['agree_rate']} "
            f"compatible={bucket['compatible_rate']} conflict={bucket['conflict_rate']}"
        )
    print(f"wrote {args.jsonl} and {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
