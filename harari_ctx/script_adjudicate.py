"""Adjudicate cross-script headword conflicts in one whole-context request.

Why: results/lexicon_v1.json already shows which lexemes attest more than one
Ge'ez or Arabic spelling, but it cannot say which spelling is canonical. The
TECkit maps settle exactly the cases they cover; the rest can only be judged
against the whole corpus at once, so every remaining conflict rides in ONE
Savant request next to the compact corpus view and the grammar reference.

The artifact (results/script_conflict_adjudication.json) keeps every candidate,
the decision method, confidence and the raw model output, so no chosen form can
be quoted without its provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .client import complete
from .dataset import build_view, load_dataset
from .scripts import (
    ARAB_MAP_NAME,
    ETHI_MAP_NAME,
    build_mapping,
    normalize_arabic,
    normalize_ethiopic,
    resolve_map_path,
)

SCRIPTS = ("geez", "arabic")
DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_DERIVATION = "results/arabic_derivation.json"
DEFAULT_GRAMMAR = "results/grammar_reference.json"
DEFAULT_MAPS_DIR = "data/script_maps"
DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_OUT = "results/script_conflict_adjudication.json"

# Reasoning tokens count against max_tokens on SubQ and one request has to hold
# a decision for every remaining conflict, so the budget is far above the
# documented 16000 long-context floor: ~1200 records need ~40-60k tokens.
MAX_TOKENS = 64000
# A whole-conflict generation is much longer than a single long-context read:
# the first real run was still generating at the client's 1800s default, so
# the request gets a full hour instead of dying mid-answer.
REQUEST_TIMEOUT = 3600
# Only correspondences the derivation itself calls high-confidence
# (share >= 0.85) may pre-resolve a conflict.
MIN_DERIVATION_SHARE = 0.85

_NORMALIZERS = {"geez": normalize_ethiopic, "arabic": normalize_arabic}
# Matres lectionis are written inconsistently by the sources, so they are
# dropped before consonant skeletons are compared.
_MATRES = frozenset("اوي")


# ---------------------------------------------------------------------------
# Loading the conflicts
# ---------------------------------------------------------------------------


def load_conflicts(lexicon_path: str | Path = DEFAULT_LEXICON) -> list[dict]:
    """Every conflicting lexeme with all candidate forms and their support.

    Why from the flag: ``script_conflict`` is the lexicon's own rule (more than
    one canonical form in either script), so re-deriving it here could only
    disagree with the artifact this work starts from. The stats count is
    cross-checked to catch a stale or partial lexicon file.
    """
    doc = json.loads(Path(lexicon_path).read_text(encoding="utf-8"))
    conflicts: list[dict] = []
    for lexeme, record in sorted((doc.get("lexemes") or {}).items()):
        if not record.get("script_conflict"):
            continue
        scripts: dict[str, list[dict]] = {}
        for script in SCRIPTS:
            scripts[script] = [
                {
                    "form": cand.get("form") or "",
                    "count": cand.get("count") or 0,
                    "sources": list(cand.get("sources") or []),
                    "entry_ids": list(cand.get("entry_ids") or []),
                }
                for cand in (record.get("scripts") or {}).get(script) or []
            ]
        conflicts.append(
            {
                "lexeme": lexeme,
                "headwords": list(record.get("headwords") or []),
                "entry_ids": sorted(record.get("entry_ids") or []),
                "scripts": scripts,
            }
        )
    expected = (doc.get("stats") or {}).get("lexemes_with_script_conflict")
    if expected is not None and expected != len(conflicts):
        raise ValueError(
            f"{lexicon_path}: stats says {expected} conflicting lexemes, "
            f"flagged records say {len(conflicts)}"
        )
    return conflicts


# ---------------------------------------------------------------------------
# Deterministic pre-resolution
# ---------------------------------------------------------------------------


def _top_correspondence(record: dict, min_share: float) -> dict | None:
    """First correspondence at or above ``min_share``, else None.

    Why: the derivation table is ordered by count and only a high-share entry
    is deterministic evidence - a 0.001-share vowel guess must never decide a
    canonical spelling.
    """
    for cand in (record or {}).get("correspondences") or []:
        share = cand.get("share")
        if isinstance(share, (int, float)) and share >= min_share:
            return cand
    return None


def skeleton(arabic: str) -> str:
    """Consonant skeleton of an Arabic spelling (matres lectionis dropped).

    Why: the same Harari word is written with and without ا/و/ي across sources
    (dalil: دالل vs داليل), so keeping them would split one spelling in two.
    """
    return "".join(ch for ch in normalize_arabic(arabic) if ch not in _MATRES)


class ArabicDerivation:
    """Empirical Ge'ez -> Arabic consonant expectations.

    Why consonants only: the consonant rows of results/arabic_derivation.json
    agree at share > 0.98 while the vowel-order matres are weak (the 5th
    order's top letter has share 0.0009), so only the consonant skeleton is
    deterministic enough to pre-resolve a conflict.
    """

    def __init__(self, tables: dict, min_share: float = MIN_DERIVATION_SHARE):
        self._consonants: dict[str, str] = {}
        for base, record in ((tables or {}).get("geez_consonants") or {}).items():
            top = _top_correspondence(record, min_share)
            if top and top.get("arabic"):
                self._consonants[base] = top["arabic"]

    @classmethod
    def from_file(cls, path: str | Path = DEFAULT_DERIVATION) -> "ArabicDerivation":
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(doc.get("tables") or {})

    def consonant_skeleton(self, geez_form: str) -> str | None:
        """Arabic consonant skeleton implied by a Ge'ez spelling, or None.

        Why None: one unknown consonant row makes the whole derivation
        unusable - a partial skeleton would match by accident.
        """
        out: list[str] = []
        for ch in geez_form or "":
            cp = ord(ch)
            if not (0x1200 <= cp <= 0x135A):
                continue
            base = chr(0x1200 + ((cp - 0x1200) // 8) * 8)
            arabic = self._consonants.get(base)
            if not arabic:
                return None
            out.append(arabic)
        return skeleton("".join(out)) or None


def _map_matches(
    headwords: list[str], candidates: list[dict], mapping, script: str
) -> dict[int, str]:
    """{candidate index: headword} for candidates the TECkit map produces.

    Why a dict: the evidence string should cite the headword that actually
    mapped, and a candidate matched by several headwords is still one match.
    """
    mapped: dict[int, str] = {}
    for headword in headwords:
        result = mapping.transliterate(headword, script)
        if not result.ok:
            continue
        text = _NORMALIZERS[script](result.text)
        if not text:
            continue
        for index, cand in enumerate(candidates):
            if _NORMALIZERS[script](cand["form"]) == text:
                mapped.setdefault(index, headword)
    return mapped


def pre_resolve(conflicts: list[dict], mapping, derivation: ArabicDerivation) -> list[dict]:
    """Decide every conflict the deterministic resources already agree on.

    Why this order: a single attested form needs no decision; the TECkit map is
    exact evidence when it matches exactly one candidate; the consonant
    skeleton is weaker evidence and only runs once the Ge'ez form is settled,
    so the Arabic guess is never built on an unsettled spelling.
    """
    resolved: list[dict] = []
    for record in conflicts:
        out = {
            "lexeme": record["lexeme"],
            "headwords": record["headwords"],
            "entry_ids": record["entry_ids"],
            "scripts": {},
        }
        for script in SCRIPTS:
            candidates = record["scripts"][script]
            rec = {
                "candidates": candidates,
                "chosen": None,
                "method": "unresolved",
                "confidence": None,
                "evidence": "",
            }
            if len(candidates) == 1:
                rec.update(
                    chosen=candidates[0]["form"],
                    method="map",
                    confidence="single",
                    evidence=f"only attested {script} form",
                )
            elif candidates:
                hits = _map_matches(record["headwords"], candidates, mapping, script)
                if len(hits) == 1:
                    index, headword = next(iter(hits.items()))
                    rec.update(
                        chosen=candidates[index]["form"],
                        method="map",
                        confidence="high",
                        evidence=f"{headword!r} transliterates to it with the TECkit {script} map",
                    )
            out["scripts"][script] = rec

        geez = out["scripts"]["geez"]
        arabic = out["scripts"]["arabic"]
        if (
            arabic["method"] == "unresolved"
            and len(arabic["candidates"]) > 1
            and geez["chosen"]
        ):
            target = derivation.consonant_skeleton(geez["chosen"])
            if target:
                hits = [
                    index
                    for index, cand in enumerate(arabic["candidates"])
                    if skeleton(cand["form"]) == target
                ]
                if len(hits) == 1:
                    arabic.update(
                        chosen=arabic["candidates"][hits[0]]["form"],
                        method="map",
                        confidence="medium",
                        evidence=(
                            f"consonant skeleton {target} (from {geez['chosen']}) "
                            "matches only this candidate"
                        ),
                    )
        resolved.append(out)
    return resolved


# ---------------------------------------------------------------------------
# The one Savant request
# ---------------------------------------------------------------------------


def build_items(conflicts: list[dict]) -> list[dict]:
    """One item per still-ambiguous (lexeme, script) slot.

    Why per slot and not per lexeme: a pre-resolved form does not need to be
    repeated by the model, so asking only the ambiguous slots keeps the long
    generation as short as the evidence allows; the artifact still records one
    canonical form for each script of each lexeme.
    """
    items: list[dict] = []
    for record in conflicts:
        for script in SCRIPTS:
            rec = record["scripts"][script]
            if rec["method"] != "unresolved" or len(rec["candidates"]) < 2:
                continue
            other = "arabic" if script == "geez" else "geez"
            item = {
                "id": f"s{len(items) + 1:04d}",
                "lexeme": record["lexeme"],
                "script": script,
                "headwords": record["headwords"],
                "candidates": [cand["form"] for cand in rec["candidates"]],
                "counts": [cand["count"] for cand in rec["candidates"]],
            }
            fixed = record["scripts"][other]["chosen"]
            if fixed:
                item[f"{other}_fixed"] = fixed
            items.append(item)
    return items


def _task_text(item_count: int) -> str:
    return f"""TASK: cross-script headword adjudication for Harari dictionary lexemes.

The corpus above is the complete merged Harari digital dictionary, one entry
per line: H: headword  G: Ge'ez script  A: Arabic script  P: part of speech
D: definitions  S: source. The grammar reference is machine-readable JSON
compiled from Harari grammars; use it when the lexeme is a grammatical form.

Each item below is ONE lexeme and ONE script whose attested spellings conflict.
`candidates` lists the canonical spellings and `counts` how many dictionary
entries attest each. Decide which single candidate is the canonical spelling
of that lexeme in that script.

Rules:
- Choose exactly one candidate from that item's own list, copied character for
  character. Never invent a spelling.
- Use the corpus (the same lexeme in other entries, G/A pairs, definitions,
  sources) and the grammar reference; prefer the spelling the Harari evidence
  actually supports, not the shortest or most frequent one by default.
- `geez_fixed`/`arabic_fixed`, when present, is the already-decided form of the
  other script of the same lexeme - stay consistent with it.
- Ethiopic spelling notes: 6th-order syllables are the bare consonant, and a
  word-initial vowel may or may not carry its glottal carrier (አ/ዐ series).
- Arabic spelling notes: sources add or omit matres lectionis (ا و ي) freely;
  judge the consonants plus the vowels the corpus actually writes.
- `evidence`: at most 8 words citing headwords, source labels or grammar forms
  you actually saw.
- Answer EVERY item id - there are {item_count} items - exactly once, with one
  record each. No commentary outside the JSON.

Return ONLY this JSON shape (one record per item id, in any order):
{{"choices": [["s0001", "<candidate>", "<short citation>"]]}}
Each record is [id, form, evidence] - form copied from that item's candidates."""


def build_prompt(items: list[dict], view: str, grammar: dict) -> str:
    """One prompt: whole-corpus view, grammar reference, task, then the items.

    Why this order: the corpus is the stable prefix, so a retry after invalid
    JSON hits the prompt cache instead of paying for the whole prompt again.
    """
    grammar_text = json.dumps(grammar, ensure_ascii=False, separators=(",", ":"))
    item_lines = "\n".join(json.dumps(item, ensure_ascii=False) for item in items)
    return (
        f"{view}\n\n"
        "--- END OF CORPUS ---\n\n"
        "GRAMMAR REFERENCE (results/grammar_reference.json):\n"
        f"{grammar_text}\n\n"
        f"{_task_text(len(items))}\n\n"
        "--- ITEMS TO ADJUDICATE ---\n"
        f"{item_lines}\n"
    )


def extract_json(text: str) -> dict:
    """Take the outermost JSON object out of the model reply.

    Why outermost: models wrap JSON in prose or fences, and evidence strings
    may contain braces, so slicing from the first '{' to the last '}' is the
    only cut that cannot truncate the object.
    """
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"no JSON object in model output: {text[:400]}")
    return json.loads(text[start : end + 1])


def _choice_fields(record) -> tuple:
    """(id, form, evidence) out of a [id, form, evidence] record or an object.

    Why both: the prompt asks for the compact triple (a long generation is the
    bottleneck), but a model that answers with named keys is still saying the
    same thing - rejecting it would waste a 20-minute attempt on formatting.
    """
    if isinstance(record, (list, tuple)) and len(record) == 3:
        return record[0], record[1], record[2]
    if isinstance(record, dict):
        return record.get("id"), record.get("form"), record.get("evidence")
    return None, None, None


def validate_choices(payload: dict, items: list[dict]) -> dict:
    """Keep only well-formed choices; report everything else by id.

    Why not fail fast: one mangled record must not throw away the other
    thousand good ones, and the artifact has to show exactly which slots were
    missed, duplicated, unknown or filled with a non-candidate form.
    """
    expected = {item["id"]: item for item in items}
    problems: list[str] = []
    accepted: dict[str, dict] = {}
    rejected: list = []

    records = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        return {
            "choices": [],
            "missing": list(expected),
            "rejected": [],
            "problems": ["payload has no 'choices' list"],
        }

    for record in records:
        item_id, form, evidence = _choice_fields(record)
        if item_id is None and form is None and evidence is None:
            rejected.append(record)
            problems.append(f"choice is not [id, form, evidence]: {record!r}"[:200])
            continue
        if item_id not in expected:
            rejected.append(record)
            problems.append(f"unknown item id: {item_id!r}")
        elif item_id in accepted:
            rejected.append(record)
            problems.append(f"duplicate choice for {item_id}")
        elif not isinstance(form, str) or form.strip() not in expected[item_id]["candidates"]:
            rejected.append(record)
            problems.append(f"{item_id}: form {form!r} not in its candidate list")
        elif not isinstance(evidence, str) or not evidence.strip():
            rejected.append(record)
            problems.append(f"{item_id}: missing evidence")
        else:
            accepted[item_id] = {
                "id": item_id,
                "form": form.strip(),
                "evidence": evidence.strip(),
            }

    missing = [item_id for item_id in expected if item_id not in accepted]
    if missing:
        problems.append(
            f"missing choices for {len(missing)} item(s): {', '.join(missing[:10])}"
        )
    return {
        "choices": [accepted[i] for i in expected if i in accepted],
        "missing": missing,
        "rejected": rejected,
        "problems": problems,
    }


def _repair_suffix(previous: str, problems: list[str]) -> str:
    """Append the rejection reasons and the clipped previous reply.

    The prefix (corpus + grammar + task + items) stays byte-identical, so only
    this suffix is new to the cache.
    """
    return (
        "\n\n---\nYour previous reply was rejected for: "
        + "; ".join(problems[:10])
        + "\nPrevious reply (clipped):\n"
        + previous[:4000]
        + '\nReturn ONLY the JSON object {"choices": [[id, form, evidence], ...]} '
        "with exactly one record per item id."
    )


def adjudicate(
    items: list[dict],
    prompt: str,
    *,
    complete_fn=complete,
    model: str | None = None,
    max_tokens: int = MAX_TOKENS,
    timeout: int = REQUEST_TIMEOUT,
) -> dict:
    """Ask for one choice per item, retrying once on invalid output.

    Returns the best attempt (most accepted choices), not the last one: a retry
    that comes back worse must not erase the first reply's good choices.
    """
    attempts: list[dict] = []
    problems: list[str] = []
    best: dict | None = None

    for attempt in range(2):
        ask = prompt if attempt == 0 else prompt + _repair_suffix(attempts[-1]["raw"], problems)
        kwargs: dict = {"max_tokens": max_tokens, "timeout": timeout}
        if model:
            kwargs["model"] = model
        response = complete_fn(ask, **kwargs)
        attempts.append(
            {
                "attempt": attempt + 1,
                "model": response.get("model"),
                "seconds": response.get("seconds"),
                "usage": response.get("usage") or {},
                "raw": response.get("content") or "",
            }
        )
        try:
            payload = extract_json(attempts[-1]["raw"])
        except ValueError as exc:
            problems = [f"invalid JSON: {exc}"]
            continue
        result = validate_choices(payload, items)
        problems = result["problems"]
        if best is None or len(result["choices"]) > len(best["choices"]):
            best = result
        if not problems:
            break

    if best is None:
        best = {
            "choices": [],
            "missing": [item["id"] for item in items],
            "rejected": [],
            "problems": problems or ["no reply"],
        }
    return {
        "choices": best["choices"],
        "missed": best["missing"],
        "rejected": best["rejected"],
        "problems": best["problems"],
        "attempts": attempts,
        "prompt_chars": len(prompt),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
    }


# ---------------------------------------------------------------------------
# The artifact
# ---------------------------------------------------------------------------


def _usage_totals(attempts: list[dict]) -> dict:
    """Sum per-attempt usage so the token cost is quotable from the artifact."""
    totals: dict[str, int] = {}
    for attempt in attempts:
        usage = attempt.get("usage") or {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if isinstance(usage.get(key), int):
                totals[key] = totals.get(key, 0) + usage[key]
        details = usage.get("completion_tokens_details") or {}
        if isinstance(details.get("reasoning_tokens"), int):
            totals["reasoning_tokens"] = (
                totals.get("reasoning_tokens", 0) + details["reasoning_tokens"]
            )
        prompt_details = usage.get("prompt_tokens_details") or {}
        if isinstance(prompt_details.get("cached_tokens"), int):
            totals["cached_tokens"] = (
                totals.get("cached_tokens", 0) + prompt_details["cached_tokens"]
            )
    return totals


METHOD_NOTES = [
    "map = decided deterministically without the model: a TECkit map match, an Arabic consonant-skeleton match from the derivation table, or the only attested form; the confidence field says which (high, medium, single)",
    "savant = chosen by SubQ Savant in the one whole-context request; confidence 'model' means the model's evidence is recorded, not a calibrated score",
    "unresolved = no deterministic match and no valid model choice",
    "items are per (lexeme, script): pre-resolved slots are not asked again, so the model only spends output on ambiguous ones; the artifact still records one canonical form per script of every lexeme",
    "Arabic pre-resolution compares consonant skeletons only: the derivation table's consonant rows are high-share while its vowel matres are weak, and sources write matres inconsistently",
    "every candidate keeps the source labels and entry ids that attest it, so any chosen form can be traced back to the dataset entries",
]


def build_report(
    conflicts: list[dict],
    items: list[dict],
    outcome: dict,
    provenance: dict,
) -> dict:
    """Assemble the artifact: per-lexeme decisions, method counts, usage."""
    choices = {choice["id"]: choice for choice in outcome["choices"]}
    by_slot = {(item["lexeme"], item["script"]): item["id"] for item in items}
    methods: dict[str, Counter] = {script: Counter() for script in SCRIPTS}
    lexeme_methods: Counter = Counter()
    conflict_slots: Counter = Counter()
    pre_resolved: Counter = Counter()
    unresolved: Counter = Counter()
    lexemes: dict[str, dict] = {}

    for record in conflicts:
        entry = {"headwords": record["headwords"], "scripts": {}}
        slot_methods: list[str] = []
        for script in SCRIPTS:
            rec = record["scripts"][script]
            slot = {
                "candidates": rec["candidates"],
                "chosen": rec["chosen"],
                "method": rec["method"],
                "confidence": rec["confidence"],
                "evidence": rec["evidence"],
            }
            if rec["method"] == "unresolved":
                item_id = by_slot.get((record["lexeme"], script))
                choice = choices.get(item_id) if item_id else None
                if choice:
                    slot.update(
                        chosen=choice["form"],
                        method="savant",
                        confidence="model",
                        evidence=choice["evidence"],
                        item_id=item_id,
                    )
            methods[script][slot["method"]] += 1
            if len(rec["candidates"]) > 1:
                conflict_slots[script] += 1
                if slot["method"] == "map":
                    pre_resolved[script] += 1
                elif slot["method"] == "unresolved":
                    unresolved[script] += 1
                slot_methods.append(slot["method"])
            entry["scripts"][script] = slot
        if "unresolved" in slot_methods:
            entry["method"] = "unresolved"
        elif "savant" in slot_methods:
            entry["method"] = "savant"
        else:
            entry["method"] = "map"
        lexeme_methods[entry["method"]] += 1
        lexemes[record["lexeme"]] = entry

    stats = {
        "lexemes": len(conflicts),
        "conflict_slots": dict(sorted(conflict_slots.items())),
        "candidates_total": {
            script: sum(len(r["scripts"][script]) for r in conflicts)
            for script in SCRIPTS
        },
        "methods": {script: dict(sorted(methods[script].items())) for script in SCRIPTS},
        "lexeme_methods": dict(sorted(lexeme_methods.items())),
        "pre_resolved_conflicts": dict(sorted(pre_resolved.items())),
        "savant_items": len(items),
        "savant_answered": len(outcome["choices"]),
        "unresolved_conflicts": dict(sorted(unresolved.items())),
    }
    return {
        "generated_by": "harari_ctx.script_adjudicate",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": provenance,
        "stats": stats,
        "lexemes": lexemes,
        "savant": {
            "model": (outcome["attempts"][-1].get("model") if outcome["attempts"] else None),
            "prompt_chars": outcome["prompt_chars"],
            "prompt_sha256": outcome["prompt_sha256"],
            "items": items,
            "missed": outcome["missed"],
            "rejected": outcome["rejected"],
            "problems": outcome["problems"],
            "usage_totals": _usage_totals(outcome["attempts"]),
            "attempts": outcome["attempts"],
        },
        "notes": METHOD_NOTES,
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run(
    lexicon_path: str | Path = DEFAULT_LEXICON,
    dataset_path: str | Path = DEFAULT_DATASET,
    derivation_path: str | Path = DEFAULT_DERIVATION,
    grammar_path: str | Path = DEFAULT_GRAMMAR,
    maps_dir: str | Path = DEFAULT_MAPS_DIR,
    out_path: str | Path = DEFAULT_OUT,
    *,
    complete_fn=complete,
    model: str | None = None,
    max_tokens: int = MAX_TOKENS,
    batch_size: int | None = None,
) -> dict:
    """End to end: load, pre-resolve, ask Savant once, save the artifact.

    batch_size splits the conflict items into several requests. The corpus +
    grammar prefix is byte-identical across batches, so only the first batch
    pays the full prompt: reasoning per request stays small enough to finish
    instead of wandering until max_tokens runs out.
    """
    conflicts = load_conflicts(lexicon_path)
    entries = load_dataset(dataset_path)
    view = build_view(entries)
    grammar = json.loads(Path(grammar_path).read_text(encoding="utf-8"))
    derivation = ArabicDerivation.from_file(derivation_path)
    mapping, _ = build_mapping(
        resolve_map_path(maps_dir, ETHI_MAP_NAME),
        resolve_map_path(maps_dir, ARAB_MAP_NAME),
    )

    resolved = pre_resolve(conflicts, mapping, derivation)
    items = build_items(resolved)
    if batch_size and 0 < batch_size < len(items):
        outcomes = []
        for start in range(0, len(items), batch_size):
            chunk = items[start : start + batch_size]
            chunk_prompt = build_prompt(chunk, view, grammar)
            outcomes.append(
                adjudicate(
                    chunk,
                    chunk_prompt,
                    complete_fn=complete_fn,
                    model=model,
                    max_tokens=max_tokens,
                )
            )
        outcome = {
            "choices": [c for o in outcomes for c in o["choices"]],
            "missed": [m for o in outcomes for m in o["missed"]],
            "rejected": [r for o in outcomes for r in o["rejected"]],
            "problems": [p for o in outcomes for p in o["problems"]],
            "attempts": [a for o in outcomes for a in o["attempts"]],
            "prompt_chars": sum(o["prompt_chars"] for o in outcomes),
            "prompt_sha256": hashlib.sha256(
                "".join(o["prompt_sha256"] for o in outcomes).encode()
            ).hexdigest(),
            "batches": len(outcomes),
        }
    else:
        prompt = build_prompt(items, view, grammar)
        outcome = adjudicate(
            items, prompt, complete_fn=complete_fn, model=model, max_tokens=max_tokens
        )
    provenance = {
        "lexicon": str(lexicon_path),
        "dataset": str(dataset_path),
        "arabic_derivation": str(derivation_path),
        "grammar_reference": str(grammar_path),
        "script_maps": str(maps_dir),
        "corpus_entries": len(entries),
        "corpus_view_chars": len(view),
    }
    report = build_report(resolved, items, outcome, provenance)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    """Run on the real artifacts and print the counts the report needs."""
    parser = argparse.ArgumentParser(
        prog="harari_ctx.script_adjudicate",
        description="Adjudicate cross-script conflicts in one whole-context request.",
    )
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--derivation", default=DEFAULT_DERIVATION)
    parser.add_argument("--grammar", default=DEFAULT_GRAMMAR)
    parser.add_argument("--maps-dir", default=DEFAULT_MAPS_DIR)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    parser.add_argument("--batch-size", type=int, default=None)
    args = parser.parse_args(argv)

    report = run(
        args.lexicon,
        args.dataset,
        args.derivation,
        args.grammar,
        args.maps_dir,
        args.out,
        model=args.model,
        max_tokens=args.max_tokens,
        batch_size=args.batch_size,
    )
    stats = report["stats"]
    print(
        f"lexemes={stats['lexemes']} conflict_slots={stats['conflict_slots']} "
        f"pre_resolved={stats['pre_resolved_conflicts']} "
        f"items={stats['savant_items']} answered={stats['savant_answered']} "
        f"unresolved={stats['unresolved_conflicts']}"
    )
    print(f"lexeme_methods={stats['lexeme_methods']}")
    print(f"usage={report['savant']['usage_totals']}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
