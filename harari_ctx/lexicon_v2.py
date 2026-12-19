"""Build lexicon v2: apply only the evidence-backed, notation-only cleanups.

WHY: dedupe v2 proposed 30 near-duplicate merges, gloss-typo analysis flagged
255 tokens and the POS report flagged 145 conflicts.  Applying everything
blindly would overwrite curated data; applying nothing leaves real duplicates
in the lexicon.  This module applies the merges that are notation-only and
POS-compatible, elects one primary POS per lexeme while keeping every other
class in ``pos_alternates``, and leaves gloss rewrites as human-reviewed
proposals.  It never touches lexicon v1.

Stdlib only.  Run ``python3 -m harari_ctx.lexicon_v2`` from the repo root.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from .phonology import GEMINATION, VOWEL_LENGTH
from .pos import PRIORITY, TAXONOMY

DEFAULT_DATASET = "data/derived/dataset_v2.json"
DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_DEDUPE = "results/dedupe_v2.json"
DEFAULT_TYPOS = "results/gloss_typos.json"
DEFAULT_POS = "results/pos_normalization.json"
DEFAULT_OUT = "results"

#: The only join causes that are pure notation.  A gemination join is a
#: phonemic contrast (phonology.GEMINATION), so it is never in this set.
ALLOWED_JOIN_CAUSES = frozenset({"E1:apostrophe", "E3:hyphen"})


def load_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump_json(obj, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Merge criteria
# ---------------------------------------------------------------------------


def walk_clusters(node):
    """Yield every cluster, including nested subclusters, once."""
    if isinstance(node, dict):
        if "cluster_id" in node and "members" in node:
            yield node
        for value in node.values():
            yield from walk_clusters(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_clusters(value)


def index_clusters(clusters) -> dict[str, dict]:
    return {cluster["cluster_id"]: cluster for cluster in walk_clusters(clusters)}


def pos_set(record: dict) -> set[str]:
    """The lexeme's POS classes; a missing POS is the empty set.

    dataset_v2 stores the elected POS as a string (or null), while a merged
    v2 record stores the union as a list.  Both are accepted here so the
    criteria never depend on which shape a record happens to have.
    """
    value = record.get("pos")
    if not value:
        return set()
    if isinstance(value, str):
        return {value}
    return set(value)


def record_pos_tags(record: dict) -> set[str]:
    """Every POS class attested for a lexeme, elected or not.

    The dataset's ``pos`` field keeps only the elected class, while
    ``pos_candidates`` keeps every tag that was voted on.  A conflict is a
    property of the full set, so both are unioned here.
    """
    tags = pos_set(record)
    for candidate in record.get("pos_candidates") or []:
        tag = candidate.get("tag")
        if tag:
            tags.add(tag)
    return tags


def pos_compatible(a: set[str], b: set[str]) -> bool:
    """Agree, or one is a subset of the other.

    An absent POS is the empty set, which is a subset of everything, so a
    lexeme with no POS never blocks a merge by itself.  Two non-empty,
    disjoint sets (noun vs verb) do block it: that is a real conflict.
    """
    return a <= b or b <= a


def notation_only(evidence: dict) -> tuple[bool, list[str]]:
    """True only when the join is notation and no phonemic contrast is crossed."""
    reasons: list[str] = []
    causes = set((evidence.get("join_causes") or {}).keys())
    disallowed = sorted(causes - ALLOWED_JOIN_CAUSES)
    if disallowed:
        reasons.append("non-notation join cause: " + ", ".join(disallowed))
    if not causes:
        reasons.append("no join cause recorded")
    if evidence.get("phonemic_veto"):
        reasons.append("dedupe veto: " + ", ".join(evidence.get("veto_reasons") or []))
    if evidence.get("phonemic_conflicts"):
        reasons.append(
            "phonemic contrast: " + ", ".join(sorted(evidence["phonemic_conflicts"]))
        )
    if (evidence.get("pairs_with_length_difference") or 0) > 0 and VOWEL_LENGTH.get(
        "phonemic"
    ):
        reasons.append(
            "vowel length differs and phonology.VOWEL_LENGTH marks it phonemic"
        )
    if (evidence.get("join_causes") or {}).get("E3:gemination-or-other") and GEMINATION.get(
        "phonemic"
    ):
        reasons.append("gemination differs and phonology.GEMINATION marks it phonemic")
    return (not reasons), reasons


def survivor_key(record: dict) -> tuple:
    """Documented election: most entries, then most sources, then shortest."""
    entries = record.get("entry_count")
    if entries is None:
        entries = len(record.get("entries") or [])
    sources = len(record.get("sources") or [])
    head = record.get("headword") or record.get("lexeme") or ""
    return (-entries, -sources, len(head), record.get("lexeme") or "")


def elect_survivor(records: list[dict]) -> tuple[dict, str]:
    """Return the survivor and the criterion that decided it."""
    if len(records) == 1:
        return records[0], "only member"
    ordered = sorted(records, key=survivor_key)
    best = ordered[0]
    rest = ordered[1:]

    def entries(r):
        return r.get("entry_count", len(r.get("entries") or []))

    if entries(best) > entries(rest[0]):
        return best, f"most entries: {entries(best)} vs {entries(rest[0])}"
    if len(best.get("sources") or []) > len(rest[0].get("sources") or []):
        return best, (
            f"most sources: {len(best.get('sources') or [])} vs "
            f"{len(rest[0].get('sources') or [])}"
        )
    if len(best.get("headword") or "") < len(rest[0].get("headword") or ""):
        return best, "shortest spelling"
    return best, "string order"


def decide_proposal(proposal: dict, cluster: dict, lexemes: dict[str, dict]) -> dict:
    """Apply the merge criteria to one dedupe proposal.

    Returns a decision record; ``apply`` is true only when every criterion
    passes.  The reasons are kept for the diff and the docs.
    """
    members = cluster.get("members") or []
    keys = [m["lexeme"] for m in members if m.get("lexeme") in lexemes]
    records = [lexemes[k] for k in keys]
    reasons: list[str] = []

    if cluster.get("verdict") != "true_duplicate":
        reasons.append(f"dedupe verdict is {cluster.get('verdict')!r}, not true_duplicate")
    if len(keys) != len(members):
        reasons.append("a proposal member is missing from the v2 dataset")
    ok_notation, notation_reasons = notation_only(cluster.get("evidence") or {})
    if not ok_notation:
        reasons.extend(notation_reasons)
    if (cluster.get("evidence") or {}).get("gloss_state") not in (None, "connected"):
        reasons.append("glosses are not connected")

    pos = [record_pos_tags(r) for r in records]
    conflict = False
    for i in range(len(pos)):
        for j in range(i + 1, len(pos)):
            if not pos_compatible(pos[i], pos[j]):
                conflict = True
    if conflict:
        reasons.append(
            "POS conflict: "
            + " vs ".join(sorted(",".join(sorted(p)) or "none" for p in pos))
        )

    survivor = None
    survivor_reason = None
    if records:
        survivor, survivor_reason = elect_survivor(records)

    return {
        "cluster_id": proposal.get("cluster_id"),
        "level": proposal.get("level"),
        "headwords": proposal.get("headwords") or [m.get("headword") for m in members],
        "keys": keys,
        "apply": not reasons,
        "reasons": reasons,
        "survivor": survivor.get("lexeme") if survivor else None,
        "survivor_headword": survivor.get("headword") if survivor else None,
        "survivor_reason": survivor_reason,
        "pos": {k: sorted(record_pos_tags(lexemes[k])) for k in keys},
    }


# ---------------------------------------------------------------------------
# POS election
# ---------------------------------------------------------------------------


def aggregate_pos_candidates(records: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        for candidate in record.get("pos_candidates") or []:
            tag = candidate.get("tag")
            if tag:
                counts[tag] = counts.get(tag, 0) + int(candidate.get("entries") or 0)
    return counts


def elect_pos(tags, counts: dict[str, int] | None = None) -> dict:
    """Elect one primary class; keep every other class as an alternate.

    Rule: most entries attesting the class (one vote per entry per distinct
    tag), then the documented TAXONOMY order (lexical classes before function
    classes), then string order.  A tie is still elected, but marked
    ``taxonomy_tie`` so a curator can see it was not a majority.
    """
    counts = counts or {}
    tags = sorted(set(tags))
    if not tags:
        return {"primary": None, "alternates": [], "basis": "none", "counts": {}}
    ordered = sorted(
        tags,
        key=lambda t: (-counts.get(t, 0), PRIORITY.get(t, len(PRIORITY)), t),
    )
    primary = ordered[0]
    if len(ordered) == 1:
        basis = "single"
    elif counts.get(primary, 0) > counts.get(ordered[1], 0):
        basis = "entry_majority"
    else:
        basis = "taxonomy_tie"
    return {
        "primary": primary,
        "alternates": ordered[1:],
        "basis": basis,
        "counts": {tag: counts.get(tag, 0) for tag in ordered},
    }


def _pos_status(election: dict, tag_count: int) -> str:
    if not election["primary"]:
        return "none"
    if tag_count == 1:
        return "single"
    return "resolved" if election["basis"] == "entry_majority" else "flagged"


# ---------------------------------------------------------------------------
# Record merging
# ---------------------------------------------------------------------------


def _merge_scripts(records: list[dict]) -> dict[str, list[dict]]:
    scripts: dict[str, list[dict]] = {}
    for script in ("latin", "geez", "arabic"):
        forms: dict[str, dict] = {}
        for record in records:
            for item in (record.get("scripts") or {}).get(script) or []:
                form = item.get("form")
                if form is None:
                    continue
                current = forms.setdefault(
                    form,
                    {
                        "form": form,
                        "status": item.get("status", "attested"),
                        "count": 0,
                        "attested": set(),
                        "sources": set(),
                        "entry_ids": set(),
                    },
                )
                current["count"] += int(item.get("count") or 0)
                current["attested"].update(item.get("attested") or [])
                current["sources"].update(item.get("sources") or [])
                current["entry_ids"].update(item.get("entry_ids") or [])
                for extra in ("confidence", "method", "from_geez", "min_share", "min_support"):
                    if extra in item and extra not in current:
                        current[extra] = item[extra]
                if item.get("status") == "attested":
                    current["status"] = "attested"
        items = []
        for current in forms.values():
            current["attested"] = sorted(current["attested"])
            current["sources"] = sorted(current["sources"])
            current["entry_ids"] = sorted(current["entry_ids"])
            items.append(current)
        attested = [i for i in items if i.get("status") == "attested"]
        elected = None
        if attested:
            elected = sorted(
                attested, key=lambda i: (-i["count"], -len(i["sources"]), i["form"])
            )[0]["form"]
        for item in items:
            item["elected"] = item.get("status") == "attested" and item["form"] == elected
        items.sort(key=lambda i: (i.get("status") != "attested", i["form"]))
        scripts[script] = items
    return scripts


def _merge_senses(records: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for record in records:
        for sense in record.get("senses") or []:
            key = sense.get("normalized_gloss") or sense.get("canonical_gloss") or ""
            groups.setdefault(key, []).append(sense)

    merged: list[dict] = []
    for normalized, senses in groups.items():
        variants: dict[str, dict] = {}
        for sense in senses:
            for variant in sense.get("variants") or []:
                gloss = variant.get("gloss") or ""
                current = variants.setdefault(
                    gloss,
                    {"gloss": gloss, "count": 0, "sources": set(), "entry_ids": set()},
                )
                current["count"] += int(variant.get("count") or 0)
                current["sources"].update(variant.get("sources") or [])
                current["entry_ids"].update(variant.get("entry_ids") or [])
        variant_list = [
            {
                "gloss": v["gloss"],
                "count": v["count"],
                "sources": sorted(v["sources"]),
                "entry_ids": sorted(v["entry_ids"]),
            }
            for v in variants.values()
        ]
        ordered = sorted(
            variant_list,
            key=lambda v: (-v["count"], -len(v["sources"]), len(v["gloss"]), v["gloss"]),
        )
        canonical = (
            ordered[0]["gloss"]
            if ordered
            else (senses[0].get("canonical_gloss") or "")
        )
        sources = sorted({s for sense in senses for s in (sense.get("sources") or [])})
        entry_ids = sorted(
            {e for sense in senses for e in (sense.get("entry_ids") or [])}
        )
        adjudications = [
            sense["adjudication"] for sense in senses if "adjudication" in sense
        ]
        item = {
            "sense_id": None,
            "canonical_gloss": canonical,
            "normalized_gloss": normalized,
            "member_count": sum(int(s.get("member_count") or 0) for s in senses),
            "sources": sources,
            "entry_ids": entry_ids,
            "variants": variant_list,
        }
        if adjudications:
            item["adjudications"] = adjudications
        merged.append(item)

    merged.sort(key=lambda s: (-s["member_count"], s["canonical_gloss"]))
    for index, sense in enumerate(merged, 1):
        sense["sense_id"] = f"s{index}"
    return merged


def merge_records(survivor: dict, members: list[dict], decision: dict) -> dict:
    """Fold member records into the survivor, keeping all provenance."""
    merged = copy.deepcopy(survivor)

    headwords = sorted({h for r in members for h in (r.get("headwords") or [])})
    sources = sorted({s for r in members for s in (r.get("sources") or [])})
    entries: dict[str, dict] = {}
    for record in members:
        for entry in record.get("entries") or []:
            entries[entry.get("id")] = entry
    pos = sorted(
        {p for r in members for p in record_pos_tags(r)},
        key=lambda t: (PRIORITY.get(t, len(PRIORITY)), t),
    )
    counts = aggregate_pos_candidates(members)
    election = elect_pos(pos, counts)

    merged.update(
        {
            "lexeme": survivor["lexeme"],
            "headword": survivor.get("headword"),
            "headwords": headwords,
            "entry_count": len(entries),
            "entries": [entries[k] for k in sorted(entries)],
            "sources": sources,
            "pos": pos,
            "pos_candidates": [
                {"tag": tag, "entries": counts.get(tag, 0)}
                for tag in sorted(
                    counts, key=lambda t: (-counts[t], PRIORITY.get(t, len(PRIORITY)), t)
                )
            ],
            "pos_status": _pos_status(election, len(pos)),
            "pos_primary": election["primary"],
            "pos_alternates": election["alternates"],
            "pos_basis": election["basis"],
            "script_conflict": any(r.get("script_conflict") for r in members),
            "scripts": _merge_scripts(members),
            "senses": _merge_senses(members),
            "merge": {
                "cluster_id": decision["cluster_id"],
                "level": decision["level"],
                "survivor_reason": decision["survivor_reason"],
                "merged_from": sorted(m["lexeme"] for m in members if m["lexeme"] != survivor["lexeme"]),
                "merged_headwords": {
                    m["lexeme"]: m.get("headword")
                    for m in sorted(members, key=lambda m: m["lexeme"])
                },
                "criteria": [
                    "dedupe verdict true_duplicate",
                    "notation-only join (apostrophe or hyphen; no phonemic contrast)",
                    "POS agrees or one set is a subset",
                ],
            },
        }
    )
    return merged


# ---------------------------------------------------------------------------
# Typo proposals (never applied)
# ---------------------------------------------------------------------------


def build_typo_proposals(typos: list[dict], lexemes: dict[str, dict]) -> list[dict]:
    """Enrich each typo flag with the lexemes and glosses it would change.

    The gloss itself is never rewritten: a token can be a real word, an
    abbreviation or a source language, so a human decides.
    """
    by_entry: dict[str, list[str]] = {}
    for key, record in lexemes.items():
        for entry in record.get("entries") or []:
            by_entry.setdefault(entry.get("id"), []).append(key)

    proposals = []
    for typo in typos:
        token = typo.get("token") or ""
        keys = sorted({k for e in typo.get("entry_ids") or [] for k in by_entry.get(e, [])})
        affected = []
        for key in keys:
            record = lexemes[key]
            glosses = []
            for sense in record.get("senses") or []:
                for field in ("canonical_gloss",):
                    text = sense.get(field) or ""
                    if token and token.casefold() in text.casefold():
                        glosses.append(
                            {
                                "sense_id": sense.get("sense_id"),
                                "field": field,
                                "text": text,
                            }
                        )
                for variant in sense.get("variants") or []:
                    text = variant.get("gloss") or ""
                    if token and token.casefold() in text.casefold():
                        glosses.append(
                            {
                                "sense_id": sense.get("sense_id"),
                                "field": "variant",
                                "text": text,
                            }
                        )
            affected.append({"lexeme": key, "glosses": glosses})
        proposals.append(
            {
                "original": token,
                "suggestion": typo.get("suggestion"),
                "distance": typo.get("distance"),
                "context": typo.get("references") or [],
                "entry_ids": typo.get("entry_ids") or [],
                "lexemes": affected,
                "decision": "pending human review",
            }
        )
    proposals.sort(key=lambda p: (p["original"], p["suggestion"] or ""))
    return proposals


# ---------------------------------------------------------------------------
# Invariants
# ---------------------------------------------------------------------------


def check_invariants(v1_keys: set[str], artifact: dict, entries_total: int | None = None) -> dict:
    """Every v1 lexeme is in exactly one place and every merge is accounted for."""
    problems: list[str] = []
    lexemes = artifact.get("lexemes") or {}
    merged = artifact.get("merged") or {}

    overlap = set(lexemes) & set(merged)
    if overlap:
        problems.append(f"lexeme both kept and merged: {sorted(overlap)[:5]}")
    union = set(lexemes) | set(merged)
    if v1_keys - union:
        problems.append(f"lexemes lost: {sorted(v1_keys - union)[:5]}")
    if union - v1_keys:
        problems.append(f"unknown lexemes: {sorted(union - v1_keys)[:5]}")

    for key, record in merged.items():
        target = record.get("merged_into")
        if target not in lexemes:
            problems.append(f"{key}: merged_into {target!r} is not a v2 lexeme")
            continue
        provenance = (lexemes[target].get("merge") or {}).get("merged_from") or []
        if key not in provenance:
            problems.append(f"{key}: not listed in {target}'s merged_from")
        if not record_pos_tags(record) <= record_pos_tags(lexemes[target]):
            problems.append(f"{key}: POS not preserved on {target}")

    for key, record in lexemes.items():
        for consumed in (record.get("merge") or {}).get("merged_from") or []:
            if consumed not in merged:
                problems.append(f"{key}: merged_from {consumed} has no record")
            elif merged[consumed].get("merged_into") != key:
                problems.append(f"{key}: merged_from {consumed} points elsewhere")

    seen_entries: dict[str, str] = {}
    for key, record in lexemes.items():
        for entry in record.get("entries") or []:
            entry_id = entry.get("id") if isinstance(entry, dict) else entry
            if entry_id in seen_entries:
                problems.append(f"entry {entry_id} in both {seen_entries[entry_id]} and {key}")
            seen_entries[entry_id] = key
    if entries_total is not None and len(seen_entries) != entries_total:
        problems.append(
            f"entry accounting: {len(seen_entries)} in v2 lexemes, {entries_total} expected"
        )

    if len(lexemes) + len(merged) != len(v1_keys):
        problems.append(
            f"count: {len(lexemes)} kept + {len(merged)} merged != {len(v1_keys)}"
        )

    return {
        "ok": not problems,
        "v1_lexemes": len(v1_keys),
        "v2_lexemes": len(lexemes),
        "merged_lexemes": len(merged),
        "entry_ids": len(seen_entries),
        "problems": problems,
    }


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build(
    dataset: dict,
    lexicon_v1: dict,
    dedupe: dict,
    typos: dict,
    pos_normalization: dict | None = None,
) -> tuple[dict, dict]:
    records = dataset["lexemes"]
    lexemes = {r["lexeme"]: r for r in records}
    v1_keys = set(lexicon_v1.get("lexemes") or {})
    clusters = index_clusters(dedupe.get("clusters") or [])

    decisions = [
        decide_proposal(proposal, clusters[proposal["cluster_id"]], lexemes)
        for proposal in dedupe.get("proposals") or []
    ]

    # A lexeme may be consumed at most once, even if two proposals overlap.
    consumed: dict[str, str] = {}
    groups: dict[str, list[str]] = {}
    applied = []
    for decision in decisions:
        if not decision["apply"]:
            continue
        if any(key in consumed for key in decision["keys"]):
            decision["apply"] = False
            decision["reasons"].append("a member was already merged by an earlier proposal")
            continue
        survivor = decision["survivor"]
        groups[survivor] = list(decision["keys"])
        for key in decision["keys"]:
            if key != survivor:
                consumed[key] = survivor
        applied.append(decision)

    out_lexemes: dict[str, dict] = {}
    merged_records: dict[str, dict] = {}
    pos_elections = []

    for key, record in lexemes.items():
        if key in consumed:
            continue
        members = [lexemes[k] for k in groups.get(key, [key])]
        if len(members) > 1:
            decision = next(d for d in applied if d["survivor"] == key)
            out = merge_records(record, members, decision)
        else:
            out = dict(record)
            counts = aggregate_pos_candidates(members)
            election = elect_pos(record_pos_tags(out), counts)
            out["pos_primary"] = election["primary"]
            out["pos_alternates"] = election["alternates"]
            out["pos_basis"] = election["basis"]
        out_lexemes[key] = out
        classes = record_pos_tags(out)
        if len(classes) > 1:
            counts = aggregate_pos_candidates(members)
            election = elect_pos(classes, counts)
            pos_elections.append(
                {
                    "lexeme": key,
                    "pos": sorted(classes, key=lambda t: (PRIORITY.get(t, len(PRIORITY)), t)),
                    "primary": out.get("pos_primary"),
                    "alternates": out.get("pos_alternates"),
                    "basis": out.get("pos_basis"),
                    "counts": election["counts"],
                    "merged": len(members) > 1,
                }
            )

    for key, target in consumed.items():
        merged_records[key] = dict(lexemes[key])
        merged_records[key]["merged_into"] = target

    typo_proposals = build_typo_proposals(typos.get("typos") or [], lexemes)

    artifact = {
        "schema_version": "lexicon.v2",
        "generated_by": "harari_ctx.lexicon_v2",
        "inputs": {
            "dataset": dataset.get("schema_version"),
            "lexicon": lexicon_v1.get("schema_version"),
            "dedupe": dedupe.get("schema_version"),
            "gloss_typos": typos.get("schema_version"),
        },
        "rules": {
            "merge": "apply a dedupe true_duplicate only when the join is notation-only (apostrophe or hyphen; no phonemic contrast, no phonemic length difference) and the members' POS sets agree or one is a subset",
            "survivor": "most entries, then most sources, then shortest headword, then string order",
            "pos": "elect the class with the most attesting entries; tie by the documented TAXONOMY order (lexical before function), then string; every other class stays in pos_alternates",
            "typos": "never rewrite a gloss; emit original, suggestion, context and affected lexemes for human review",
            "homograph": "a dedupe homograph or variant verdict is never merged",
        },
        "stats": {},
        "lexemes": {k: out_lexemes[k] for k in sorted(out_lexemes)},
        "merged": {k: merged_records[k] for k in sorted(merged_records)},
    }

    artifact["stats"] = {
        "v1_lexemes": len(v1_keys),
        "v2_lexemes": len(artifact["lexemes"]),
        "merged_lexemes": len(artifact["merged"]),
        "merge_clusters_applied": len(applied),
        "proposals_total": len(decisions),
        "proposals_applied": len(applied),
        "proposals_refused": len(decisions) - len(applied),
        "entries": sum(len(r.get("entries") or []) for r in artifact["lexemes"].values()),
        "senses": sum(len(r.get("senses") or []) for r in artifact["lexemes"].values()),
        "pos_lexemes_with_conflict": len(pos_elections),
        "pos_elected_by_majority": sum(
            1 for e in pos_elections if e["basis"] == "entry_majority"
        ),
        "pos_elected_by_taxonomy_tie": sum(
            1 for e in pos_elections if e["basis"] == "taxonomy_tie"
        ),
        "pos_alternates": sum(len(e["alternates"]) for e in pos_elections),
        "typo_proposals": len(typo_proposals),
        "typo_proposals_with_lexeme": sum(1 for p in typo_proposals if p["lexemes"]),
    }

    invariants = check_invariants(
        v1_keys,
        artifact,
        entries_total=(dataset.get("stats") or {}).get("entries"),
    )
    artifact["invariants"] = invariants

    diff = {
        "schema_version": "lexicon_v2_diff.v1",
        "generated_by": "harari_ctx.lexicon_v2",
        "counts": dict(artifact["stats"]),
        "merges": [
            {
                "cluster_id": d["cluster_id"],
                "level": d["level"],
                "survivor": d["survivor"],
                "survivor_headword": d["survivor_headword"],
                "survivor_reason": d["survivor_reason"],
                "merged_from": sorted(k for k in d["keys"] if k != d["survivor"]),
                "headwords": d["headwords"],
                "pos": d["pos"],
            }
            for d in applied
        ],
        "refused_merges": [
            {
                "cluster_id": d["cluster_id"],
                "level": d["level"],
                "headwords": d["headwords"],
                "keys": d["keys"],
                "pos": d["pos"],
                "reasons": d["reasons"],
            }
            for d in decisions
            if not d["apply"]
        ],
        "pos_elections": pos_elections,
        "typo_proposals": typo_proposals,
        "pos_normalization_input": (
            {
                "corpus": pos_normalization.get("corpus"),
                "priority_rule": pos_normalization.get("priority_rule"),
            }
            if pos_normalization
            else None
        ),
        "invariants": invariants,
    }
    return artifact, diff


def run(
    dataset_path: str | Path = DEFAULT_DATASET,
    lexicon_path: str | Path = DEFAULT_LEXICON,
    dedupe_path: str | Path = DEFAULT_DEDUPE,
    typos_path: str | Path = DEFAULT_TYPOS,
    pos_path: str | Path = DEFAULT_POS,
    out_dir: str | Path = DEFAULT_OUT,
) -> tuple[dict, dict]:
    artifact, diff = build(
        load_json(dataset_path),
        load_json(lexicon_path),
        load_json(dedupe_path),
        load_json(typos_path),
        load_json(pos_path) if Path(pos_path).exists() else None,
    )
    out = Path(out_dir)
    dump_json(artifact, out / "lexicon_v2.json")
    dump_json(diff, out / "lexicon_v2_diff.json")
    return artifact, diff


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.lexicon_v2")
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON)
    parser.add_argument("--dedupe", default=DEFAULT_DEDUPE)
    parser.add_argument("--typos", default=DEFAULT_TYPOS)
    parser.add_argument("--pos", default=DEFAULT_POS)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    artifact, diff = run(
        args.dataset, args.lexicon, args.dedupe, args.typos, args.pos, args.out
    )
    stats = artifact["stats"]
    print(
        f"lexemes {stats['v1_lexemes']} -> {stats['v2_lexemes']} "
        f"(merged {stats['merged_lexemes']} into {stats['merge_clusters_applied']} clusters)"
    )
    print(
        f"proposals {stats['proposals_applied']} applied / "
        f"{stats['proposals_refused']} refused; "
        f"POS conflicts {stats['pos_lexemes_with_conflict']} "
        f"({stats['pos_elected_by_majority']} majority, "
        f"{stats['pos_elected_by_taxonomy_tie']} tie)"
    )
    print(f"typo proposals {stats['typo_proposals']} (not applied)")
    invariants = artifact["invariants"]
    print(f"invariants ok={invariants['ok']} problems={len(invariants['problems'])}")
    print(f"wrote {Path(args.out) / 'lexicon_v2.json'}")
    print(f"wrote {Path(args.out) / 'lexicon_v2_diff.json'}")
    return 0 if invariants["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
