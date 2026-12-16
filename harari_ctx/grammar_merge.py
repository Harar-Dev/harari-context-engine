"""Merge the v1 grammar reference with the newer corpus evidence (v2).

Why this module exists: ``results/grammar_reference.json`` was compiled from the
grammar books alone.  Since then the project has acquired speaker-stated
community forms, aligned riddle/primer/prayer texts, Leslau's vocabulary
analysis and a phonology inventory.  Those sources can confirm, extend or
contradict v1, but they must never silently replace it: a v1 cell keeps its
original form, gloss and source, and every new attestation is added alongside.

The merge deliberately separates four outcomes:

``confirmed``
    a v1 cell is repeated by an independent new source (with a compatible
    gloss, where the source has a gloss);
``new``
    a well-formed cell that v1 did not have;
``conflict``
    the same form carries an incompatible gloss - both readings are kept and
    reported, never averaged;
``variant``
    a spelling or register variant of a v1 cell.

Everything else stays ``unchanged``.  Only attested forms are emitted; no
paradigm is reconstructed from a pattern.

Run as ``python -m harari_ctx.grammar_merge``.  The module uses the standard
library plus the project's own normalization helpers.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .community import (
    GRAMMAR_SECTIONS,
    ReferenceIndex,
    gloss_tokens,
    variant_key,
)
from .normalize import normalize

DEFAULT_V1 = Path("results/grammar_reference.json")
DEFAULT_COMMUNITY = Path("results/community_forms.json")
DEFAULT_CORPUS = Path("results/master_parallel.jsonl")
DEFAULT_PHONOLOGY = Path("results/phonology.json")
DEFAULT_JSON_OUT = Path("results/grammar_reference_v2.json")
DEFAULT_MD_OUT = Path("docs/grammar_reference_v2.md")

STATUS_ORDER = ("confirmed", "new", "conflict", "variant", "unchanged")
MAX_LOCATORS = 3

# The aligned material that can attest a v1 form.  ``fields`` says which side
# of an alignment carries Harari in Latin script; the other side is either
# Fidel (harmless: Latin matching ignores it) or an English/Arabic translation
# (which must not be searched, or English words would "confirm" Harari forms).
CORPUS_SOURCES = {
    "catalog_2026/aligned/riddles_hibiri_wa_gibery.jsonl": {
        "id": "riddles",
        "label": "riddles_hibiri_wa_gibery (Fidel/Latin alignments)",
        "fields": ("harari", "parallel"),
    },
    "catalog_2026_more/aligned/asas_latin__asas_sabi.jsonl": {
        "id": "asas_primer",
        "label": "Harari Asas primer (Latin/Fidel twins)",
        "fields": ("harari", "parallel"),
    },
    "catalog_2026_more/aligned/salat_latin__salat_sabai.jsonl": {
        "id": "salat_prayer",
        "label": "Salat prayer book (Latin/Fidel twins)",
        "fields": ("harari", "parallel"),
    },
    "catalog_2026_more/aligned/harari_vocab_analysis_leslau.jsonl": {
        "id": "leslau_vocab_analysis",
        "label": "Leslau, Analysis of the Harari Vocabulary (alignments)",
        "fields": ("harari",),
    },
}


# ---------------------------------------------------------------------------
# Small text helpers
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", re.UNICODE)
_LATIN_RE = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")


def cell_variants(form: str) -> list[str]:
    """Every spelling packed into one v1 cell.

    Why: v1 writes alternates as ``enach (also inach)``, ``-it / -t`` or
    ``-āč (-ach)``.  Matching only the whole string would lose the alternates,
    so parentheses and slashes are both unpacked.
    """
    out: list[str] = []

    def add(value: str) -> None:
        value = value.strip(" .,")
        if value and value not in out:
            out.append(value)

    for match in re.finditer(r"\(([^)]*)\)", form or ""):
        inner = re.sub(r"^also\s+", "", match.group(1))
        for part in re.split(r"[,/]", inner):
            add(part)
    main = re.sub(r"\([^)]*\)", " ", form or "")
    for part in re.split(r"\s*/\s*", main):
        add(part)
    return out


def latin_tokens(text: str) -> list[str]:
    """Harari tokens in Latin script, in order.

    Why filter: the primer's Fidel side is tokenized as Unicode letters too, so
    requiring at least one Latin letter keeps Fidel and Arabic out.
    """
    return [
        token
        for token in _TOKEN_RE.findall(text or "")
        if _LATIN_RE.search(token)
    ]


def variant_kinds(v1_form: str, new_form: str) -> list[str]:
    """Describe how two spellings differ, for the variant note.

    Why keep several kinds: a form can differ by more than one convention
    (``eze``/``azze`` differs in both vowel quality and gemination), and each
    kind carries a different phonological caveat.
    """
    a = normalize(v1_form)
    b = normalize(new_form)
    if not a or not b or a == b:
        return []

    kinds: list[str] = []
    xa, xb = a.replace("x", "kh"), b.replace("x", "kh")
    if xa == xb:
        kinds.append("transliteration-x")

    def collapse_vowels(value: str) -> str:
        return re.sub(r"([aeiou])\1+", r"\1", value)

    def fold_doubles(value: str) -> str:
        return re.sub(r"(.)\1+", r"\1", value)

    def fold_ae(value: str) -> str:
        return value.replace("e", "a")

    if collapse_vowels(xa) == collapse_vowels(xb) and xa != xb:
        kinds.append("vowel-length")
    else:
        fa, fb = fold_ae(xa), fold_ae(xb)
        if fa == fb and xa != xb:
            kinds.append("vowel-quality")
        elif fold_doubles(fa) == fold_doubles(fb) and fa != fb:
            # e.g. eze/azze: both the vowel and the consonant length differ.
            kinds.append("vowel-quality")
            kinds.append("gemination")
    return kinds or ["other"]


def phonology_note(kinds: list[str], phonology: dict | None = None) -> str:
    """Turn variant kinds into a short, honest caveat.

    Why cite phonology: the community report folds a/e and doubled letters, but
    the inventory says gemination and vowel length are contrastive.  A variant
    that relies on those folds is therefore flagged for review instead of being
    called "just spelling".
    """
    notes: list[str] = []
    if "transliteration-x" in kinds:
        notes.append(
            "x/kh is one consonant /x/ in the phonology inventory, so this is a "
            "transliteration difference"
        )
    if "vowel-length" in kinds:
        notes.append(
            "vowel length is phonemic (phonology.vowel_length), so this may be "
            "a different form rather than a spelling variant"
        )
    if "gemination" in kinds:
        notes.append(
            "gemination is contrastive (phonology.gemination), so the "
            "doubled-letter fold alone does not prove a variant"
        )
    if "vowel-quality" in kinds:
        notes.append(
            "a and e are distinct vowels; the chat's a/e spelling is "
            "orthographic and needs review"
        )
    return "; ".join(notes)


# ---------------------------------------------------------------------------
# Corpus index
# ---------------------------------------------------------------------------


class CorpusIndex:
    """Token and phrase index over the aligned corpus records.

    Why index once: every v1 spelling is looked up against thousands of aligned
    records.  Keeping capped locators (instead of every occurrence) makes the
    v2 JSON readable while the occurrence count stays exact.
    """

    def __init__(self, records: list[dict]):
        self.record_counts: Counter[str] = Counter()
        self._token_counts: Counter[tuple[str, str]] = Counter()
        self._token_locators: dict[str, dict[str, list[str]]] = defaultdict(
            lambda: defaultdict(list)
        )
        self._texts: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for record in records:
            source = record.get("source", "")
            if not source:
                continue
            self.record_counts[source] += 1
            text = record.get("text", "")
            locator = record.get("locator", "")
            self._texts[source].append((normalize(text), locator))
            for token in latin_tokens(text):
                key = normalize(token).strip("-")
                if not key:
                    continue
                self._token_counts[(key, source)] += 1
                locators = self._token_locators[key][source]
                if (
                    locator
                    and locator not in locators
                    and len(locators) < MAX_LOCATORS
                ):
                    locators.append(locator)

    def lookup_word(self, form: str) -> dict[str, dict]:
        key = normalize(form).strip("-")
        out: dict[str, dict] = {}
        for source, locators in self._token_locators.get(key, {}).items():
            out[source] = {
                "occurrences": self._token_counts[(key, source)],
                "locators": list(locators),
            }
        return out

    def lookup_phrase(self, phrase: str) -> dict[str, dict]:
        needle = f" {normalize(phrase)} "
        out: dict[str, dict] = {}
        for source, rows in self._texts.items():
            hits = [loc for text, loc in rows if needle in f" {text} "]
            if hits:
                out[source] = {
                    "occurrences": len(hits),
                    "locators": hits[:MAX_LOCATORS],
                }
        return out


def load_corpus_records(path: Path, sources: dict | None = None) -> list[dict]:
    """Read aligned pairs out of master_parallel.jsonl.

    Why master_parallel: the private alignment files are not in the public
    repository, but every aligned pair was merged there with its origin and
    locator, so the evidence is reproducible from the worktree.
    """
    sources = sources or CORPUS_SOURCES
    records: list[dict] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            spec = sources.get(item.get("origin"))
            if not spec:
                continue
            text = " ".join(
                item.get(field, "") for field in spec["fields"] if item.get(field)
            )
            records.append(
                {
                    "source": spec["id"],
                    "text": text,
                    "locator": item.get("locator", ""),
                    "confidence": item.get("confidence", ""),
                }
            )
    return records


# ---------------------------------------------------------------------------
# Community records
# ---------------------------------------------------------------------------


def community_records(community: dict) -> list[dict]:
    """Speaker-stated records only.

    Why filter again: the JSON already separates ``inferred_by_model``, but a
    merge that trusts a list name could turn model output into evidence.  The
    explicit ``speaker_stated`` flag is checked as well.
    """
    out: list[dict] = []
    for kind in ("pronouns", "verb_forms", "phrases"):
        for record in community.get(kind, []):
            if record.get("inferred_by_model"):
                continue
            if record.get("evidence", {}).get("speaker_stated") is not True:
                continue
            out.append({**record, "kind": kind})
    return out


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------


def _reference_entries(v2: dict) -> list[dict]:
    entries: list[dict] = []
    for section in GRAMMAR_SECTIONS:
        for index, cell in enumerate(v2.get(section, [])):
            cell_id = f"{section}:{index}"
            for form in cell_variants(cell.get("form", "")):
                entries.append(
                    {
                        "form": form,
                        "gloss": cell.get("gloss", ""),
                        "register": cell.get("register", ""),
                        "section": section,
                        "category": cell.get("category", ""),
                        "source": "grammar_reference",
                        "cell_id": cell_id,
                    }
                )
    return entries


def _best_match(gloss: str, candidates: list[dict]) -> tuple[dict | None, int]:
    tokens = gloss_tokens(gloss)
    best = None
    best_score = -1
    for candidate in candidates:
        score = len(tokens & candidate["gloss_tokens"])
        if score > best_score:
            best, best_score = candidate, score
    return best, best_score


def _v1_source(cell: dict) -> dict:
    evidence = cell.get("evidence", {}) or {}
    return {
        "source": evidence.get("source", "grammar_reference"),
        "locator": evidence.get("locator", ""),
        "confidence": cell.get("confidence", ""),
        "role": "v1",
    }


def _public_source(entry: dict) -> dict:
    keys = (
        "source",
        "source_id",
        "locator",
        "confidence",
        "role",
        "classification",
        "form",
        "gloss",
        "register",
        "occurrences",
        "variant_kinds",
        "note",
        "gloss_checked",
        "also_matches",
    )
    return {key: entry[key] for key in keys if key in entry}


def _gloss_sets_compatible(entries: list[dict]) -> bool:
    """Whether all candidate cells could describe the same occurrence.

    Why not plain overlap: ``halkhu`` is both 1sg and 2pl in v1, and the two
    glosses share "be" and "present".  Treating that as compatible would
    confirm two different cells from one ambiguous token.  Subset equality is
    the stricter test; identical glosses pass, unrelated paradigms do not.
    """
    sets = [frozenset(entry["gloss_tokens"]) for entry in entries]
    if len(set(sets)) <= 1:
        return True
    for a in sets:
        for b in sets:
            if not (a <= b or b <= a):
                return False
    return True


def _matchable(form: str) -> bool:
    """Whether a v1 spelling can be searched as a free token or phrase.

    Why: affixes (``-kha``) live inside words and one- or two-letter forms
    (``ta``, ``ya``) match running text by accident.  Confirming those from a
    corpus would manufacture agreement, so they are left to the glossed
    community evidence.
    """
    key = normalize(form).strip("-")
    return bool(key) and len(key) >= 3 and not form.strip().startswith("-")


def _corpus_sources(
    corpus: CorpusIndex, reference: ReferenceIndex
) -> tuple[dict[str, list[dict]], dict[str, set[str]]]:
    """Attach corpus attestations to v1 cells.

    Returns ``(evidence_by_cell, matched_cells_by_source)``.  A token shared by
    homographic cells is recorded as ``ambiguous`` and does not change either
    status; a token unique to one cell confirms the form only (the aligned text
    gives no gloss for that token).
    """
    evidence: dict[str, list[dict]] = defaultdict(list)
    matched: dict[str, set[str]] = defaultdict(set)
    seen: set[tuple[str, str, str]] = set()

    for key in list(reference.exact):
        candidates = [
            entry for entry in reference.exact.get(key, []) if _matchable(entry["form"])
        ]
        if not candidates:
            continue
        lookup = (
            corpus.lookup_phrase(key)
            if " " in key
            else corpus.lookup_word(key)
        )
        if not lookup:
            continue
        compatible = _gloss_sets_compatible(candidates)
        for source, hit in lookup.items():
            for candidate in candidates:
                cell_id = candidate["cell_id"]
                marker = (cell_id, source, key)
                if marker in seen:
                    continue
                seen.add(marker)
                classification = "confirmed" if compatible else "ambiguous"
                evidence[cell_id].append(
                    {
                        "source": _corpus_label(source),
                        "source_id": source,
                        "locator": "; ".join(hit["locators"]),
                        "occurrences": hit["occurrences"],
                        "role": "new",
                        "classification": classification,
                        "gloss_checked": False,
                        "note": (
                            "form attested; the aligned source gives no gloss "
                            "for this token"
                        ),
                    }
                )
                if compatible:
                    matched[source].add(cell_id)
    return evidence, matched


def _corpus_label(source_id: str) -> str:
    for spec in CORPUS_SOURCES.values():
        if spec["id"] == source_id:
            return spec["label"]
    return source_id


def _new_cell(records: list[dict], conflict: bool) -> dict:
    first = records[0]
    glosses: list[str] = []
    for record in records:
        gloss = record.get("gloss", "")
        if gloss and gloss not in glosses:
            glosses.append(gloss)
    cell = {
        "form": first["form"],
        "gloss": " / ".join(glosses),
        "category": f"community-{first['kind'].rstrip('s')}",
        "register": first.get("register", ""),
        "evidence": copy.deepcopy(first.get("evidence", {})),
        "confidence": max((r.get("confidence", "") for r in records), key=_confidence_rank),
        "status": "conflict" if conflict else "new",
        "sources": [
            {
                "source": "community_forms",
                "source_id": "community_forms",
                "locator": record.get("evidence", {}).get("quote", ""),
                "confidence": record.get("confidence", ""),
                "role": "new",
                "classification": "conflict" if conflict else "new",
                "form": record["form"],
                "gloss": record.get("gloss", ""),
                "register": record.get("register", ""),
                "gloss_checked": True,
            }
            for record in records
        ],
    }
    if conflict:
        cell["conflict"] = {
            "v1": None,
            "new": [
                {
                    "form": record["form"],
                    "gloss": record.get("gloss", ""),
                    "source": "community_forms",
                    "locator": record.get("evidence", {}).get("quote", ""),
                }
                for record in records
            ],
            "note": "two new attestations of the same form disagree; both are kept",
        }
    return cell


_CONFIDENCE = {"low": 0, "medium": 1, "high": 2}


def _confidence_rank(value: str) -> int:
    return _CONFIDENCE.get(value, -1)


def merge_reference(
    v1: dict,
    community: dict,
    corpus_records: list[dict] | CorpusIndex | None = None,
    phonology: dict | None = None,
) -> dict:
    """Merge all evidence into a v2 reference without overwriting v1.

    The returned dict is a deep copy of v1 plus ``status`` and ``sources`` on
    every cell and a ``summary`` block.  New cells are appended to their
    section; v1 indices never move.
    """
    v2 = copy.deepcopy(v1)
    v1_count = sum(len(v2.get(section, [])) for section in GRAMMAR_SECTIONS)

    reference = ReferenceIndex(_reference_entries(v2))
    evidence_by_cell: dict[str, list[dict]] = defaultdict(list)
    unplaced: Counter[str] = Counter()
    new_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)

    # Community forms: exact spelling first, then the documented variant fold.
    for record in community_records(community):
        form = record.get("form", "")
        gloss = record.get("gloss", "")
        exact = reference.exact.get(normalize(form), [])
        near = [
            entry
            for entry in reference.variant.get(variant_key(form), [])
            if normalize(entry["form"]) != normalize(form)
        ]

        classification = "new"
        targets: list[dict] = []
        detail: dict = {}

        if exact:
            best, score = _best_match(gloss, exact)
            if score > 0:
                classification = "confirmed"
                tokens = gloss_tokens(gloss)
                # Duplicate cells (same form and gloss in two sections) both
                # receive the evidence; homographs with a weaker gloss do not.
                targets = [
                    entry
                    for entry in exact
                    if len(tokens & entry["gloss_tokens"]) == score
                ]
                others = sorted(
                    {
                        entry["cell_id"]
                        for entry in exact
                        if entry not in targets
                    }
                )
                if others:
                    detail["also_matches"] = others
            else:
                classification = "conflict"
                targets = [best]
        elif near:
            best, score = _best_match(gloss, near)
            if score > 0:
                classification = "variant"
                tokens = gloss_tokens(gloss)
                targets = [
                    entry
                    for entry in near
                    if len(tokens & entry["gloss_tokens"]) == score
                ]
                detail["variant_kinds"] = variant_kinds(best["form"], form)
                detail["note"] = phonology_note(
                    detail["variant_kinds"], phonology
                )

        for target in targets:
            evidence_by_cell[target["cell_id"]].append(
                {
                    "source": "community_forms",
                    "source_id": "community_forms",
                    "locator": record.get("evidence", {}).get("quote", ""),
                    "confidence": record.get("confidence", ""),
                    "role": "new",
                    "classification": classification,
                    "form": form,
                    "gloss": gloss,
                    "register": record.get("register", ""),
                    "variant_kinds": detail.get("variant_kinds", []),
                    "note": detail.get("note", ""),
                    "also_matches": detail.get("also_matches", []),
                    "gloss_checked": True,
                }
            )
        if not targets and record["kind"] in ("pronouns", "verb_forms"):
            section = "pronouns" if record["kind"] == "pronouns" else "verbs"
            new_groups[(section, normalize(form))].append(record)
        elif not targets:
            unplaced[record["kind"]] += 1

    # Corpus attestations (riddles, primer, prayer, Leslau vocabulary).
    corpus = (
        corpus_records
        if isinstance(corpus_records, CorpusIndex)
        else CorpusIndex(corpus_records or [])
    )
    corpus_evidence, matched = _corpus_sources(corpus, reference)
    for cell_id, entries in corpus_evidence.items():
        evidence_by_cell[cell_id].extend(entries)

    # Finalize v1 cells.
    for section in GRAMMAR_SECTIONS:
        for index, cell in enumerate(v2.get(section, [])):
            cell_id = f"{section}:{index}"
            entries = evidence_by_cell.get(cell_id, [])
            cell["sources"] = [_v1_source(cell)] + [
                _public_source(entry) for entry in entries
            ]
            classes = {entry["classification"] for entry in entries}
            if "conflict" in classes:
                cell["status"] = "conflict"
            elif "confirmed" in classes:
                cell["status"] = "confirmed"
            elif "variant" in classes:
                cell["status"] = "variant"
            else:
                cell["status"] = "unchanged"

            kinds = sorted(
                {kind for entry in entries for kind in entry.get("variant_kinds", [])}
            )
            if kinds:
                cell["variant"] = {
                    "kinds": kinds,
                    "forms": sorted(
                        {
                            entry["form"]
                            for entry in entries
                            if entry.get("variant_kinds")
                        }
                    ),
                    "note": phonology_note(kinds, phonology),
                }

            conflicts = [
                entry for entry in entries if entry["classification"] == "conflict"
            ]
            if conflicts:
                cell["conflict"] = {
                    "v1": {
                        "form": cell.get("form", ""),
                        "gloss": cell.get("gloss", ""),
                        "source": _v1_source(cell)["source"],
                        "locator": _v1_source(cell)["locator"],
                    },
                    "new": [
                        {
                            "form": entry["form"],
                            "gloss": entry["gloss"],
                            "source": entry["source"],
                            "locator": entry["locator"],
                        }
                        for entry in conflicts
                    ],
                    "note": "same form, incompatible gloss; both are kept",
                }

    # Append new cells from unmatched community paradigm forms.
    added = 0
    for (section, _key), records in sorted(new_groups.items(), key=lambda x: (x[0][0], x[0][1])):
        # Two records of one form can share a word ("went") and still disagree
        # on person ("I went" vs "you pl. went").  The subset test catches that;
        # plain overlap would merge them silently.
        conflict = not _gloss_sets_compatible(
            [{"gloss_tokens": gloss_tokens(record.get("gloss", ""))} for record in records]
        )
        v2.setdefault(section, []).append(_new_cell(records, conflict))
        added += 1

    stats = {
        "v1_cells": v1_count,
        "added_cells": added,
        "community_attested": sum(
            1 for _ in community_records(community)
        ),
        "unplaced": dict(unplaced),
        "corpus_records": dict(corpus.record_counts),
        "corpus_matched_cells": {k: len(v) for k, v in matched.items()},
        "phonology_used": bool(phonology),
    }
    v2["summary"] = build_summary(v2, stats)
    return v2


# ---------------------------------------------------------------------------
# Summary and Markdown
# ---------------------------------------------------------------------------


def _conflict_row(section: str, index: int, cell: dict) -> dict:
    conflict = cell.get("conflict", {})
    return {
        "section": section,
        "index": index,
        "form": cell.get("form", ""),
        "v1": conflict.get("v1"),
        "new": conflict.get("new", []),
        "note": conflict.get("note", ""),
    }


def _new_row(section: str, index: int, cell: dict) -> dict:
    return {
        "section": section,
        "index": index,
        "form": cell.get("form", ""),
        "gloss": cell.get("gloss", ""),
        "category": cell.get("category", ""),
        "register": cell.get("register", ""),
        "confidence": cell.get("confidence", ""),
        "sources": [
            {
                "source": source.get("source", ""),
                "locator": source.get("locator", ""),
                "form": source.get("form", ""),
                "gloss": source.get("gloss", ""),
            }
            for source in cell.get("sources", [])
        ],
    }


def build_summary(v2: dict, stats: dict) -> dict:
    counts: Counter[str] = Counter()
    per_section: dict[str, Counter[str]] = defaultdict(Counter)
    conflicts: list[dict] = []
    new_cells: list[dict] = []
    variants: list[dict] = []
    source_cells: dict[str, set[str]] = defaultdict(set)

    for section in GRAMMAR_SECTIONS:
        for index, cell in enumerate(v2.get(section, [])):
            status = cell.get("status", "unchanged")
            counts[status] += 1
            per_section[section][status] += 1
            if status == "conflict":
                conflicts.append(_conflict_row(section, index, cell))
            if status == "new":
                new_cells.append(_new_row(section, index, cell))
            if cell.get("variant"):
                variants.append(
                    {
                        "section": section,
                        "index": index,
                        "form": cell.get("form", ""),
                        "status": status,
                        "forms": cell["variant"].get("forms", []),
                        "kinds": cell["variant"].get("kinds", []),
                        "note": cell["variant"].get("note", ""),
                    }
                )
            for source in cell.get("sources", []):
                if source.get("role") == "v1":
                    continue
                source_cells[source.get("source_id", source.get("source", ""))].add(
                    f"{section}:{index}"
                )

    leslau = stats.get("corpus_records", {}).get("leslau_vocab_analysis", 0)
    notes = [
        "Corpus confirmations are form-level: an aligned token has no gloss of "
        "its own, so the match confirms the form, not the sense.",
        "A token shared by homographic v1 cells (for example halkhu, both 1sg "
        "and 2pl) is recorded as ambiguous and does not confirm either cell.",
        "Register labels from the community chat are speaker descriptions, not "
        "independently checked grammatical labels.",
        "Community phrases that are not paradigm cells were not added as cells; "
        "they remain conversational evidence.",
        f"The Leslau vocabulary alignment was scanned ({leslau} records) but no "
        "v1 cell form occurs in it; it is lexical material, not a paradigm table.",
        "The private alignment files are not in the repository; "
        "master_parallel.jsonl carries the aligned pairs used here.",
    ]

    return {
        "generated_by": "harari_ctx.grammar_merge",
        "v1_cells": stats.get("v1_cells", 0),
        "added_cells": stats.get("added_cells", 0),
        "total_cells": sum(counts.values()),
        "counts": {status: counts.get(status, 0) for status in STATUS_ORDER},
        "counts_by_section": {
            section: {
                status: per_section[section].get(status, 0)
                for status in STATUS_ORDER
            }
            for section in GRAMMAR_SECTIONS
        },
        "conflicts": conflicts,
        "new_cells_list": new_cells,
        "variants": variants,
        "evidence": {
            "community_forms": {
                "attested": stats.get("community_attested", 0),
                "unplaced": stats.get("unplaced", {}),
            },
            "corpus_alignments": {
                "records": stats.get("corpus_records", {}),
                "matched_cells": stats.get("corpus_matched_cells", {}),
            },
            "phonology": {"used_for_variant_notes": stats.get("phonology_used", False)},
        },
        "source_cells": {k: len(v) for k, v in sorted(source_cells.items())},
        "notes": notes,
    }


def _md_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |"]
    lines.append("|" + "|".join("---" for _ in headers) + "|")
    for row in rows:
        lines.append("| " + " | ".join(str(value) for value in row) + " |")
    return lines


def render_markdown(v2: dict) -> str:
    summary = v2.get("summary", {})
    counts = summary.get("counts", {})
    lines: list[str] = []
    lines.append("# Harari grammar reference, v2 (merged)")
    lines.append("")
    lines.append(
        "This edition keeps the v1 cells exactly as they were and adds the "
        "evidence that arrived after the grammar books: speaker-stated community "
        "forms, the aligned riddle collection, the Asas primer and Salat prayer "
        "book twins, Leslau's vocabulary analysis, and the phonology inventory."
    )
    lines.append("")
    lines.append(
        "Every v1 cell keeps its original form, gloss and source.  A new "
        "attestation is written next to it in `sources`, with one of four merge "
        "statuses: `confirmed` (an independent source repeats the cell), `new` "
        "(a cell v1 did not have), `conflict` (the same form carries an "
        "incompatible gloss), or `variant` (a spelling/register variant).  "
        "Cells with no new attestation stay `unchanged`."
    )
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.extend(
        _md_table(
            ["Status", "Cells"],
            [[status, counts.get(status, 0)] for status in STATUS_ORDER],
        )
    )
    lines.append("")
    lines.append(
        f"Total: {summary.get('total_cells', 0)} cells "
        f"({summary.get('v1_cells', 0)} from v1 + "
        f"{summary.get('added_cells', 0)} added)."
    )
    lines.append("")
    lines.append("### By section")
    lines.append("")
    rows = []
    for section in GRAMMAR_SECTIONS:
        section_counts = summary.get("counts_by_section", {}).get(section, {})
        rows.append(
            [section]
            + [section_counts.get(status, 0) for status in STATUS_ORDER]
            + [sum(section_counts.values())]
        )
    lines.extend(
        _md_table(["Section"] + list(STATUS_ORDER) + ["Total"], rows)
    )
    lines.append("")

    lines.append("## What the new evidence changes")
    lines.append("")
    lines.append(
        f"- **{counts.get('confirmed', 0)}** v1 cells are repeated by an "
        "independent new source.  Most come from the Asas primer's explicit "
        "paradigm lists (the `hal` present series, `halkhu`/`halkhi`/`halshi`) "
        "and from the riddle and prayer texts; the community forms add the "
        "speaker-stated pronouns."
    )
    lines.append(
        f"- **{counts.get('variant', 0)}** v1 cells have only a variant "
        "attestation.  These are the chat spellings `aan`/`an`, `ezo`/`azo`, "
        "`ezeyach`/`azeyach` and `akhakhu`/`axāxu`; each carries a phonology "
        "caveat rather than being silently normalized."
    )
    lines.append(
        f"- **{counts.get('new', 0)}** new cells were added, all from the "
        "community `meleta` \"go\" paradigm and its negation/tense forms.  They "
        "are colloquial chat forms, not a scholarly paradigm, and keep their "
        "speaker quotes."
    )
    lines.append(
        f"- **{counts.get('conflict', 0)}** cells are conflicts.  They are not "
        "resolved: both forms and both sources are listed below."
    )
    lines.append(
        f"- **{counts.get('unchanged', 0)}** v1 cells have no new attestation "
        "yet.  Many are affixes or rare paradigm slots that a running text "
        "cannot confirm as a standalone token."
    )
    lines.append("")

    lines.append("## Conflicts")
    lines.append("")
    conflicts = summary.get("conflicts", [])
    if not conflicts:
        lines.append("No conflicts were found.")
        lines.append("")
    else:
        for conflict in conflicts:
            v1 = conflict.get("v1")
            lines.append(
                f"### {conflict['section']}: {conflict['form']} "
                f"(cell {conflict['index']})"
            )
            lines.append("")
            if v1:
                lines.append(
                    f"- v1: **{v1.get('form')}** \"{v1.get('gloss')}\" "
                    f"({v1.get('source')}, {v1.get('locator')})"
                )
            for entry in conflict.get("new", []):
                lines.append(
                    f"- new: **{entry.get('form')}** \"{entry.get('gloss')}\" "
                    f"({entry.get('source')}, {entry.get('locator')})"
                )
            lines.append("")
            lines.append(conflict.get("note", ""))
            lines.append("")

    lines.append("## New cells")
    lines.append("")
    new_rows = summary.get("new_cells_list", [])
    if not new_rows:
        lines.append("No new cells.")
    else:
        lines.extend(
            _md_table(
                ["Section", "Form", "Gloss", "Register", "Conf."],
                [
                    [
                        row["section"],
                        row["form"],
                        row["gloss"],
                        row.get("register", ""),
                        row.get("confidence", ""),
                    ]
                    for row in new_rows
                ],
            )
        )
    lines.append("")

    lines.append("## Variants")
    lines.append("")
    variants = summary.get("variants", [])
    if not variants:
        lines.append("No variants.")
    else:
        lines.extend(
            _md_table(
                ["Section", "v1 form", "Status", "New forms", "Kinds", "Phonology note"],
                [
                    [
                        row["section"],
                        row["form"],
                        row.get("status", ""),
                        ", ".join(row.get("forms", [])),
                        ", ".join(row.get("kinds", [])),
                        row.get("note", ""),
                    ]
                    for row in variants
                ],
            )
        )
    lines.append("")

    lines.append("## Confirmed cells")
    lines.append("")
    confirmed_rows = []
    for section in GRAMMAR_SECTIONS:
        for cell in v2.get(section, []):
            if cell.get("status") != "confirmed":
                continue
            new_sources = [
                source for source in cell.get("sources", []) if source.get("role") != "v1"
            ]
            confirmed_rows.append(
                [
                    section,
                    cell.get("form", ""),
                    cell.get("gloss", ""),
                    "; ".join(
                        f"{source.get('source')} ({source.get('occurrences', 1)}x)"
                        for source in new_sources
                    ),
                ]
            )
    if not confirmed_rows:
        lines.append("No confirmed cells.")
    else:
        lines.extend(
            _md_table(
                ["Section", "Form", "Gloss", "New sources"],
                confirmed_rows,
            )
        )
    lines.append("")

    lines.append("## Evidence that did not map")
    lines.append("")
    evidence = summary.get("evidence", {})
    community_stats = evidence.get("community_forms", {})
    unplaced = community_stats.get("unplaced", {})
    unplaced_text = (
        ", ".join(f"{kind}: {count}" for kind, count in sorted(unplaced.items()))
        or "none"
    )
    lines.append(
        f"- Community forms attested: {community_stats.get('attested', 0)}; "
        f"unplaced by kind: {unplaced_text}.  Unplaced records are "
        "conversational phrases, not paradigm cells."
    )
    corpus_stats = evidence.get("corpus_alignments", {})
    records = corpus_stats.get("records", {})
    matched = corpus_stats.get("matched_cells", {})
    records_text = ", ".join(
        f"{source}: {count}" for source, count in sorted(records.items())
    )
    matched_text = ", ".join(
        f"{source}: {count}" for source, count in sorted(matched.items())
    )
    lines.append(f"- Aligned records read: {records_text}.")
    lines.append(
        f"- Cells matched by the aligned corpus: {matched_text or 'none'}."
    )
    lines.append(
        "- The Leslau vocabulary alignment contributes lexical pairs but no "
        "v1 paradigm cell; this is reported rather than forced."
    )
    lines.append(
        "- Corpus matches are form-level only: no aligned token has its own "
        "gloss, so `confirmed` here means the form is repeated, not that the "
        "sense is verified."
    )
    lines.append("")

    lines.append("## Method notes")
    lines.append("")
    for note in summary.get("notes", []):
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def write_outputs(v2: dict, json_path: Path, md_path: Path) -> None:
    json_path = Path(json_path)
    md_path = Path(md_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(v2, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(render_markdown(v2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--v1", type=Path, default=DEFAULT_V1)
    parser.add_argument("--community", type=Path, default=DEFAULT_COMMUNITY)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--phonology", type=Path, default=DEFAULT_PHONOLOGY)
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    args = parser.parse_args(argv)

    v1 = json.loads(args.v1.read_text(encoding="utf-8"))
    community = json.loads(args.community.read_text(encoding="utf-8"))
    phonology = (
        json.loads(args.phonology.read_text(encoding="utf-8"))
        if args.phonology.exists()
        else None
    )
    corpus_records = (
        load_corpus_records(args.corpus) if args.corpus.exists() else []
    )

    v2 = merge_reference(v1, community, corpus_records, phonology)
    write_outputs(v2, args.json_out, args.md_out)

    counts = v2["summary"]["counts"]
    print(
        "grammar v2: "
        + ", ".join(f"{status}={counts.get(status, 0)}" for status in STATUS_ORDER)
    )
    print(f"wrote {args.json_out} and {args.md_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
