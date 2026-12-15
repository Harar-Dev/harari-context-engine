"""Resolve the dangling cross-reference targets of the etymology graph.

WHY: ``harari_ctx.graph`` never drops a reference it cannot match - it turns
the miss into a ``dangling`` node that keeps the raw OCR string.  That is the
right behaviour for a graph, but it leaves 867 targets that a reader still
wants interpreted: is ``(a)bōʾara`` the headword ``bōʾara`` with Leslau's
optional-prefix notation, is ``Cerulli 249`` a bibliography pointer, or is it
just an OCR fragment?

This module answers that question one target at a time, with the *whole*
headword inventory in view, and records the answer together with the
candidates and the evidence that produced it.  Three outcomes are allowed:

``resolved``   a headword exists and the match is defensible.  The chosen
               headword is always a real inventory entry - never invented.
``ambiguous``  several headwords fit about equally well; they are listed
               instead of guessing one.
``absent``     no plausible headword.  The record says what the string
               probably is instead (citation, page number, prose fragment,
               derived form, OCR noise).

The matcher deliberately distinguishes two normalizations.  ``normalize()``
(graph.py's key) folds many contrasts - ḥ/h, ṣ/s, ṭ/t, č/c, š/s, all vowel
diacritics - so a hit under it is *weaker* evidence than a hit under
``translit.to_canonical()``, which keeps the contrasts the Ge'ez script
distinguishes (see docs/translit.md).  A candidate that only matches after
folding, or after gemination is collapsed, is never accepted silently: the
record says so in its evidence and the confidence is lowered.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import normalize
from .translit import to_canonical

DEFAULT_GRAPH = Path("results/etymology_graph.json")
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_OUT = Path("results/dangling_resolution.json")

# ---------------------------------------------------------------------------
# Strings that are not headword references at all
# ---------------------------------------------------------------------------
# Why regexes and not a list: the page extractions repeat the same citation in
# many spellings ("Cerulli 249", "Cerulli p.241", "Cerulli, Giangerò 74"), so a
# pattern is more honest than pretending each spelling was seen before.

_AUTHOR = (
    r"(?:Cerulli|Cohen|Dozy|Jeffery|Leslau|Littmann|Praetorius|Reinisch|"
    r"Zimmern|Ho[ʼ']?ottān)"
)
_CITATION_RE = re.compile(
    rf"^(?:{_AUTHOR})\b|^(?:Amh|Tna|Z|S\.\s*W)\.\s|^p\.\s*\d+$"
    r"|^below$|^above$",
    re.IGNORECASE,
)
_PROSE_RE = re.compile(
    r"\b(?:above|below|cf\.|root|relative|imperfect|perhaps|related to|"
    r"connection with|for the relation)\b|\+",
    re.IGNORECASE,
)
_PAGE_RE = re.compile(r"^(?:p\.\s*)?\d+(?:\s*[-–]\s*\d+)?$")

# Affixes that only mark a derived/inflected form.  They are used to *explain*
# an absent target ("derived form of X"), never to turn it into a resolution:
# a different word is not a spelling variant of its base.
_DERIVATIONAL_PREFIXES = (
    "at", "tä", "ta", "an", "a", "abä", "ab", "af", "ag", "as", "aṭ", "aḥ",
    "aš", "ač", "am", "ar", "al", "ak", "aw", "ay", "az", "ad", "ax", "aġ",
    "aś", "ə", "t",
)


_VOWELS = set("aeiouəäāēīōūâêîôûå")
_APOSTROPHES = set("ʼʾʔ'’‘ʻʿ")
_LARYNGEALS = set("ḥḫhʕ") | _APOSTROPHES
_NOTATION = set("-–—.,;: ()[]/+")


def _difference_kinds(a: str, b: str) -> list[str]:
    """Classify how two canonical forms differ.

    A consonant substitution (other than gemination or a laryngeal) is a
    different word, not a spelling variant, so the caller can refuse it.  The
    labels are also what the evidence text reports.
    """
    kinds: list[str] = []
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        left, right = a[i1:i2], b[j1:j2]
        if tag == "replace" and len(left) == len(right):
            for x, y in zip(left, right):
                if x == y:
                    continue
                if x in _VOWELS and y in _VOWELS:
                    kinds.append("vowel")
                elif x in _NOTATION or y in _NOTATION:
                    kinds.append("notation")
                elif (x in _APOSTROPHES or y in _APOSTROPHES) or (
                    x in _LARYNGEALS and y in _LARYNGEALS
                ):
                    kinds.append("laryngeal")
                else:
                    kinds.append("consonant")
        else:
            # insert/delete: the character itself is what differs.  It is
            # gemination only when it sits next to an identical consonant.
            if tag == "insert":
                position, whole = j1, b
            else:
                position, whole = i1, a
            for offset, ch in enumerate(right or left):
                pos = position + offset
                neighbours = whole[max(0, pos - 1): pos] + whole[pos + 1: pos + 2]
                if ch in _VOWELS:
                    kinds.append("vowel")
                elif ch in _NOTATION:
                    kinds.append("notation")
                elif ch in _LARYNGEALS:
                    kinds.append("laryngeal")
                elif ch in neighbours:
                    kinds.append("gemination")
                else:
                    kinds.append("consonant")
    # dedupe, keep a stable order
    order = ["consonant", "gemination", "laryngeal", "vowel", "notation"]
    return [k for k in order if k in kinds]


@dataclass
class Candidate:
    """One headword that could be the target, with how well and how it fits."""

    headword: str
    canonical: str
    score: float
    method: str
    edit_distance: int = 0
    folded: bool = False
    gemination: bool = False
    laryngeal: bool = False
    differences: list[str] = field(default_factory=list)
    notes: str = ""

    @property
    def acceptable(self) -> bool:
        """A real spelling variant never differs by a plain consonant."""
        return "consonant" not in self.differences

    def to_dict(self) -> dict:
        return {
            "headword": self.headword,
            "canonical": self.canonical,
            "score": self.score,
            "method": self.method,
            "edit_distance": self.edit_distance,
            "folded": self.folded,
            "gemination": self.gemination,
            "laryngeal": self.laryngeal,
            "differences": self.differences,
            "notes": self.notes,
        }


@dataclass
class Resolution:
    """The decision for one dangling target, plus everything behind it."""

    raw: str
    normalized: str
    references: list[dict] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    decision: str = "absent"
    headword: str | None = None
    confidence: str = "none"
    evidence: str = ""
    likely: str | None = None

    def to_dict(self) -> dict:
        return {
            "raw": self.raw,
            "normalized": self.normalized,
            "references": self.references,
            "decision": self.decision,
            "headword": self.headword,
            "candidates": [c.to_dict() for c in self.candidates],
            "evidence": self.evidence,
            "confidence": self.confidence,
            "likely": self.likely,
        }


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------


def load_dangling(graph_path: str | Path) -> list[dict]:
    """Return ``[{raw, normalized, references}]`` for every dangling node.

    References carry the owning entry and page from the edge provenance, so a
    decision can always be traced back to the dictionary page that produced
    the raw string.
    """
    graph = json.loads(Path(graph_path).read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    refs: dict[str, list[dict]] = defaultdict(list)
    for edge in graph.get("edges", []):
        target = edge.get("target", "")
        if not target.startswith("dangling:"):
            continue
        source = nodes.get(edge.get("source"), {})
        for prov in edge.get("provenance") or [{}]:
            ref = {
                "entry_id": prov.get("entry_id"),
                "entry": source.get("label"),
                "page": prov.get("page"),
                "edge_type": edge.get("type"),
                "reference_type": prov.get("reference_type"),
                "form_type": prov.get("form_type"),
                "raw_target": prov.get("raw_target"),
            }
            # One edge can be attested by both the dataset and a page scan;
            # keep distinct facts, collapse exact repeats.
            if ref not in refs[target]:
                refs[target].append(ref)
    out = []
    for node_id, node in sorted(nodes.items()):
        if node.get("kind") != "dangling":
            continue
        out.append(
            {
                "raw": node.get("raw") or node.get("label"),
                "normalized": node.get("normalized") or normalize(node.get("raw") or ""),
                "references": refs.get(node_id, []),
            }
        )
    return out


def load_inventory(dataset_path: str | Path) -> list[str]:
    """Distinct headwords of the merged dataset, the only allowed targets."""
    payload = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    entries = payload["entries"] if isinstance(payload, dict) and "entries" in payload else payload
    return sorted({e["headword"] for e in entries if e.get("headword")})


# ---------------------------------------------------------------------------
# Surface variants and candidate generation
# ---------------------------------------------------------------------------


def variant_forms(raw: str) -> set[str]:
    """Ways Leslau's OCR spelling may denote the same headword.

    Only notation is changed: parentheses are optional material, a leading
    ``a-`` is the same optional prefix written with a hyphen, and trailing
    hyphens/apostrophes are dangling punctuation.  No letter is rewritten
    here - that is left to the scored fuzzy step where it is visible.
    """
    forms = {raw.strip()}
    for _ in range(2):
        for form in list(forms):
            forms.add(re.sub(r"\([^)]*\)", "", form))
    for form in list(forms):
        forms.add(re.sub(r"\s+(above|below)\s*$", "", form, flags=re.IGNORECASE))
        forms.add(form.strip("-'’‘ʾʼ"))
        forms.add(re.sub(r"[-–]+$", "", form))
        forms.add(re.sub(r"^[-–]+", "", form))
        match = re.match(r"^([a-zäṭčšžñḥġ]+)-(.+)$", form)
        if match:
            forms.add(f"({match.group(1)}){match.group(2)}")
    return {f for f in forms if f}


def _edit_distance(a: str, b: str, limit: int) -> int:
    """Levenshtein distance, cut off once it cannot beat ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        best = i
        for j, cb in enumerate(b, 1):
            value = min(
                previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)
            )
            current.append(value)
            best = min(best, value)
        if best > limit:
            return limit + 1
        previous = current
    return previous[-1]


class Matcher:
    """Candidate generator over the headword inventory.

    Headwords are indexed by canonical first letter and length-filtered before
    the edit distance runs, because 867 targets times 21k headwords is only
    tractable with that pruning.
    """

    def __init__(self, inventory: list[str]):
        self.inventory = inventory
        self.by_canon: dict[str, list[str]] = defaultdict(list)
        self.by_norm: dict[str, list[str]] = defaultdict(list)
        self.rows: list[tuple[str, str]] = []
        for headword in inventory:
            canon = to_canonical(headword)
            self.by_canon[canon].append(headword)
            self.by_norm[normalize(headword)].append(headword)
            self.rows.append((headword, canon))
        self.by_first: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for headword, canon in self.rows:
            self.by_first[canon[:1]].append((headword, canon))

    def candidates(self, raw: str, limit: int = 5) -> list[Candidate]:
        """Exact canonical/normalized matches first, then bounded fuzzy ones."""
        found: dict[str, Candidate] = {}

        def keep(candidate: Candidate) -> None:
            old = found.get(candidate.headword)
            if old is None or candidate.score > old.score:
                found[candidate.headword] = candidate

        variants = variant_forms(raw)
        for form in variants:
            canon = to_canonical(form)
            for headword in self.by_canon.get(canon, []):
                keep(Candidate(headword, to_canonical(headword), 1.0, "canon_exact"))
            norm = normalize(form)
            for headword in self.by_norm.get(norm, []):
                hcanon = to_canonical(headword)
                if hcanon == canon:
                    continue  # already recorded as an exact canonical match
                differences = _difference_kinds(canon, hcanon)
                keep(
                    Candidate(
                        headword,
                        hcanon,
                        0.95,
                        "norm_exact",
                        folded=True,
                        gemination="gemination" in differences,
                        laryngeal="laryngeal" in differences,
                        differences=differences,
                        notes=(
                            f"only equal after normalize(): {canon!r} vs "
                            f"{hcanon!r} (normalize folds diacritics and some "
                            "phonemic contrasts; differing features: "
                            f"{', '.join(differences) or 'diacritics only'})"
                        ),
                    )
                )

        base = max(variants, key=len)
        base_canon = to_canonical(base)
        bound = 1 if len(base_canon) <= 5 else 2 if len(base_canon) <= 10 else 3
        for headword, canon in self.by_first.get(base_canon[:1], ()):
            if abs(len(canon) - len(base_canon)) > bound:
                continue
            distance = _edit_distance(base_canon, canon, bound)
            if distance > bound:
                continue
            score = round(1 - distance / max(len(base_canon), len(canon), 1), 3)
            if score < 0.6:
                continue
            folded = base_canon != canon
            differences = _difference_kinds(base_canon, canon)
            gemination = "gemination" in differences
            laryngeal = "laryngeal" in differences
            notes = f"edit distance {distance} on canonical form: {base_canon!r} vs {canon!r}"
            if differences:
                notes += f"; differing features: {', '.join(differences)}"
            if gemination:
                notes += " (gemination is contrastive in Harari)"
            if laryngeal:
                notes += " (a laryngeal/apostrophe differs)"
            keep(
                Candidate(
                    headword,
                    canon,
                    score,
                    "fuzzy_canon",
                    edit_distance=distance,
                    folded=folded,
                    gemination=gemination,
                    laryngeal=laryngeal,
                    differences=differences,
                    notes=notes,
                )
            )

        ordered = sorted(found.values(), key=lambda c: (-c.score, c.headword))
        return ordered[:limit]


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------


def _citation_kind(raw: str) -> str | None:
    text = raw.strip()
    if _PAGE_RE.match(text):
        return "page number"
    if text.lower() in {"above", "below"}:
        return "page locator (points at another dictionary page)"
    if _CITATION_RE.search(text):
        return "external source citation"
    if _PROSE_RE.search(text):
        return "prose fragment (cross-reference by position or grammar note)"
    return None


def _derive_base(raw: str, matcher: Matcher) -> str | None:
    """Best headword left after stripping a known derivational prefix."""
    canon = to_canonical(raw)
    best: str | None = None
    for prefix in _DERIVATIONAL_PREFIXES:
        if not canon.startswith(prefix) or len(canon) <= len(prefix) + 1:
            continue
        matches = matcher.by_canon.get(canon[len(prefix):])
        if matches:
            best = matches[0]
            break
    return best


def decide(record: dict, matcher: Matcher, overrides: dict | None = None) -> Resolution:
    """Turn one dangling record into a documented decision.

    The order is deliberate: non-headword strings (citations, prose) are
    classified before matching, so a stray word inside a citation can never
    be promoted to a headword.
    """
    raw = record["raw"]
    res = Resolution(raw=raw, normalized=record["normalized"], references=record["references"])

    override = (overrides or {}).get(raw)
    candidates = matcher.candidates(raw)
    res.candidates = candidates

    citation = _citation_kind(raw)
    locator = re.search(r"\s+(above|below)\s*$", raw, flags=re.IGNORECASE)
    exact = [c for c in candidates if c.method == "canon_exact"]
    folded = [c for c in candidates if c.method == "norm_exact"]
    fuzzy = [c for c in candidates if c.method == "fuzzy_canon"]

    if override:
        res.decision = override["decision"]
        res.headword = override.get("headword")
        res.confidence = override.get("confidence", "medium")
        res.evidence = override["evidence"]
        res.likely = override.get("likely")
        return res

    if exact:
        chosen = exact[0]
        res.decision = "resolved"
        res.headword = chosen.headword
        res.confidence = "high"
        res.evidence = (
            f"canonical form {to_canonical(raw)!r} equals the headword's "
            f"{chosen.canonical!r} after only notational changes "
            "(parentheses/hyphen/punctuation)"
        )
        if locator:
            res.evidence += (
                f"; the trailing {locator.group(0).strip()!r} is a page locator, "
                "not part of the headword"
            )
        return res

    if locator and folded:
        chosen = folded[0]
        res.decision = "resolved"
        res.headword = chosen.headword
        res.confidence = "medium"
        res.evidence = (
            chosen.notes
            + f"; the trailing {locator.group(0).strip()!r} is a page locator"
        )
        return res

    if citation:
        res.decision = "absent"
        res.likely = citation
        res.confidence = "high"
        res.evidence = f"the string is a {citation}, not a Harari headword"
        return res

    if folded:
        # Prefer the candidate whose folded features are least destructive.
        folded.sort(key=lambda c: ("consonant" in c.differences, len(c.differences), c.headword))
        chosen = folded[0]
        tied = [
            c
            for c in folded[1:]
            if c.score == chosen.score and c.differences == chosen.differences
        ]
        if tied:
            # Same evidence, different headword: do not break the tie by
            # alphabet, that would be a guess dressed up as a decision.
            res.decision = "ambiguous"
            res.confidence = "none"
            res.evidence = (
                "several headwords match equally after normalize(): "
                + ", ".join(c.headword for c in [chosen, *tied])
            )
            return res
        res.decision = "resolved"
        res.headword = chosen.headword
        res.confidence = "low" if "consonant" in chosen.differences else "medium"
        res.evidence = chosen.notes
        return res

    # A gemination-only difference is still a variant worth naming (with a
    # warning), even when the raw score is slightly lower: gemination is one
    # edit, so long words lose more score than short ones.
    strong = [
        c
        for c in fuzzy
        if c.acceptable
        and (
            c.score >= 0.85
            or (c.score >= 0.8 and set(c.differences) <= {"gemination", "laryngeal"})
        )
    ]
    if strong:
        top = strong[0]
        rivals = [c for c in strong[1:] if top.score - c.score < 0.03]
        if rivals:
            res.decision = "ambiguous"
            res.confidence = "none"
            res.evidence = (
                "several headwords fit equally well: "
                + ", ".join(c.headword for c in [top, *rivals])
            )
            return res
        res.decision = "resolved"
        res.headword = top.headword
        res.confidence = "low" if (top.gemination or top.laryngeal) else "medium"
        res.evidence = top.notes
        return res

    res.decision = "absent"
    res.confidence = "medium"
    base = _derive_base(raw, matcher)
    derived = [
        r for r in res.references if r.get("edge_type") == "derived_form"
    ]
    if derived:
        owners = sorted({r.get("entry") for r in derived if r.get("entry")})
        owner = ", ".join(owners)
        res.likely = (
            f"derived/inflected form of {owner} (listed under that entry, not a "
            "headword of its own)"
            if owner
            else "derived/inflected form, not a headword"
        )
    elif base:
        res.likely = f"inflected/derived form of the headword {base!r}"
    elif " " in raw and any(
        to_canonical(part) in matcher.by_canon for part in raw.split()
    ):
        res.likely = "compound or sub-entry; only a component is a headword"
    else:
        res.likely = "OCR fragment or unrecognized form (no plausible headword)"
    if candidates:
        best = candidates[0]
        reason = ", ".join(best.differences) or best.method
        res.evidence = (
            f"closest headword {best.headword!r} (score {best.score}) is not a "
            f"spelling variant: {reason}"
        )
    else:
        res.evidence = "no headword is close enough to be a candidate"
    return res


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def build_report(
    graph_path: str | Path = DEFAULT_GRAPH,
    dataset_path: str | Path = DEFAULT_DATASET,
    overrides: dict | None = None,
) -> dict:
    """Resolve every dangling target and return the serializable report."""
    records = load_dangling(graph_path)
    inventory = load_inventory(dataset_path)
    matcher = Matcher(inventory)
    resolutions = [decide(r, matcher, overrides) for r in records]
    counts = Counter(r.decision for r in resolutions)
    return {
        "schema_version": 1,
        "inputs": {"graph": str(graph_path), "dataset": str(dataset_path)},
        "inventory_size": len(inventory),
        "counts": {
            "total": len(resolutions),
            **{k: counts.get(k, 0) for k in ("resolved", "absent", "ambiguous")},
        },
        "targets": [r.to_dict() for r in resolutions],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.refs")
    parser.add_argument("--graph", default=str(DEFAULT_GRAPH))
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    report = build_report(args.graph, args.dataset)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    counts = report["counts"]
    print(
        f"dangling targets: {counts['total']} "
        f"resolved={counts['resolved']} absent={counts['absent']} "
        f"ambiguous={counts['ambiguous']}"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
