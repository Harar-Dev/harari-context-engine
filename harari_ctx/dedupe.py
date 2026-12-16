"""Near-duplicate analysis of the derived lexicon: a proposal, never a merge.

Why this module exists: the before/after quality check found duplicates were the
one section that improved beyond noise (25 -> 13 model-reported clusters), but 13
remain - ``addünya``/``addinya``, ``harbānño``/``harbaniio``/``harbāño``,
``qurān``/``qur'an``/``quran``.  The pipeline merged lexemes by normalized
spelling, so variants that differ in vowels, apostrophes or gemination survive as
separate lexemes.  This module clusters the 19,131 lexemes of
``data/derived/dataset_v2.json`` under an explicit equivalence ladder, checks
every candidate against the phonemic contrasts ``harari_ctx.phonology`` keeps, and
records a verdict per cluster.

Nothing is merged here.  A ``true_duplicate`` is a merge *proposal* for a
curator, ``homograph`` is a real outcome (two words that look alike and are not
the same), and ``variant`` keeps both spellings while marking the relationship.
A merge must never cross a contrast phonology.py lists as phonemic (``h``/``ḥ``,
``s``/``š``, short/long vowel, single/geminate consonant, ...).

The ladder is diagnostic: E2 and E3 group spellings that differ in length or
gemination, which are phonemic, so their clusters can never be merged
automatically - they are where the homographs and variants are found.
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .lexicon import normalize_gloss
from .normalize import normalize
from .phonology import GEMINATION, VOWEL_LENGTH
from .translit import KEPT_DISTINCT
from .writeback import source_rank

DEFAULT_DATASET = Path("data/derived/dataset_v2.json")
DEFAULT_OUTPUT = Path("results/dedupe_v2.json")
DEFAULT_QUALITY_DELTA = Path("results/quality_delta.json")
SCHEMA_VERSION = "dedupe.v2"

# ---------------------------------------------------------------------------
# The equivalence ladder
# ---------------------------------------------------------------------------
# Each level is the previous one plus one documented fold.  The folds only
# rewrite notation - none substitutes one phoneme for another - but E2 and E3
# fold contrasts (length, gemination) that phonology marks phonemic, so those
# two levels are never allowed to license a merge.
#
# E0 is the v1 lexeme key (harari_ctx.normalize).  It already strips every
# combining diacritic - vowel length, ä/a, ṭ/t, ṣ/s, ... - so it is by
# construction the identity partition of dataset_v2: one cluster per lexeme.
# That is a fact to report, not a result to hide.

#: Apostrophe glyphs that are notation of the glottal stop / hamza.  ʿ (ayin)
#: and ʻ are deliberately absent: phonology keeps ʾ and ʿ apart.
APOSTROPHE_NOTATION = "'\u2019\u2018\u02bc\u02be\u02c8`\u0294"

_LONG_VOWELS = str.maketrans("āēīōūâêîôû", "aeiouaeiou")
_CIRCUMFLEX_TO_MACRON = str.maketrans("âêîôû", "āēīōū")
_VOWELS = frozenset("aeiouəä")
_HYPHENS = re.compile(r"[-\u2010-\u2015]+")


def fold_apostrophes(s: str) -> str:
    return "".join(c for c in s if c not in APOSTROPHE_NOTATION)


def fold_vowel_length(s: str) -> str:
    """Unify length notation: macron/circumflex, and a doubled vowel letter.

    A doubled vowel is normally the ASCII notation of a long vowel
    (``arbiin`` = ``arbīn``), but it can also be two vowels in hiatus
    (``fu'ur``), so this fold is diagnostic only - phonology marks length
    phonemic.
    """
    s = s.translate(_LONG_VOWELS)
    out: list[str] = []
    for c in s:
        if out and c == out[-1] and c in _VOWELS:
            continue
        out.append(c)
    return "".join(out)


def fold_gemination(s: str) -> str:
    """Collapse a doubled consonant to one letter; vowels are never geminated."""
    out: list[str] = []
    i = 0
    while i < len(s):
        c = s[i]
        j = i
        while j + 1 < len(s) and s[j + 1] == c:
            j += 1
        if j > i and c not in _VOWELS:
            out.append(c)
        else:
            out.append(s[i:j + 1])
        i = j + 1
    return "".join(out)


def fold_hyphens(s: str) -> str:
    return _HYPHENS.sub("", s)


def e0(headword: str) -> str:
    return normalize(headword)


def e1(headword: str) -> str:
    return fold_apostrophes(e0(headword))


def e2(headword: str) -> str:
    return fold_vowel_length(e1(headword))


def e3(headword: str) -> str:
    return fold_gemination(fold_hyphens(e2(headword)))


LEVELS = ("E0", "E1", "E2", "E3")
_FOLDS = {"E0": e0, "E1": e1, "E2": e2, "E3": e3}

LADDER: tuple[dict, ...] = (
    {
        "id": "E0",
        "rule": "normalize()",
        "adds": "the v1 lexeme key: diacritics stripped, modifier letters removed, "
                "parentheses to spaces, casefolded",
        "merge_licensed": True,
        "note": "Given key, not this module's fold.  It already folds length, ä/a and "
                "every diacritic, so on dataset_v2 it is the identity partition.",
    },
    {
        "id": "E1",
        "rule": "E0 + apostrophe/glottal notation folding",
        "adds": "delete ' ’ ‘ ʼ ʾ ʔ ˀ ` (translit.VARIANT_GROUPS glottal_apostrophe); the "
                "fold never touches ʿ (ayin), though E0 already removes it, which is why "
                "the guard compares raw spellings",
        "merge_licensed": True,
        "note": "The only level above E0 that can license a merge.",
    },
    {
        "id": "E2",
        "rule": "E1 + vowel-length notation folding",
        "adds": "macron/circumflex to the plain vowel, and a doubled vowel letter to one",
        "merge_licensed": False,
        "note": "phonology.VOWEL_LENGTH marks length phonemic; macron folding is a no-op "
                "after E0, so a doubled vowel is all this level can add.",
    },
    {
        "id": "E3",
        "rule": "E2 + gemination/hyphen folding",
        "adds": "a doubled consonant to one letter, and hyphens removed",
        "merge_licensed": False,
        "note": "phonology.GEMINATION marks gemination phonemic.  A hyphen-only join is "
                "still licensed at verdict time; a gemination join is not.",
    },
)

# ---------------------------------------------------------------------------
# Phonemic guard
# ---------------------------------------------------------------------------
# The contrasts come from phonology.py, not from a list written here: every
# KEPT_DISTINCT group is a contrast the Ge'ez script keeps (h/ḥ, s/š, ...), and
# the two phonemic facts recorded outside that tuple (gemination, vowel length)
# are checked to be present in it.  A merge proposal is refused when the raw
# spellings differ exactly in one of these.


def phonemic_contrasts() -> tuple[dict, ...]:
    return tuple(
        {
            "id": group["id"],
            "members": list(group["members"]),
            "script": list(group["script"]),
            "evidence": group["evidence"],
        }
        for group in KEPT_DISTINCT
    )


CONTRASTS = phonemic_contrasts()
_CONTRAST_IDS = tuple(c["id"] for c in CONTRASTS)


def phonemic_guard() -> dict:
    """Explicit statement of what the guard checks and which levels it licenses."""
    return {
        "source": "harari_ctx.phonology.KEPT_DISTINCT, plus the GEMINATION and "
                  "VOWEL_LENGTH phonemic flags",
        "contrasts": list(_CONTRAST_IDS),
        "gemination_phonemic": GEMINATION["phonemic"],
        "vowel_length_phonemic": VOWEL_LENGTH["phonemic"],
        "gemination_listed": "gemination" in _CONTRAST_IDS,
        "vowel_length_listed": "short_vs_long_vowel" in _CONTRAST_IDS,
        "merge_licensed_levels": [lvl["id"] for lvl in LADDER if lvl["merge_licensed"]],
        "diagnostic_only_levels": [lvl["id"] for lvl in LADDER if not lvl["merge_licensed"]],
        "rule": "a true_duplicate is refused when a pair differs in one of the contrasts, "
                "or when the join needs the length or gemination fold",
    }


#: Extra vowel-length pairs.  KEPT_DISTINCT documents the contrast with a/ā; the
#: guard checks every vowel, because length applies to all of them.
_LENGTH_PAIRS = (("a", "ā"), ("e", "ē"), ("i", "ī"), ("o", "ō"), ("u", "ū"))

_GLOTTAL = frozenset("'\u2019\u2018\u02bc\u02be\u02c8`\u0294")
_AYIN = frozenset("\u02bf\u02bb\u02bd")


def _prep(s: str) -> str:
    """NFC, lowercase, apostrophes canonicalized, punctuation removed.

    NFC matters: contrast members are single characters only in composed form
    (ḥ U+1E25, š U+0161, ā U+0101, ä U+00E4).  Circumflex is mapped to macron so
    both notations of length are one member.
    """
    s = unicodedata.normalize("NFC", (s or "").lower()).translate(_CIRCUMFLEX_TO_MACRON)
    out: list[str] = []
    for c in s:
        if c in _GLOTTAL:
            out.append("\u02be")
        elif c in _AYIN:
            out.append("\u02bf")
        elif c.isalnum():
            out.append(c)
    return "".join(out)


def _build_owners() -> dict[str, list[tuple[int, int]]]:
    owners: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for gi, group in enumerate(CONTRASTS):
        members = list(group["members"])
        if group["id"] == "short_vs_long_vowel":
            members = [m for pair in _LENGTH_PAIRS for m in pair]
        for mi, member in enumerate(members):
            if len(member) == 1:
                owners[member].append((gi, mi))
    return dict(owners)


_OWNERS = _build_owners()


def _collapse(s: str) -> str:
    out: list[str] = []
    for c in s:
        if out and c == out[-1] and c not in _VOWELS:
            continue
        out.append(c)
    return "".join(out)


def _present(s: str) -> dict[str, set[str]]:
    """Which members of each contrast group occur in the spelling."""
    found: dict[str, set[str]] = {gid: set() for gid in _CONTRAST_IDS}
    for c in s:
        for gi, _ in _OWNERS.get(c, ()):
            found[_CONTRAST_IDS[gi]].add(c)
    return found


def phonemic_conflicts(a: str, b: str) -> list[str]:
    """Which listed phonemic contrasts the two raw spellings differ in.

    A contrast is reported when both spellings contain a member of that group
    and the members differ (h vs ḥ, s vs š, ʾ vs ʿ, ...).  Length is handled by
    the notation rule in ``_node``: it is reported separately because the Ge'ez
    field can corroborate it.  A group present in one spelling only is not a
    contrast (that is the apostrophe notation the ladder is allowed to fold).
    """
    pa, pb = _prep(a), _prep(b)
    if not pa or not pb or pa == pb:
        return []
    fa, fb = _present(pa), _present(pb)
    hits: list[str] = []
    for gid in _CONTRAST_IDS:
        if gid == "short_vs_long_vowel":
            continue
        if gid == "gemination":
            if _collapse(pa) == _collapse(pb):
                hits.append(gid)
            continue
        if fa[gid] and fb[gid] and fa[gid] != fb[gid]:
            hits.append(gid)
    return hits


def length_notation_differs(a: str, b: str) -> bool:
    """True when the two spellings differ in vowel length (short vs long)."""
    pa, pb = _prep(a), _prep(b)
    if not pa or not pb or pa == pb:
        return False
    fa, fb = _present(pa), _present(pb)
    la, lb = fa["short_vs_long_vowel"], fb["short_vs_long_vowel"]
    return bool(la or lb) and la != lb


def notation_gap(a: str, b: str) -> bool:
    """True when the raw spellings differ in more than separators.

    E1 folds apostrophe notation only, so a remaining difference (length,
    gemination, vowel quality, a stray letter) needs script corroboration
    before a merge is proposed.
    """
    return _strip_separators(a) != _strip_separators(b)


# ---------------------------------------------------------------------------
# Lexeme view
# ---------------------------------------------------------------------------
_GLOSS_STOPWORDS = frozenset({"see", "also", "lit", "var", "cf", "idem", "same"})


def _gloss_tokens(glosses: list[str]) -> set[str]:
    tokens: set[str] = set()
    for gloss in glosses:
        for token in normalize_gloss(gloss).split():
            if len(token) > 1 and token not in _GLOSS_STOPWORDS:
                tokens.add(token)
    return tokens


def _cap(values, limit: int = 5) -> list:
    values = list(values)
    if len(values) <= limit:
        return values
    return values[:limit] + [f"... (+{len(values) - limit} more)"]


def _member(entry: dict) -> dict:
    scripts = entry.get("scripts") or {}

    def forms(script: str) -> list[str]:
        return sorted({f.get("form") for f in scripts.get(script) or [] if f.get("form")})

    glosses = [
        (sense.get("canonical_gloss") or "").strip()
        for sense in entry.get("senses") or []
        if (sense.get("canonical_gloss") or "").strip()
    ]
    sources = list(entry.get("sources") or [])
    return {
        "headword": entry.get("headword") or entry.get("lexeme") or "",
        "lexeme": entry.get("lexeme") or "",
        "sources": sources,
        "source_count": len(sources),
        "entries": entry.get("entry_count", 0),
        "pos": entry.get("pos"),
        "glosses": glosses,
        "geez": forms("geez"),
        "arabic": forms("arabic"),
        "latin": forms("latin"),
        "tokens": _gloss_tokens(glosses),
    }


def _public_member(member: dict) -> dict:
    return {
        "headword": member["headword"],
        "lexeme": member["lexeme"],
        "sources": member["sources"],
        "source_count": member["source_count"],
        "entries": member["entries"],
        "pos": member["pos"],
        "glosses": member["glosses"],
        "geez": _cap(member["geez"]),
        "arabic": _cap(member["arabic"]),
        "latin": _cap(member["latin"]),
    }


def load_lexemes(path: str | Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "lexemes" in data:
        return data["lexemes"]
    return data


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------
def _cluster(lexemes: list[dict], key) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for entry in lexemes:
        groups[key(entry["headword"])].append(entry)
    return dict(groups)


def key_at(headword: str, level: str) -> str:
    return _FOLDS[level](headword)


def ladder_report(lexemes: list[dict]) -> dict:
    """Cluster counts per level - the honest measure of what each fold buys."""
    levels = {}
    for level in LEVELS:
        groups = _cluster(lexemes, lambda h, lvl=level: key_at(h, lvl))
        sizes = Counter(len(v) for v in groups.values())
        multi = {k: v for k, v in groups.items() if len(v) > 1}
        levels[level] = {
            "rule": next(lvl["rule"] for lvl in LADDER if lvl["id"] == level),
            "merge_licensed": next(lvl["merge_licensed"] for lvl in LADDER if lvl["id"] == level),
            "clusters": len(groups),
            "multi_member_clusters": len(multi),
            "lexemes_in_multi_member_clusters": sum(len(v) for v in multi.values()),
            "largest_cluster": max(sizes) if sizes else 0,
            "size_histogram": {str(k): v for k, v in sorted(sizes.items())},
        }
    levels["E0"]["identity_partition"] = (
        levels["E0"]["multi_member_clusters"] == 0
    )
    return levels


# ---------------------------------------------------------------------------
# Verdicts
# ---------------------------------------------------------------------------
def _pair_level(a: str, b: str) -> str | None:
    for level in LEVELS:
        if key_at(a, level) == key_at(b, level):
            return level
    return None


def _strip_separators(s: str) -> str:
    """Apostrophe notation, hyphens and spaces removed; everything else kept."""
    return fold_apostrophes(_HYPHENS.sub("", s)).replace(" ", "")


def _pair_cause(a: str, b: str, level: str) -> str:
    """What the pair needed at its join level.

    ``hyphen`` is the only E3 cause that may license a merge: it means the raw
    spellings are identical once separators are removed, so no phoneme differs.
    A length join (E2) is never licensed - vowel length is phonemic.
    """
    if level == "E0":
        return "normalize"
    if level == "E1":
        return "apostrophe"
    if level == "E2":
        return "vowel-length"
    if _strip_separators(a) == _strip_separators(b):
        return "hyphen"
    return "gemination-or-other"


def _join_level(members: list[dict]) -> str:
    for level in LEVELS:
        if len({key_at(m["headword"], level) for m in members}) == 1:
            return level
    return "E3"


def _gloss_compatible(a: dict, b: dict) -> bool | None:
    if not a["tokens"] or not b["tokens"]:
        return None
    return len(a["tokens"] & b["tokens"]) / min(len(a["tokens"]), len(b["tokens"])) >= 0.5


def _gloss_state(members: list[dict]) -> str:
    with_tokens = [m for m in members if m["tokens"]]
    if len(with_tokens) < 2:
        return "missing"
    parent = {m["headword"]: m["headword"] for m in with_tokens}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(with_tokens):
        for b in with_tokens[i + 1:]:
            if _gloss_compatible(a, b):
                parent[find(a["headword"])] = find(b["headword"])
    connected = len({find(m["headword"]) for m in with_tokens}) == 1
    if not connected:
        return "disconnected"
    return "connected" if len(with_tokens) == len(members) else "partial"


def _script_relation(members: list[dict]) -> str:
    for field in ("geez", "arabic"):
        sets = [set(m[field]) for m in members if m[field]]
        if len(sets) >= 2:
            if set.intersection(*sets):
                return "shared"
            if any(a & b for i, a in enumerate(sets) for b in sets[i + 1:]):
                return "partial"
            return "disjoint"
        if len(sets) == 1:
            return "single"
    return "missing"


def _verdict(veto: bool, gloss: str, script: str) -> str:
    if veto:
        if gloss == "disconnected":
            return "homograph"
        if gloss == "connected":
            return "variant"
        return "uncertain"
    if gloss == "connected":
        return "true_duplicate" if script in ("shared", "single", "missing") else "uncertain"
    if gloss == "partial":
        if script == "shared":
            return "true_duplicate"
        if script == "disjoint":
            return "homograph"
        return "uncertain"
    if gloss == "disconnected":
        return "uncertain" if script == "shared" else "homograph"
    return "uncertain"


def _survivor(members: list[dict]) -> tuple[dict, str]:
    def rank(m: dict) -> int:
        return min((source_rank(s) for s in m["sources"]), default=source_rank(""))

    ordered = sorted(
        members,
        key=lambda m: (-m["source_count"], rank(m), len(m["headword"]), m["headword"]),
    )
    best = ordered[0]
    if len(ordered) == 1:
        return best, "only member"
    second = ordered[1]
    if best["source_count"] != second["source_count"]:
        reason = f"most sources: {best['source_count']} vs {second['source_count']}"
    elif rank(best) != rank(second):
        reason = f"same source count; source priority rank {rank(best)} vs {rank(second)}"
    elif len(best["headword"]) != len(second["headword"]):
        reason = "same sources and priority; shorter spelling"
    else:
        reason = "same sources, priority and length; string order"
    return best, reason


def _gloss_summary(members: list[dict]) -> str:
    return "; ".join(
        f"{m['headword']!r}: " + (" | ".join(m["glosses"][:2]) if m["glosses"] else "(no gloss)")
        for m in members
    )


def _script_summary(members: list[dict]) -> str:
    parts = []
    for m in members:
        if m["geez"]:
            parts.append(f"{m['headword']!r} Ge'ez {'/'.join(_cap(m['geez'], 3))}")
        if m["arabic"]:
            parts.append(f"{m['headword']!r} Arabic {'/'.join(_cap(m['arabic'], 3))}")
    return "; ".join(parts) if parts else "no non-Latin script attested"


def _rationale(
    verdict: str,
    join_level: str,
    causes: Counter,
    gloss_state: str,
    script_relation: str,
    conflicts: Counter,
    members: list[dict],
    survivor: dict | None,
    survivor_reason: str,
) -> str:
    cause = ", ".join(f"{c} x{n}" for c, n in sorted(causes.items()))
    clauses = [f"joined at {join_level} ({cause})"]
    if conflicts:
        clauses.append("phonemic contrast: " + ", ".join(f"{c} x{n}" for c, n in sorted(conflicts.items())))
    if gloss_state == "connected":
        clauses.append("glosses agree (" + _gloss_summary(members) + ")")
    elif gloss_state == "partial":
        clauses.append("glosses agree where present (" + _gloss_summary(members) + ")")
    elif gloss_state == "disconnected":
        clauses.append("glosses are disjoint (" + _gloss_summary(members) + ")")
    else:
        clauses.append("no usable gloss (" + _gloss_summary(members) + ")")
    clauses.append(f"script {script_relation} (" + _script_summary(members) + ")")
    if verdict == "true_duplicate":
        clauses.append(f"survivor {survivor['headword']!r}: {survivor_reason}")
    elif verdict == "variant":
        clauses.append("same word by gloss, but the difference is a phonemic contrast - keep both, marked as variant")
    elif verdict == "homograph":
        clauses.append("different senses - keep both")
    elif verdict == "uncertain":
        clauses.append("evidence is missing to decide - keep both")
    return "; ".join(clauses)


def _node(members: list[dict], cluster_id: str) -> dict:
    join_level = _join_level(members)
    causes: Counter = Counter()
    pair_levels: Counter = Counter()
    conflicts: Counter = Counter()
    notation_pairs = 0
    length_pairs = 0
    unlicensed = False
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            level = _pair_level(a["headword"], b["headword"])
            if level is None:
                pair_levels["not_joined"] += 1
                continue
            pair_levels[level] += 1
            cause = _pair_cause(a["headword"], b["headword"], level)
            causes[f"{level}:{cause}"] += 1
            if level == "E2" or (level == "E3" and cause != "hyphen"):
                unlicensed = True
            if notation_gap(a["headword"], b["headword"]):
                notation_pairs += 1
            if length_notation_differs(a["headword"], b["headword"]):
                length_pairs += 1
            for conflict in phonemic_conflicts(a["headword"], b["headword"]):
                conflicts[conflict] += 1
    gloss_state = _gloss_state(members)
    script_relation = _script_relation(members)
    # A remaining notation difference is only mergeable when the Ge'ez field -
    # the phonemic ground truth - agrees; otherwise length, gemination or a
    # stray letter could be a real contrast.
    notation_veto = notation_pairs > 0 and script_relation != "shared"
    veto = unlicensed or bool(conflicts) or notation_veto
    verdict = _verdict(veto, gloss_state, script_relation)
    survivor = None
    survivor_reason = ""
    if verdict == "true_duplicate":
        survivor, survivor_reason = _survivor(members)
    return {
        "cluster_id": cluster_id,
        "level": join_level,
        "size": len(members),
        "members": [_public_member(m) for m in members],
        "evidence": {
            "join_level": join_level,
            "pair_levels": dict(sorted(pair_levels.items())),
            "join_causes": dict(sorted(causes.items())),
            "phonemic_conflicts": dict(sorted(conflicts.items())),
            "pairs_with_notation_gap": notation_pairs,
            "pairs_with_length_difference": length_pairs,
            "phonemic_veto": veto,
            "veto_reasons": [
                reason for reason, hit in (
                    ("unlicensed_join_level", unlicensed),
                    ("phonemic_contrast", bool(conflicts)),
                    ("notation_gap_without_shared_script", notation_veto),
                ) if hit
            ],
            "gloss_state": gloss_state,
            "script_relation": script_relation,
        },
        "verdict": verdict,
        "rationale": _rationale(
            verdict, join_level, causes, gloss_state, script_relation, conflicts,
            members, survivor, survivor_reason,
        ),
        "surviving_headword": survivor["headword"] if survivor else None,
        "survivor_reason": survivor_reason or None,
    }


def _tree(members: list[dict], level_index: int, cluster_id: str) -> dict:
    node = _node(members, cluster_id)
    if level_index > 0:
        parent_level = LEVELS[level_index - 1]
        groups: dict[str, list[dict]] = defaultdict(list)
        for m in members:
            groups[key_at(m["headword"], parent_level)].append(m)
        nested = [
            (key, group) for key, group in sorted(groups.items())
            if len(group) > 1 and len(group) < len(members)
        ]
        children = [
            _tree(group, level_index - 1, f"{cluster_id}.{i}")
            for i, (_, group) in enumerate(nested)
        ]
        if children:
            node["subclusters"] = children
    return node


def _proposals(node: dict) -> list[dict]:
    """Every true_duplicate node, except those already merged by an ancestor."""
    if node["verdict"] == "true_duplicate":
        return [{
            "cluster_id": node["cluster_id"],
            "level": node["level"],
            "headwords": [m["headword"] for m in node["members"]],
            "surviving_headword": node["surviving_headword"],
            "survivor_reason": node["survivor_reason"],
            "sources": {m["headword"]: m["source_count"] for m in node["members"]},
        }]
    out: list[dict] = []
    for child in node.get("subclusters") or []:
        out.extend(_proposals(child))
    return out


def _walk(nodes: list[dict]) -> list[dict]:
    out = []
    for node in nodes:
        out.append(node)
        out.extend(_walk(node.get("subclusters") or []))
    return out


# ---------------------------------------------------------------------------
# Model findings (input, not truth)
# ---------------------------------------------------------------------------
def model_findings(report_nodes: list[dict], lexemes: list[dict], quality_delta: dict) -> list[dict]:
    findings = (
        quality_delta.get("sections", {})
        .get("duplicate_or_split_entries", {})
        .get("delta_v2_vs_control", {})
        .get("new", [])
    )
    by_headword: dict[str, dict] = {}
    for node in _walk(report_nodes):
        for member in node["members"]:
            by_headword.setdefault(member["headword"].casefold(), node)
    out = []
    for finding in findings:
        needle = finding.casefold()
        exact = [
            (h, node) for h, node in by_headword.items()
            if normalize(h) == normalize(finding)
        ]
        matched = exact or [
            (h, node) for h, node in by_headword.items() if h.startswith(needle)
        ]
        matched.sort(key=lambda pair: (len(pair[0]), pair[0]))
        if matched:
            node = matched[0][1]
            out.append({
                "finding": finding,
                "status": "in_cluster",
                "cluster_id": node["cluster_id"],
                "verdict": node["verdict"],
                "members": [m["headword"] for m in node["members"]],
            })
        else:
            same_key = [x for x in lexemes if normalize(x["headword"]) == normalize(finding)]
            out.append({
                "finding": finding,
                "status": "not_joined",
                "lexemes": [
                    {
                        "headword": x["headword"],
                        "headwords": _cap(x.get("headwords") or [], 8),
                        "senses": len(x.get("senses") or []),
                        "geez": _cap([f.get("form") for f in (x.get("scripts") or {}).get("geez") or []], 3),
                    }
                    for x in same_key
                ],
                "e3_key": e3(same_key[0]["headword"]) if same_key else None,
            })
    return out


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def build_report(
    lexemes: list[dict],
    dataset: str | None = None,
    quality_delta: dict | None = None,
) -> dict:
    ladder = ladder_report(lexemes)
    groups = _cluster(lexemes, e3)
    nodes = [
        _tree([_member(x) for x in members], LEVELS.index("E3"), f"c{i:04d}")
        for i, (_, members) in enumerate(sorted(groups.items()))
        if len(members) > 1
    ]
    all_nodes = _walk(nodes)
    proposals = [p for node in nodes for p in _proposals(node)]
    conflicts = Counter(
        c for node in all_nodes for c, n in node["evidence"]["phonemic_conflicts"].items() for _ in range(n)
    )
    top_verdicts = Counter(node["verdict"] for node in nodes)
    all_verdicts = Counter(node["verdict"] for node in all_nodes)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_by": "harari_ctx.dedupe",
        "dataset": dataset,
        "method": {
            "ladder": [
                {k: lvl[k] for k in ("id", "rule", "adds", "merge_licensed", "note")}
                for lvl in LADDER
            ],
            "phonemic_rule": phonemic_guard()["rule"],
            "verdicts": {
                "true_duplicate": "merge proposed; survivor by most sources, then source priority, then shortest",
                "homograph": "keep both; the glosses name different senses",
                "variant": "keep both, marked as variant; same word by gloss but a phonemic contrast differs",
                "uncertain": "keep both; the evidence needed to decide is missing",
            },
            "decided_on": "the E3 partition; nested E1/E2 groups are decided again as subclusters",
        },
        "phonemic_guard": phonemic_guard(),
        "counts": {
            "lexemes": len(lexemes),
            "ladder": ladder,
            "top_level_clusters": len(nodes),
            "top_level_verdicts": dict(sorted(top_verdicts.items())),
            "all_nodes": len(all_nodes),
            "all_node_verdicts": dict(sorted(all_verdicts.items())),
            "proposals": len(proposals),
            "headwords_in_proposals": sum(len(p["headwords"]) for p in proposals),
            "clusters_with_phonemic_veto": sum(
                1 for node in all_nodes if node["evidence"]["phonemic_veto"]
            ),
            "phonemic_conflicts_seen": dict(sorted(conflicts.items())),
        },
        "clusters": nodes,
        "proposals": proposals,
        "model_findings": model_findings(nodes, lexemes, quality_delta) if quality_delta else [],
        "limits": [
            "Nothing is merged: every proposal needs a curator's review.",
            "Glosses are noisy, fragmentary and sometimes in Amharic or Oromo; gloss agreement is token overlap, not a semantic analysis.",
            "E0 (normalize) already strips vowel length and every diacritic, so length-only variation is invisible above E0 by construction.",
            "The Ge'ez fields are uneven and sometimes fragments; a script disagreement can be a bad field rather than a different word.",
            "The source priority used to elect a survivor is a documented policy, not a measured reliability.",
            "The ladder never folds vowel quality (addünya/addinya) - the vowel inventory is phonemic and there is no notation rule for ü/i.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.dedupe")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--quality-delta", default=str(DEFAULT_QUALITY_DELTA))
    args = parser.parse_args(argv)

    lexemes = load_lexemes(args.dataset)
    quality = None
    path = Path(args.quality_delta)
    if path.exists():
        quality = json.loads(path.read_text(encoding="utf-8"))
    report = build_report(lexemes, dataset=args.dataset, quality_delta=quality)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    counts = report["counts"]
    for level, row in counts["ladder"].items():
        print(
            f"{level}: clusters={row['clusters']:,} multi={row['multi_member_clusters']:,} "
            f"lexemes_in_multi={row['lexemes_in_multi_member_clusters']:,}"
        )
    print(
        "verdicts (top level): "
        + " ".join(f"{k}={v}" for k, v in counts["top_level_verdicts"].items())
    )
    print(
        "verdicts (all nodes): "
        + " ".join(f"{k}={v}" for k, v in counts["all_node_verdicts"].items())
    )
    print(f"proposals={counts['proposals']} headwords={counts['headwords_in_proposals']}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
