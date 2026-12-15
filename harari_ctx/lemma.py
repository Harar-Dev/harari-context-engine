"""Lemmatization: link inflected and derived forms to their base lexeme.

WHY: the lexicon is keyed by headword, so ``əḥit`` ("younger sister") and
``aḥ`` ("sister") are two unrelated lexemes, and a dangling reference such as
``abäqa`` (listed under ``bäqa``) is just an unresolved string.  This module
collects the evidence that one entry is a form of another, decides the link
against the *whole* lexeme inventory, and records the relation and the reason.

Evidence comes from four places, strongest first:

* an explicit statement in the dataset (``derived_forms`` type
  ``causative``/``passive``/``feminine``/..., or a gloss like ``pl. of X``);
* the grammar reference (an attested paradigm cell with a ``lemma``, or a
  feature such as feminine gender / plural number for this exact form);
* a reference target that resolved to a lexeme (``results/dangling_resolution``);
* morphological shape (``-it``, ``-āč``, ``t-``, ``a-``, ``mä-``,
  reduplication).

Shape alone never decides a link.  The grammar attests ``-it`` as a feminine
marker and ``-āč`` as a plural marker, but the same suffixes occur on unrelated
words (``fāṭit`` "rope" is not a feminine of ``fāṭ`` "pole"), and ``-t`` is
worse: ``ḥarat`` "four" does not come from ``hara``.  So a shape candidate is
accepted only when the gloss, the grammar or an explicit dataset statement
agrees.  A form with no plausible base stays unlinked; when two bases fit
equally well the decision is ``ambiguous`` instead of a guess.

The output is ``results/lemma_links.jsonl`` (one decision per line) and
``results/lemma_report.json`` (counts, ambiguities, unlinked forms and the
counter-examples behind the shape rules).  Run with::

    python3 -m harari_ctx.lemma
    python3 -m unittest tests.test_lemma
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .dataset import load_dataset
from .normalize import normalize

DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_LEXICON = Path("results/lexicon_v1.json")
DEFAULT_DANGLING = Path("results/dangling_resolution.json")
DEFAULT_GRAMMAR = Path("results/grammar_reference.json")
DEFAULT_LINKS = Path("results/lemma_links.jsonl")
DEFAULT_REPORT = Path("results/lemma_report.json")

RELATIONS = (
    "plural",
    "feminine",
    "causative",
    "passive",
    "diminutive",
    "verbal_noun",
    "variant",
    "other",
)

#: How a ``derived_forms`` type in the dataset names a relation.  Types that
#: describe a word class rather than a morphological process (``noun``,
#: ``phrase`` ...) are deliberately absent: they say what the form is, not how
#: it relates to its base.
TYPE_RELATION = {
    "feminine": "feminine",
    "causative": "causative",
    "passive": "passive",
    "verb (passive)": "passive",
    "verbal noun": "verbal_noun",
    "variant": "variant",
    "metathesis": "variant",
    "plural": "plural",
    "diminutive": "diminutive",
    "reduplicated": "other",
    "reflexive": "other",
    "reciprocal": "other",
    "intensive": "other",
}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Evidence:
    """One reason to believe ``headword`` has ``base_headword`` as its base.

    ``strength`` is 3 for an explicit dataset/grammar statement, 2 for a
    labelled but indirect one, 1 for shape or a bare cross-reference.
    """

    kind: str
    relation: str
    base_headword: str
    detail: str
    strength: int


@dataclass
class Decision:
    """The outcome for one subject: a link, an ambiguity, or no link."""

    entry_id: str
    headword: str
    status: str
    base_headword: str | None = None
    base_id: str | None = None
    relation: str | None = None
    evidence: str = ""
    confidence: str = "none"
    candidates: list[dict] = field(default_factory=list)
    reason: str = ""

    def link_record(self) -> dict:
        """The lemma_links.jsonl record (exactly the documented fields)."""
        return {
            "entry_id": self.entry_id,
            "headword": self.headword,
            "base_headword": self.base_headword,
            "base_id": self.base_id,
            "relation": self.relation,
            "evidence": self.evidence,
            "confidence": self.confidence,
        }


# ---------------------------------------------------------------------------
# Loading and the base index
# ---------------------------------------------------------------------------


def load_lexemes(path: str | Path = DEFAULT_LEXICON) -> dict:
    """Return the ``lexemes`` object of lexicon_v1.json (key -> record)."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return payload["lexemes"]


def load_grammar(path: str | Path = DEFAULT_GRAMMAR) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_dangling(path: str | Path = DEFAULT_DANGLING) -> list[dict]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return payload.get("targets", [])


def _loose_forms(text: str) -> set[str]:
    """Spellings of ``text`` that only change notation, never a letter.

    Parentheses are optional material in Leslau's headwords, a comma/slash
    lists alternatives (the schema keeps the first), and dangling hyphens or
    apostrophes are punctuation.  This mirrors ``refs.variant_forms`` but is
    kept local so lemma.py does not depend on the graph resolver.
    """
    forms = {text.strip()}
    for _ in range(2):
        for form in list(forms):
            forms.add(re.sub(r"\([^)]*\)", "", form))
    for form in list(forms):
        forms.add(form.split(",")[0].split("/")[0])
    for form in list(forms):
        # '(a)ḥ' can be read as 'aḥ' (keep the optional letter) or 'ḥ' (drop
        # it); both readings are notation, not a letter change.
        forms.add(re.sub(r"[()]", "", form))
    for form in list(forms):
        forms.add(form.strip("-'’‘ʾʼ"))
        forms.add(re.sub(r"^[-–]+", "", form))
        forms.add(re.sub(r"[-–]+$", "", form))
    return {f.strip() for f in forms if f.strip()}


class BaseIndex:
    """The lexeme inventory, the only place a base is ever allowed to come from."""

    def __init__(self, lexemes: dict):
        self.lexemes = lexemes
        self.keys = set(lexemes)

    def lookup(self, text: str) -> str | None:
        """Return the lexeme key for ``text`` or ``None`` (never invent one)."""
        if not text:
            return None
        exact = normalize(text)
        if exact in self.keys:
            return exact
        for form in sorted(_loose_forms(text), key=lambda f: (-len(f), f)):
            key = normalize(form)
            if key in self.keys:
                return key
        return None

    def display(self, key: str) -> str:
        record = self.lexemes.get(key) or {}
        headwords = record.get("headwords") or []
        return headwords[0] if headwords else key


# ---------------------------------------------------------------------------
# Evidence extractors
# ---------------------------------------------------------------------------


def _definitions(entry: dict) -> list[str]:
    return [
        (sense.get("definition") or "").strip()
        for sense in entry.get("senses") or []
        if (sense.get("definition") or "").strip()
    ]


def _pos(entry: dict) -> str:
    return (entry.get("part_of_speech") or "").lower()


#: Gloss statements that name a base explicitly.  The capture stops at
#: whitespace or punctuation because the base is always one headword; noisy
#: OCR around it is ignored rather than guessed at.
GLOSS_PATTERNS = (
    (re.compile(r"\b(?:plural|pl\.)\s+of\s+([^\s;,()]+)", re.IGNORECASE), "plural"),
    (re.compile(r"\b(?:feminine|fem\.|f\.)\s+of\s+([^\s;,()]+)", re.IGNORECASE), "feminine"),
    (re.compile(r"\bcausative\s+of\s+([^\s;,()]+)", re.IGNORECASE), "causative"),
    (re.compile(r"\bpassive\s+of\s+([^\s;,()]+)", re.IGNORECASE), "passive"),
    (re.compile(r"\bdiminutive\s+of\s+([^\s;,()]+)", re.IGNORECASE), "diminutive"),
    (re.compile(r"\bverbal\s+noun\s+of\s+([^\s;,()]+)", re.IGNORECASE), "verbal_noun"),
    (re.compile(r"\b(?:variant|metathesi[sz]ed)\s+(?:form\s+)?of\s+([^\s;,()]+)", re.IGNORECASE), "variant"),
    (re.compile(r"\bsingular\s+of\s+([^\s;,()]+)", re.IGNORECASE), "other"),
    (re.compile(r"\bform\s+of\s+([^\s;,()]+)", re.IGNORECASE), "other"),
)


def _clean_capture(text: str) -> str:
    # A trailing apostrophe can be part of the headword ('ya''), so only
    # punctuation that cannot end a Harari headword is stripped.
    return text.strip().strip(".,;:\"“”‘’")


def gloss_evidence(entry: dict) -> list[Evidence]:
    """Explicit ``plural of X`` / ``fem. of X`` ... statements in the glosses."""
    out: list[Evidence] = []
    for definition in _definitions(entry):
        for pattern, relation in GLOSS_PATTERNS:
            for match in pattern.finditer(definition):
                base = _clean_capture(match.group(1))
                if not base:
                    continue
                out.append(
                    Evidence(
                        kind="gloss",
                        relation=relation,
                        base_headword=base,
                        detail=f"definition says {match.group(0)!r}",
                        strength=3,
                    )
                )
    return out


#: Female words in a gloss.  Used only with the attested ``-it`` suffix (not
#: with bare ``-t``), because a gloss cue plus a shape is evidence, while a
#: gloss cue alone would link ``adet`` "woman" to ``ad`` "threshing field".
_FEMALE_CUE = re.compile(
    r"\b(woman|women|girl|bride|sister|female|mother|daughter|wife|queen|"
    r"granddaughter|niece|aunt|matron|lady)\b",
    re.IGNORECASE,
)


def female_gloss_cue(entry: dict) -> str | None:
    for definition in _definitions(entry):
        match = _FEMALE_CUE.search(definition)
        if match:
            return f"gloss {match.group(0)!r} marks a female word: {definition[:80]!r}"
    return None


def _shape_rules(entry: dict, index: BaseIndex) -> list[dict]:
    """All shape rules that fire on this entry, whether or not they decide.

    Each hit keeps the rule name so the report can show which rules were
    accepted and which produced counter-examples.
    """
    headword = entry.get("headword") or ""
    hn = normalize(headword)
    pos = _pos(entry)
    hits: list[dict] = []

    def add(rule: str, relation: str, base: str, detail: str) -> None:
        key = index.lookup(base)
        if key is None or key == hn:
            return
        hits.append(
            {
                "rule": rule,
                "relation": relation,
                "base_key": key,
                "base_headword": index.display(key),
                "detail": detail,
            }
        )

    if len(hn) > 3 and hn.endswith("it"):
        add(
            "-it",
            "feminine",
            hn[:-2],
            "headword ends in -it; grammar_reference attests -it / -t as a "
            "feminine marker (medium), but the suffix also occurs on "
            "non-feminine nouns",
        )
    if len(hn) > 2 and hn.endswith("t") and not hn.endswith("it"):
        add(
            "-t",
            "feminine",
            hn[:-1],
            "headword ends in -t; the -t side of the grammar's -it / -t marker "
            "is not reliable (verbs and non-feminine nouns also end in -t)",
        )
    for suffix in ("yac", "ac"):
        if len(hn) > len(suffix) + 1 and hn.endswith(suffix):
            add(
                f"-{suffix}",
                "plural",
                hn[: -len(suffix)],
                "headword ends in the plural suffix -āč/-yāč (grammar: high), "
                "but lexical words also end in -ach",
            )
            break
    if pos.startswith("verb"):
        # A prefix glued to the stem only: in '(a)bōʾara' the 'a' is optional
        # parenthetical material (normalized to 'a b...'), not a causative.
        for prefix in ("ta", "t"):
            if (
                hn.startswith(prefix)
                and len(hn) > len(prefix) + 2
                and hn[len(prefix)] != " "
            ):
                add(
                    f"{prefix}-",
                    "passive",
                    hn[len(prefix):],
                    "verb with the t-/tä- prefix; grammar attests a passive "
                    "t- stem, but t- is also person and reflexive/reciprocal",
                )
                break
        for prefix in ("as", "a"):
            if (
                hn.startswith(prefix)
                and len(hn) > len(prefix) + 2
                and hn[len(prefix)] != " "
            ):
                add(
                    f"{prefix}-",
                    "causative",
                    hn[len(prefix):],
                    "verb with the a-/as- prefix; Harari causatives are "
                    "a-prefixed, but not every a- verb is causative",
                )
                break
        if hn.startswith("ma") and len(hn) > 3 and hn[2] != " ":
            add(
                "ma-",
                "verbal_noun",
                hn[2:],
                "word with the mä- prefix; mä- forms verbal nouns but "
                "also instrument and place nouns",
            )
    if len(hn) >= 4:
        half = len(hn) // 2
        if hn[:half] == hn[half : half * 2]:
            add(
                "reduplication",
                "other",
                hn[half:],
                "the first syllable is repeated (reduplicated form)",
            )
        elif hn[:2] == hn[2:4]:
            add(
                "reduplication",
                "other",
                hn[2:],
                "the first two letters are repeated (reduplicated form)",
            )
    return hits


def shape_evidence(entry: dict, index: BaseIndex) -> list[Evidence]:
    """Shape hits as weak evidence; a shape never decides a link alone.

    ``-t`` is left out on purpose.  It is the weak half of the grammar's
    ``-it / -t`` marker and the corpus is full of non-feminine nouns and verbs
    in ``-t`` (``ḥarat`` "four", ``narti`` "she was"), so it contributes only to
    the counter-example report, never to a decision.
    """
    return [
        Evidence(
            kind="shape",
            relation=hit["relation"],
            base_headword=hit["base_headword"],
            detail=hit["detail"],
            strength=1,
        )
        for hit in _shape_rules(entry, index)
        if hit["rule"] != "-t"
    ]


def build_derived_map(entries: list[dict]) -> dict[str, list[dict]]:
    """Reverse index: normalized form -> entries that list it as derived."""
    out: dict[str, list[dict]] = defaultdict(list)
    for parent in entries:
        for item in parent.get("derived_forms") or []:
            form = (item.get("form") or "").strip()
            if not form:
                continue
            out[normalize(form)].append(
                {
                    "parent_headword": parent.get("headword") or "",
                    "parent_id": parent.get("id"),
                    "type": item.get("type"),
                    "definition": item.get("definition") or "",
                    "raw_form": form,
                }
            )
    return out


def _relation_from_text(text: str) -> str | None:
    low = (text or "").lower()
    if re.search(r"\bplural\b|\bpl\.", low):
        return "plural"
    if re.search(r"\bfeminine\b|\bfem\.|\bfemale\b", low):
        return "feminine"
    if "causative" in low or low.startswith("cause ") or low.startswith("make "):
        return "causative"
    if "passive" in low:
        return "passive"
    if "diminutive" in low:
        return "diminutive"
    if "verbal noun" in low:
        return "verbal_noun"
    if "variant" in low or "metathes" in low:
        return "variant"
    return None


def _relation_from_shape(form: str, base: str) -> str:
    """Name a relation from how ``form`` is built on ``base`` (best effort)."""
    f, b = normalize(form), normalize(base)
    if f.startswith(b):
        suffix = f[len(b):]
        if suffix == "it":
            return "feminine"
        if suffix in ("ac", "yac"):
            return "plural"
    if f.startswith("ta") and f[2:] == b:
        return "passive"
    if f.startswith("t") and f[1:] == b:
        return "passive"
    if f.startswith("a") and f[1:] == b:
        return "causative"
    if f.startswith("ma") and f[2:] == b:
        return "verbal_noun"
    return "other"


def _derived_relation(item: dict, subject_headword: str) -> tuple[str, bool]:
    """Relation for one derived_forms listing and whether it is explicit."""
    typed = TYPE_RELATION.get(item.get("type") or "")
    if typed:
        return typed, True
    from_text = _relation_from_text(item.get("definition") or "")
    if from_text:
        return from_text, True
    if item.get("type") in (None, "", "form"):
        return _relation_from_shape(
            subject_headword, item.get("parent_headword") or ""
        ), False
    return "other", False


def derived_evidence(
    entry: dict, derived_map: dict[str, list[dict]]
) -> list[Evidence]:
    """Evidence that a parent entry explicitly lists this entry as a form."""
    headword = entry.get("headword") or ""
    key = normalize(headword)
    out: list[Evidence] = []
    for item in derived_map.get(key, []):
        parent = item["parent_headword"]
        if normalize(parent) == key:
            continue  # a parent listing itself is not a base
        relation, explicit = _derived_relation(item, headword)
        definition = item["definition"]
        detail = (
            f"listed as a derived form under {parent!r}"
            + (f" (type {item['type']!r})" if item.get("type") else "")
            + (f": {definition}" if definition else "")
        )
        # A multiword form with no named relation is a phrase/compound, not an
        # inflected word: keep it as weak evidence instead of a lemma link.
        multiword = len(headword.split()) > 1
        strength = 3 if explicit else (1 if multiword else 2)
        out.append(
            Evidence(
                kind="derived_form",
                relation=relation,
                base_headword=parent,
                detail=detail,
                strength=strength,
            )
        )
    return out


def reference_evidence(entry: dict, index: BaseIndex) -> list[Evidence]:
    """Cross-references that point at a real lexeme (supporting evidence only).

    A ``see`` reference is not a claim that the entry is derived from the
    target, so it can only confirm a base that the shape already suggests.
    """
    out: list[Evidence] = []
    for ref in entry.get("cross_references") or []:
        target = (ref.get("target") or "").strip()
        key = index.lookup(target)
        if key is None:
            continue
        out.append(
            Evidence(
                kind="reference",
                relation="other",
                base_headword=index.display(key),
                detail=f"cross-reference {target!r} resolves to lexeme {key!r}",
                strength=1,
            )
        )
    return out


def build_grammar_index(grammar: dict) -> dict[str, list[dict]]:
    """Normalized form -> grammar records, for the sections that name forms."""
    out: dict[str, list[dict]] = defaultdict(list)
    for section in ("nouns", "verbs", "pronouns", "honorifics"):
        for record in grammar.get(section) or []:
            form = (record.get("form") or "").split(" (also")[0].strip()
            # '-it / -t' is a morpheme, not a word; it must not match an entry.
            if not form or form.startswith("-") or "/" in form:
                continue
            out[normalize(form)].append({**record, "_section": section})
    return out


def grammar_evidence(
    entry: dict, grammar_index: dict[str, list[dict]]
) -> tuple[list[Evidence], dict[str, str]]:
    """Direct lemma statements and feature confirmations from the grammar.

    The feature map (``feminine``/``plural``) does not name a base; it can only
    confirm a shape candidate with the same relation.
    """
    out: list[Evidence] = []
    features: dict[str, str] = {}
    for record in grammar_index.get(normalize(entry.get("headword") or ""), []):
        section = record["_section"]
        where = ", ".join(
            x
            for x in (
                (record.get("evidence") or {}).get("source"),
                (record.get("evidence") or {}).get("locator"),
            )
            if x
        )
        lemma = record.get("lemma")
        if lemma:
            base = re.split(r"[\s']", lemma.strip())[0]
            out.append(
                Evidence(
                    kind="grammar",
                    relation="other",
                    base_headword=base,
                    detail=(
                        f"grammar_reference[{section}] attests "
                        f"{record.get('form')!r} as a form of {lemma!r}"
                        + (f" ({where})" if where else "")
                    ),
                    strength=3,
                )
            )
        # Gender/number agreement on a verb is not lexical, so only nouns,
        # pronouns and honorifics can confirm a noun feature here.
        if section in ("nouns", "pronouns", "honorifics"):
            if (record.get("gender") or "").lower().startswith("f"):
                features["feminine"] = (
                    f"grammar_reference[{section}] marks "
                    f"{record.get('form')!r} feminine"
                )
            if (record.get("number") or "").lower() == "pl":
                features["plural"] = (
                    f"grammar_reference[{section}] marks "
                    f"{record.get('form')!r} plural"
                )
    return out, features


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------


def _relation_totals(evidence: list[Evidence]) -> dict[str, int]:
    totals: dict[str, int] = Counter()
    for item in evidence:
        weight = item.strength
        # An untyped derived form says "related", not which relation; it must
        # not outvote a specific relation that the shape or gloss names.
        if item.kind == "derived_form" and item.relation == "other":
            weight = max(1, weight - 1)
        totals[item.relation] += weight
    return dict(totals)


def _choose_relation(evidence: list[Evidence]) -> str:
    totals = _relation_totals(evidence)
    other = totals.get("other", 0)
    specific = [(w, r) for r, w in totals.items() if r != "other"]
    if not specific:
        return "other"
    weight, relation = max(specific, key=lambda x: (x[0], -RELATIONS.index(x[1])))
    # A vague "other" wins ties: the sources did not name a relation, so the
    # shape must not promote one on equal footing.
    return relation if weight > other else "other"


def _confidence(evidence: list[Evidence], score: float) -> str:
    kinds = {item.kind for item in evidence}
    best = max(item.strength for item in evidence)
    if any(
        item.kind == "derived_form" and item.strength == 3 for item in evidence
    ):
        return "high"
    if any(
        item.kind in ("gloss", "grammar") and item.strength == 3
        for item in evidence
    ) and (len(kinds) >= 2 or score >= 3):
        return "high"
    if best >= 2:
        return "medium"
    return "low"


def decide(
    entry: dict,
    index: BaseIndex,
    derived_map: dict[str, list[dict]] | None = None,
    grammar_index: dict[str, list[dict]] | None = None,
) -> Decision:
    """Decide one entry's base, or record why it stays unlinked."""
    headword = entry.get("headword") or ""
    entry_id = entry.get("id") or ""
    subject_key = normalize(headword)
    decision = Decision(entry_id=entry_id, headword=headword, status="unlinked")

    if not subject_key:
        decision.reason = "headword normalizes to nothing"
        return decision

    evidence: list[Evidence] = []
    evidence += gloss_evidence(entry)
    if derived_map:
        evidence += derived_evidence(entry, derived_map)
    if index:
        evidence += shape_evidence(entry, index)
        evidence += reference_evidence(entry, index)

    features: dict[str, str] = {}
    if grammar_index:
        grammar_ev, features = grammar_evidence(entry, grammar_index)
        evidence += grammar_ev

    # A feature confirmed by the grammar upgrades the matching shape hit: the
    # suffix now has independent support instead of being assumed.
    for relation, detail in features.items():
        for item in evidence:
            if item.kind == "shape" and item.relation == relation:
                evidence.append(
                    Evidence(
                        kind="grammar_feature",
                        relation=relation,
                        base_headword=item.base_headword,
                        detail=detail,
                        strength=2,
                    )
                )

    # Group by the real lexeme the evidence points at.
    candidates: dict[str, list[Evidence]] = defaultdict(list)
    rejected: list[dict] = []
    for item in evidence:
        key = index.lookup(item.base_headword) if index else None
        if key is None:
            rejected.append(
                {
                    "base": item.base_headword,
                    "relation": item.relation,
                    "detail": item.detail,
                }
            )
            continue
        if key == subject_key:
            continue
        candidates[key].append(item)

    if not candidates:
        if rejected:
            decision.reason = (
                "evidence names a base that is not a lexeme: "
                + ", ".join(sorted({r['base'] for r in rejected})[:5])
            )
        elif evidence:
            decision.reason = (
                "shape only ("
                + ", ".join(sorted({e.relation for e in evidence}))
                + "); suffix rules have counter-examples and never decide alone"
            )
        else:
            decision.reason = "no derived/inflected shape, gloss or reference"
        return decision

    scored: list[dict] = []
    for key, items in candidates.items():
        kinds = {item.kind for item in items}
        best = max(item.strength for item in items)
        score = best + 0.5 * (len(kinds) - 1)
        decisive = any(item.strength >= 2 for item in items)
        scored.append(
            {
                "base_key": key,
                "base_headword": index.display(key),
                "relation": _choose_relation(items),
                "score": round(score, 2),
                "decisive": decisive,
                "evidence": items,
            }
        )
    scored.sort(key=lambda c: (-c["score"], c["base_headword"]))

    decisive = [c for c in scored if c["decisive"]]
    if not decisive:
        kinds = {item.kind for item in evidence}
        if kinds <= {"reference"}:
            decision.reason = (
                "cross-reference only; a see-reference does not assert that "
                "the entry is derived from the target"
            )
        elif "shape" in kinds:
            decision.reason = (
                "shape only ("
                + ", ".join(sorted({e.relation for e in evidence if e.kind == "shape"}))
                + "); suffix rules have counter-examples and never decide alone"
            )
        else:
            decision.reason = (
                "only weak evidence; no gloss, grammar or explicit "
                "derived-form statement agrees"
            )
        decision.candidates = [_candidate_view(c) for c in scored[:3]]
        return decision

    top = decisive[0]
    rivals = [c for c in decisive[1:] if c["score"] == top["score"]]
    if rivals:
        decision.status = "ambiguous"
        decision.candidates = [_candidate_view(c) for c in [top, *rivals]]
        decision.reason = (
            "several bases fit equally well; not choosing one by alphabet"
        )
        return decision

    items = top["evidence"]
    decision.status = "linked"
    decision.base_headword = top["base_headword"]
    decision.base_id = top["base_key"]
    decision.relation = top["relation"]
    decision.confidence = _confidence(items, top["score"])
    decision.evidence = "; ".join(
        f"{item.kind}: {item.detail}" for item in sorted(
            items, key=lambda i: (-i.strength, i.kind, i.detail)
        )
    )
    return decision


def _candidate_view(candidate: dict) -> dict:
    return {
        "base_headword": candidate["base_headword"],
        "base_id": candidate["base_key"],
        "relation": candidate["relation"],
        "score": candidate["score"],
        "why": "; ".join(
            f"{item.kind}: {item.detail}" for item in candidate["evidence"]
        ),
    }


# ---------------------------------------------------------------------------
# Dangling forms from the reference resolver
# ---------------------------------------------------------------------------


def _dangling_base(target: dict) -> tuple[str | None, list[str]]:
    """Base named by one dangling target and every competing owner.

    A resolved target names one headword.  An absent derived form is owned by
    the entries that list it; if they are different lexemes the choice is
    ambiguous rather than the first owner.
    """
    if target.get("decision") == "resolved" and target.get("headword"):
        return target["headword"], [target["headword"]]
    owners: list[str] = []
    for ref in target.get("references") or []:
        if ref.get("edge_type") != "derived_form":
            continue
        owner = (ref.get("entry") or "").strip()
        if owner and owner not in owners:
            owners.append(owner)
    if len(owners) == 1:
        return owners[0], owners
    return None, owners


def dangling_decisions(
    targets: list[dict],
    entries: list[dict],
    index: BaseIndex,
    derived_map: dict[str, list[dict]],
) -> list[Decision]:
    """Lemmatize the dangling forms too, keyed by their graph node id.

    They are not dataset entries, so ``entry_id`` is the graph's own id
    (``dangling:<raw>``); the base is still only a real lexeme.
    """
    by_headword = {normalize(e.get("headword") or ""): e for e in entries}
    out: list[Decision] = []
    for target in targets:
        # Only forms the resolver actually called derived/inflected (or that it
        # resolved to a lexeme) belong in a lemmatization pass; OCR fragments
        # and citations do not.
        likely = target.get("likely")
        is_derived = isinstance(likely, str) and likely.startswith(
            "derived/inflected form"
        )
        if target.get("decision") != "resolved" and not is_derived:
            continue
        raw = target.get("raw") or ""
        base, owners = _dangling_base(target)
        subject_id = f"dangling:{raw}"
        decision = Decision(entry_id=subject_id, headword=raw, status="unlinked")
        if not raw.strip():
            decision.reason = "empty form"
            out.append(decision)
            continue
        if len(raw.split()) > 1:
            decision.reason = "multiword phrase, not an inflected word form"
            out.append(decision)
            continue
        if base is None and owners:
            # Several raw owner spellings can still be one lexeme; only a real
            # disagreement between lexemes is ambiguous.
            owner_keys = {index.lookup(owner) for owner in owners}
            owner_keys.discard(None)
            if len(owner_keys) == 1:
                base = index.display(next(iter(owner_keys)))
        if base is None:
            if len(owners) > 1:
                keys = []
                for owner in owners:
                    key = index.lookup(owner)
                    if key:
                        keys.append(
                            {
                                "base_headword": index.display(key),
                                "base_id": key,
                                "relation": "other",
                                "score": 2.0,
                                "why": f"listed as a derived form under {owner!r}",
                            }
                        )
                if len({c["base_id"] for c in keys}) > 1:
                    decision.status = "ambiguous"
                    decision.candidates = keys
                    decision.reason = (
                        "the form is listed under several different lexemes"
                    )
                else:
                    decision.reason = "no derived-form owner that is a lexeme"
            else:
                decision.reason = "no resolved base and no derived-form owner"
            out.append(decision)
            continue

        key = index.lookup(base)
        if key is None:
            decision.reason = f"base {base!r} is not a lexeme"
            out.append(decision)
            continue
        if key == normalize(raw):
            decision.reason = "base equals the form itself"
            out.append(decision)
            continue

        # Evidence: the resolver's decision, plus the parent's own type when
        # the form is listed as a derived form.
        evidence: list[Evidence] = []
        if target.get("decision") == "resolved":
            candidates = target.get("candidates") or []
            exact = bool(candidates) and candidates[0].get("method") == "canon_exact"
            # '(a)bōʾara' is the same word as 'bōʾara' with optional material
            # in parentheses, so a loose form that equals the base is a
            # variant, not a new derivation.
            raw_loose = {normalize(f) for f in _loose_forms(raw)}
            relation = (
                "variant" if normalize(base) in raw_loose else "other"
            )
            evidence.append(
                Evidence(
                    kind="resolved_reference",
                    relation=relation,
                    base_headword=base,
                    detail=(
                        f"dangling reference {raw!r} resolved to {base!r} "
                        f"({target.get('confidence')} confidence)"
                    ),
                    strength=3 if exact else 2,
                )
            )
        for owner in owners:
            owner_entry = by_headword.get(normalize(owner))
            if not owner_entry:
                continue
            for item in derived_map.get(normalize(raw), []):
                if normalize(item["parent_headword"]) != normalize(owner):
                    continue
                relation, explicit = _derived_relation(item, raw)
                evidence.append(
                    Evidence(
                        kind="derived_form",
                        relation=relation,
                        base_headword=owner,
                        detail=(
                            f"listed as a derived form under {owner!r}"
                            + (f" (type {item['type']!r})" if item.get("type") else "")
                            + (f": {item['definition']}" if item.get("definition") else "")
                        ),
                        strength=3 if explicit else 2,
                    )
                )
        if not evidence:
            # A cross-reference owner is still a statement that the form
            # belongs to that entry, but it is weak.
            evidence.append(
                Evidence(
                    kind="reference",
                    relation="other",
                    base_headword=base,
                    detail=f"reference owner {base!r}",
                    strength=1,
                )
            )
        items = evidence
        decision.status = "linked"
        decision.base_headword = index.display(key)
        decision.base_id = key
        decision.relation = _choose_relation(items)
        decision.confidence = _confidence(items, max(e.strength for e in items))
        decision.evidence = "; ".join(
            f"{item.kind}: {item.detail}" for item in items
        )
        out.append(decision)
    return out


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _shape_report(
    entries: list[dict],
    index: BaseIndex,
    linked: dict[str, Decision],
) -> list[dict]:
    """Per-rule accepted/rejected counts with rejected examples.

    The rejected examples are the counter-examples the suffix/prefix rules have
    to live with: a base exists, but the entry's decided link (if any) is not
    that base with that relation.
    """
    stats: dict[str, dict] = {}
    for entry in entries:
        decided = linked.get(entry.get("id") or "")
        for hit in _shape_rules(entry, index):
            rule = stats.setdefault(
                hit["rule"],
                {
                    "rule": hit["rule"],
                    "relation": hit["relation"],
                    "base_exists": 0,
                    "accepted": 0,
                    "rejected": 0,
                    "rejected_examples": [],
                },
            )
            rule["base_exists"] += 1
            ok = (
                decided is not None
                and decided.status == "linked"
                and decided.base_id == hit["base_key"]
                and decided.relation == hit["relation"]
            )
            if ok:
                rule["accepted"] += 1
            else:
                rule["rejected"] += 1
                if len(rule["rejected_examples"]) < 8:
                    glosses = _definitions(entry)
                    rule["rejected_examples"].append(
                        {
                            "headword": entry.get("headword"),
                            "candidate_base": hit["base_headword"],
                            "base_gloss": (
                                (index.lexemes.get(hit["base_key"]) or {})
                                .get("senses", [{}])[0]
                                .get("canonical_gloss", "")
                            ),
                            "entry_gloss": glosses[0][:80] if glosses else "",
                        }
                    )
    return sorted(stats.values(), key=lambda r: r["rule"])


def build(
    entries: list[dict],
    lexemes: dict,
    dangling: list[dict] | None = None,
    grammar: dict | None = None,
) -> tuple[list[Decision], dict]:
    """Run the whole pass and return every decision plus the report."""
    index = BaseIndex(lexemes)
    derived_map = build_derived_map(entries)
    grammar_index = build_grammar_index(grammar or {})

    decisions = [
        decide(entry, index, derived_map, grammar_index) for entry in entries
    ]
    dangling = dangling or []
    dangling_decisions_list = dangling_decisions(
        dangling, entries, index, derived_map
    )
    decisions.extend(dangling_decisions_list)

    linked = {d.entry_id: d for d in decisions if d.status == "linked"}
    ambiguous = [d for d in decisions if d.status == "ambiguous"]
    unlinked = [d for d in decisions if d.status == "unlinked"]

    entry_decisions = [d for d in decisions if not d.entry_id.startswith("dangling:")]
    dangling_only = [d for d in decisions if d.entry_id.startswith("dangling:")]

    def counts(subset: list[Decision]) -> dict:
        return {
            "total": len(subset),
            "linked": sum(1 for d in subset if d.status == "linked"),
            "ambiguous": sum(1 for d in subset if d.status == "ambiguous"),
            "unlinked": sum(1 for d in subset if d.status == "unlinked"),
        }

    report = {
        "schema_version": 1,
        "generated_by": "harari_ctx.lemma",
        "relation_definitions": {
            "plural": "plural of a singular base (-āč/-yāč attested by the grammar)",
            "feminine": "feminine counterpart (-it attested as a marker, not a rule)",
            "causative": "causative of a verb (a-/as- or an explicit dataset type)",
            "passive": "passive/reflexive of a verb (t-/tä- or explicit type)",
            "diminutive": "diminutive of a base",
            "verbal_noun": "verbal noun (mä- or explicit type)",
            "variant": "spelling/notation variant or metathesis of the same lexeme",
            "other": "derived form whose relation the sources do not name",
        },
        "counts": {
            "entries": len(entries),
            "decisions": len(decisions),
            "links": len(linked),
            "by_relation": dict(Counter(d.relation for d in linked.values())),
            "by_confidence": dict(Counter(d.confidence for d in linked.values())),
            "ambiguous": len(ambiguous),
            "unlinked": len(unlinked),
            "entry_decisions": counts(entry_decisions),
            "dangling_forms": counts(dangling_only),
        },
        "shape_rules": _shape_report(entries, index, linked),
        "ambiguous": [
            {
                "entry_id": d.entry_id,
                "headword": d.headword,
                "candidates": d.candidates,
                "why": d.reason,
            }
            for d in ambiguous
        ],
        "unlinked": [
            {
                "entry_id": d.entry_id,
                "headword": d.headword,
                "reason": d.reason,
                "candidates": d.candidates,
            }
            for d in unlinked
            if d.reason
            and not d.reason.startswith("no derived/inflected shape")
            and not d.reason.startswith("cross-reference only")
        ],
        "notes": [
            "base_id is the lexicon_v1 key (the normalized headword), the "
            "schema's identity for a lexeme.",
            "entry_id is a dataset entry id; for dangling forms, which are not "
            "dataset entries, it is the etymology graph node id 'dangling:<raw>'.",
            "shape rules never decide a link alone: -t/-it/-āč/-t-/-a-/-mä- have "
            "counter-examples, listed under shape_rules.rejected_examples.",
        ],
    }
    return decisions, report


def write_outputs(
    decisions: list[Decision],
    report: dict,
    links_path: str | Path = DEFAULT_LINKS,
    report_path: str | Path = DEFAULT_REPORT,
) -> None:
    links = Path(links_path)
    links.parent.mkdir(parents=True, exist_ok=True)
    with links.open("w", encoding="utf-8") as handle:
        for decision in decisions:
            if decision.status != "linked":
                continue
            handle.write(
                json.dumps(decision.link_record(), ensure_ascii=False) + "\n"
            )
    out = Path(report_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.lemma")
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help="dataset.slim.json")
    parser.add_argument("--lexicon", default=str(DEFAULT_LEXICON))
    parser.add_argument("--dangling", default=str(DEFAULT_DANGLING))
    parser.add_argument("--grammar", default=str(DEFAULT_GRAMMAR))
    parser.add_argument("--links", default=str(DEFAULT_LINKS))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    decisions, report = build(
        load_dataset(args.dataset),
        load_lexemes(args.lexicon),
        load_dangling(args.dangling),
        load_grammar(args.grammar),
    )
    write_outputs(decisions, report, args.links, args.report)

    counts = report["counts"]
    print(
        f"links={counts['links']} "
        f"ambiguous={counts['ambiguous']} unlinked={counts['unlinked']}"
    )
    print("by relation:", counts["by_relation"])
    print("by confidence:", counts["by_confidence"])
    print("dangling forms:", counts["dangling_forms"])
    print(f"wrote {args.links} and {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
