"""Lemma links from segmentation evidence: group inflected forms under a base.

WHY: the gloss-pattern lemmatizer (``harari_ctx.lemma``) can only link a form
when a source *names* its base, so it found 933 links.  Most running-text
tokens are not named anywhere: they are a known lexeme plus clitics and
inflections (``ጩቅቲያች`` = ``ጩቅቲ`` + plural ``ያች``).  The segmentation pass has
already learned which affix surfaces are productive from the corpus itself
(``results/token_segmentation.json``, 146 admitted affixes with their
evidence).  Applying those affixes to the unmatched tokens turns each split
into one more form -> base link, without inventing a base: the residual must
be an existing lexeme.

The rules, in order:

1. Re-run the documented segmentation ladder (same sources, same exact base
   matching, same admitted affixes) and keep every token it analyzes.
2. A token with several plausible bases is ``ambiguous`` and produces no
   link.  A base surface that belongs to several lexemes is ambiguous too.
3. A token with one base and one lexeme id becomes a link.  Its relation is
   read from the affixes in the chain (see ``RELATION_PRIORITY``).
4. Merge with ``results/lemma_links.jsonl``: an existing (surface, base) pair
   is never duplicated and an existing surface is never re-pointed at another
   base (that is reported as a conflict instead).

Everything is deterministic and every link can be traced back to a real token
and a real lexeme.  Run with::

    python3 -m harari_ctx.lemma_seg
    python3 -m unittest tests.test_lemma_seg
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .concordance import (
    LexemeIndex,
    load_lemma_links,
    load_lexemes,
    load_sources,
    normalize,
)
from .segmentation import (
    CONFIDENCE_RANK,
    MIN_BASE_CHARS,
    Affix,
    AffixInventory,
    Segment,
    Segmenter,
    collect_unmatched,
    script_of,
)

DEFAULT_LEXICON = Path("results/lexicon_v1.json")
DEFAULT_LEMMA = Path("results/lemma_links.jsonl")
DEFAULT_SEGMENTATION = Path("results/token_segmentation.json")
DEFAULT_CONCORDANCE = Path("results/concordance.jsonl")
DEFAULT_OUT = Path("results/lemma_links_v2.jsonl")
DEFAULT_REPORT = Path("results/lemma_seg_report.json")

#: Relation vocabulary of a link.  ``other`` is the honest default: the
#: corpus shows a morpheme boundary but not what grammatical meaning it has.
RELATIONS = ("plural", "possessive", "case", "converb", "negative", "relative", "other")

#: When one chain carries several known relations, the first one here names
#: the link.  WHY this order: negation and relativization change the word's
#: distribution the most, then converb (clause linking), then the nominal
#: inflections plural > possessive > case.  Every relation found is still
#: recorded in the evidence, so the choice is visible, not hidden.
RELATION_PRIORITY = (
    "negative",
    "relative",
    "converb",
    "plural",
    "possessive",
    "case",
    "other",
)

#: A base lexeme seen fewer times than this in the concordance is weak evidence
#: for the link: the split is real but the base is nearly unattested, so the
#: link goes to the suspicious list instead of being trusted silently.
MIN_BASE_ATTESTATION = 3

MAX_RELATION_DEPTH = 2
SUSPICIOUS_CAP = 100
AMBIGUOUS_CAP = 100
CONFLICT_CAP = 100
CANDIDATES_PER_RECORD = 3

#: Gloss wording -> relation.  All matching keywords contribute, so
#: "your (plural, possessive suffix)" is both plural and possessive.
GLOSS_RELATION_HINTS: tuple[tuple[str, str], ...] = (
    ("plural", "plural"),
    ("possessive", "possessive"),
    ("converb", "converb"),
    ("negative", "negative"),
    ("relative", "relative"),
    ("postposition", "case"),
    ("preposition", "case"),
    ("accusative", "case"),
    ("genitive", "case"),
    ("dative", "case"),
    ("locative", "case"),
    ("instrumental", "case"),
    ("ablative", "case"),
    ("case marker", "case"),
)

#: Form-level hints for affixes whose gloss carries no grammatical label.
#: The keys are (kind, latin_hint); a Ge'ez surface reaches the same entry
#: through the Latin hint the segmentation report already stores.  These only
#: name relations the grammar documents (or the task's affix list names);
#: anything absent stays ``other``.
FORM_RELATION_HINTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("prefix", "zi"): ("relative",),
    ("prefix", "al"): ("negative",),
    ("suffix", "be"): ("possessive",),
    ("suffix", "zo"): ("possessive",),
    ("suffix", "ziyu"): ("possessive",),
    ("suffix", "ze"): ("possessive",),
    ("suffix", "e"): ("possessive",),
    ("suffix", "kha"): ("possessive",),
    ("suffix", "khash"): ("possessive",),
    ("suffix", "kho"): ("possessive",),
    ("suffix", "zina"): ("possessive",),
    ("suffix", "xma"): ("possessive",),
    ("suffix", "ma"): ("converb",),
    ("suffix", "yach"): ("plural",),
    ("suffix", "ach"): ("plural",),
    ("suffix", "ac"): ("plural",),
    ("suffix", "yac"): ("plural",),
    ("suffix", "ch"): ("plural",),
}


# ---------------------------------------------------------------------------
# Reading the segmentation artifact
# ---------------------------------------------------------------------------


def inventory_from_report(report: dict) -> AffixInventory:
    """Rebuild the admitted affix inventory from ``token_segmentation.json``.

    WHY read the published artifact instead of re-learning the affixes: the
    admission decision (which surfaces are productive enough to be a rule) is
    the segmentation pass's finding, with its evidence.  This module only
    consumes that decision, so the two layers cannot drift apart.
    """
    records = []
    for rec in report.get("affix_inventory", {}).get("affixes", []):
        records.append(
            Affix(
                form=rec["form"],
                kind=rec["kind"],
                script=rec["script"],
                confidence=rec["confidence"],
                gloss=rec.get("gloss") or "",
                evidence=rec.get("evidence") or [],
                stats=rec.get("stats") or {},
                examples=rec.get("examples") or [],
                residual_top=rec.get("residual_when_unfit") or [],
                latin_hint=rec.get("latin_hint"),
                grammar_link=rec.get("grammar_link"),
                standalone_lexemes=rec.get("standalone_lexemes") or [],
                parts=rec.get("parts") or [],
            )
        )
    return AffixInventory(records)


# ---------------------------------------------------------------------------
# Relation of an affix (and of a chain)
# ---------------------------------------------------------------------------


def relation_candidates(
    affix: Affix,
    by_key: dict[tuple[str, str, str], Affix],
    depth: int = 0,
) -> tuple[str, ...]:
    """Every relation this affix could carry, in the canonical order.

    WHY a set and not one label: affixes are homographic (``-w``, ``-m``,
    ``-č``), and a composite surface inherits the relations of its parts
    (``ያችቤ`` = plural + possessive).  Keeping all candidates lets the caller
    pick a primary relation *and* mark the link as ambiguous.
    """
    found: set[str] = set()
    gloss = (affix.gloss or "").casefold()
    for keyword, relation in GLOSS_RELATION_HINTS:
        if keyword in gloss:
            found.add(relation)
    hint = affix.latin_hint or affix.form
    found.update(FORM_RELATION_HINTS.get((affix.kind, hint), ()))
    if depth < MAX_RELATION_DEPTH and affix.parts:
        for part in affix.parts:
            sub = by_key.get((affix.kind, affix.script, part))
            if sub is not None and sub is not affix:
                found.update(relation_candidates(sub, by_key, depth + 1))
    if not found:
        found.add("other")
    return tuple(relation for relation in RELATIONS if relation in found)


def link_relation(
    affixes: list[Affix],
    by_key: dict[tuple[str, str, str], Affix],
) -> tuple[str, tuple[str, ...]]:
    """Primary relation of a chain plus all relations it could carry."""
    found: set[str] = set()
    for affix in affixes:
        found.update(relation_candidates(affix, by_key))
    if not found:
        found.add("other")
    primary = next(relation for relation in RELATION_PRIORITY if relation in found)
    return primary, tuple(relation for relation in RELATIONS if relation in found)


def homograph_risk(
    affix: Affix,
    by_key: dict[tuple[str, str, str], Affix],
) -> bool:
    """Is this affix too short and too unlabelled to trust as one morpheme?

    WHY: a one-character surface whose relation is still unknown (``ው``) is
    exactly where several morphemes collapse in the corpus.  The link is kept,
    but it is flagged as suspicious rather than presented as certain.  A
    one-letter affix with a named relation (``ቤ`` possessive) is not flagged:
    its meaning is known even though its surface is short.
    """
    return (
        len(affix.form) == 1
        and not affix.grammar_attested
        and not affix.grammar_link
        and relation_candidates(affix, by_key) == ("other",)
    )


# ---------------------------------------------------------------------------
# Segmentation of one token
# ---------------------------------------------------------------------------


def _rank(segmenter: Segmenter, kind: str, script: str, form: str) -> int:
    affix = segmenter.inventory.get(kind, script, form)
    return CONFIDENCE_RANK[affix.confidence] if affix else 0


def analyze_token(token: str, segmenter: Segmenter) -> list[tuple[Segment, int]]:
    """All winning analyses of ``token``, longest base first.

    WHY this repeats ``Segmenter.segment`` instead of calling it: the published
    method returns only the winner plus a count, but an ambiguity decision needs
    the *bases* of every tied analysis ("several plausible bases -> no link").
    The ordering is copied exactly from ``harari_ctx.segmentation`` so the
    token set stays the one the segmentation report describes.
    """
    script = script_of(token)
    length = len(token)
    for base_len in range(length, MIN_BASE_CHARS - 1, -1):
        candidates: list[tuple[Segment, int]] = []
        for start in range(0, length - base_len + 1):
            end = start + base_len
            base = token[start:end]
            if base not in segmenter.base_forms:
                continue
            prefix = token[:start]
            suffix = token[end:]
            prefixes = segmenter.chain(prefix, "prefix", script) if prefix else ()
            if prefixes is None:
                continue
            suffixes = segmenter.chain(suffix, "suffix", script) if suffix else ()
            if suffixes is None:
                continue
            ranks = [_rank(segmenter, "prefix", script, p) for p in prefixes]
            ranks += [_rank(segmenter, "suffix", script, s) for s in suffixes]
            candidates.append(
                (Segment(base=base, prefixes=prefixes, suffixes=suffixes), min(ranks, default=2))
            )
        if candidates:
            candidates.sort(
                key=lambda c: (
                    len(c[0].parts),
                    -c[1],
                    c[0].base,
                    c[0].prefixes,
                    c[0].suffixes,
                )
            )
            return candidates
    return []


def resolve_base(base: str, index: LexemeIndex) -> tuple[str | None, tuple[str, ...]]:
    """Map a base surface to one lexeme key, or report why it cannot.

    WHY the direct-key preference: a base that is itself a lexicon key is a
    stronger identification than one that happens to share a script form with
    several keys (the same rule as ``LexemeIndex._resolve``).
    """
    candidates = index.exact.get(base, set())
    if base in candidates:
        return base, tuple(sorted(candidates))
    if len(candidates) == 1:
        return next(iter(candidates)), tuple(sorted(candidates))
    return None, tuple(sorted(candidates))


def base_headword(base_id: str, lexemes: dict) -> str:
    headwords = (lexemes.get(base_id) or {}).get("headwords") or []
    return headwords[0] if headwords else base_id


# ---------------------------------------------------------------------------
# Concordance counts
# ---------------------------------------------------------------------------


def load_concordance_counts(path: str | Path = DEFAULT_CONCORDANCE) -> dict[str, int]:
    """Token attestation per lexeme, from the published concordance.

    WHY: a base that is itself almost never an independent token may be an
    artifact of the split.  The count does not veto the link, it grades it.
    """
    counts: Counter[str] = Counter()
    path = Path(path)
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            if not raw.strip():
                continue
            record = json.loads(raw)
            key = record.get("lexeme")
            if key:
                counts[key] += int(record.get("count") or 0)
    return dict(counts)


# ---------------------------------------------------------------------------
# Merge with the curated links
# ---------------------------------------------------------------------------


def merge_links(
    existing_links: list[dict],
    new_links: list[dict],
) -> tuple[list[dict], list[dict], dict[str, set[str]]]:
    """Add the new links that neither duplicate nor contradict a curated one.

    WHY skip instead of overwrite: the existing 933 links were decided with
    named evidence (glosses, grammar cells, cross-references).  A segmentation
    split is weaker evidence, so it may fill a gap but never re-point a surface
    the curated pass already assigned; a disagreement is reported instead.
    Existing records themselves are returned untouched.
    """
    existing_pairs: set[tuple[str, str]] = set()
    existing_surface_bases: dict[str, set[str]] = defaultdict(set)
    for link in existing_links:
        surface = normalize(link.get("headword") or link.get("surface") or "")
        base = link.get("base_id")
        if not surface or not base:
            continue
        existing_pairs.add((surface, base))
        existing_surface_bases[surface].add(base)

    merged_new: list[dict] = []
    conflicts: list[dict] = []
    for link in new_links:
        surface = normalize(link["surface"])
        base = link["base_id"]
        if (surface, base) in existing_pairs:
            continue
        if surface in existing_surface_bases and base not in existing_surface_bases[surface]:
            conflicts.append(
                {
                    "surface": link["surface"],
                    "new_base_id": base,
                    "existing_base_ids": sorted(existing_surface_bases[surface]),
                    "token_count": link["token_count"],
                }
            )
            continue
        merged_new.append(link)
    return merged_new, conflicts, dict(existing_surface_bases)


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------


def build_lemma_seg(
    lexemes: dict,
    existing_links: list[dict],
    segmentation: dict,
    sources: list[tuple[str, list[str]]],
    concordance_counts: dict[str, int] | None = None,
) -> tuple[list[dict], dict]:
    """Segment the unmatched tokens, turn splits into links, merge and report."""
    counts = concordance_counts or {}
    index = LexemeIndex(lexemes, existing_links)
    base_forms = frozenset(index.exact)
    unmatched = collect_unmatched(sources, index)["unmatched"]
    inventory = inventory_from_report(segmentation)
    by_key = {(a.kind, a.script, a.form): a for a in inventory.affixes}
    segmenter = Segmenter(base_forms, inventory)

    new_links: dict[tuple[str, str], dict] = {}
    suspicious: list[dict] = []
    ambiguous: list[dict] = []

    segmented_types = segmented_tokens = 0
    unsegmented_types = unsegmented_tokens = 0
    ambiguous_types = ambiguous_tokens = 0

    for token, count in unmatched.most_common():
        analyses = analyze_token(token, segmenter)
        if not analyses:
            unsegmented_types += 1
            unsegmented_tokens += count
            continue
        segmented_types += 1
        segmented_tokens += count

        bases = sorted({analysis.base for analysis, _rank_value in analyses})
        if len(bases) > 1:
            ambiguous_types += 1
            ambiguous_tokens += count
            if len(ambiguous) < AMBIGUOUS_CAP:
                ambiguous.append(
                    {
                        "surface": token,
                        "count": count,
                        "reason": "several plausible bases",
                        "bases": bases,
                        "analyses": [
                            {
                                "base": analysis.base,
                                "prefixes": list(analysis.prefixes),
                                "suffixes": list(analysis.suffixes),
                            }
                            for analysis, _rank_value in analyses[:CANDIDATES_PER_RECORD]
                        ],
                    }
                )
            continue

        chosen = analyses[0][0]
        base_id, base_candidates = resolve_base(chosen.base, index)
        if base_id is None:
            ambiguous_types += 1
            ambiguous_tokens += count
            if len(ambiguous) < AMBIGUOUS_CAP:
                ambiguous.append(
                    {
                        "surface": token,
                        "count": count,
                        "reason": "base surface belongs to several lexemes",
                        "base_surface": chosen.base,
                        "bases": list(base_candidates),
                    }
                )
            continue

        affix_objs: list[Affix] = []
        for kind, forms in (("prefix", chosen.prefixes), ("suffix", chosen.suffixes)):
            for form in forms:
                affix = inventory.get(kind, script_of(token), form)
                if affix is not None:
                    affix_objs.append(affix)
        relation, relation_candidates = link_relation(affix_objs, by_key)
        confidences = [affix.confidence for affix in affix_objs]
        base_count = counts.get(base_id, 0)
        confidence = (
            "high"
            if all(c == "high" for c in confidences)
            and len(relation_candidates) == 1
            and len(analyses) == 1
            and not any(homograph_risk(affix, by_key) for affix in affix_objs)
            else "medium"
        )
        link = {
            "surface": token,
            "base_headword": base_headword(base_id, lexemes),
            "base_id": base_id,
            "affixes": [affix.form for affix in affix_objs],
            "relation": relation,
            "evidence": (
                "segmentation: "
                + " + ".join(list(chosen.prefixes) + [chosen.base] + list(chosen.suffixes))
                + f"; affix relations {list(relation_candidates)}"
                + f"; base attested {base_count} times in the concordance"
            ),
            "confidence": confidence,
            "token_count": count,
        }
        new_links.setdefault((token, base_id), link)

        reasons: list[str] = []
        if base_count < MIN_BASE_ATTESTATION:
            reasons.append(f"base attested rarely ({base_count})")
        if len(relation_candidates) > 1 or any(
            homograph_risk(affix, by_key) for affix in affix_objs
        ):
            reasons.append("affix ambiguous")
        if len(analyses) > 1:
            reasons.append("boundary ambiguous")
        if reasons:
            suspicious.append(
                {
                    "surface": token,
                    "base_id": base_id,
                    "count": count,
                    "relation": relation,
                    "affixes": [affix.form for affix in affix_objs],
                    "affix_confidence": confidences,
                    "reasons": reasons,
                }
            )

    ordered_new = [
        link
        for _pair, link in sorted(
            new_links.items(), key=lambda item: (-item[1]["token_count"], item[0])
        )
    ]
    merged_new, conflicts, existing_surface_bases = merge_links(existing_links, ordered_new)

    by_relation = Counter(link["relation"] for link in merged_new)
    by_confidence = Counter(link["confidence"] for link in merged_new)
    tokens_by_relation: Counter[str] = Counter()
    for link in merged_new:
        tokens_by_relation[link["relation"]] += link["token_count"]

    suspicious.sort(key=lambda r: (-r["count"], r["surface"], r["base_id"]))
    conflicts.sort(key=lambda r: (-r["token_count"], r["surface"]))

    exact_pairs = Counter(
        ((link.get("headword") or link.get("surface") or ""), link.get("base_id"))
        for link in existing_links
    )
    normalized_pairs = Counter(
        (
            normalize(link.get("headword") or link.get("surface") or ""),
            link.get("base_id"),
        )
        for link in existing_links
    )

    report = {
        "schema_version": 1,
        "generated_by": "harari_ctx.lemma_seg",
        "method": {
            "segmentation": (
                "the same ladder as harari_ctx.segmentation: exact normalized base, "
                "prefix* + base + suffix*, longest base first, then fewest parts, "
                "then highest affix confidence"
            ),
            "affix_source": "the admitted (high/medium) affixes in results/token_segmentation.json",
            "base_rule": "the residual must be a lexicon_v1 form; a base that is several lexemes is ambiguous",
            "ambiguity_rule": "a token with more than one plausible base produces no link",
            "relation_rule": (
                "relation candidates come from the affix gloss, the documented form hints and "
                "composite parts; the link takes the first one in RELATION_PRIORITY and records all"
            ),
            "confidence_rule": (
                "high when every affix is high confidence, the relation is unambiguous and the "
                "analysis is unique; medium otherwise"
            ),
            "merge_rule": (
                "existing (surface, base) pairs are never duplicated and an existing surface is "
                "never re-pointed at a different base"
            ),
        },
        "summary": {
            "existing_links": len(existing_links),
            "new_links": len(merged_new),
            "merged_links": len(existing_links) + len(merged_new),
            "token_types_explained": len(merged_new),
            "tokens_explained": sum(link["token_count"] for link in merged_new),
            "segmented_types": segmented_types,
            "segmented_tokens": segmented_tokens,
            "unsegmented_types": unsegmented_types,
            "unsegmented_tokens": unsegmented_tokens,
            "ambiguous_types": ambiguous_types,
            "ambiguous_tokens": ambiguous_tokens,
            "conflicts_with_existing": len(conflicts),
            "suspicious_links": len(suspicious),
        },
        "new_links_by_relation": dict(sorted(by_relation.items())),
        "new_links_by_confidence": dict(sorted(by_confidence.items())),
        "tokens_explained_by_relation": dict(sorted(tokens_by_relation.items())),
        "ambiguous": {
            "total_types": ambiguous_types,
            "total_tokens": ambiguous_tokens,
            "cap": AMBIGUOUS_CAP,
            "examples": ambiguous,
        },
        "conflicts": {
            "total": len(conflicts),
            "cap": CONFLICT_CAP,
            "examples": conflicts[:CONFLICT_CAP],
        },
        "suspicious": {
            "total": len(suspicious),
            "cap": SUSPICIOUS_CAP,
            "examples": suspicious[:SUSPICIOUS_CAP],
        },
        "existing_links_audit": {
            "exact_duplicate_pairs": sum(1 for value in exact_pairs.values() if value > 1),
            "exact_extra_records": sum(value - 1 for value in exact_pairs.values() if value > 1),
            "normalized_duplicate_pairs": sum(
                1 for value in normalized_pairs.values() if value > 1
            ),
            "surfaces_with_two_bases": sum(
                1
                for bases in existing_surface_bases.values()
                if len(bases) > 1
            ),
            "kept_unchanged": True,
        },
        "notes": [
            "Existing lemma_links.jsonl records are copied unchanged; only new links are filtered against them.",
            "The existing file already contains duplicate pairs under normalization (different raw spellings of one surface); they are reported, not rewritten.",
            "Every base_id is a key of lexicon_v1.json; no base is invented.",
            "Affix homography (-w, -m, -ch) and boundary ambiguity are why medium confidence exists; the suspicious list names the affected links.",
        ],
    }
    return list(existing_links) + merged_new, report


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def write_links(links: list[dict], path: str | Path = DEFAULT_OUT) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for link in links:
            handle.write(json.dumps(link, ensure_ascii=False) + "\n")
    return out


def write_report(report: dict, path: str | Path = DEFAULT_REPORT) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.lemma_seg")
    parser.add_argument("--lexicon", default=str(DEFAULT_LEXICON))
    parser.add_argument("--lemma-links", default=str(DEFAULT_LEMMA))
    parser.add_argument("--segmentation", default=str(DEFAULT_SEGMENTATION))
    parser.add_argument("--concordance", default=str(DEFAULT_CONCORDANCE))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    links, report = build_lemma_seg(
        lexemes=load_lexemes(args.lexicon),
        existing_links=load_lemma_links(args.lemma_links),
        segmentation=json.loads(Path(args.segmentation).read_text(encoding="utf-8")),
        sources=load_sources(),
        concordance_counts=load_concordance_counts(args.concordance),
    )
    report["inputs"] = {
        "lexicon": args.lexicon,
        "lemma_links": args.lemma_links,
        "segmentation": args.segmentation,
        "concordance": args.concordance,
        "sources": "results/hararibooks_harari.jsonl, results/example_bank.jsonl, results/parallel_corpus.jsonl",
    }

    out = write_links(links, args.out)
    report_path = write_report(report, args.report)
    summary = report["summary"]
    print(
        f"new links {summary['new_links']:,} "
        f"({summary['tokens_explained']:,} tokens) "
        f"ambiguous {summary['ambiguous_types']:,} types "
        f"conflicts {summary['conflicts_with_existing']:,} "
        f"merged {summary['merged_links']:,}"
    )
    print(f"wrote {out} and {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
