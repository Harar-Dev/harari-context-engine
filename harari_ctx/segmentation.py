"""Token segmentation: recover inflected forms and learn the affix system.

WHY: the concordance explains 57.2% of 211,849 running-text tokens.  The most
frequent tokens it rejects (``ጩቅቲያች``, ``ባይቲቤ``, ``አሐዴ``) look like a known
lexeme carrying clitics and inflections, so the remaining coverage is mostly a
*segmentation* problem, not a vocabulary problem.  Splitting those tokens is
also the only way to get frequency evidence for the affixes themselves: each
split is one observation of "affix X follows base lexeme Y", and an affix that
recurs across many unrelated bases is a productive morpheme.  That is how the
morphology gets learned from the corpus instead of assumed.

The method, in order:

1. Re-run the concordance matching ladder and keep only what it rejects, with
   per-source counts.  (This reproduces the published report exactly; the
   report is loaded too and the two are cross-checked.)
2. Seed the affix inventory from the grammar reference and the community
   forms - morphs a published source states, in Latin transliteration.
3. Discover affix surfaces from the unmatched tokens themselves: every split
   ``token = base + suffix`` or ``token = prefix + base`` whose base is a known
   lexeme form is one observation.  Counting observations per surface gives
   tokens, base types, how many base types are also independent running-text
   tokens, and the residual when the affix does not fit.
4. Admit a surface to the inventory by a documented evidence rule.  Only
   ``high``/``medium`` affixes may be used as rules; a low-confidence affix is
   listed with its counts and nothing else.
5. Segment each unmatched token as ``prefix* + base + suffix*``, longest base
   first, using only admitted affixes.  Anything that does not fit stays
   unmatched: the segmenter never forces a split.

The segmentation is an analysis layer.  Source tokens are never rewritten, and
every count in the report can be traced back to a split of a real token.

Run with::

    python3 -m harari_ctx.segmentation
    python3 -m unittest tests.test_segmentation
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .concordance import (
    AMBIGUOUS,
    LexemeIndex,
    load_lemma_links,
    load_lexemes,
    load_sources,
    tokenize,
)
from .normalize import normalize

try:  # the fidel table is only a labelling aid; segmentation works without it
    from .scripts import parse_teckit_map
except Exception:  # pragma: no cover - import can only fail on a broken tree
    parse_teckit_map = None

DEFAULT_LEXICON = Path("results/lexicon_v1.json")
DEFAULT_LEMMA = Path("results/lemma_links.jsonl")
DEFAULT_GRAMMAR = Path("results/grammar_reference.json")
DEFAULT_COMMUNITY = Path("results/community_forms.json")
DEFAULT_CONCORDANCE = Path("results/concordance_report.json")
DEFAULT_ETHI_MAP = Path("data/script_maps/har-latn2ethi.map")
DEFAULT_OUT = Path("results/token_segmentation.json")

# ---------------------------------------------------------------------------
# Evidence rules
# ---------------------------------------------------------------------------
# A base shorter than two characters is almost always a function word that can
# follow anything (``ዪ``, ``ሚ``), so such a split says nothing about morphology.
MIN_BASE_CHARS = 2

# The longest affix surface considered.  The longest real chain seen is
# ``ያችቤ`` (plural + postposition), five characters; six leaves headroom.
MAX_AFFIX_CHARS = 6

# Chains: two prefixes and three suffixes are enough for the layered clitics
# (``ያችቤም`` = plural + in + focus), and keep the search bounded.
MAX_PREFIX_PARTS = 2
MAX_SUFFIX_PARTS = 3

#: Admission tiers for corpus-discovered affixes.  ``types`` is the number of
#: distinct base lexeme forms, ``attested`` how many of those also occur as
#: independent tokens, ``share`` = attested / types, ``tokens`` the running-text
#: frequency.  Suffixes are easier to trust than prefixes: a word-initial
#: syllable like ``መ`` recurs before thousands of unrelated words, so the
#: prefix bar is higher.
SUFFIX_TIERS = {
    "high": {"types": 30, "attested": 25, "tokens": 50, "share": 0.70},
    "medium": {"types": 10, "attested": 5, "tokens": 20, "share": 0.50},
}
PREFIX_TIERS = {
    "high": {"types": 50, "attested": 40, "tokens": 150, "share": 0.75},
    "medium": {"types": 15, "attested": 10, "tokens": 40, "share": 0.60},
}

#: A grammar-seeded affix may be used as a rule without corpus support only
#: when it is at least two characters long: one-letter morphs (``-e``, ``-t``,
#: ``-m``, ``y-``) are real but would fire on almost every word.
MIN_UNUSABLE_TYPES = 5
MIN_SEED_CHARS = 2

#: Low-confidence records are kept in compact form (no examples) up to this
#: many, because a surface seen once or twice is a coincidence, not a finding.
LOW_AFFIX_CAP = 300

EXAMPLES_PER_AFFIX = 5
RESIDUALS_PER_AFFIX = 5
SEGMENTATION_EXAMPLES = 200
TOP_REMAINING = 100

CONFIDENCE_RANK = {"high": 2, "medium": 1, "low": 0}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def script_of(token: str) -> str:
    """Which writing system a token is in (the tokenizer keeps runs pure)."""
    for ch in token:
        if 0x1200 <= ord(ch) <= 0x137F:
            return "geez"
    return "latin"


def _vowel_less(text: str) -> str:
    """Consonant skeleton used to link a Ge'ez surface to a Latin morpheme.

    WHY: the grammar writes morphemes in Latin (``-āč``) while running text is
    written in Ge'ez syllables (``ች``); the vowel of a word-final bare consonant
    is not written at all, so only the consonants can be compared.  Digraphs
    (``ch``, ``kh``, ``sh``) are kept as written, they are single Harari
    consonants spelled with two letters.
    """
    return "".join(ch for ch in normalize(text) if ch not in "aeiou")


def fidel_latin_table(map_path: str | Path = DEFAULT_ETHI_MAP) -> dict[str, str]:
    """Ge'ez syllable -> shortest Latin reading, inverted from the TECkit map.

    WHY: this is a *label*, not evidence - it makes ``ቤ`` readable as ``be`` and
    lets a Ge'ez surface be linked to the grammar's Latin morphemes.  The map
    is the Harari Latin-to-Ethiopic conversion the dataset itself uses, so the
    readings are the project's own orthography, not an invention.
    """
    path = Path(map_path)
    if parse_teckit_map is None or not path.exists():
        return {}
    inverse: dict[str, set[str]] = defaultdict(set)
    for rule in parse_teckit_map(path):
        if rule.direction not in (">", "<>"):
            continue
        left = rule.left.replace(".", "").replace(" ", "")
        right = rule.right.replace(".", "").replace(" ", "")
        if len(right) == 1 and left:
            inverse[right].add(left)
    return {
        geez: min(readings, key=lambda s: (len(s), s))
        for geez, readings in inverse.items()
    }


def latin_hint(form: str, table: dict[str, str]) -> str | None:
    """Best-effort Latin reading of a Ge'ez surface (``ያች`` -> ``yâch``)."""
    if not table or not form:
        return None
    parts = [table.get(ch) for ch in form]
    if any(part is None for part in parts):
        return None
    return "".join(parts)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Unmatched tokens
# ---------------------------------------------------------------------------


def collect_unmatched(sources, index: LexemeIndex) -> dict:
    """Walk the concordance ladder and keep only the rejected tokens.

    WHY re-walk instead of reading the report: the report keeps the top 100
    unmatched tokens, but segmentation needs every one of them, with its
    per-source counts.  The loop is the same as ``build_concordance``'s, so the
    totals are directly comparable with the published report.
    """
    unmatched: Counter[str] = Counter()
    by_source: dict[str, Counter[str]] = {name: Counter() for name, _ in sources}
    tokens_by_source: Counter[str] = Counter()
    matched_by_source: Counter[str] = Counter()
    ambiguous_by_source: Counter[str] = Counter()
    raw_forms: dict[str, Counter[str]] = defaultdict(Counter)

    for name, lines in sources:
        for text in lines:
            tokens = tokenize(text)
            tokens_by_source[name] += len(tokens)
            i = 0
            while i < len(tokens):
                level, key, length = index.match_at(tokens, i)
                if level is not None and key is not AMBIGUOUS:
                    matched_by_source[name] += length
                    i += length
                elif level is not None:  # ambiguous span: neither matched nor unmatched
                    ambiguous_by_source[name] += length
                    i += length
                else:
                    norm = normalize(tokens[i])
                    unmatched[norm] += 1
                    by_source[name][norm] += 1
                    raw_forms[norm][tokens[i]] += 1
                    i += 1

    return {
        "unmatched": unmatched,
        "by_source": by_source,
        "tokens_by_source": tokens_by_source,
        "matched_by_source": matched_by_source,
        "ambiguous_by_source": ambiguous_by_source,
        "raw": raw_forms,
    }


# ---------------------------------------------------------------------------
# Affix discovery
# ---------------------------------------------------------------------------


def discover_affixes(
    unmatched: Counter[str],
    base_forms: frozenset[str],
    attested: frozenset[str],
    kind: str,
    max_chars: int = MAX_AFFIX_CHARS,
) -> dict[str, dict]:
    """Count every (affix surface, base lexeme) split of the unmatched tokens.

    WHY this is the evidence: a split is only counted when the residual is a
    real lexeme form, so a surface earns observations only by carrying words
    that exist.  A coincidence (``ጊርጋራ`` = ``ጊ`` + ``ጋራ``) produces one or two
    base types, while a productive affix (``ቤ``) carries hundreds of unrelated
    bases - that difference is what the admission tiers measure.
    """
    found: dict[str, dict] = {}
    for token, count in unmatched.items():
        length = len(token)
        for i in range(1, length):
            if kind == "suffix":
                affix, residual = token[i:], token[:i]
            else:
                affix, residual = token[:i], token[i:]
            if len(affix) > max_chars or len(residual) < MIN_BASE_CHARS:
                continue
            if residual not in base_forms:
                continue
            stat = found.get(affix)
            if stat is None:
                stat = found[affix] = {
                    "tokens": 0,
                    "bases": Counter(),
                    "attested": set(),
                }
            stat["tokens"] += count
            stat["bases"][residual] += count
            if residual in attested:
                stat["attested"].add(residual)
    return found


def finalize_stats(stat: dict) -> dict:
    """Turn raw observations into the numbers the evidence rule reads."""
    bases: Counter = stat["bases"]
    types = len(bases)
    attested = len(stat["attested"])
    top = bases.most_common(1)
    return {
        "tokens": stat["tokens"],
        "base_types": types,
        "attested_base_types": attested,
        "attested_share": round(attested / types, 4) if types else 0.0,
        "top_base_share": round(top[0][1] / stat["tokens"], 4) if top else 0.0,
        "top_bases": [
            {"base": base, "count": count} for base, count in bases.most_common(EXAMPLES_PER_AFFIX)
        ],
    }


def confidence_tier(stats: dict, kind: str) -> str:
    """Apply the documented admission rule; anything else is ``low``."""
    table = PREFIX_TIERS if kind == "prefix" else SUFFIX_TIERS
    for name in ("high", "medium"):
        tier = table[name]
        if (
            stats["base_types"] >= tier["types"]
            and stats["attested_base_types"] >= tier["attested"]
            and stats["tokens"] >= tier["tokens"]
            and stats["attested_share"] >= tier["share"]
        ):
            return name
    return "low"


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------


@dataclass
class Affix:
    """One affix surface in one script, with the evidence that admitted it."""

    form: str
    kind: str  # "prefix" | "suffix"
    script: str  # "geez" | "latin"
    confidence: str  # "high" | "medium" | "low"
    gloss: str
    evidence: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    examples: list[dict] = field(default_factory=list)
    residual_top: list[dict] = field(default_factory=list)
    latin_hint: str | None = None
    grammar_link: str | None = None
    standalone_lexemes: list[str] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return f"{self.kind[:3]}-{self.script}-{self.form}"

    @property
    def grammar_attested(self) -> bool:
        return any(e["kind"] in ("grammar_reference", "community_forms") for e in self.evidence)

    @property
    def usable(self) -> bool:
        """May this surface be used to split tokens?

        WHY the extra test beyond confidence: the grammar attests one-letter
        morphs (``-e``, ``-t``, ``y-``) that are real but would fire on nearly
        every word, so an unsupported one-letter affix is listed, not used.
        """
        if self.confidence not in ("high", "medium"):
            return False
        if self.stats.get("base_types", 0) >= MIN_UNUSABLE_TYPES:
            return True
        return len(self.form) >= MIN_SEED_CHARS and self.grammar_attested

    def to_dict(self) -> dict:
        record = {
            "id": self.id,
            "kind": self.kind,
            "script": self.script,
            "form": self.form,
            "latin_hint": self.latin_hint,
            "gloss": self.gloss,
            "confidence": self.confidence,
            "usable_as_rule": self.usable,
            "grammar_link": self.grammar_link,
            "standalone_lexemes": self.standalone_lexemes,
            "parts": self.parts,
            "evidence": self.evidence,
            "stats": self.stats,
        }
        if self.confidence != "low":
            record["examples"] = self.examples
            record["residual_when_unfit"] = self.residual_top
        return record


@dataclass
class AffixInventory:
    affixes: list[Affix]
    _by_key: dict = field(init=False, repr=False, default_factory=dict)

    def __post_init__(self) -> None:
        # One index for the whole run: get() is called for every candidate
        # split, so rebuilding it per call would dominate the runtime.
        self._by_key = {(a.kind, a.script, a.form): a for a in self.affixes}

    def get(self, kind: str, script: str, form: str) -> Affix | None:
        return self._by_key.get((kind, script, form))

    def usable_forms(self, kind: str, script: str) -> frozenset[str]:
        return frozenset(
            a.form for a in self.affixes if a.kind == kind and a.script == script and a.usable
        )

    def to_dict(self) -> dict:
        by_confidence = Counter(a.confidence for a in self.affixes)
        by_kind = Counter(a.kind for a in self.affixes)
        by_script = Counter(a.script for a in self.affixes)
        admitted = [a for a in self.affixes if a.confidence != "low"]
        low = sorted(
            (a for a in self.affixes if a.confidence == "low"),
            key=lambda a: (-a.stats.get("tokens", 0), a.form),
        )
        return {
            "summary": {
                "total": len(self.affixes),
                "by_confidence": dict(sorted(by_confidence.items())),
                "by_kind": dict(sorted(by_kind.items())),
                "by_script": dict(sorted(by_script.items())),
                "usable_as_rules": sum(1 for a in self.affixes if a.usable),
            },
            "affixes": [
                a.to_dict()
                for a in sorted(
                    admitted,
                    key=lambda a: (
                        a.kind,
                        a.script,
                        -CONFIDENCE_RANK[a.confidence],
                        -a.stats.get("tokens", 0),
                        a.form,
                    ),
                )
            ],
            # A surface seen once or twice is listed, but only as a count: it
            # carries no evidence beyond a coincidence, so it gets no examples.
            "low_confidence": [
                {
                    "form": a.form,
                    "kind": a.kind,
                    "script": a.script,
                    "tokens": a.stats.get("tokens", 0),
                    "base_types": a.stats.get("base_types", 0),
                }
                for a in low
            ],
            "notes": [
                f"{len(low)} low-confidence surfaces are listed compactly; none is used as a rule.",
                "Only high and medium confidence affixes can split tokens.",
            ],
        }


# ---------------------------------------------------------------------------
# Grammar / community seeds
# ---------------------------------------------------------------------------
# Affixes stated in docs/grammar_reference.md beyond the machine-readable
# suffix records: the perfect endings of the only complete paradigm (§2.4) and
# the imperfect person prefixes (§2.1).  Each is cited, none is assumed.
GRAMMAR_DOC_AFFIXES: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "khu", "suffix", "perfect 1sg / 2pl ending (-khu)",
        "grammar_reference.md §2.4", "high",
    ),
    ("na", "suffix", "perfect 1pl ending (-na)", "grammar_reference.md §2.4", "high"),
    ("khi", "suffix", "perfect 2m ending (-khi)", "grammar_reference.md §2.4", "high"),
    ("shi", "suffix", "perfect 2f ending (-shi)", "grammar_reference.md §2.4", "high"),
    ("ti", "suffix", "perfect 3f ending (-ti)", "grammar_reference.md §2.4", "high"),
    ("u", "suffix", "perfect 3pl ending (-u)", "grammar_reference.md §2.4", "high"),
    ("n", "prefix", "imperfect 1pl prefix (n-)", "grammar_reference.md §2.1", "high"),
    ("t", "prefix", "imperfect 2nd person / 3f prefix (t-)", "grammar_reference.md §2.1", "high"),
    ("y", "prefix", "imperfect 3m / 3pl prefix (y-)", "grammar_reference.md §2.1", "high"),
)

#: Affixes the community-form records state or decompose themselves.
COMMUNITY_AFFIXES: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "al", "prefix", "negative prefix (al-...-m circumfix)",
        "community_forms: almeleta 'to not go', alletim (al- + leti + -m)", "high",
    ),
    (
        "m", "suffix", "negative suffix (-m)",
        "community_forms: alletim (al- + leti + -m), alletnam, alletum", "high",
    ),
    (
        "ti", "prefix", "future / imperfective prefix (ti-)",
        "community_forms: tilitinakhu, tilitumesh", "high",
    ),
    (
        "ach", "suffix", "plural (akhakhach 'you pl.', ezeyach 'they')",
        "community_forms pronouns", "high",
    ),
    (
        "khu", "suffix", "1sg / 2sg / 2pl verb ending (-khu)",
        "community_forms: letkhu, halkhu", "high",
    ),
    (
        "khi", "suffix", "2m verb ending (-khi)",
        "community_forms: letkhi, halkhi", "high",
    ),
    (
        "sh", "suffix", "2f verb ending (-sh)",
        "community_forms: tilintinash, letshi", "medium",
    ),
    (
        "kh", "suffix", "2m verb ending (-kh)",
        "community_forms: tilitinakh", "medium",
    ),
    ("u", "suffix", "3pl verb ending (-u)", "community_forms: letu", "high"),
    ("na", "suffix", "1pl verb ending (-na)", "community_forms: letna", "high"),
)


def _suffix_forms(raw: str) -> list[str]:
    """Split a grammar record's form cell into affix surfaces.

    ``-āč (-ach)`` has two spellings and ``-it / -t`` two allomorphs; both are
    separate surfaces for the segmenter, so the cell is parsed, not guessed.
    Only chunks written with a leading hyphen count: the same tables also list
    whole words (``axāxāč``, ``ənñāč``) as examples of a morpheme.
    """
    text = raw.strip()
    forms: list[str] = []
    for chunk in text.replace("/", " ").replace("(", " ").replace(")", " ").split():
        if not chunk.startswith("-"):
            continue
        chunk = chunk.strip("-")
        if chunk:
            forms.append(chunk)
    return forms


def grammar_seeds(grammar: dict, community: dict) -> list[dict]:
    """Collect the affixes a published source states, with their citation."""
    seeds: list[dict] = []

    def walk(node, path: str):
        if isinstance(node, dict):
            if "form" in node and "category" in node:
                yield path, node
            for key, value in node.items():
                yield from walk(value, f"{path}/{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                yield from walk(value, f"{path}[{i}]")

    for path, rec in walk(grammar, ""):
        forms = _suffix_forms(rec.get("form", ""))
        if not forms:
            continue
        category = rec.get("category", "")
        kind = "prefix" if "prefix" in category else "suffix"
        gloss = rec.get("gloss") or category
        confidence = rec.get("confidence") or "medium"
        for form in forms:
            seeds.append(
                {
                    "form": form,
                    "kind": kind,
                    "gloss": gloss,
                    "confidence": confidence,
                    "source": f"grammar_reference.json {path}",
                    "evidence_kind": "grammar_reference",
                }
            )
    for form, kind, gloss, source, confidence in GRAMMAR_DOC_AFFIXES:
        seeds.append(
            {
                "form": form,
                "kind": kind,
                "gloss": gloss,
                "confidence": confidence,
                "source": source,
                "evidence_kind": "grammar_reference",
            }
        )
    for form, kind, gloss, source, confidence in COMMUNITY_AFFIXES:
        seeds.append(
            {
                "form": form,
                "kind": kind,
                "gloss": gloss,
                "confidence": confidence,
                "source": source,
                "evidence_kind": "community_forms",
            }
        )
    return seeds


def build_inventory(
    seeded: list[dict],
    discovered: dict[str, dict[str, dict]],
    base_forms: frozenset[str],
    attested: frozenset[str],
    lexeme_forms: dict[str, list[str]],
    hints: dict[str, str],
) -> AffixInventory:
    """Merge grammar seeds and corpus discoveries into one graded inventory.

    WHY merge by surface: the grammar's Latin ``-kha`` and the corpus's Ge'ez
    ``ኻ`` are the same morpheme in two scripts, and a surface may be both
    grammar-attested and productive.  Records are keyed by
    (kind, script, surface), so each keeps its own counts and the link between
    them is stored, not assumed.
    """
    records: dict[tuple[str, str, str], Affix] = {}

    def ensure(form: str, kind: str, script: str) -> Affix:
        key = (kind, script, form)
        if key not in records:
            records[key] = Affix(
                form=form,
                kind=kind,
                script=script,
                confidence="low",
                gloss="",
                latin_hint=form if script == "latin" else latin_hint(form, hints),
            )
        return records[key]

    # 1. grammar / community seeds (Latin surfaces)
    for seed in seeded:
        form = normalize(seed["form"]).strip("-")
        if not form:
            continue
        affix = ensure(form, seed["kind"], "latin")
        affix.confidence = _max_confidence(affix.confidence, seed["confidence"])
        affix.gloss = affix.gloss or seed["gloss"]
        affix.evidence.append(
            {
                "kind": seed["evidence_kind"],
                "detail": f"{seed['gloss']} ({seed['source']}, confidence {seed['confidence']})",
                "counts": {},
            }
        )

    # 2. corpus discoveries, both scripts
    for kind, by_form in discovered.items():
        for form, stat in by_form.items():
            script = script_of(form)
            affix = ensure(form, kind, script)
            stats = finalize_stats(stat)
            affix.stats = stats
            tier = confidence_tier(stats, kind)
            affix.confidence = _max_confidence(affix.confidence, tier)
            affix.evidence.append(
                {
                    "kind": "corpus_recurrence",
                    "detail": (
                        f"{stats['base_types']} distinct base lexeme forms, "
                        f"{stats['tokens']} tokens, "
                        f"{stats['attested_share']:.0%} of base types also occur as "
                        f"independent tokens"
                    ),
                    "counts": {
                        "tokens": stats["tokens"],
                        "base_types": stats["base_types"],
                        "attested_base_types": stats["attested_base_types"],
                    },
                }
            )
            if not affix.gloss:
                affix.gloss = (
                    "no grammar label; productive by corpus recurrence"
                    if tier != "low"
                    else "no grammar label; too little corpus evidence to be a rule"
                )

    # 3. standalone-lexeme evidence and grammar links
    seeds = [a for a in records.values() if a.grammar_attested]
    by_skeleton: dict[tuple[str, str], list[Affix]] = defaultdict(list)
    for seed in seeds:
        by_skeleton[(seed.kind, _vowel_less(seed.form))].append(seed)
    for affix in records.values():
        keys = lexeme_forms.get(normalize(affix.form)) or lexeme_forms.get("-" + affix.form) or []
        affix.standalone_lexemes = sorted(keys)[:6]
        if affix.standalone_lexemes:
            affix.evidence.append(
                {
                    "kind": "standalone_lexeme",
                    "detail": "also written as a separate word: "
                    + ", ".join(affix.standalone_lexemes),
                    "counts": {},
                }
            )
        linked = _grammar_link(affix, seeds, by_skeleton)
        if linked is not None:
            affix.grammar_link = linked.form
            if not affix.grammar_attested:
                affix.gloss = f"grammar: {linked.gloss}"

    # 4. composition: a surface that splits into two or more admitted affixes.
    # WHY only high-confidence parts and no grammar attestation: otherwise
    # every one-letter clitic manufactures a "decomposition" (``kha`` = ``kh``
    # + ``a``) that says nothing about the language.
    forms_by_scope: dict[tuple[str, str], set[str]] = defaultdict(set)
    for affix in records.values():
        if affix.confidence == "high":
            forms_by_scope[(affix.kind, affix.script)].add(affix.form)
    for affix in records.values():
        if affix.grammar_attested or affix.grammar_link:
            continue
        scope = forms_by_scope.get((affix.kind, affix.script), set()) - {affix.form}
        max_parts = MAX_PREFIX_PARTS if affix.kind == "prefix" else MAX_SUFFIX_PARTS
        chain = split_chain(affix.form, scope, max_parts)
        if chain and len(chain) >= 2:
            affix.parts = list(chain)
            affix.evidence.append(
                {
                    "kind": "composition",
                    "detail": "decomposes into " + " + ".join(chain),
                    "counts": {},
                }
            )
            affix.gloss = "composite: " + " + ".join(chain)

    return AffixInventory(list(records.values()))


def _max_confidence(a: str, b: str) -> str:
    return a if CONFIDENCE_RANK[a] >= CONFIDENCE_RANK[b] else b


def _vowels(text: str) -> str:
    """The vowel sequence a Latin reading writes (used to keep links honest)."""
    return "".join(ch for ch in normalize(text) if ch in "aeiou")


def _grammar_link(
    affix: Affix,
    seeds: list[Affix],
    by_skeleton: dict[tuple[str, str], list[Affix]],
) -> Affix | None:
    """Link a surface to a grammar-seeded morpheme of the same kind.

    Exact form first.  The consonant-skeleton fallback is only for Ge'ez
    surfaces (Ge'ez drops the final vowel) and only when the skeleton and the
    vowel count identify exactly one seed - the link is a hint, never a proof.
    """
    exact = [a for a in seeds if a.kind == affix.kind and a.form == affix.form and a is not affix]
    if len(exact) == 1:
        return exact[0]
    if affix.script != "geez":
        return None
    hint = affix.latin_hint
    if not hint:
        return None
    skeleton = _vowel_less(hint)
    if not skeleton:
        return None
    matches = [
        a
        for a in by_skeleton.get((affix.kind, skeleton), ())
        if a is not affix and _vowels(a.form) == _vowels(hint)
    ]
    return matches[0] if len(matches) == 1 else None


# ---------------------------------------------------------------------------
# Segmentation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Segment:
    base: str
    prefixes: tuple[str, ...] = ()
    suffixes: tuple[str, ...] = ()

    @property
    def parts(self) -> tuple[str, ...]:
        return self.prefixes + self.suffixes


@lru_cache(maxsize=16)
def _form_index(forms: frozenset[str]) -> dict[str, tuple[str, ...]]:
    """Group affix surfaces by first character, longest first.

    WHY: split_chain is called for every candidate substring of every unmatched
    token; indexing by first character turns the inner loop from "all affixes"
    into "the few affixes that can possibly match here".
    """
    index: dict[str, list[str]] = defaultdict(list)
    for form in sorted(forms, key=lambda f: (-len(f), f)):
        index[form[0]].append(form)
    return {char: tuple(group) for char, group in index.items()}


def split_chain(
    chain: str, forms: set[str] | frozenset[str], max_parts: int
) -> tuple[str, ...] | None:
    """Decompose a surface into the fewest inventory affixes.

    WHY fewest parts: ``ያችቤ`` is listed both as one surface and as ``ያች`` +
    ``ቤ``; the shorter analysis is the more informative one, and the DP keeps
    the choice deterministic (longest part first at every position).
    """
    if not chain:
        return ()
    if max_parts < 1:
        return None
    index = _form_index(frozenset(forms))
    # best[pos] = fewest-part decomposition of chain[:pos]
    best: dict[int, tuple[str, ...]] = {0: ()}
    for pos in range(len(chain)):
        current = best.get(pos)
        if current is None:
            continue
        for form in index.get(chain[pos], ()):
            if not chain.startswith(form, pos):
                continue
            end = pos + len(form)
            candidate = current + (form,)
            if len(candidate) > max_parts:
                continue
            if end not in best or len(candidate) < len(best[end]):
                best[end] = candidate
    return best.get(len(chain))


class Segmenter:
    """Split unmatched tokens with only the affixes admitted as rules."""

    def __init__(
        self,
        base_forms: frozenset[str],
        inventory: AffixInventory,
        max_prefix: int = MAX_PREFIX_PARTS,
        max_suffix: int = MAX_SUFFIX_PARTS,
    ):
        self.base_forms = base_forms
        self.inventory = inventory
        self.max_prefix = max_prefix
        self.max_suffix = max_suffix
        self._forms = {
            (kind, script): inventory.usable_forms(kind, script)
            for kind in ("prefix", "suffix")
            for script in ("geez", "latin")
        }
        self._chains: dict[tuple[str, str, str], tuple[str, ...] | None] = {}

    def chain(self, surface: str, kind: str, script: str) -> tuple[str, ...] | None:
        key = (surface, kind, script)
        if key not in self._chains:
            max_parts = self.max_prefix if kind == "prefix" else self.max_suffix
            forms = self._forms.get((kind, script), frozenset())
            self._chains[key] = split_chain(surface, forms, max_parts)
        return self._chains[key]

    def _confidence(self, kind: str, script: str, form: str) -> int:
        affix = self.inventory.get(kind, script, form)
        return CONFIDENCE_RANK[affix.confidence] if affix else 0

    def segment(self, token: str) -> tuple[Segment | None, int]:
        """Longest known base first; ties go to fewer affixes, then confidence.

        Returns the chosen analysis and how many distinct analyses shared the
        winning base length (the boundary ambiguity, reported not hidden).
        """
        script = script_of(token)
        length = len(token)
        for base_len in range(length, MIN_BASE_CHARS - 1, -1):
            candidates: list[tuple[Segment, int]] = []
            for start in range(0, length - base_len + 1):
                end = start + base_len
                base = token[start:end]
                if base not in self.base_forms:
                    continue
                prefix = token[:start]
                suffix = token[end:]
                prefixes = self.chain(prefix, "prefix", script) if prefix else ()
                if prefixes is None:
                    continue
                suffixes = self.chain(suffix, "suffix", script) if suffix else ()
                if suffixes is None:
                    continue
                ranks = [self._confidence("prefix", script, p) for p in prefixes]
                ranks += [self._confidence("suffix", script, p) for p in suffixes]
                segment = Segment(base=base, prefixes=prefixes, suffixes=suffixes)
                candidates.append((segment, min(ranks, default=2)))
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
                return candidates[0][0], len(candidates)
        return None, 0


# ---------------------------------------------------------------------------
# Residuals
# ---------------------------------------------------------------------------


def collect_residuals(
    unmatched: Counter[str],
    inventory: AffixInventory,
    base_forms: frozenset[str],
) -> dict[str, list[dict]]:
    """What is left when applying an affix does not produce a lexeme.

    WHY: the residual is the honest failure mode of each affix (OCR damage,
    another affix not yet in the inventory, a homograph base).  It is counted
    per affix so a user can see why a rule does not explain more.
    """
    records = [a for a in inventory.affixes if a.confidence != "low"]
    by_last: dict[str, list[Affix]] = defaultdict(list)
    by_first: dict[str, list[Affix]] = defaultdict(list)
    for affix in records:
        if affix.kind == "suffix":
            by_last[affix.form[-1]].append(affix)
        else:
            by_first[affix.form[0]].append(affix)

    residuals: dict[str, Counter[str]] = defaultdict(Counter)
    for token, count in unmatched.items():
        if not token:
            continue
        for affix in by_last.get(token[-1], ()):
            if token.endswith(affix.form):
                rest = token[: -len(affix.form)]
                if len(rest) >= MIN_BASE_CHARS and rest not in base_forms:
                    residuals[affix.id][rest] += count
        for affix in by_first.get(token[0], ()):
            if token.startswith(affix.form):
                rest = token[len(affix.form):]
                if len(rest) >= MIN_BASE_CHARS and rest not in base_forms:
                    residuals[affix.id][rest] += count
    return {
        key: [{"residual": r, "count": c} for r, c in counter.most_common(RESIDUALS_PER_AFFIX)]
        for key, counter in residuals.items()
    }


# ---------------------------------------------------------------------------
# The full pipeline
# ---------------------------------------------------------------------------


def build_segmentation(
    sources,
    lexemes: dict,
    lemma_links: list[dict],
    grammar: dict,
    community: dict,
    hints: dict[str, str] | None = None,
) -> dict:
    """Run discovery, admission and segmentation; return the report artifact."""
    index = LexemeIndex(lexemes, lemma_links)
    base_forms = frozenset(index.exact)
    collected = collect_unmatched(sources, index)
    unmatched: Counter[str] = collected["unmatched"]
    attested = frozenset(
        token
        for _name, lines in sources
        for text in lines
        for token in (normalize(t) for t in tokenize(text))
    )

    discovered = {
        kind: discover_affixes(unmatched, base_forms, attested, kind)
        for kind in ("prefix", "suffix")
    }
    inventory = build_inventory(
        grammar_seeds(grammar, community),
        discovered,
        base_forms,
        attested,
        index.exact,
        hints or {},
    )
    segmenter = Segmenter(base_forms, inventory)
    residuals = collect_residuals(unmatched, inventory, base_forms)
    for affix in inventory.affixes:
        affix.residual_top = residuals.get(affix.id, [])

    # examples per affix, straight from its own observations
    for affix in inventory.affixes:
        bases = affix.stats.get("top_bases") or []
        affix.examples = [
            {
                "token": (
                    entry["base"] + affix.form
                    if affix.kind == "suffix"
                    else affix.form + entry["base"]
                ),
                "base": entry["base"],
                "count": entry["count"],
            }
            for entry in bases
        ]

    # segmentation pass
    segments: list[dict] = []
    segmented_by_source: Counter[str] = Counter()
    remaining: Counter[str] = Counter()
    segmented_tokens = 0
    segmented_types = 0
    ambiguous_tokens = 0
    ambiguous_types = 0
    attested_base_tokens = 0
    for token, count in unmatched.most_common():
        segment, alternatives = segmenter.segment(token)
        if segment is None:
            remaining[token] = count
            continue
        segmented_tokens += count
        segmented_types += 1
        if alternatives > 1:
            ambiguous_tokens += count
            ambiguous_types += 1
        if segment.base in attested:
            attested_base_tokens += count
        for source, counter in collected["by_source"].items():
            segmented_by_source[source] += counter.get(token, 0)
        if len(segments) >= SEGMENTATION_EXAMPLES:
            continue
        segments.append(
            {
                "token": token,
                "count": count,
                "base": segment.base,
                "base_lexemes": sorted(index.exact.get(segment.base, ())),
                "prefixes": list(segment.prefixes),
                "suffixes": list(segment.suffixes),
                "alternatives": alternatives,
                "sources": {
                    source: counter[token]
                    for source, counter in collected["by_source"].items()
                    if counter.get(token)
                },
            }
        )

    # coverage before / after, per source
    tokens_by_source = collected["tokens_by_source"]
    matched_by_source = collected["matched_by_source"]
    by_source = {}
    for source in tokens_by_source:
        total = tokens_by_source[source]
        before = matched_by_source[source]
        after = before + segmented_by_source[source]
        by_source[source] = {
            "tokens": total,
            "matched_before": before,
            "segmented": segmented_by_source[source],
            "matched_after": after,
            "coverage_before": round(before / total, 4) if total else 0.0,
            "coverage_after": round(after / total, 4) if total else 0.0,
        }
    total = sum(tokens_by_source.values())
    before = sum(matched_by_source.values())
    after = before + segmented_tokens

    return {
        "schema_version": 1,
        "generated_by": "harari_ctx.segmentation",
        "inputs": {
            "lexicon": str(DEFAULT_LEXICON),
            "lemma_links": str(DEFAULT_LEMMA),
            "grammar_reference": str(DEFAULT_GRAMMAR),
            "community_forms": str(DEFAULT_COMMUNITY),
            "concordance_report": str(DEFAULT_CONCORDANCE),
            "sources": "results/hararibooks_harari.jsonl, results/example_bank.jsonl, results/parallel_corpus.jsonl",
        },
        "method": {
            "tokenization": "same as harari_ctx.concordance: Ethiopic syllable runs and Latin letter runs, punctuation and digits are separators",
            "base_matching": "exact normalized lexeme form (the concordance's exact rung); no fuzzy base matching",
            "split_rule": "prefix* + base + suffix*, longest base first, then fewest affix parts, then highest confidence",
            "chain_limits": {"prefix_parts": MAX_PREFIX_PARTS, "suffix_parts": MAX_SUFFIX_PARTS},
            "min_base_chars": MIN_BASE_CHARS,
            "affix_admission": {
                "suffix_tiers": SUFFIX_TIERS,
                "prefix_tiers": PREFIX_TIERS,
                "rule": "a surface is admitted at a tier when base types, independently attested base types, tokens and attested share all reach the tier; a surface below medium is listed but never used",
                "why_prefixes_stricter": "a word-initial syllable recurs before many unrelated words, so a prefix split is easier to produce by coincidence than a suffix split",
            },
            "grammar_seeds": "suffix/prefix records of grammar_reference.json, the perfect endings and imperfect prefixes stated in docs/grammar_reference.md, and the affixes decomposed in community_forms.json",
            "geez_latin_link": "consonant skeleton of the fidel reading (vowels are not written word-finally in Ge'ez), used only as a hint, never as proof",
        },
        "affix_inventory": inventory.to_dict(),
        "coverage": {
            "before": {
                "tokens": total,
                "matched": before,
                "coverage": round(before / total, 4) if total else 0.0,
            },
            "after": {
                "tokens": total,
                "matched": before,
                "segmented": segmented_tokens,
                "coverage": round(after / total, 4) if total else 0.0,
                "gain_tokens": segmented_tokens,
                "gain_points": round((after - before) / total, 4) if total else 0.0,
            },
            "by_source": by_source,
        },
        "segmentations": {
            "tokens": segmented_tokens,
            "types": segmented_types,
            "attested_base_tokens": attested_base_tokens,
            "attested_base_share": round(attested_base_tokens / segmented_tokens, 4) if segmented_tokens else 0.0,
            "ambiguous_types": ambiguous_types,
            "ambiguous_tokens": ambiguous_tokens,
            "examples": segments[:SEGMENTATION_EXAMPLES],
        },
        "unmatched_remaining": {
            "tokens": sum(remaining.values()),
            "types": len(remaining),
            "top": [{"token": t, "count": c} for t, c in remaining.most_common(TOP_REMAINING)],
        },
    }


def write_report(report: dict, path: str | Path = DEFAULT_OUT) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.segmentation")
    parser.add_argument("--lexicon", default=str(DEFAULT_LEXICON))
    parser.add_argument("--lemma-links", default=str(DEFAULT_LEMMA))
    parser.add_argument("--grammar", default=str(DEFAULT_GRAMMAR))
    parser.add_argument("--community", default=str(DEFAULT_COMMUNITY))
    parser.add_argument("--concordance", default=str(DEFAULT_CONCORDANCE))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    sources = load_sources()
    report = build_segmentation(
        sources=sources,
        lexemes=load_lexemes(args.lexicon),
        lemma_links=load_lemma_links(args.lemma_links),
        grammar=json.loads(Path(args.grammar).read_text(encoding="utf-8")),
        community=json.loads(Path(args.community).read_text(encoding="utf-8")),
        hints=fidel_latin_table(),
    )

    # cross-check the recomputed baseline against the published report
    published_path = Path(args.concordance)
    if published_path.exists():
        published = json.loads(published_path.read_text(encoding="utf-8"))
        pub = published.get("tokens", {})
        mine = report["coverage"]["before"]
        report["coverage"]["published_report"] = {
            "tokens": pub.get("total"),
            "matched": pub.get("matched"),
            "coverage": pub.get("token_coverage"),
            "agrees_with_recomputation": (
                pub.get("total") == mine["tokens"] and pub.get("matched") == mine["matched"]
            ),
        }

    out = write_report(report, args.out)
    coverage = report["coverage"]
    print(
        f"coverage {coverage['before']['coverage']:.1%} -> {coverage['after']['coverage']:.1%} "
        f"(+{coverage['after']['gain_tokens']:,} tokens) "
        f"affixes={report['affix_inventory']['summary']['total']} "
        f"usable={report['affix_inventory']['summary']['usable_as_rules']}"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
