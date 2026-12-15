"""Unified lexicon v1: one merged record per normalized Harari headword.

Why: dataset.slim.json still holds one entry per source, so the same word can
appear up to five times with overlapping senses, POS tags and script spellings.
The lexicon folds those entries together - senses whose glosses normalize to
the same string become one sense (confirmed by the Savant adjudication where it
ran), the most frequent exact wording becomes the canonical gloss while every
variant keeps its source and entry ids as provenance - and POS/script
disagreements are flagged for a curator instead of being silently resolved.

Limitations are deliberate and documented in docs/lexicon_schema.md: lexemes
are keyed by harari_ctx.normalize, which does not transliterate between
scripts, and the script fields are compared only within one script.
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .dataset import load_dataset
from .lexicon import DEFAULT_DATASET, build_clusters, normalize_gloss
from .normalize import normalize

DEFAULT_ADJUDICATION = "results/sense_adjudication.json"
DEFAULT_OUT = "results/lexicon_v1.json"
TOP_CONFLICTS = 25
SCHEMA_VERSION = "lexicon.v1"

VERDICTS = ("MERGE", "SPLIT", "KEEP")
SCRIPTS = ("latin", "geez", "arabic")

_ETHIOPIC = re.compile(r"[\u1200-\u137F]")
_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")


# ---------------------------------------------------------------------------
# small shared helpers


def _entry_id(entry: dict, index: int) -> str:
    """Stable provenance id; the real dataset always has one, fixtures may not."""
    return entry.get("id") or f"entry-{index}"


def source_label(entry: dict) -> str:
    """Same label rule the clustering used: label, else method, else unknown.

    Keeping this identical to harari_ctx.lexicon matters because the
    adjudication artifact was produced against those exact cluster records.
    """
    src = entry.get("source") or {}
    return src.get("label") or src.get("method") or "unknown"


def raw_gloss_key(gloss: str) -> str:
    """Light cleanup used to tell wordings apart inside one normalized cluster.

    Articles and diacritics stay, so "the pure" and "pure" are different
    wordings (which is exactly what a SPLIT verdict has to separate).
    """
    s = "".join(c if c.isalnum() else " " for c in (gloss or "").casefold())
    return " ".join(s.split())


# ---------------------------------------------------------------------------
# script forms


def _letters_of(text: str, script: str) -> str:
    """Target-script letters plus word boundaries, NFC, whitespace collapsed."""
    kept: list[str] = []
    for c in text:
        if c.isspace():
            kept.append(" ")
        elif script == "geez":
            # U+1200-U+135A are the Ethiopic syllables; U+135E and beyond are
            # punctuation/numerals, which are never part of a headword spelling.
            if "\u1200" <= c <= "\u135A":
                kept.append(c)
        elif script == "arabic":
            if (
                _ARABIC.match(c)
                and unicodedata.category(c).startswith("L")
                and c != "\u0640"  # tatweel is decorative elongation, not a letter
            ):
                kept.append(c)
    return " ".join("".join(kept).split())


def canonical_script_form(form: str, script: str) -> str:
    """Keep only the letters of `script`, NFC, whitespace collapsed.

    Why: the script fields mix Latin glosses, punctuation, bracketed variants
    and combining marks into the letters; only the letters identify the written
    form, and anything else would make two spellings of the same word look
    different. Bracketed material is dropped and comma/slash alternatives keep
    the first variant, exactly like the script_alignment_v2 canonicalization,
    so a field listing several spellings does not masquerade as one long form.
    """
    if not form:
        return ""
    s = unicodedata.normalize("NFC", form)
    if script == "latin":
        return " ".join(s.split())
    s = re.sub(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}", " ", s)
    for part in re.split(r"[,/;|]", s):
        kept = _letters_of(part, script)
        if kept:
            return kept
    return ""


def _headword_script(headword: str) -> str:
    """Which script bucket a headword belongs to.

    Most of the merged dataset's headwords are already written in Ethiopic
    script, so putting everything into 'latin' would invent conflicts between
    a Ge'ez headword and the same word in the headword_geez field.
    """
    if _ETHIOPIC.search(headword):
        return "geez"
    if _ARABIC.search(headword):
        return "arabic"
    return "latin"


def _empty_form_group() -> dict:
    return {"entry_ids": set(), "sources": set(), "attested": set()}


def collect_scripts(pairs: list[tuple[str, dict]]) -> tuple[dict, dict]:
    """Attested script forms for one lexeme, bucketed by script.

    Each form is canonicalized per script and keeps every raw spelling, source
    and entry id that attests it. Forms with no letter of their target script
    (e.g. a Latin vowel written in a Ge'ez field) are dropped and counted
    rather than guessed at - there is no transliteration here.
    """
    buckets: dict[str, dict[str, dict]] = {s: {} for s in SCRIPTS}
    dropped = {"geez": 0, "arabic": 0}
    for entry_id, entry in pairs:
        source = source_label(entry)
        headword = entry.get("headword") or ""
        forms = [(headword, _headword_script(headword))]
        if entry.get("headword_geez"):
            forms.append((entry["headword_geez"], "geez"))
        if entry.get("headword_arabic"):
            forms.append((entry["headword_arabic"], "arabic"))
        for raw, script in forms:
            canonical = canonical_script_form(raw, script)
            if not canonical:
                if script in dropped:
                    dropped[script] += 1
                continue
            group = buckets[script].setdefault(canonical, _empty_form_group())
            group["entry_ids"].add(entry_id)
            group["sources"].add(source)
            group["attested"].add(" ".join(raw.split()))
    return buckets, dropped


def _script_variants(groups: dict[str, dict]) -> list[dict]:
    """Serializable form groups, most attested first."""
    out = []
    for form in sorted(groups, key=lambda f: (-len(groups[f]["entry_ids"]), f)):
        group = groups[form]
        out.append(
            {
                "form": form,
                "count": len(group["entry_ids"]),
                "attested": sorted(group["attested"]),
                "sources": sorted(group["sources"]),
                "entry_ids": sorted(group["entry_ids"]),
            }
        )
    return out


# ---------------------------------------------------------------------------
# POS


def _clean_pos(value) -> set[str]:
    v = (value or "").strip().casefold()
    return {v} if v else set()


def collect_pos(pairs: list[tuple[str, dict]]) -> list[str]:
    """Every distinct POS tag attested for the lexeme, entry- and sense-level.

    Sense-level tags exist (578 in the merged dataset), so only reading the
    entry field would undercount.
    """
    values: set[str] = set()
    for _, entry in pairs:
        values.update(_clean_pos(entry.get("part_of_speech")))
        for sense in entry.get("senses") or []:
            values.update(_clean_pos(sense.get("part_of_speech")))
    return sorted(values)


# ---------------------------------------------------------------------------
# senses


def collect_sense_records(entries: list[dict]) -> list[dict]:
    """One record per usable sense definition, tagged with lexeme and entry id.

    Mirrors harari_ctx.lexicon.collect_senses, extended with the entry id so
    every merged sense can be traced back to the entries that attested it.
    """
    records: list[dict] = []
    for index, entry in enumerate(entries):
        lexeme = normalize(entry.get("headword") or "")
        if not lexeme:
            continue
        entry_id = _entry_id(entry, index)
        source = source_label(entry)
        for sense in entry.get("senses") or []:
            gloss = (sense.get("definition") or "").strip()
            normalized = normalize_gloss(gloss)
            if not normalized:
                continue
            records.append(
                {
                    "lexeme": lexeme,
                    "entry_id": entry_id,
                    "headword": entry.get("headword") or "",
                    "gloss": gloss,
                    "normalized": normalized,
                    "source": source,
                }
            )
    return records


def _pick_canonical_gloss(
    counts: Counter, sources: dict[str, set], entry_ids: dict[str, set]
) -> str:
    """Elect one wording for a unified sense, deterministically.

    Rule, in order: most frequent exact wording; then the wording attested by
    the most distinct sources; then the shortest wording (within one normalized
    cluster the differences are only noise such as articles or punctuation, so
    shorter is the cleaner gloss); then plain string order as the last resort.
    """
    return sorted(
        counts,
        key=lambda g: (-counts[g], -len(sources[g]), len(g), g),
    )[0]


def _unified_sense(members: list[dict], verdict: dict | None) -> dict:
    """Fold one cluster (or SPLIT subgroup) into a sense with full provenance."""
    counts = Counter(m["gloss"] for m in members)
    sources: dict[str, set] = defaultdict(set)
    entry_ids: dict[str, set] = defaultdict(set)
    for m in members:
        sources[m["gloss"]].add(m["source"])
        entry_ids[m["gloss"]].add(m["entry_id"])

    variants = [
        {
            "gloss": gloss,
            "count": counts[gloss],
            "sources": sorted(sources[gloss]),
            "entry_ids": sorted(entry_ids[gloss]),
        }
        for gloss in sorted(counts, key=lambda g: (-counts[g], g))
    ]
    sense = {
        "canonical_gloss": _pick_canonical_gloss(counts, sources, entry_ids),
        "normalized_gloss": members[0]["normalized"],
        "member_count": len(members),
        "sources": sorted({m["source"] for m in members}),
        "entry_ids": sorted({m["entry_id"] for m in members}),
        "variants": variants,
    }
    if verdict is not None:
        sense["adjudication"] = {
            "cluster_id": verdict["cluster_id"],
            "verdict": verdict["verdict"],
            "evidence": verdict["evidence"],
        }
    return sense


def _merge_cluster(members: list[dict], verdict: dict | None) -> list[dict]:
    """Apply one adjudication verdict to one normalized-gloss cluster.

    MERGE and KEEP keep the cluster as one sense (MERGE confirms the exact
    normalized equality, KEEP says the corpus could not decide). SPLIT breaks
    it apart by raw wording, because that is the only evidence inside a
    normalized-equal cluster that the wordings are different senses.
    """
    if verdict and verdict["verdict"] == "SPLIT":
        by_wording: dict[str, list[dict]] = defaultdict(list)
        for m in members:
            by_wording[raw_gloss_key(m["gloss"])].append(m)
        return [_unified_sense(by_wording[k], verdict) for k in sorted(by_wording)]
    return [_unified_sense(members, verdict)]


# ---------------------------------------------------------------------------
# lexeme records


def group_entries(entries: list[dict]) -> dict[str, list[tuple[str, dict]]]:
    """Group entries by normalized headword, each with its provenance id."""
    groups: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for index, entry in enumerate(entries):
        lexeme = normalize(entry.get("headword") or "")
        if not lexeme:
            continue
        groups[lexeme].append((_entry_id(entry, index), entry))
    return dict(sorted(groups.items()))


def _top_pos_conflicts(lexemes: dict, n: int) -> list[dict]:
    items = [
        {"lexeme": lexeme, "pos": record["pos"], "entries": len(record["entry_ids"])}
        for lexeme, record in lexemes.items()
        if record["pos_conflict"]
    ]
    items.sort(key=lambda x: (-len(x["pos"]), x["lexeme"]))
    return items[:n]


def _top_script_conflicts(lexemes: dict, n: int) -> list[dict]:
    items = []
    for lexeme, record in lexemes.items():
        if not record["script_conflict"]:
            continue
        items.append(
            {
                "lexeme": lexeme,
                "geez": [f["form"] for f in record["scripts"]["geez"]],
                "arabic": [f["form"] for f in record["scripts"]["arabic"]],
            }
        )
    items.sort(key=lambda x: (-(len(x["geez"]) + len(x["arabic"])), x["lexeme"]))
    return items[:n]


# ---------------------------------------------------------------------------
# build


def build_lexicon(
    entries: list[dict],
    verdicts: dict[tuple[str, str], dict] | None = None,
    *,
    top_n: int = TOP_CONFLICTS,
) -> dict:
    """Merge entries into the lexicon document (no file paths, no I/O).

    Pure function so tests can exercise every rule on inline fixtures and the
    artifact is reproducible byte for byte.
    """
    verdicts = verdicts or {}
    grouped = group_entries(entries)
    records = collect_sense_records(entries)
    clusters = build_clusters(records)

    senses_by_lexeme: dict[str, list[dict]] = {lexeme: [] for lexeme in grouped}
    matched: set[tuple[str, str]] = set()
    for key in sorted(clusters):
        verdict = verdicts.get(key)
        if verdict is not None:
            matched.add(key)
        senses_by_lexeme[key[0]].extend(_merge_cluster(clusters[key], verdict))

    lexemes: dict[str, dict] = {}
    script_dropped = {"geez": 0, "arabic": 0}
    for lexeme in sorted(grouped):
        pairs = grouped[lexeme]
        buckets, dropped = collect_scripts(pairs)
        for script, count in dropped.items():
            script_dropped[script] += count
        scripts = {script: _script_variants(buckets[script]) for script in SCRIPTS}
        pos = collect_pos(pairs)
        senses = sorted(
            senses_by_lexeme[lexeme],
            key=lambda s: (-s["member_count"], s["canonical_gloss"], s["normalized_gloss"]),
        )
        lexemes[lexeme] = {
            "headwords": sorted({(e.get("headword") or "") for _, e in pairs}),
            "entry_ids": sorted({entry_id for entry_id, _ in pairs}),
            "sources": sorted({source_label(e) for _, e in pairs}),
            "pos": pos,
            "pos_conflict": len(pos) > 1,
            "script_conflict": len(scripts["geez"]) > 1 or len(scripts["arabic"]) > 1,
            "scripts": scripts,
            "senses": [
                {"sense_id": f"s{i}", **sense} for i, sense in enumerate(senses, 1)
            ],
        }

    unified_senses = sum(len(record["senses"]) for record in lexemes.values())
    usable_entry_ids = {r["entry_id"] for r in records}
    unresolved = [
        key for key in sorted(verdicts) if key not in matched
    ]
    verdict_counts = Counter(
        verdicts[key]["verdict"] for key in matched
    )
    stats = {
        "entries": len(entries),
        "lexemes": len(lexemes),
        "unified_senses": unified_senses,
        "sense_records": len(records),
        "sense_records_skipped": sum(
            len(e.get("senses") or []) for e in entries
        )
        - len(records),
        "normalized_clusters": len(clusters),
        "clusters_merged": sum(
            1
            for record in lexemes.values()
            for sense in record["senses"]
            if sense["member_count"] > 1
        ),
        "sense_records_merged": len(records) - unified_senses,
        "adjudicated_clusters": len(matched),
        "adjudicated_merges": verdict_counts.get("MERGE", 0),
        "adjudicated_splits": verdict_counts.get("SPLIT", 0),
        "adjudicated_keeps": verdict_counts.get("KEEP", 0),
        "adjudication_unmatched": len(unresolved),
        "entries_without_senses": sum(
            1
            for index, entry in enumerate(entries)
            if _entry_id(entry, index) not in usable_entry_ids
        ),
        "entries_with_empty_sense_list": sum(
            1 for entry in entries if not (entry.get("senses") or [])
        ),
        "entries_without_headword": sum(
            1 for entry in entries if not normalize(entry.get("headword") or "")
        ),
        "distinct_source_labels": len({source_label(e) for e in entries}),
        "lexemes_with_pos_conflict": sum(
            1 for record in lexemes.values() if record["pos_conflict"]
        ),
        "lexemes_with_script_conflict": sum(
            1 for record in lexemes.values() if record["script_conflict"]
        ),
        "lexemes_with_geez_conflict": sum(
            1 for record in lexemes.values() if len(record["scripts"]["geez"]) > 1
        ),
        "lexemes_with_arabic_conflict": sum(
            1 for record in lexemes.values() if len(record["scripts"]["arabic"]) > 1
        ),
        "script_forms_dropped": script_dropped,
        "top_conflicts": {
            "pos": _top_pos_conflicts(lexemes, top_n),
            "script": _top_script_conflicts(lexemes, top_n),
        },
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "harari_ctx.unified",
        "gloss_normalization": [
            "strip diacritics (combining marks)",
            "casefold",
            "replace punctuation with spaces",
            "collapse whitespace",
            "drop article tokens: the, a, an",
            "same rule as harari_ctx.lexicon.normalize_gloss",
        ],
        "canonical_gloss_rule": (
            "most frequent exact wording; ties: most distinct sources, then "
            "shortest wording, then string order"
        ),
        "script_conflict_rule": (
            "a lexeme conflicts when its entries attest more than one canonical "
            "Ge'ez form or more than one canonical Arabic form; Latin spellings "
            "that differ only in diacritics are variants, not conflicts"
        ),
        "pos_conflict_rule": (
            "a lexeme conflicts when its entries or senses carry more than one "
            "distinct non-empty part_of_speech value (casefolded)"
        ),
        "stat_definitions": {
            "entries": "entry records loaded from the merged dataset",
            "lexemes": "distinct normalized headwords (harari_ctx.normalize)",
            "unified_senses": "senses across all lexemes after clustering and verdicts",
            "sense_records": "usable sense definitions before merging (same rule as sense_clusters.json)",
            "sense_records_skipped": "sense definitions dropped because nothing survives gloss normalization",
            "normalized_clusters": "(lexeme, normalized gloss) clusters before adjudication",
            "clusters_merged": "final unified senses that folded more than one sense record",
            "sense_records_merged": "sense records absorbed by merging (sense_records - unified_senses)",
            "adjudicated_clusters": "verdicts from sense_adjudication.json that matched a cluster",
            "adjudicated_merges": "matched verdicts of each kind",
            "adjudicated_splits": "matched verdicts of each kind",
            "adjudicated_keeps": "matched verdicts of each kind",
            "adjudication_unmatched": "verdicts whose (lexeme, normalized gloss) matched no cluster",
            "entries_without_senses": "entries that contributed no usable sense record",
            "entries_with_empty_sense_list": "entries whose senses list is literally empty",
            "entries_without_headword": "entries whose headword normalizes to nothing",
            "distinct_source_labels": "distinct source labels (label, else method)",
            "lexemes_with_pos_conflict": "lexemes with more than one distinct POS tag",
            "lexemes_with_script_conflict": "lexemes with more than one canonical form in Ge'ez or Arabic",
            "lexemes_with_geez_conflict": "lexemes with more than one canonical Ge'ez form",
            "lexemes_with_arabic_conflict": "lexemes with more than one canonical Arabic form",
            "script_forms_dropped": "script field values containing no letter of their target script",
            "top_conflicts": "largest POS and script conflicts, sorted deterministically",
        },
        "problems": [
            f"adjudication verdict for {lexeme!r} / {gloss!r} matched no sense cluster"
            for lexeme, gloss in unresolved
        ],
        "stats": stats,
        "lexemes": lexemes,
    }


# ---------------------------------------------------------------------------
# I/O


def load_verdicts(path: str | Path) -> dict[tuple[str, str], dict]:
    """Load adjudication verdicts keyed by (lexeme, normalized gloss).

    Why keyed: the artifact is a list, but the cluster identity used at
    adjudication time is exactly this pair, so matching by it cannot silently
    attach a verdict to the wrong sense.
    """
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    verdicts: dict[tuple[str, str], dict] = {}
    for item in doc.get("verdicts") or []:
        verdict = (item.get("verdict") or "").strip().upper()
        if verdict not in VERDICTS:
            raise ValueError(f"unknown verdict {item.get('verdict')!r} in {path}")
        key = (item.get("lexeme") or "", item.get("normalized_gloss") or "")
        if key in verdicts:
            raise ValueError(f"duplicate verdict for {key!r} in {path}")
        verdicts[key] = {
            "cluster_id": item.get("cluster_id") or "",
            "verdict": verdict,
            "evidence": item.get("evidence") or "",
        }
    return verdicts


def run(
    dataset_path: str | Path = DEFAULT_DATASET,
    adjudication_path: str | Path = DEFAULT_ADJUDICATION,
    out_path: str | Path = DEFAULT_OUT,
    *,
    top_n: int = TOP_CONFLICTS,
) -> dict:
    """Build the lexicon from the merged dataset and save it as one artifact."""
    entries = load_dataset(dataset_path)
    verdicts = load_verdicts(adjudication_path)
    doc = build_lexicon(entries, verdicts, top_n=top_n)
    doc["dataset"] = str(dataset_path)
    doc["adjudication_source"] = str(adjudication_path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.unified",
        description="Merge the dataset into the unified lexicon v1.",
    )
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--adjudication", default=DEFAULT_ADJUDICATION)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--top", type=int, default=TOP_CONFLICTS)
    args = parser.parse_args(argv)

    doc = run(args.dataset, args.adjudication, args.out, top_n=args.top)
    stats = doc["stats"]
    print(f"entries={stats['entries']} lexemes={stats['lexemes']}")
    print(
        f"senses={stats['unified_senses']} clusters_merged={stats['clusters_merged']} "
        f"records_merged={stats['sense_records_merged']}"
    )
    print(
        f"adjudicated={stats['adjudicated_clusters']} "
        f"pos_conflicts={stats['lexemes_with_pos_conflict']} "
        f"script_conflicts={stats['lexemes_with_script_conflict']}"
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
