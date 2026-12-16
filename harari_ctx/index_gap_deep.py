"""Deep pass on the index headwords the first triage left uncertain.

Why this module exists: ``harari_ctx/index_gap.py`` settled most gaps between
the printed index and the dictionary dataset, but 64 headwords stayed
``uncertain`` because one kind of evidence was not enough to prove identity.
Since then more evidence layers exist - the canonical transliteration, the
Latin-to-Ge'ez mapping, the Ge'ez field on almost every dataset entry, and the
page text itself - so each uncertain form is examined again with all of them.

The module deliberately separates *evidence* from *decision*:

- evidence: exact and notation-folded matches in the dataset, exact Ge'ez
  matches, Levenshtein distance to every headword, exact and fuzzy page-text
  occurrences, and cross-references in the book;
- decision: one of ``spelling_variant``, ``truly_missing``, ``index_error`` or
  ``still_uncertain``, with the entry that was chosen and why.

It never edits the dataset.  A match that only works after folding gemination,
laryngeals or a schwa is reported as exactly that and capped at low
confidence; a ``truly_missing`` verdict is only given when the book itself has
a quoted line for the form.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from .index_gap import (
    DEFAULT_DATASET,
    DEFAULT_GEEZ_INDEX,
    DEFAULT_INDEX,
    DEFAULT_PAGES,
    DICTIONARY_LAST_PAGE,
    MIN_SQUASH_LEN,
    build_search,
    find_phrase,
    load_book,
    load_inventory,
    loose,
    parse_geez_index,
    quote_around,
    similarity,
    squash,
)
from .normalize import normalize
from .phonology import to_ipa
from .scripts import build_mapping, normalize_ethiopic
from .translit import to_canonical

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GAP = ROOT / "results" / "index_gap.json"
DEFAULT_OUTPUT = ROOT / "results" / "index_gap_v2.json"
DEFAULT_ETHI_MAP = Path(
    "/home/hash/projects/harari/external_sources/github/enabling_har-latn2ethi.map"
)
DEFAULT_ARAB_MAP = Path(
    "/home/hash/projects/harari/external_sources/github/enabling_har-latn2arab.map"
)

# The index was read by vision and the pages by OCR+vision, so a handful of
# glyphs are notation rather than phonology.  These are the ones seen in the
# uncertain rows; each maps to the Latin letter it stands in for.
EXTRA_NOTATION = {
    "ð": "d",   # d with a bar, used for the d/ḏ glyph
    "đ": "d",   # d with a stroke, same
    "þ": "t",   # thorn, stands for a t-type letter
    "ҳ": "x",   # Cyrillic-ish h with descender, stands for ḫ/x
    "ɣ": "g",   # gamma, stands for ġ/g
}

VOWELS = set("aeiouəæɛɔɑɨäåïāēīōūâêîôû")
LARYNGEALS = set("ḥhʕʔʼ'`")
MAX_FUZZY_TEXT = 0.85   # below this a text window is not the form
MAX_CANDIDATES = 5     # kept per list in the evidence
KEYWORDS = re.compile(r"\b(also|variant|spelled|fem|feminine)\b", re.I)


# ---------------------------------------------------------------------------
# Small string machinery
# ---------------------------------------------------------------------------

def levenshtein(a: str, b: str) -> int:
    """Edit distance, used to rank every headword against the index form."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (ca != cb),
            ))
        previous = current
    return previous[-1]


def _fold_notation(s: str) -> str:
    return "".join(EXTRA_NOTATION.get(c, c) for c in s)


def _letters(s: str) -> str:
    """Canonical letters only, so punctuation and spacing cannot align."""
    return re.sub(r"[^\w]", "", to_canonical(s or "").lower())


def _vowel_class(c: str) -> str:
    """Coarse vowel class: length and schwa notation are not phonemes."""
    if c in "aäāəæ":
        return "A"
    if c in "eē":
        return "E"
    if c in "iīɨ":
        return "I"
    if c in "oō":
        return "O"
    if c in "uū":
        return "U"
    return c


def _fold_vowel_key(s: str) -> str:
    """Vowel classes, with repeated identical classes collapsed.

    Why collapse: ``ii`` and ``ī`` are the same length notation in different
    spelling styles; ``a`` and ``ə`` are one class because schwa is epenthetic
    in this dictionary.  ``a`` and ``i`` stay different - that is not a
    harmless vowel fold.
    """
    out: list[str] = []
    for c in s:
        folded = _vowel_class(c) if c in VOWELS else c
        if out and out[-1] == folded and folded in "AEIOU":
            continue
        out.append(folded)
    return "".join(out)


def _fold_gemination_key(s: str) -> str:
    """Collapse a consonant run that is one base consonant written twice.

    ``tṭ`` counts because the diacritic is not the phoneme; ``bd`` does not.
    """
    out: list[str] = []
    for c in s:
        if out and c not in VOWELS and out[-1] not in VOWELS \
                and normalize(c) == normalize(out[-1]):
            continue
        out.append(c)
    return "".join(out)


def _fold_laryngeal_key(s: str) -> str:
    return "".join("H" if c in LARYNGEALS else c for c in s)


FOLDERS = {
    "notation": _fold_notation,
    "vowel": _fold_vowel_key,
    "gemination": _fold_gemination_key,
    "laryngeal": _fold_laryngeal_key,
}


def folds_between(a: str, b: str) -> list[str]:
    """Which folds are needed to make two spellings equal, if any.

    Why not just the similarity ratio: a ratio hides *what* differs.  The
    caller must know whether the difference is notation (harmless), a vowel, a
    geminate or a laryngeal, because only the first may be trusted and the
    last two must be capped at low confidence.  The smallest set of folds that
    makes the two letter strings equal is returned; ``consonant`` means no
    combination does, i.e. a real consonant difference.
    """
    from itertools import combinations

    x, y = _letters(a), _letters(b)
    if x == y:
        return []
    names = list(FOLDERS)
    for size in range(1, len(names) + 1):
        for combo in combinations(names, size):
            fx, fy = x, y
            for name in combo:
                fx, fy = FOLDERS[name](fx), FOLDERS[name](fy)
            if fx == fy:
                return list(combo)
    return ["consonant"]


def optional_variants(s: str) -> list[str]:
    """The form with parenthetical affixes removed.

    Why: Leslau writes an optional prefix as ``(a)qälälä`` and the entry is
    filed under ``qälälä``.  The parentheses are notation, not a word.
    """
    stripped = re.sub(r"\([^)]*\)", " ", s or "")
    stripped = " ".join(stripped.split())
    return [stripped] if stripped and stripped != s else []


def _entry_key(entry: dict) -> tuple:
    return (entry.get("id"), entry.get("headword"), entry.get("page"))


def _dedupe(rows: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out = []
    for row in rows:
        key = _entry_key(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load_uncertain(path: Path = DEFAULT_GAP) -> list[dict]:
    """The 64 rows the first pass left ``uncertain``."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return [r for r in payload.get("entries", []) if r.get("verdict") == "uncertain"]


def load_lexicon(path: Path = DEFAULT_DATASET) -> list[dict]:
    """Dataset entries plus the comparison keys the deep pass needs."""
    rows = load_inventory(path)
    for row in rows:
        row["canonical"] = normalize(to_canonical(row["headword"]))
        row["geez_norm"] = normalize_ethiopic(row.get("geez") or "")
    return rows


def load_cross_references(pages_dir: Path = DEFAULT_PAGES) -> list[dict]:
    """Every cross-reference in the book, with its source entry.

    Why separately: ``index_gap.load_book`` keeps the entry text but not the
    reference target, and a reference pointing at the index form is evidence
    that some entry in the book acknowledges it.
    """
    out: list[dict] = []
    for path in sorted(Path(pages_dir).glob("page_*.json")):
        m = re.search(r"(\d+)", path.name)
        if not m:
            continue
        page = int(m.group(1))
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data["entries"] if isinstance(data, dict) else data
        for entry in entries:
            for ref in entry.get("cross_references") or []:
                target = ref.get("target") if isinstance(ref, dict) else str(ref)
                if target:
                    out.append({
                        "page": page,
                        "source": (entry.get("headword") or "").strip(),
                        "target": target.strip(),
                    })
    return out


def build_book_heads(search: dict) -> list[dict]:
    """Flat book headwords with the keys used for candidate ranking."""
    return [
        {
            "headword": entry["headword"],
            "page": page,
            "loose": entry["loose"],
            "squash": entry["squash"],
            "canonical": normalize(to_canonical(entry["headword"])),
            "definition": entry.get("definition") or "",
        }
        for page, entry in search["rows"]
    ]


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------

def _candidate(entry: dict, headword: str, source: str) -> dict:
    """One scored candidate, folds included (only called on a short list)."""
    return {
        "headword": entry["headword"],
        "id": entry.get("id"),
        "page": entry.get("page"),
        "source": source,
        "ipa": to_ipa(entry["headword"]),
        "distance": levenshtein(loose(headword), loose(entry["headword"])),
        "similarity": round(similarity(headword, entry["headword"]), 3),
        "folds": folds_between(headword, entry["headword"]),
    }


def _rank_candidates(
    headword: str, candidates: list[dict], source: str,
) -> list[dict]:
    """Nearest headwords, cheaply pruned before the expensive folds.

    Why the pruning: ``folds_between`` runs several canonicalization passes,
    so doing it for all 31k entries per headword is quadratic in practice.
    The first character class and the length bound cut the list to a few
    hundred, and only the kept candidates pay for the fold analysis.
    """
    h_loose = loose(headword)
    if not h_loose:
        return []
    h_first = _edge_class(h_loose[0])
    rows = []
    for entry in candidates:
        other = entry.get("loose") or ""
        if not other or _edge_class(other[0]) != h_first:
            continue
        if abs(len(other) - len(h_loose)) > 6:
            continue
        ratio = SequenceMatcher(None, h_loose, other).ratio()
        rows.append((not _same_edges_folded(headword, entry["headword"]), ratio, entry))
    rows.sort(key=lambda r: (r[0], -r[1]))
    out = []
    for _, ratio, entry in rows[:MAX_CANDIDATES]:
        out.append({
            "headword": entry["headword"],
            "id": entry.get("id"),
            "page": entry.get("page"),
            "source": source,
            "distance": levenshtein(h_loose, entry["loose"]),
            "similarity": round(ratio, 3),
            "folds": folds_between(headword, entry["headword"]),
        })
    return out


def _edge_class(c: str) -> str:
    return "@vowel" if c in VOWELS else c


def _same_edges_folded(a: str, b: str) -> bool:
    """First and last edge classes agree after notation folding.

    Why not ``index_gap._same_edges``: it compares loose strings, and a
    notation glyph such as ``ð`` vs ``d`` then looks like a different final
    consonant.  Here the notation map is applied first.
    """
    x, y = loose(_fold_notation(a)), loose(_fold_notation(b))
    return bool(x) and bool(y) and _edge_class(x[0]) == _edge_class(y[0]) \
        and _edge_class(x[-1]) == _edge_class(y[-1])


def _geez_runs(text: str) -> list[str]:
    """Normalized Ge'ez runs inside a Latin page text."""
    runs = re.findall(r"[\u1200-\u137F]+(?:\s+[\u1200-\u137F]+)*", text or "")
    return [normalize_ethiopic(r) for r in runs]


def _text_occurrences(headword: str, search: dict) -> list[dict]:
    """Exact phrase hits in dictionary-page text (index pages excluded).

    ``fem. wändäqīt`` is also searched without its ``fem.`` label: the book
    writes the feminine form after the masculine headword, and the label is a
    grammar note, not part of the word.
    """
    forms = [headword]
    if headword.lower().startswith("fem. "):
        forms.append(headword[5:].strip())
    out = []
    for form in forms:
        first = next((t for t in (normalize(w) for w in form.split()) if t), None)
        if not first:
            continue
        for i in search["by_token"].get(first, []):
            page, entry = search["rows"][i]
            if page > DICTIONARY_LAST_PAGE:
                continue
            span = find_phrase(entry["tokens"], form)
            if span:
                out.append({
                    "page": page,
                    "headword": entry["headword"],
                    "form": form,
                    "kind": "exact",
                    "quote": quote_around(entry["tokens"], span),
                })
    return _dedupe(out)


def _fuzzy_text(
    headword: str,
    search: dict,
    exact_pages: set[int],
) -> list[dict]:
    """Best fuzzy window per dictionary entry, when no exact hit exists there.

    Token windows of the same length are compared on loose strings.  This is
    only a trace, never proof: it is reported with its ratio so a reader can
    see how far it is from the form.
    """
    words = headword.split()
    n = len(words)
    if not n:
        return []
    want = loose(headword)
    best: dict[tuple, dict] = {}
    for page, entry in search["rows"]:
        if page > DICTIONARY_LAST_PAGE or page in exact_pages:
            continue
        toks = entry["tokens"]
        if len(toks) < n:
            continue
        for i in range(len(toks) - n + 1):
            window = " ".join(t[1] for t in toks[i:i + n])
            if not window or _edge_class(window[0]) != _edge_class(want[0]):
                continue
            ratio = SequenceMatcher(None, want, window).ratio()
            if ratio < MAX_FUZZY_TEXT:
                continue
            key = (page, entry["headword"])
            if key not in best or ratio > best[key]["similarity"]:
                best[key] = {
                    "page": page,
                    "headword": entry["headword"],
                    "kind": "fuzzy",
                    "similarity": round(ratio, 3),
                    "quote": quote_around(toks, (i, i + n)),
                }
    return sorted(best.values(), key=lambda r: r["similarity"], reverse=True)[:MAX_CANDIDATES]


def _statement_keyword(quote: str, form: str) -> str | None:
    """A variant keyword only when it sits next to the matched form.

    Why proximity: a word like ``also`` anywhere in the entry is not a claim
    about this form.  Three tokens on either side covers "also spelled X",
    "variant: X" and "fem. X".
    """
    tokens = quote.split()
    pairs = [(t, normalize(t)) for t in tokens]
    span = find_phrase(pairs, form)
    if not span:
        return None
    start, end = span
    for j in range(max(0, start - 3), min(len(tokens), end + 3)):
        match = KEYWORDS.search(tokens[j])
        if match:
            return match.group(1)
    return None


def _cross_refs(headword: str, refs: list[dict], geez_norm: str) -> list[dict]:
    """Book references whose target is the form (or its Ge'ez)."""
    h_loose, h_sq = loose(headword), squash(headword)
    out = []
    for ref in refs:
        target = ref["target"]
        t_loose, t_sq = loose(target), squash(target)
        t_geez = normalize_ethiopic(target)
        if (t_sq and t_sq == h_sq) or (t_loose and t_loose == h_loose) \
                or (geez_norm and t_geez and t_geez == geez_norm):
            out.append(ref)
    return out


def collect_evidence(
    headword: str,
    index_pages: list[int],
    inventory: list[dict],
    book: dict[int, list[dict]],
    search: dict,
    book_heads: list[dict],
    geez_forms: dict[str, list[str]],
    mapping,
    cross_refs: list[dict],
) -> dict:
    """All the deeper evidence for one index headword."""
    h_sq = squash(headword)
    h_norm = normalize(headword)
    h_can = normalize(to_canonical(headword))
    geez = mapping.transliterate(headword, "geez") if mapping else None
    geez_text = geez.text if geez else ""
    geez_norm = normalize_ethiopic(geez_text)

    normalized = [e for e in inventory if h_norm and e["norm"] == h_norm]
    canonical = [
        e for e in inventory
        if h_can and e["canonical"] == h_can and e["norm"] != h_norm
    ]
    geez_matches = [
        e for e in inventory
        if geez_norm and e["geez_norm"] == geez_norm
    ]
    opt = []
    for variant in optional_variants(headword):
        v_sq = squash(variant)
        opt += [{**e, "source": "dataset"} for e in inventory
                if len(v_sq) >= MIN_SQUASH_LEN and e["squash"] == v_sq]
        opt += [{**b, "source": "book"} for b in book_heads
                if len(v_sq) >= MIN_SQUASH_LEN and b["squash"] == v_sq]
    opt = _dedupe(opt)

    # Nearest dataset entries and nearest book headwords.
    ds_ranked = _rank_candidates(headword, inventory, "dataset")
    book_ranked = _rank_candidates(headword, book_heads, "book")
    # Every headword on the page the index cites, not just the top five: the
    # right entry can sit below unrelated forms with a higher string ratio.
    same_page = sorted(
        ({**_candidate(b, headword, "book"), "on_index_page": True}
         for b in book_heads if b["page"] in index_pages and b["loose"]),
        key=_candidate_key,
    )

    text = _text_occurrences(headword, search)
    fuzzy = _fuzzy_text(headword, search, {t["page"] for t in text})

    # Ge'ez occurrences in page text (exact normalized run).
    geez_text_hits = []
    if geez_norm:
        for page, entry in search["rows"]:
            if page > DICTIONARY_LAST_PAGE:
                continue
            for run in _geez_runs(entry["text"]):
                if run == geez_norm:
                    geez_text_hits.append({
                        "page": page, "headword": entry["headword"], "geez": run,
                    })
                    break

    # A book entry that explicitly calls the form a variant ("also ...",
    # "variant: ...", "fem. ...") is stronger than any similarity score.
    statement = None
    for occ in text:
        keyword = _statement_keyword(occ["quote"], occ.get("form") or headword)
        if keyword:
            statement = {
                "headword": occ["headword"], "page": occ["page"],
                "quote": occ["quote"], "keyword": keyword,
            }
            break

    # Prefix truncation: the index lists the first word of a compound entry.
    truncation = None
    h_loose = loose(headword)
    if h_loose:
        for entry in _dedupe([*book_heads, *[
            {"headword": e["headword"], "page": e["page"], "loose": e["loose"],
             "squash": e["squash"], "id": e["id"]} for e in inventory
        ]]):
            other = entry["loose"]
            if other.startswith(h_loose + " ") and len(other) > len(h_loose) + 1:
                truncation = {
                    "headword": entry["headword"],
                    "id": entry.get("id"),
                    "page": entry.get("page"),
                    "source": "book" if entry.get("page") in book else "dataset",
                }
                break

    return {
        "headword": headword,
        "index_pages": index_pages,
        "canonical": h_can,
        "ipa": to_ipa(headword),
        "geez": {
            "text": geez_text,
            "normalized": geez_norm,
            "ok": bool(geez.ok) if geez else False,
            "misses": list(geez.misses) if geez else [],
            "index_forms": geez_forms.get(h_sq, []),
        },
        "normalized_matches": [
            {"headword": e["headword"], "id": e["id"], "page": e["page"]}
            for e in _dedupe(normalized)[:MAX_CANDIDATES]
        ],
        "canonical_matches": [
            {"headword": e["headword"], "id": e["id"], "page": e["page"]}
            for e in _dedupe(canonical)[:MAX_CANDIDATES]
        ],
        "geez_matches": [
            {"headword": e["headword"], "id": e["id"], "page": e["page"],
             "geez": e["geez"]}
            for e in _dedupe(geez_matches)[:MAX_CANDIDATES]
        ],
        "optional_prefix_matches": [
            {"headword": e["headword"], "id": e.get("id"), "page": e.get("page"),
             "source": e["source"]}
            for e in opt[:MAX_CANDIDATES]
        ],
        "nearest_dataset": ds_ranked,
        "nearest_book": book_ranked,
        "same_page": same_page,
        "text_occurrences": text[:MAX_CANDIDATES],
        "fuzzy_text_occurrences": fuzzy,
        "geez_text_occurrences": geez_text_hits[:MAX_CANDIDATES],
        "cross_references": _cross_refs(headword, cross_refs, geez_norm)[:MAX_CANDIDATES],
        "variant_statement": statement,
        "truncation": truncation,
    }


# ---------------------------------------------------------------------------
# Decision
# ---------------------------------------------------------------------------

def _decision(
    evidence: dict,
    verdict: str,
    confidence: str,
    chosen: dict | None,
    via: str | None,
    reason: str,
    folds: list[str] | None = None,
    quote: str | None = None,
) -> dict:
    return {
        "headword": evidence["headword"],
        "index_pages": evidence["index_pages"],
        "v1_verdict": "uncertain",
        "decision": verdict,
        "confidence": confidence,
        "chosen_entry": chosen,
        "matched_via": via,
        "folds": folds or [],
        "quote": quote,
        "reason": reason,
        "evidence": evidence,
    }


def _chosen(entry: dict, source: str) -> dict:
    return {
        "headword": entry.get("headword"),
        "id": entry.get("id"),
        "page": entry.get("page"),
        "source": source,
    }


def _entry_from_candidate(cand: dict, evidence: dict) -> dict:
    """Attach the dataset id when the book candidate is also in the dataset."""
    if cand.get("id") or cand["source"] == "dataset":
        return _chosen(cand, cand["source"])
    for ds in evidence["nearest_dataset"]:
        if squash(ds["headword"]) == squash(cand["headword"]):
            return _chosen({**cand, "id": ds.get("id")}, "book+dataset")
    return _chosen(cand, "book")


def _candidate_key(cand: dict) -> tuple:
    return (len(cand["folds"]), cand["distance"],
            0 if cand.get("on_index_page") else 1, -cand["similarity"])


def _pick(cands: list[dict], allowed: set[str], headword: str) -> dict | None:
    """Best candidate whose difference is explained by ``allowed`` folds."""
    ok = [
        c for c in cands
        if c["distance"] <= 1 and set(c["folds"]) <= allowed
        and _same_edges_folded(headword, c["headword"])
    ]
    return sorted(ok, key=_candidate_key)[0] if ok else None


def decide(evidence: dict) -> dict:
    """One verdict for one headword, strongest evidence first.

    Why this order: an exact match is proof; the book having the entry as a
    headword with no dataset counterpart means it is genuinely missing; a
    truncated compound is the index abbreviating an entry; a statement in the
    book that the form is a variant is nearly proof; and a folded match is a
    guess whose confidence depends on which fold was needed.  Only when no
    entry can be named does a text occurrence keep the row uncertain, and only
    when the cited page offers a plausible misread does it become an index
    error.
    """
    h = evidence["headword"]

    # The index sometimes lists an inline explanation as if it were a
    # headword ("fisso (for fit-zo)"); that is not a word.
    if re.search(r"\(for [^)]*\)", h):
        return _decision(evidence, "index_error", "medium", None, None,
                         "the index row is an inline explanation, not a headword: "
                         "it says the form stands for another word")

    # 1. Exact normalized/canonical match in the dataset.
    for match in evidence["normalized_matches"]:
        return _decision(evidence, "spelling_variant", "high",
                         _chosen(match, "dataset"), "normalized",
                         f"the dataset has {match['headword']!r} after normalization")
    for match in evidence["canonical_matches"]:
        return _decision(evidence, "spelling_variant", "high",
                         _chosen(match, "dataset"), "canonical",
                         f"the dataset has {match['headword']!r} after canonical "
                         "transliteration")

    # 2. Exact Ge'ez script match (only when the whole form converted).
    if evidence["geez"]["ok"]:
        for match in evidence["geez_matches"]:
            return _decision(evidence, "spelling_variant", "high",
                             _chosen(match, "dataset"), "geez",
                             f"the Ge'ez form {match['geez']!r} equals the script of "
                             f"{match['headword']!r}")

    # 3. The book has an exact headword the dataset does not: truly missing.
    for cand in evidence["nearest_book"]:
        if cand["similarity"] < 0.999 or cand["page"] not in evidence["index_pages"]:
            continue
        explained = [
            c for c in evidence["nearest_dataset"]
            if _same_edges_folded(h, c["headword"])
            and set(c["folds"]) <= {"notation", "vowel", "gemination", "laryngeal"}
        ]
        if explained:
            continue
        return _decision(
            evidence, "truly_missing", "medium",
            _chosen(cand, "book"), "book headword",
            f"the book has the entry {cand['headword']!r} on the cited page "
            "and the dataset has no counterpart",
            quote=f"{cand['headword']}: {cand.get('definition') or '(entry headword)'}",
        )

    # 4. The index truncated a compound headword.
    tr = evidence["truncation"]
    if tr:
        return _decision(evidence, "spelling_variant", "medium",
                         _chosen(tr, tr["source"]), "compound truncation",
                         f"the index lists the first word of the compound entry "
                         f"{tr['headword']!r}")

    # 5. The book itself says the form is a variant ("also ...", "variant:").
    st = evidence["variant_statement"]
    if st:
        return _decision(evidence, "spelling_variant", "medium",
                         _chosen(st, "book"), "book statement",
                         f"the book entry {st['headword']!r} says {st['keyword']!r}: "
                         f"{st['quote']}")

    # 6. Optional affix notation, e.g. (a)qälälä is filed as qälälä.
    for match in evidence["optional_prefix_matches"]:
        return _decision(evidence, "spelling_variant", "medium",
                         _chosen(match, match["source"]), "optional affix",
                         f"removing the parenthetical affix gives {match['headword']!r}")

    # 7. A near entry whose difference is only notation or a vowel.
    same_page = evidence["same_page"]
    pool = same_page + evidence["nearest_dataset"]
    cand = _pick(pool, {"notation", "vowel"}, h)
    if cand:
        folds = set(cand["folds"])
        return _decision(evidence, "spelling_variant",
                         "medium" if folds else "high",
                         _entry_from_candidate(cand, evidence), "fold",
                         f"{cand['headword']!r} differs only by "
                         f"{'/'.join(sorted(folds)) or 'nothing'}",
                         sorted(folds))

    # 8. The same, but the match needs gemination or a laryngeal: report the
    #    fold and cap the confidence, per the honesty rule.  Only entries on
    #    the cited page are considered, and at most two fold kinds: more than
    #    that is a coincidence, not a variant.
    cand = _pick(same_page, {"notation", "vowel", "gemination", "laryngeal"}, h)
    if cand and len(cand["folds"]) <= 2:
        return _decision(evidence, "spelling_variant", "low",
                         _entry_from_candidate(cand, evidence), "fold",
                         f"{cand['headword']!r} needs the fold(s) "
                         f"{'/'.join(cand['folds'])}; reported at low confidence",
                         cand["folds"])

    # 8b. A dataset entry that needs a laryngeal fold is still worth naming:
    #     ḥariir / harir are one word in Arabic, and the fold is reported.
    cand = _pick(evidence["nearest_dataset"], {"notation", "vowel", "laryngeal"}, h)
    if cand and "laryngeal" in cand["folds"] and len(cand["folds"]) <= 2:
        return _decision(evidence, "spelling_variant", "low",
                         _chosen(cand, "dataset"), "fold",
                         f"{cand['headword']!r} needs the fold(s) "
                         f"{'/'.join(cand['folds'])}; reported at low confidence",
                         cand["folds"])

    # 9. A same-page entry that differs by one consonant: the index reading
    #    is probably wrong, but only when the form has no exact trace in the
    #    text and the candidate is clearly better than every other one.  A
    #    reconstructed form (*rgbāg) is never a target.
    if not evidence["text_occurrences"]:
        close = sorted(
            (c for c in same_page
             if c["distance"] <= 1 and "consonant" in c["folds"]
             and c["similarity"] >= 0.85 and not c["headword"].startswith("*")),
            key=lambda c: -c["similarity"],
        )
        if close and (len(close) == 1
                      or close[1]["similarity"] <= close[0]["similarity"] - 0.05):
            cand = close[0]
            return _decision(
                evidence, "index_error", "low",
                _entry_from_candidate(cand, evidence), "book page",
                f"the form occurs nowhere in the book; the cited page has "
                f"{cand['headword']!r} at distance {cand['distance']} and "
                f"similarity {cand['similarity']}, so the index reading is "
                "probably a misreading of it",
                cand["folds"])

    # 10. The form occurs in running text but no entry can be named.
    if evidence["text_occurrences"] or evidence["fuzzy_text_occurrences"]:
        occ = (evidence["text_occurrences"] or evidence["fuzzy_text_occurrences"])[0]
        return _decision(evidence, "still_uncertain", "low", None, None,
                         f"occurs in running text ({occ['headword']!r}, p{occ['page']}: "
                         f"{occ['quote']}) but never as an entry headword; what is missing "
                         "is an entry attestation or a variant statement")

    # 11. Nothing in the book at all.
    best = max(
        [c["similarity"] for c in evidence["nearest_dataset"]]
        + [c["similarity"] for c in evidence["nearest_book"]]
        + [0.0]
    )
    if best < 0.8:
        return _decision(evidence, "index_error", "low", None, None,
                         "no trace of this form in the book or the dataset")
    return _decision(evidence, "still_uncertain", "low", None, None,
                     "the closest forms are similar but not close enough to claim; "
                     "what is missing is a book attestation or a Ge'ez match")


def summarize(rows: list[dict]) -> dict:
    """Counts per decision, confidence, and how many moved off ``uncertain``."""
    decisions = Counter(r["decision"] for r in rows)
    confidence = Counter(r["confidence"] for r in rows)
    return {
        "uncertain_in": len(rows),
        "decisions": dict(sorted(decisions.items())),
        "confidence": dict(sorted(confidence.items())),
        "changed_from_v1": sum(1 for r in rows if r["decision"] != "still_uncertain"),
        "still_uncertain": decisions.get("still_uncertain", 0),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gap", type=Path, default=DEFAULT_GAP)
    ap.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    ap.add_argument("--geez-index", type=Path, default=DEFAULT_GEEZ_INDEX)
    ap.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    ap.add_argument("--pages", type=Path, default=DEFAULT_PAGES)
    ap.add_argument("--ethi-map", type=Path, default=DEFAULT_ETHI_MAP)
    ap.add_argument("--arab-map", type=Path, default=DEFAULT_ARAB_MAP)
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = ap.parse_args(argv)

    uncertain = load_uncertain(args.gap)
    inventory = load_lexicon(args.dataset)
    book = load_book(args.pages)
    search = build_search(book)
    book_heads = build_book_heads(search)
    geez_forms = parse_geez_index(args.geez_index)
    cross_refs = load_cross_references(args.pages)
    mapping = None
    if args.ethi_map.exists() and args.arab_map.exists():
        mapping, _ = build_mapping(args.ethi_map, args.arab_map)

    rows = []
    for item in uncertain:
        ev = collect_evidence(item["headword"], item["index_pages"], inventory,
                              book, search, book_heads, geez_forms, mapping,
                              cross_refs)
        rows.append(decide(ev))

    summary = summarize(rows)
    payload = {
        "source": {
            "gap": str(args.gap),
            "index": str(args.index),
            "geez_index": str(args.geez_index),
            "dataset": str(args.dataset),
            "book_pages": str(args.pages),
        },
        "method": (
            "deep pass over the 64 uncertain rows: canonical transliteration, "
            "Latin-to-Ge'ez conversion, exact Ge'ez fields, Levenshtein ranking, "
            "exact and fuzzy page-text search, and book cross-references; "
            "gemination/laryngeal/schwa folds are reported and capped at low"
        ),
        "counts": summary,
        "v1": {"uncertain": 64, "spelling_variant": 156, "index_error": 10,
               "truly_missing": 1},
        "entries": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print(f"uncertain in : {summary['uncertain_in']}")
    for key, value in summary["decisions"].items():
        print(f"  {key:16s}: {value}")
    print(f"changed from v1: {summary['changed_from_v1']}")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
