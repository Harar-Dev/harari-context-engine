"""Resumable morphology annotation pass (GRANDPLAN Phase 3).

The pass reads the merged dataset and the machine-readable grammar reference and
emits one structured record per entry::

    {"id", "headword", "pos", "gender", "number", "register", "tam",
     "evidence", "confidence"}

Only fields that are actually evidenced are filled.  Four kinds of evidence are
used, each tagged in the ``evidence`` string:

* ``grammar_reference`` - the headword is an attested paradigm cell in
  ``results/grammar_reference.json`` (the strongest evidence),
* ``gloss_label``      - an explicit metalinguistic label in a definition,
  e.g. ``(fem.)``, ``(pl.)``, ``(polite)``, ``(imperative)``,
* ``gloss_subject``    - a definition that is a finite clause with a subject
  pronoun, e.g. ``she approaches``,
* ``form_suffix``      - a productive affix on the headword (``-it`` feminine,
  ``-āč`` plural), citing the grammar's own suffix records,
* ``related_entry``    - a counterpart entry in the dataset (``gidir`` /
  ``gidirit``, ``dukan`` / ``dukanach``),
* ``usage_note``       - an editorial usage note that is itself a label
  (``feminine form``).

Entries the dataset leaves unmarked join a slice only when an explicit
parenthetical gloss label (``(n.)``, ``(adj.)`` ...) or a ``plural of X``
statement puts them in it; a bare English gloss is never enough.

A field with conflicting evidence of equal confidence is deliberately left
``null`` and the conflict is written into the evidence string, never silently
resolved.

Progress is kept in ``results/morph_state.json`` (``processed_ids``,
``next_letter``) and records are appended to ``results/morph_annotations.jsonl``;
earlier records are never rewritten.
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from .normalize import normalize

DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_GRAMMAR = "results/grammar_reference.json"
DEFAULT_OUT = "results"

FIELDS = ("gender", "number", "register", "tam")
FIELD_VALUES = {
    "gender": ("masc", "fem"),
    "number": ("sg", "pl"),
    "register": ("plain", "polite", "honorific"),
    "tam": ("perfect", "imperfect", "jussive", "imperative", "converb"),
}
_CONF_RANK = {"low": 0, "medium": 1, "high": 2}

_GENDER_MAP = {
    "m": "masc", "masc": "masc", "masculine": "masc", "male": "masc",
    "f": "fem", "fem": "fem", "feminine": "fem", "female": "fem",
}
_NUMBER_MAP = {
    "sg": "sg", "singular": "sg", "pl": "pl", "plural": "pl",
}
_REGISTER_MAP = {
    "polite": "polite", "polite/deferential": "polite",
    "deferential": "polite", "honorific": "honorific",
    # 'respectful' is how the grammar labels address terms for elders and
    # saints; the annotation vocabulary folds it into 'honorific'.
    "respectful": "honorific",
}

# Grammar sections only apply to compatible parts of speech.  The grammar
# files plural pronoun forms (ənñāč, axāxāč) under 'nouns', so pronouns are
# allowed to see that section as well.
_SECTION_POS = {
    "verbs": {"verb", None},
    "pronouns": {"pronoun", None},
    "nouns": {"noun", "adjective", "pronoun", None},
    "honorifics": None,  # any part of speech
}


# --------------------------------------------------------------------------
# small helpers


def _pos(entry: dict) -> str | None:
    p = entry.get("part_of_speech")
    return p if p else None


def _pos_key(entry: dict) -> str:
    return (_pos(entry) or "").lower()


def _definitions(entry: dict) -> list[str]:
    out = []
    for sense in entry.get("senses") or []:
        d = (sense.get("definition") or "").strip()
        if d:
            out.append(d)
    return out


def _initial_letter(entry: dict) -> str:
    h = normalize(entry.get("headword") or "")
    return h[:1].upper() if h else "#"


def _strip_quotes(s: str) -> str:
    return s.strip().lstrip("'‘\"“").strip()


@dataclass
class Candidate:
    value: str
    confidence: str
    evidence: str


@dataclass
class FieldResult:
    value: str | None
    confidence: str
    evidence: str


def _merge_candidates(cands: list[Candidate]) -> FieldResult | None:
    """Resolve candidates for one field without guessing.

    Highest confidence wins.  If the highest confidence is shared by two
    different values the field is left null and the conflict is recorded.
    """
    if not cands:
        return None
    top = max(_CONF_RANK[c.confidence] for c in cands)
    top_cands = [c for c in cands if _CONF_RANK[c.confidence] == top]
    values = {c.value for c in top_cands}
    evidence = " / ".join(dict.fromkeys(c.evidence for c in cands))
    if len(values) > 1:
        return FieldResult(
            None, "low", evidence + " [conflict: " + ", ".join(sorted(values)) + "]"
        )
    best = top_cands[0]
    return FieldResult(best.value, best.confidence, evidence)


# --------------------------------------------------------------------------
# context: the whole dataset + the grammar reference in view


class MorphContext:
    """Whole-dataset indexes so every annotation is made globally consistent."""

    def __init__(self, entries: list[dict], grammar: dict):
        self.entries = entries
        self.by_norm: dict[str, list[dict]] = defaultdict(list)
        for e in entries:
            self.by_norm[normalize(e.get("headword") or "")].append(e)
        self.grammar: dict[str, list[dict]] = defaultdict(list)
        self.grammar_records: list[dict] = []
        for section in ("pronouns", "verbs", "nouns", "honorifics"):
            for rec in grammar.get(section) or []:
                rec = dict(rec)
                rec["_section"] = section
                self.grammar_records.append(rec)
                key = normalize(_grammar_form(rec.get("form") or ""))
                if key:
                    self.grammar[key].append(rec)

    def has(self, word: str) -> bool:
        return normalize(word) in self.by_norm

    def variants(self, word: str) -> list[dict]:
        return self.by_norm.get(normalize(word), [])

    def morpheme_record(self, section: str, category: str,
                        prefix: str | None = None) -> dict | None:
        for rec in self.grammar_records:
            if rec["_section"] != section or rec.get("category") != category:
                continue
            form = rec.get("form") or ""
            if prefix is None or form.startswith(prefix):
                return rec
        return None


def _grammar_form(form: str) -> str:
    """'enach (also inach)' -> 'enach'; '-it / -t' -> '' (not a word)."""
    form = form.split(" (also")[0].strip()
    if form.startswith("-") or "/" in form:
        return ""
    return form


def _grammar_evidence(rec: dict) -> str:
    ev = rec.get("evidence") or {}
    src = ev.get("source") or ""
    loc = ev.get("locator") or ""
    where = ", ".join(x for x in (src, loc) if x)
    return (
        f"grammar_reference[{rec['_section']}] '{rec.get('form')}' = "
        f"'{rec.get('gloss')}'" + (f" ({where})" if where else "")
    )


def _suffix_evidence(ctx: MorphContext, section: str, category: str,
                    prefix: str) -> str:
    rec = ctx.morpheme_record(section, category, prefix)
    if rec is None:
        rec = ctx.morpheme_record(section, category)
    if rec is None:
        return f"grammar_reference[{section}] {category}"
    return _grammar_evidence(rec)


# --------------------------------------------------------------------------
# evidence rules


def _tam_from_text(text: str) -> str | None:
    t = text.lower()
    for name in ("imperfect", "perfect", "jussive", "imperative", "converb"):
        if name in t:
            return name
    return None


def _grammar_candidates(entry: dict, ctx: MorphContext) -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = defaultdict(list)
    pos = _pos_key(entry)
    for rec in ctx.grammar.get(normalize(entry.get("headword") or ""), []):
        allowed = _SECTION_POS.get(rec["_section"])
        if allowed is not None and pos not in allowed:
            continue
        conf = rec.get("confidence") or "medium"
        ev = _grammar_evidence(rec)
        g = _GENDER_MAP.get((rec.get("gender") or "").lower())
        if g:
            out["gender"].append(Candidate(g, conf, ev))
        n = _NUMBER_MAP.get((rec.get("number") or "").lower())
        if n is None and rec["_section"] == "nouns":
            # plural-lexical / plural-suffix records often omit the 'number'
            # key; their category is the grammar's own statement of number.
            if "plural" in (rec.get("category") or "").lower():
                n = "pl"
        if n:
            out["number"].append(Candidate(n, conf, ev))
        r = _REGISTER_MAP.get((rec.get("register") or "").lower())
        if r:
            out["register"].append(Candidate(r, conf, ev))
        tam = _tam_from_text(rec.get("category") or "")
        if tam is None:
            tam = _tam_from_text(rec.get("gloss") or "")
        if tam:
            out["tam"].append(Candidate(tam, conf, ev))
    return out


_LABEL_GENDER = {"f": "fem", "fem": "fem", "feminine": "fem", "female": "fem",
                 "m": "masc", "masc": "masc", "masculine": "masc", "male": "masc"}
_LABEL_NUMBER = {"sg": "sg", "singular": "sg", "pl": "pl", "plural": "pl"}


def _gloss_label_candidates(entry: dict, ctx: MorphContext) -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = defaultdict(list)
    for definition in _definitions(entry):
        # A label must be a free-standing parenthetical, not something glued to
        # a word (e.g. the cognate citation "gäbba(m)" is not a gender label).
        for raw in re.findall(r"(?:(?<=\s)|^)\(([^)]*)\)", definition):
            label = raw.strip().lower().strip(".").strip()
            ev = f"gloss_label: '({raw.strip()})' in definition '{definition[:70]}'"
            if label in _LABEL_GENDER:
                out["gender"].append(Candidate(_LABEL_GENDER[label], "medium", ev))
            if label in _LABEL_NUMBER:
                out["number"].append(Candidate(_LABEL_NUMBER[label], "medium", ev))
            if "polite" in label or "deferential" in label:
                out["register"].append(Candidate("polite", "medium", ev))
            elif "honorific" in label or "respectful" in label:
                out["register"].append(Candidate("honorific", "medium", ev))
            tam = _tam_from_text(label)
            if tam:
                out["tam"].append(Candidate(tam, "medium", ev))
    return out


_SUBJECT_RE = re.compile(r"^(he|she|they|we|you|i)\b", re.IGNORECASE)


def _gloss_subject_candidates(entry: dict, ctx: MorphContext) -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = defaultdict(list)
    # Subject agreement in an English gloss only reports morphology for a verb
    # ("he broke" = 3m sg).  A noun glossed "he is a teacher" says nothing
    # about the noun's gender, so declared non-verbs are skipped.
    if _pos_key(entry) and not _pos_key(entry).startswith("verb"):
        return out
    for definition in _definitions(entry):
        for segment in re.split(r"\s*;\s*", definition):
            seg = _strip_quotes(segment)
            m = _SUBJECT_RE.match(seg)
            if not m or "lit." in seg.lower():
                continue
            if re.match(r"^(he|she|they|we|you|i)\s+(who|which|that)\b",
                        seg, re.IGNORECASE):
                continue  # relative clause ("he who carries"), not agreement
            pronoun = m.group(1).lower()
            ev = f"gloss_subject: '{seg[:80]}'"
            if pronoun == "he":
                out["gender"].append(Candidate("masc", "medium", ev))
                out["number"].append(Candidate("sg", "medium", ev))
            elif pronoun == "she":
                out["gender"].append(Candidate("fem", "medium", ev))
                out["number"].append(Candidate("sg", "medium", ev))
            elif pronoun == "i":
                out["number"].append(Candidate("sg", "medium", ev))
            elif pronoun in ("they", "we"):
                out["number"].append(Candidate("pl", "medium", ev))
            # 'you' is ambiguous for number in English; leave it alone.
            low = seg.lower()
            tam = None
            if re.search(r"\b(is|are)\b\s+\w+ing\b", low):
                tam = "imperfect"
            elif re.search(r"\bwas|were\b", low):
                tam = "perfect"
            elif re.match(r"let\b", low):
                tam = "jussive"
            if tam:
                out["tam"].append(Candidate(tam, "medium", ev))
        if re.match(r"^having\b", _strip_quotes(definition), re.IGNORECASE):
            out["tam"].append(Candidate(
                "converb", "medium",
                f"gloss_subject: '{definition[:80]}' (converb gloss)"))

    # Explicit 'plural of' / 'pl. of' statements.
    for definition in _definitions(entry):
        if re.search(r"\b(plural of|pl\. of)\b", definition, re.IGNORECASE):
            out["number"].append(Candidate(
                "pl", "medium", f"gloss_label: '{definition[:70]}' says plural"))
    return out


def _form_suffix_candidates(entry: dict, ctx: MorphContext) -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = defaultdict(list)
    pos = _pos_key(entry)
    if pos.startswith("verb"):
        return out
    h = entry.get("headword") or ""
    low = h.lower()

    # Feminine -it / -t (grammar section 3.1).
    if low.endswith("it") and len(h) > 3:
        ev = _suffix_evidence(ctx, "nouns", "gender-suffix", "-it")
        out["gender"].append(Candidate(
            "fem", "medium", f"form_suffix: headword ends in -it; {ev}"))
        base = h[:-2]
        if ctx.has(base):
            other = ctx.variants(base)[0].get("headword")
            out["gender"].append(Candidate(
                "fem", "medium",
                f"related_entry: base '{other}' is a separate entry"))
    if ctx.has(h + "it"):
        other = ctx.variants(h + "it")[0].get("headword")
        out["gender"].append(Candidate(
            "masc", "medium",
            f"related_entry: feminine counterpart '{other}' carries -it"))

    # Productive plural -āč / -yāč, including the ASCII transcription -ach.
    for suffix, prefix in (("yāč", "-yāč"), ("yach", "-yāč"),
                           ("āč", "-āč"), ("ach", "-āč")):
        if low.endswith(suffix.lower()):
            ev = _suffix_evidence(ctx, "nouns", "plural-suffix", prefix)
            base = h[: -len(suffix)]
            extra = ""
            if ctx.has(base):
                extra = f"; singular '{ctx.variants(base)[0].get('headword')}' exists"
            out["number"].append(Candidate(
                "pl", "medium", f"form_suffix: headword ends in {suffix}; {ev}{extra}"))
            break
    for suffix in ("yāč", "yach", "āč", "ach"):
        if ctx.has(h + suffix):
            other = ctx.variants(h + suffix)[0].get("headword")
            out["number"].append(Candidate(
                "sg", "medium",
                f"related_entry: plural counterpart '{other}' exists"))
            break
    return out


# Usage notes only count when the whole note is a label.  A note such as
# "is used as abuse; for a polite expression, see ..." mentions politeness
# without describing this entry, so substring matching would be wrong.
_USAGE_GENDER = {"feminine form": "fem", "feminine": "fem",
                 "masculine form": "masc", "masculine": "masc"}
_USAGE_REGISTER = {"polite": "polite", "polite form": "polite",
                   "honorific": "honorific", "honorific form": "honorific",
                   "respectful": "honorific"}


def _usage_note_candidates(entry: dict, ctx: MorphContext) -> dict[str, list[Candidate]]:
    """Editorial usage notes are explicit labels, so they count as evidence."""
    out: dict[str, list[Candidate]] = defaultdict(list)
    for sense in entry.get("senses") or []:
        note = (sense.get("usage_notes") or "").strip().lower()
        if not note:
            continue
        ev = f"usage_note: '{note}'"
        if note in _USAGE_GENDER:
            out["gender"].append(Candidate(_USAGE_GENDER[note], "medium", ev))
        if note in _USAGE_REGISTER:
            out["register"].append(Candidate(_USAGE_REGISTER[note], "medium", ev))
    return out


_RULES = (
    _grammar_candidates,
    _gloss_label_candidates,
    _gloss_subject_candidates,
    _form_suffix_candidates,
    _usage_note_candidates,
)


# --------------------------------------------------------------------------
# one entry


def annotate_entry(entry: dict, ctx: MorphContext) -> dict:
    cands: dict[str, list[Candidate]] = defaultdict(list)
    for rule in _RULES:
        for f, cs in rule(entry, ctx).items():
            cands[f].extend(cs)

    resolved: dict[str, FieldResult] = {}
    for f in FIELDS:
        r = _merge_candidates(cands.get(f, []))
        if r is not None:
            resolved[f] = r

    if resolved:
        confidence = min(
            (r.confidence for r in resolved.values()), key=lambda c: _CONF_RANK[c])
        evidence = " | ".join(f"{f}: {resolved[f].evidence}" for f in FIELDS if f in resolved)
        if len(evidence) > 900:
            evidence = evidence[:897] + "..."
    else:
        confidence = "low"
        evidence = (
            "no morphological evidence in the form, gloss, grammar reference "
            "or a related entry"
        )

    return {
        "id": entry.get("id"),
        "headword": entry.get("headword"),
        "pos": _pos(entry),
        "gender": resolved["gender"].value if "gender" in resolved else None,
        "number": resolved["number"].value if "number" in resolved else None,
        "register": resolved["register"].value if "register" in resolved else None,
        "tam": resolved["tam"].value if "tam" in resolved else None,
        "evidence": evidence,
        "confidence": confidence,
    }


# --------------------------------------------------------------------------
# resumable pipeline


def load_dataset(path: str | Path) -> list[dict]:
    data = json.loads(Path(path).read_text())
    return data["entries"] if isinstance(data, dict) and "entries" in data else data


def load_state(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {"processed_ids": [], "next_letter": None}
    state = json.loads(p.read_text())
    return {
        "processed_ids": list(state.get("processed_ids") or []),
        "next_letter": state.get("next_letter"),
    }


def save_state(path: str | Path, state: dict) -> None:
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False))
    tmp.replace(p)


def _existing_ids(path: Path) -> set[str]:
    ids: set[str] = set()
    if not path.exists():
        return ids
    with path.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                ids.add(json.loads(line)["id"])
            except (json.JSONDecodeError, KeyError):
                continue
    return ids


# Explicit class labels a dictionary writes in parentheses.  Only these are
# trusted for entries the dataset leaves unmarked: the gloss "bird" does not
# prove a word is a noun (it could be a phrase or an interjection), but "(n.)"
# is the lexicographer's own statement.
_POS_LABEL = {
    "n": "noun", "noun": "noun",
    "adj": "adjective", "adjective": "adjective",
    "pron": "pronoun", "pronoun": "pronoun",
    "num": "numeral", "numeral": "numeral",
    "v": "verb", "verb": "verb",
    "adv": "adverb", "adverb": "adverb",
}

# Long definitions are etymology prose that quotes other words' labels
# ('bärdi "cold" (n.)' inside a verb entry), so they are never used.
_LABEL_MAX_DEF = 80


def infer_pos(entry: dict, ctx: MorphContext | None = None) -> str | None:
    """Infer a word class for an unmarked entry from an explicit gloss label.

    Only parenthetical labels ("(n.)", "(adj.)", ...) in a short definition and
    "plural of X" statements are used.  Returns None when the gloss says
    nothing explicit, so an unmarked entry is never dragged into a slice on the
    strength of its English meaning alone.
    """
    for definition in _definitions(entry):
        if len(definition) > _LABEL_MAX_DEF:
            continue
        for raw in re.findall(r"(?:(?<=\s)|^)\(([^)]*)\)", definition):
            label = raw.strip().lower().strip(".")
            if label in _POS_LABEL:
                return _POS_LABEL[label]
        m = re.search(r"\b(?:plural|pl\.) of\s+([^\s;,)]+)", definition,
                      re.IGNORECASE)
        if m:
            if ctx is not None:
                for other in ctx.variants(m.group(1)):
                    if _pos(other):
                        return _pos(other)
            return "noun"
    return None


def matches_pos(entry: dict, pos_filter: str | None,
                inferred_pos: str | None = None) -> bool:
    """Does the entry belong to the requested POS slice?

    ``pos_filter`` may list several classes separated by commas.  The declared
    part of speech always wins; ``inferred_pos`` is consulted only for entries
    the dataset leaves unmarked.
    """
    if not pos_filter:
        return True
    pos = _pos_key(entry) or (inferred_pos or "")
    # Word-boundary match per token: the slice "verb" must not swallow
    # "adverb", and "noun" must not swallow "pronoun".
    return any(
        re.search(rf"\b{re.escape(token.strip().lower())}\b", pos)
        for token in pos_filter.split(",") if token.strip()
    )


def run(
    dataset_path: str | Path = DEFAULT_DATASET,
    grammar_path: str | Path = DEFAULT_GRAMMAR,
    out_dir: str | Path = DEFAULT_OUT,
    pos_filter: str | None = "verb",
    max_letters: int | None = None,
    include_unmarked: bool = False,
) -> dict:
    """Annotate the selected slice, resuming from the saved state.

    ``max_letters`` stops after that many letter batches (a clean batch
    boundary) and records the next letter in the state file.  With
    ``include_unmarked`` entries without a declared part of speech join the
    slice only when an explicit gloss label puts them in one of the requested
    classes.
    """
    entries = load_dataset(dataset_path)
    grammar = json.loads(Path(grammar_path).read_text())
    ctx = MorphContext(entries, grammar)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jsonl_path = out / "morph_annotations.jsonl"
    state_path = out / "morph_state.json"

    state = load_state(state_path)
    done = set(state["processed_ids"]) | _existing_ids(jsonl_path)

    def in_slice(entry: dict) -> bool:
        inferred = None
        if include_unmarked and not _pos(entry):
            inferred = infer_pos(entry, ctx)
        return matches_pos(entry, pos_filter, inferred)

    ordered = sorted(
        (e for e in entries if in_slice(e)),
        key=lambda e: (_initial_letter(e), e.get("id") or ""),
    )
    letters = list(dict.fromkeys(_initial_letter(e) for e in ordered))
    start = state.get("next_letter")
    written = 0
    batches = 0

    with jsonl_path.open("a") as fh:
        for letter, group in itertools.groupby(ordered, key=_initial_letter):
            if start is not None and letter < start:
                continue
            batch = [e for e in group if e.get("id") not in done]
            if not batch:
                continue
            for entry in batch:
                record = annotate_entry(entry, ctx)
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                done.add(entry["id"])
                state["processed_ids"].append(entry["id"])
                written += 1
            fh.flush()
            idx = letters.index(letter)
            state["next_letter"] = letters[idx + 1] if idx + 1 < len(letters) else None
            save_state(state_path, state)
            batches += 1
            if max_letters is not None and batches >= max_letters:
                break

    # If nothing was left, make sure the state says so.
    remaining = [e for e in ordered if e.get("id") not in done]
    if not remaining:
        state["next_letter"] = None
        save_state(state_path, state)

    return {
        "written": written,
        "processed_total": len(done),
        "slice_total": len(ordered),
        "unmarked_inferred": sum(1 for e in ordered if not _pos(e)),
        "pending_slice": len(remaining),
        "next_letter": state.get("next_letter"),
    }


# --------------------------------------------------------------------------
# report


def build_report(
    entries: list[dict],
    records: list[dict],
    state: dict,
    slice_info: dict | None = None,
) -> dict:
    counts = {
        f: {**{v: 0 for v in FIELD_VALUES[f]}, "null": 0} for f in FIELDS
    }
    confidence = {"high": 0, "medium": 0, "low": 0}
    examples: dict[str, dict[str, list[dict]]] = {
        f: {v: [] for v in FIELD_VALUES[f]} for f in FIELDS
    }
    rules: Counter = Counter()
    annotated_fields = 0

    for rec in records:
        confidence[rec.get("confidence", "low")] = (
            confidence.get(rec.get("confidence", "low"), 0) + 1)
        for f in FIELDS:
            value = rec.get(f)
            counts[f][value or "null"] += 1
            if value:
                annotated_fields += 1
                if len(examples[f].get(value, [])) < 3:
                    examples[f][value].append({
                        "id": rec.get("id"),
                        "headword": rec.get("headword"),
                        "evidence": rec.get("evidence"),
                    })
        for part in (rec.get("evidence") or "").split(" | "):
            if ":" not in part:
                continue
            rest = part.split(":", 1)[1].strip()
            tag = re.split(r"[\[:\s]", rest, maxsplit=1)[0].strip()
            if tag:
                rules[tag] += 1

    processed = {r.get("id") for r in records}
    pending = [e for e in entries if e.get("id") not in processed]
    pending_by_pos = Counter((_pos(e) or "none") for e in pending)
    pending_verbs = sum(1 for e in pending if matches_pos(e, "verb"))

    return {
        "entries_processed": len(processed),
        "records": len(records),
        "fields_annotated": annotated_fields,
        "slice": slice_info or {},
        "field_counts": counts,
        "confidence": confidence,
        "evidence_rules": dict(rules.most_common()),
        "examples": examples,
        "state": {
            "processed": len(state.get("processed_ids") or []),
            "next_letter": state.get("next_letter"),
        },
        "pending": {
            "entries": len(pending),
            "verb_entries": pending_verbs,
            "by_pos": dict(pending_by_pos.most_common()),
            "next_letter": state.get("next_letter"),
        },
    }


def load_records(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open() as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


# --------------------------------------------------------------------------
# CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dataset", default=DEFAULT_DATASET)
    ap.add_argument("--grammar", default=DEFAULT_GRAMMAR)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--pos", default="verb",
                    help="POS to annotate, comma-separated for several "
                         "(e.g. noun,adjective,pronoun,numeral); "
                         "empty string = whole dataset")
    ap.add_argument("--max-letters", type=int, default=None,
                    help="stop after N letter batches (clean batch boundary)")
    ap.add_argument("--include-unmarked", action="store_true",
                    help="also take entries without a declared POS when an "
                         "explicit gloss label puts them in the slice")
    args = ap.parse_args(argv)

    summary = run(
        dataset_path=args.dataset,
        grammar_path=args.grammar,
        out_dir=args.out,
        pos_filter=args.pos or None,
        max_letters=args.max_letters,
        include_unmarked=args.include_unmarked,
    )

    out = Path(args.out)
    entries = load_dataset(args.dataset)
    records = load_records(out / "morph_annotations.jsonl")
    state = load_state(out / "morph_state.json")
    report = build_report(entries, records, state, {
        "pos_filter": args.pos,
        "include_unmarked": args.include_unmarked,
        "unmarked_inferred": summary["unmarked_inferred"],
        "dataset_entries": len(entries),
    })
    (out / "morph_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
