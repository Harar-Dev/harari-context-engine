"""Write-back layer: unified lexicon v1 -> derived dataset v2 (Phase 5).

Why: ``results/lexicon_v1.json`` is an analysis view.  It folds the 31,756
merged entries into 19,131 lexemes with unified senses, but it has no
canonical headword, no resolved POS and no Arabic proposals, and it is keyed
by normalized spelling only.  This module turns it into a *new* derived
dataset (``data/derived/dataset_v2.json``) while the original
dictionary-engine dataset is only ever read:

- every lexeme gets one elected headword (most sources, then source
  priority, then canonical transliteration - see ``elect_headword``);
- the unified senses are carried unchanged, variants and entry ids included,
  so every sense keeps its provenance;
- script forms are marked ``attested`` or ``derived``; Arabic proposals come
  from the saved Ge'ez->Arabic tables in ``results/arabic_derivation.json``
  and only high-confidence ones are attached;
- POS and script conflicts are resolved by documented rules when the data
  has a majority and flagged for a curator otherwise;
- ``results/writeback_diff.json`` records what changed, and the build fails
  closed if an original entry id is lost, duplicated or split.

Nothing here overwrites the source dataset: ``run`` writes only the two
output paths it is given.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .arabic import (
    HIGH_SHARE,
    MEDIUM_SHARE,
    MIN_SUPPORT,
    MIN_VOWEL_PROB,
    VOWEL_LETTERS,
    split_syllable,
)
from .dataset import load_dataset
from .translit import to_canonical

DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_ARABIC = "results/arabic_derivation.json"
DEFAULT_OUT = "data/derived/dataset_v2.json"
DEFAULT_DIFF = "results/writeback_diff.json"
DEFAULT_MAPS_DIR = "data/script_maps"

SCHEMA_VERSION = "dataset.v2"
MAX_EXAMPLES = 25
SCRIPTS = ("latin", "geez", "arabic")

# ---------------------------------------------------------------------------
# Source priority
# ---------------------------------------------------------------------------
# Curation priority for the headword election, highest first.  This is a
# policy, not a measured reliability: it only breaks ties once two spellings
# are attested by the same number of distinct sources.  The order follows the
# nature of the sources - the scholarly reference dictionary first, then the
# institutional and curated dictionaries, then community data, then
# machine-derived entries.
SOURCE_PRIORITY: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("leslau", ("leslau",)),
    ("ritma-academy", ("ritma academy",)),
    ("harari-amharic", ("harari-amharic",)),
    ("gey-sinan", ("gey sinan",)),
    ("glosbe", ("glosbe",)),
    ("corpus-attested", ("corpus-attested",)),
)
MACHINE_SOURCES = frozenset({"vision", "ocr+vision"})
MACHINE_SOURCE_RANK = len(SOURCE_PRIORITY)
UNKNOWN_SOURCE_RANK = len(SOURCE_PRIORITY) + 1


def source_rank(label: str) -> int:
    """Priority of one source label; lower wins.

    Only the documented policy above is applied, so the same label always
    ranks the same in the election and in the diff examples.
    """
    text = (label or "").casefold()
    for rank, (_, markers) in enumerate(SOURCE_PRIORITY):
        if any(marker in text for marker in markers):
            return rank
    if text in MACHINE_SOURCES:
        return MACHINE_SOURCE_RANK
    return UNKNOWN_SOURCE_RANK


# ---------------------------------------------------------------------------
# Entry index (read-only view of the original dataset)
# ---------------------------------------------------------------------------


def _entry_tags(entry: dict) -> set[str]:
    """POS tags one entry votes with: entry-level plus sense-level, casefolded.

    Sense-level tags exist (578 in the merged dataset), so reading only the
    entry field would undercount the same way the v1 lexicon would.
    """
    tags: set[str] = set()
    pos = (entry.get("part_of_speech") or "").strip().casefold()
    if pos:
        tags.add(pos)
    for sense in entry.get("senses") or []:
        pos = (sense.get("part_of_speech") or "").strip().casefold()
        if pos:
            tags.add(pos)
    return tags


def index_entries(entries: list[dict]) -> dict[str, dict]:
    """Map entry id -> the few fields the write-back needs.

    Why read the original at all: lexicon v1 aggregates headwords, sources and
    POS per lexeme, so which *spelling* a source attested is not recoverable
    from it.  The index is a read-only lookup, never written back.
    """
    index: dict[str, dict] = {}
    for entry in entries:
        entry_id = entry.get("id")
        if not entry_id:
            raise ValueError("every entry needs an id to be accounted for")
        if entry_id in index:
            raise ValueError(f"duplicate entry id in the source dataset: {entry_id!r}")
        source = entry.get("source") or {}
        index[entry_id] = {
            "headword": entry.get("headword") or "",
            "source": source.get("label") or source.get("method") or "unknown",
            "tags": _entry_tags(entry),
        }
    return index


# ---------------------------------------------------------------------------
# Headword election
# ---------------------------------------------------------------------------


def headword_attestation(entry_ids: list[str], entry_index: dict[str, dict]) -> dict[str, dict]:
    """Per raw spelling: how many entries and which sources attest it."""
    attestation: dict[str, dict] = {}
    for entry_id in entry_ids:
        entry = entry_index[entry_id]
        row = attestation.setdefault(entry["headword"], {"entries": 0, "sources": set()})
        row["entries"] += 1
        row["sources"].add(entry["source"])
    return attestation


def _election_key(headword: str, attestation: dict[str, dict]) -> tuple:
    row = attestation[headword]
    canonical = to_canonical(headword)
    return (
        -len(row["sources"]),
        min(source_rank(source) for source in row["sources"]),
        -row["entries"],
        0 if canonical == headword else 1,
        canonical,
        headword,
    )


def _deciding_criterion(first: str, second: str, attestation: dict[str, dict]) -> str | None:
    """Which rule separated the top two candidates (for the diff examples)."""
    if second is None:
        return None
    a = _election_key(first, attestation)
    b = _election_key(second, attestation)
    if a[0] != b[0]:
        return "sources"
    if a[1] != b[1]:
        return "source_priority"
    if a[2] != b[2]:
        return "entries"
    if a[3:5] != b[3:5]:
        return "transliteration"
    return "string_order"


def elect_headword(attestation: dict[str, dict]) -> dict:
    """Elect one canonical spelling for a lexeme.

    Rule, in order:

    1. most distinct sources attest it (breadth beats repetition);
    2. the best source priority among those sources (a scholarly dictionary
       outranks a community one);
    3. most entries attest it;
    4. canonical transliteration (``harari_ctx.translit``): a spelling that
       is already canonical wins, then the canonical form, then the raw
       string, so the winner is deterministic.

    Returns the elected spelling, the ranked candidates and the criterion
    that separated the top two.
    """
    if not attestation:
        raise ValueError("cannot elect a headword from an empty attestation")
    ranked = sorted(attestation, key=lambda h: _election_key(h, attestation))
    return {
        "headword": ranked[0],
        "candidates": [
            {
                "headword": headword,
                "entries": attestation[headword]["entries"],
                "sources": sorted(attestation[headword]["sources"]),
                "elected": headword == ranked[0],
            }
            for headword in ranked
        ],
        "deciding_criterion": _deciding_criterion(
            ranked[0], ranked[1] if len(ranked) > 1 else None, attestation
        ),
    }


def _plurality_headword(attestation: dict[str, dict]) -> str:
    """The spelling a naive "most entries" rule would pick (diff baseline)."""
    return min(attestation, key=lambda h: (-attestation[h]["entries"], h))


# ---------------------------------------------------------------------------
# POS election
# ---------------------------------------------------------------------------


def elect_pos(entry_tags: list[set[str]]) -> dict:
    """Elect one POS tag or flag the conflict.

    Rule: each entry votes once per distinct tag it carries (entry-level and
    sense-level).  A tag is elected only when it holds a strict majority of
    all tag votes; otherwise nothing is elected and the conflict is flagged
    with the vote counts for a curator.  One entry carrying two tags is a
    conflict, not a majority.
    """
    counts = Counter(tag for tags in entry_tags for tag in tags)
    candidates = [
        {"tag": tag, "entries": count}
        for tag, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    if not counts:
        return {"pos": None, "status": "none", "candidates": []}
    if len(counts) == 1:
        return {"pos": candidates[0]["tag"], "status": "single", "candidates": candidates}
    if candidates[0]["entries"] * 2 > sum(counts.values()):
        return {"pos": candidates[0]["tag"], "status": "resolved", "candidates": candidates}
    return {"pos": None, "status": "flagged", "candidates": candidates}


# ---------------------------------------------------------------------------
# Arabic derivation applied from the saved tables
# ---------------------------------------------------------------------------


class ArabicProposal:
    """One Arabic spelling proposed from a Ge'ez form, with its weakest evidence."""

    __slots__ = ("text", "confidence", "min_share", "min_support", "misses")

    def __init__(self, text, confidence, min_share, min_support, misses):
        self.text = text
        self.confidence = confidence
        self.min_share = min_share
        self.min_support = min_support
        self.misses = misses

    def as_dict(self) -> dict:
        return {
            "proposed": self.text,
            "confidence": self.confidence,
            "min_share": self.min_share,
            "min_support": self.min_support,
            "misses": list(self.misses),
        }


class ArabicPredictor:
    """Applies the Ge'ez->Arabic tables saved in results/arabic_derivation.json.

    Why rebuild the predictor from the artifact instead of the dataset: the
    tables are the committed evidence.  Applying exactly their top
    correspondences reproduces the artifact's own coverage counts (checked
    against ``coverage`` when the real tables are loaded), so no new
    correspondence is invented at write-back time.
    """

    def __init__(self, tables: dict, min_vowel_prob: float = MIN_VOWEL_PROB):
        geez = tables.get("geez_consonants") or {}
        vowels = tables.get("vowel_orders") or {}
        self.row_table = {
            key: list(value.get("correspondences") or []) for key, value in geez.items()
        }
        self.vowel_table: dict[int, list[dict]] = {}
        for key, value in vowels.items():
            order = int(str(key).split()[0])
            self.vowel_table[order] = list(value.get("correspondences") or [])
        self.min_vowel_prob = min_vowel_prob

    @classmethod
    def from_report(cls, report: dict, min_vowel_prob: float = MIN_VOWEL_PROB) -> "ArabicPredictor":
        return cls(report.get("tables") or {}, min_vowel_prob)

    def predict(self, geez: str) -> ArabicProposal:
        """Spell Arabic for one canonical Ge'ez form, same rule as the artifact.

        Every syllable contributes its best Arabic consonant; a mater
        lectionis is added only when the vowel order predicts it with at
        least ``min_vowel_prob``.  Confidence is the artifact's bucket rule
        (all letters attested, weakest share and support over the evidence).
        """
        out: list[str] = []
        misses: list[str] = []
        evidence: list[tuple[int, float]] = []
        for ch in geez:
            split = split_syllable(ch)
            if split is None:
                continue
            row, vowel = split
            consonant = ""
            correspondences = self.row_table.get(chr(row))
            if correspondences:
                top = correspondences[0]
                consonant = top["arabic"]
                out.append(consonant)
                evidence.append((top["count"], top["share"]))
            else:
                misses.append(ch)
            vowel_correspondences = self.vowel_table.get(vowel)
            if vowel_correspondences:
                top = vowel_correspondences[0]
                if (
                    top["arabic"] in VOWEL_LETTERS
                    and top["share"] >= self.min_vowel_prob
                    and top["arabic"] != consonant
                ):
                    out.append(top["arabic"])
                    evidence.append((top["count"], top["share"]))
        if misses or not evidence:
            return ArabicProposal("".join(out), "low", None, None, tuple(misses))
        min_share = min(share for _, share in evidence)
        min_support = min(support for support, _ in evidence)
        if min_share >= HIGH_SHARE and min_support >= MIN_SUPPORT:
            confidence = "high"
        elif min_share >= MEDIUM_SHARE:
            confidence = "medium"
        else:
            confidence = "low"
        return ArabicProposal("".join(out), confidence, min_share, min_support, tuple(misses))


# ---------------------------------------------------------------------------
# Script forms
# ---------------------------------------------------------------------------


def _form_order(group: dict) -> tuple:
    return (-group["count"], -len(group["sources"]), group["form"])


def _script_resolution(groups: list[dict]) -> str:
    """A conflict is resolved only when one form has a strict majority.

    Votes are the forms' attestation counts; an entry may attest more than
    one form, which can only make a majority harder, never easier.
    """
    total = sum(group["count"] for group in groups)
    top = max(group["count"] for group in groups)
    return "resolved" if top * 2 > total else "flagged"


def build_scripts(
    record: dict, predictor: ArabicPredictor, counters: Counter
) -> tuple[dict, dict]:
    """Attested script forms plus high-confidence derived Arabic, per lexeme.

    Every form record carries ``status``: ``attested`` forms keep the v1
    provenance (raw spellings, sources, entry ids) and exactly one is
    ``elected``; ``derived`` Arabic forms exist only when the lexeme has no
    attested Arabic at all, carry the Ge'ez form(s) they came from and their
    confidence, and are never allowed to compete with attestation.
    """
    scripts: dict[str, list[dict]] = {}
    conflict: dict[str, str] = {}
    for script in SCRIPTS:
        groups = [
            {
                "form": group["form"],
                "status": "attested",
                "count": group["count"],
                "attested": list(group["attested"]),
                "sources": list(group["sources"]),
                "entry_ids": list(group["entry_ids"]),
            }
            for group in record["scripts"][script]
        ]
        groups.sort(key=_form_order)
        for position, group in enumerate(groups):
            group["elected"] = position == 0
        # Latin spellings that differ only in diacritics are variants, not a
        # conflict - the same rule lexicon v1 documents for its flag.
        if script != "latin" and len(groups) > 1:
            conflict[script] = _script_resolution(groups)
        scripts[script] = groups
        counters[f"attested_{script}"] += len(groups)

    if not scripts["arabic"]:
        proposals: dict[str, dict] = {}
        for group in scripts["geez"]:
            proposal = predictor.predict(group["form"])
            if proposal.confidence != "high":
                counters[f"rejected_{proposal.confidence}"] += 1
                continue
            row = proposals.setdefault(
                proposal.text,
                {
                    "form": proposal.text,
                    "status": "derived",
                    "confidence": "high",
                    "method": "arabic_derivation",
                    "from_geez": [],
                    "min_share": proposal.min_share,
                    "min_support": proposal.min_support,
                },
            )
            row["from_geez"].append(group["form"])
            row["min_share"] = min(row["min_share"], proposal.min_share)
            row["min_support"] = min(row["min_support"], proposal.min_support)
        scripts["arabic"] = sorted(proposals.values(), key=lambda row: (-row["min_share"], row["form"]))
        counters["added_high"] += len(scripts["arabic"])
    return scripts, conflict


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def _capped(items: list, cap: int) -> list:
    return items[:cap]


def build_derived(
    lexicon: dict,
    entries: list[dict],
    arabic: dict,
    *,
    max_examples: int = MAX_EXAMPLES,
) -> tuple[dict, dict]:
    """Turn lexicon v1 into dataset v2 plus its diff document (pure, no I/O).

    Why pure: the rules are the deliverable, so tests can exercise every one
    of them on inline fixtures and the saved artifacts are reproducible.
    """
    entry_index = index_entries(entries)
    predictor = ArabicPredictor.from_report(arabic)

    counters: Counter = Counter()
    pos_counter: Counter = Counter()
    script_conflicts: Counter = Counter()
    headword_changes: list[dict] = []
    merged_examples: list[dict] = []
    added_examples: list[dict] = []
    pos_resolved_examples: list[dict] = []
    pos_flagged_examples: list[dict] = []

    records: list[dict] = []
    for lexeme in sorted(lexicon["lexemes"]):
        record = lexicon["lexemes"][lexeme]
        entry_ids = list(record["entry_ids"])
        missing = [entry_id for entry_id in entry_ids if entry_id not in entry_index]
        if missing:
            raise ValueError(f"lexeme {lexeme!r} references unknown entry ids: {missing}")

        attestation = headword_attestation(entry_ids, entry_index)
        election = elect_headword(attestation)
        plurality = _plurality_headword(attestation)
        if election["headword"] != plurality:
            counters["headwords_changed"] += 1
            headword_changes.append(
                {
                    "lexeme": lexeme,
                    "elected": election["headword"],
                    "plurality": plurality,
                    "criterion": election["deciding_criterion"],
                }
            )
        if len(attestation) > 1:
            counters["multi_headword_lexemes"] += 1

        pos = elect_pos([entry_index[entry_id]["tags"] for entry_id in entry_ids])
        pos_counter[pos["status"]] += 1
        # The vote set must equal v1's tag list (both read entry and sense
        # tags); a mismatch would mean the index lost provenance.
        if {candidate["tag"] for candidate in pos["candidates"]} != set(record["pos"]):
            counters["pos_set_mismatches"] += 1
        if pos["status"] == "resolved":
            pos_resolved_examples.append(
                {"lexeme": lexeme, "pos": pos["pos"], "candidates": pos["candidates"]}
            )
        elif pos["status"] == "flagged":
            pos_flagged_examples.append({"lexeme": lexeme, "candidates": pos["candidates"]})

        scripts, conflict = build_scripts(record, predictor, counters)
        for script, resolution in conflict.items():
            script_conflicts[script] += 1
            script_conflicts[f"{script}_{resolution}"] += 1
        for script in SCRIPTS:
            for group in scripts[script]:
                if group["status"] == "derived":
                    added_examples.append(
                        {
                            "lexeme": lexeme,
                            "form": group["form"],
                            "from_geez": group["from_geez"],
                            "confidence": group["confidence"],
                            "min_share": group["min_share"],
                        }
                    )

        if len(entry_ids) > 1:
            counters["lexemes_merged"] += 1
            if len(merged_examples) < max_examples:
                merged_examples.append(
                    {"lexeme": lexeme, "entries": len(entry_ids), "headword": election["headword"]}
                )

        records.append(
            {
                "lexeme": lexeme,
                "headword": election["headword"],
                "headword_canonical": to_canonical(election["headword"]),
                "headwords": list(record["headwords"]),
                "headword_attestation": election["candidates"],
                "entry_count": len(entry_ids),
                "sources": list(record["sources"]),
                "entries": [
                    {
                        "id": entry_id,
                        "headword": entry_index[entry_id]["headword"],
                        "source": entry_index[entry_id]["source"],
                    }
                    for entry_id in sorted(entry_ids)
                ],
                "pos": pos["pos"],
                "pos_status": pos["status"],
                "pos_candidates": pos["candidates"],
                "script_conflict": bool(conflict),
                "scripts": scripts,
                "senses": record["senses"],
            }
        )

    # Entry accounting: every original id exactly once across the output.
    positions: dict[str, list[str]] = defaultdict(list)
    for record in records:
        for entry in record["entries"]:
            positions[entry["id"]].append(record["lexeme"])
    source_ids = set(entry_index)
    dropped = sorted(source_ids - set(positions))
    split = sorted(entry_id for entry_id, where in positions.items() if len(set(where)) > 1)
    duplicate = sorted(entry_id for entry_id, where in positions.items() if len(where) > 1)
    accounted = sum(len(record["entries"]) for record in records)

    stats = {
        "lexemes": len(records),
        "entries": accounted,
        "senses": sum(len(record["senses"]) for record in records),
        "script_forms": {
            "latin": counters["attested_latin"],
            "geez": counters["attested_geez"],
            "arabic_attested": counters["attested_arabic"],
            "arabic_derived": counters["added_high"],
        },
        "pos": {status: pos_counter[status] for status in ("single", "resolved", "flagged", "none")},
        "pos_set_mismatches": counters["pos_set_mismatches"],
        "script_conflicts": sum(script_conflicts[s] for s in SCRIPTS),
        "pos_conflicts": pos_counter["resolved"] + pos_counter["flagged"],
    }

    dataset = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "harari_ctx.writeback",
        "source_note": "the original dictionary-engine dataset is read, never written",
        "rules": {
            "headword": (
                "most distinct sources attest it; then best source priority; then most "
                "entries; then canonical transliteration (already-canonical spelling "
                "first, then canonical form, then raw string)"
            ),
            "pos": (
                "one vote per entry per distinct tag (entry-level and sense-level); a tag "
                "is elected only on a strict majority of tagged entries, otherwise the "
                "conflict is flagged and no tag is elected"
            ),
            "script": (
                "attested forms keep their v1 provenance; one form is elected per script "
                "by attestation count, then source count, then string; a conflict is "
                "resolved only when one form has a strict majority of attestations and "
                "flagged otherwise; all forms are kept"
            ),
            "arabic_derivation": (
                "only for lexemes with no attested Arabic, from the saved Ge'ez->Arabic "
                "tables in results/arabic_derivation.json, and only when the proposal is "
                "high confidence (all letters attested, weakest share >= "
                f"{HIGH_SHARE}, weakest support >= {MIN_SUPPORT})"
            ),
            "entry_accounting": (
                "each original entry id appears exactly once across the derived lexemes; "
                "dropped or split ids fail the build"
            ),
        },
        "stats": stats,
        "lexemes": records,
    }

    diff = {
        "generated_by": "harari_ctx.writeback",
        "schema_version": "writeback.diff.v1",
        "definitions": {
            "lexemes_merged": "output lexemes that folded more than one source entry",
            "entries_folded": "source entries absorbed by the merge (entries - lexemes)",
            "headwords_changed": (
                "lexemes whose elected headword differs from the spelling most entries "
                "attest (the naive plurality), i.e. where source priority or canonical "
                "transliteration decided"
            ),
            "multi_headword_lexemes": "lexemes with more than one raw headword spelling",
            "script_forms_added": (
                "derived Arabic forms attached, deduplicated by spelling, by "
                "confidence; only high is ever attached"
            ),
            "script_forms_rejected": (
                "Arabic proposals computed per Ge'ez form but not attached because "
                "they were not high confidence"
            ),
            "pos_resolved": "POS conflicts where one tag holds a strict majority",
            "pos_flagged": "POS conflicts without a majority (no tag elected)",
            "script_conflicts": "lexemes with more than one canonical form in a script",
            "script_conflicts_resolved": "script conflicts where the elected form has a strict majority",
            "script_conflicts_flagged": "script conflicts without a majority (all forms kept)",
            "entries_dropped": "source entry ids absent from every derived lexeme",
            "entries_split": "source entry ids placed in more than one derived lexeme",
            "entries_duplicated": "source entry ids repeated inside the output",
        },
        "summary": {
            "lexemes_in": len(lexicon["lexemes"]),
            "lexemes_out": len(records),
            "lexemes_merged": counters["lexemes_merged"],
            "entries_folded": accounted - len(records),
            "headwords_elected": len(records),
            "headwords_changed": counters["headwords_changed"],
            "multi_headword_lexemes": counters["multi_headword_lexemes"],
            "script_forms_attested": {
                "latin": counters["attested_latin"],
                "geez": counters["attested_geez"],
                "arabic": counters["attested_arabic"],
            },
            "script_forms_added": {"high": counters["added_high"], "medium": 0, "low": 0},
            "script_forms_rejected": {
                "high": 0,
                "medium": counters["rejected_medium"],
                "low": counters["rejected_low"],
            },
            "pos_conflicts": pos_counter["resolved"] + pos_counter["flagged"],
            "pos_resolved": pos_counter["resolved"],
            "pos_flagged": pos_counter["flagged"],
            "script_conflicts": {
                script: script_conflicts[script] for script in SCRIPTS
            },
            "script_conflicts_resolved": {
                script: script_conflicts[f"{script}_resolved"] for script in SCRIPTS
            },
            "script_conflicts_flagged": {
                script: script_conflicts[f"{script}_flagged"] for script in SCRIPTS
            },
            "entries_dropped": len(dropped),
            "entries_split": len(split),
            "entries_duplicated": len(duplicate),
        },
        "entry_accounting": {
            "source_entries": len(entries),
            "source_unique_ids": len(source_ids),
            "accounted": accounted,
            "dropped": _capped(dropped, max_examples),
            "split": _capped(split, max_examples),
            "duplicated": _capped(duplicate, max_examples),
        },
        "examples": {
            "lexemes_merged": merged_examples,
            "headwords_changed": _capped(headword_changes, max_examples),
            "script_forms_added": _capped(added_examples, max_examples),
            "pos_resolved": _capped(pos_resolved_examples, max_examples),
            "pos_flagged": _capped(pos_flagged_examples, max_examples),
        },
    }
    return dataset, diff


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------


def check_invariants(dataset: dict, source_ids: set[str]) -> list[dict]:
    """Verify the write-back contract on a built dataset document.

    Why a separate function: the same checks guard the real run and can be
    pointed at a deliberately broken document in tests.  Each check returns
    ``{"name", "ok", "detail"}``; ``run`` refuses to write unless all pass.
    """
    checks: list[dict] = []
    positions: dict[str, list[str]] = defaultdict(list)
    for record in dataset["lexemes"]:
        for entry in record["entries"]:
            positions[entry["id"]].append(record["lexeme"])

    missing = sorted(source_ids - set(positions))
    extra = sorted(set(positions) - source_ids)
    checks.append(
        {
            "name": "entry_ids_covered",
            "ok": not missing and not extra,
            "detail": f"missing={len(missing)} unknown={len(extra)} of {len(source_ids)} source ids",
        }
    )
    repeated = sorted(entry_id for entry_id, where in positions.items() if len(where) > 1)
    checks.append(
        {
            "name": "entry_ids_unique",
            "ok": not repeated,
            "detail": f"{len(repeated)} ids appear more than once",
        }
    )
    bad_counts = [
        record["lexeme"]
        for record in dataset["lexemes"]
        if record["entry_count"] != len(record["entries"])
    ]
    checks.append(
        {
            "name": "entry_count_matches_entries",
            "ok": not bad_counts,
            "detail": f"{len(bad_counts)} lexemes disagree with their entries list",
        }
    )
    stray_senses = [
        record["lexeme"]
        for record in dataset["lexemes"]
        if any(
            entry_id not in {entry["id"] for entry in record["entries"]}
            for sense in record["senses"]
            for entry_id in sense["entry_ids"]
        )
    ]
    checks.append(
        {
            "name": "sense_entry_ids_belong_to_lexeme",
            "ok": not stray_senses,
            "detail": f"{len(stray_senses)} lexemes have a sense id outside their entries",
        }
    )
    accounted = sum(len(record["entries"]) for record in dataset["lexemes"])
    stats = dataset["stats"]
    checks.append(
        {
            "name": "counts_reconcile",
            "ok": (
                stats["entries"] == accounted
                and stats["lexemes"] == len(dataset["lexemes"])
                and stats["senses"] == sum(len(r["senses"]) for r in dataset["lexemes"])
            ),
            "detail": (
                f"stats entries={stats['entries']} accounted={accounted} "
                f"lexemes={stats['lexemes']}/{len(dataset['lexemes'])}"
            ),
        }
    )
    bad_headwords = [
        record["lexeme"]
        for record in dataset["lexemes"]
        if not record["headword"] or record["headword"] not in record["headwords"]
    ]
    checks.append(
        {
            "name": "headword_elected_from_lexeme",
            "ok": not bad_headwords,
            "detail": f"{len(bad_headwords)} lexemes have no headword among their spellings",
        }
    )
    bad_pos = [
        record["lexeme"]
        for record in dataset["lexemes"]
        if record["pos"] is not None
        and record["pos"] not in {candidate["tag"] for candidate in record["pos_candidates"]}
    ]
    checks.append(
        {
            "name": "pos_elected_from_candidates",
            "ok": not bad_pos,
            "detail": f"{len(bad_pos)} lexemes elect a POS they do not list",
        }
    )
    bad_scripts = [
        record["lexeme"]
        for record in dataset["lexemes"]
        for script in SCRIPTS
        if len({form["form"] for form in record["scripts"][script]}) != len(record["scripts"][script])
    ]
    checks.append(
        {
            "name": "script_forms_unique_per_script",
            "ok": not bad_scripts,
            "detail": f"{len(bad_scripts)} duplicated script forms",
        }
    )
    return checks


# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------


def _read_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path: str | Path, doc: dict) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def arabic_derivation_check(
    entries: list[dict], report: dict, predictor: ArabicPredictor, maps_dir: str | Path
) -> dict:
    """Recompute the artifact's own entry-level coverage to prove the tables fit.

    The artifact stores only capped example proposals, so the check re-applies
    the saved tables to every entry missing Arabic and compares the bucket
    counts with ``coverage``.  It is a fidelity check on applying the tables,
    not a new claim: a mismatch is reported, never hidden.
    """
    from .arabic import canonicalize_geez_field, load_script_mapping
    from .scripts import normalize_ethiopic

    mapping = load_script_mapping(maps_dir)
    counts: Counter = Counter()
    for entry in entries:
        if (entry.get("headword_arabic") or "").strip():
            continue
        raw = entry.get("headword_geez") or ""
        if not raw:
            counts["no_geez"] += 1
            continue
        if mapping is not None:
            geez, flags = canonicalize_geez_field(raw, mapping)
            if flags["latin_runs_dropped"]:
                counts["unusable"] += 1
                continue
        else:
            geez = normalize_ethiopic(raw)
        if not geez:
            counts["unusable"] += 1
            continue
        counts["mappable"] += 1
        counts[predictor.predict(geez).confidence] += 1
    # The artifact omits a bucket with no entries (medium is null there), the
    # recomputation always has an integer - compare them as counts.
    artifact = {
        key: report.get("coverage", {}).get(key) or 0
        for key in ("mappable", "high", "medium", "low")
    }
    recomputed = {key: counts[key] for key in ("mappable", "high", "medium", "low")}
    return {
        "artifact": artifact,
        "recomputed": recomputed,
        "match": artifact == recomputed,
        "note": (
            "entry-level coverage recomputed from the saved tables; only possible "
            "when data/script_maps is available"
            if mapping is not None
            else "script maps unavailable, Ge'ez fields were not canonicalized the same way"
        ),
    }


def run(
    lexicon_path: str | Path = DEFAULT_LEXICON,
    dataset_path: str | Path = DEFAULT_DATASET,
    arabic_path: str | Path = DEFAULT_ARABIC,
    out_path: str | Path = DEFAULT_OUT,
    diff_path: str | Path = DEFAULT_DIFF,
    *,
    maps_dir: str | Path = DEFAULT_MAPS_DIR,
) -> tuple[dict, dict]:
    """Build dataset v2 and the diff, verify the invariants, then write both."""
    lexicon = _read_json(lexicon_path)
    entries = load_dataset(dataset_path)
    arabic = _read_json(arabic_path)

    dataset, diff = build_derived(lexicon, entries, arabic)
    dataset["derived_from"] = {
        "lexicon": str(lexicon_path),
        "source_dataset": str(dataset_path),
        "arabic_derivation": str(arabic_path),
    }
    diff["inputs"] = dict(dataset["derived_from"])

    source_ids = {entry["id"] for entry in entries}
    checks = check_invariants(dataset, source_ids)
    diff["invariants"] = {
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
    }
    if not diff["invariants"]["ok"]:
        failed = [check for check in checks if not check["ok"]]
        raise RuntimeError(f"write-back invariants failed: {failed}")

    predictor = ArabicPredictor.from_report(arabic)
    diff["arabic_derivation_check"] = arabic_derivation_check(entries, arabic, predictor, maps_dir)

    _write_json(out_path, dataset)
    _write_json(diff_path, diff)
    return dataset, diff


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.writeback",
        description="Write lexicon v1 back as derived dataset v2 plus a diff.",
    )
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--arabic", default=DEFAULT_ARABIC)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--diff", default=DEFAULT_DIFF)
    parser.add_argument("--maps-dir", default=DEFAULT_MAPS_DIR)
    args = parser.parse_args(argv)

    dataset, diff = run(
        args.lexicon, args.dataset, args.arabic, args.out, args.diff, maps_dir=args.maps_dir
    )
    summary = diff["summary"]
    stats = dataset["stats"]
    print(f"lexemes={stats['lexemes']} entries={stats['entries']} senses={stats['senses']}")
    print(
        f"merged={summary['lexemes_merged']} headwords_changed={summary['headwords_changed']} "
        f"pos_resolved={summary['pos_resolved']} pos_flagged={summary['pos_flagged']}"
    )
    print(
        f"arabic_attested={summary['script_forms_attested']['arabic']} "
        f"arabic_derived_high={summary['script_forms_added']['high']} "
        f"rejected_medium={summary['script_forms_rejected']['medium']} "
        f"rejected_low={summary['script_forms_rejected']['low']}"
    )
    print(
        f"dropped={summary['entries_dropped']} split={summary['entries_split']} "
        f"duplicated={summary['entries_duplicated']}"
    )
    print(f"wrote {args.out}")
    print(f"wrote {args.diff}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
