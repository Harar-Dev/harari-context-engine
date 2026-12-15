"""Classify the index headwords that the dictionary dataset does not contain.

Why this module exists: Leslau's printed index lists every headword of the
dictionary, so it is the ground truth for *what should exist*.  The built
dataset (31,756 entries) still lacks a few hundred of them.  Each gap is one
of three things - a spelling variant the matcher failed on, an entry the page
extraction never produced, or an index reading that is not a word - and only
evidence from the book can tell them apart.  This module does that triage
mechanically and writes a proposal artifact; it never edits the dataset.

The index list is ``headwords/headwords_index.txt`` (page | headword), the
same list the earlier reconciliation counted (360 -> 240 after re-reads).
The English-Harari index is not used as a headword list: it contains phrases
and inflected forms, not dictionary headwords, and it feeds no count.

Matching uses ``harari_ctx.normalize`` (the project normalizer) and two
stricter folds derived from it:

- ``loose``: normalized, punctuation removed (what a human would call the
  same string ignoring spaces and marks);
- ``squash``: loose with spaces removed, so ``ad dalaha`` and ``addalaha``
  compare equal - the page extraction and the index disagree on spacing all
  the time.

A squash match is only trusted for strings of at least ``MIN_SQUASH_LEN``
characters: for ``be`` or ``hi`` any two short entries would collide.

For every missing headword the whole book (all 152 page extractions) is
searched at once for attestation, both as an entry headword and as a phrase
in entry text (definitions, examples, etymology).  Text matches are found on
a normalized token sequence and quoted from the original tokens, so a quote
is always the book's own words.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from .normalize import normalize
from .translit import to_canonical

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX = Path("/home/hash/projects/harari/headwords/headwords_index.txt")
DEFAULT_GEEZ_INDEX = Path("/home/hash/projects/harari/extracted/index/pages")
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_PAGES = Path("/home/hash/projects/harari/extracted/dictionary")
DEFAULT_OUTPUT = ROOT / "results" / "index_gap.json"

# Pages up to this number are dictionary entries; after it the extraction
# holds the index itself, which is not independent evidence for a headword.
DICTIONARY_LAST_PAGE = 175

MIN_SQUASH_LEN = 3      # shorter folded strings collide by accident
VARIANT_SIM = 0.90      # a near-identical entry is the same word
TRACE_SIM = 0.80        # below this the book has no trace of the form
QUOTE_WINDOW = 8       # raw tokens kept on each side of a text match


# ---------------------------------------------------------------------------
# Comparison keys
# ---------------------------------------------------------------------------

# Glyph confusions that are notation, not phonology: ħ is the IPA spelling of
# ḥ (and normalize drops it entirely, which merged unrelated words), ı is a
# dotless i, ŋ a nasal with no fidel of its own.
NOTATION = {"ħ": "ḥ", "ı": "i", "ŋ": "n"}


def loose(s: str) -> str:
    """Normalized, punctuation removed, spaces collapsed.

    ``to_canonical`` first unifies the documented notation variants
    (x/ḫ/kh, č/ch/c, š/sh, the apostrophe glyphs, ā/â) so two spellings of one
    word compare, then ``normalize`` strips the remaining marks.  Unicode
    letters are kept (``\\w``): ``ə`` and ``æ`` are real parts of the spelling
    and dropping them merged ``ərāz`` with ``raz``.
    """
    s = "".join(NOTATION.get(c, c) for c in (s or ""))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", normalize(to_canonical(s)))).strip()


def squash(s: str) -> str:
    """Loose without spaces: the extraction and the index split words freely."""
    return loose(s).replace(" ", "")


def similarity(a: str, b: str) -> float:
    """Ratio on loose strings; one ruler for every candidate.

    Loose, not normalize: the apostrophe glyphs (ʼ ʾ ' ’) are notation, and
    normalize keeps them apart, which made two spellings of one word score 0.75.
    """
    return SequenceMatcher(None, loose(a), loose(b)).ratio()


VOWELS = set("aeiouəæɛɔɑɨ")


def skeleton(s: str) -> str:
    """Consonants only, spaces removed: what OCR variants usually agree on."""
    return "".join(c for c in squash(s) if c not in VOWELS)


def likely_variant(headword: str, candidate: str) -> bool:
    """Whether ``candidate`` is plausibly the same word as ``headword``.

    Two independent bars: a high ratio (>= VARIANT_SIM) or the same consonant
    skeleton with a decent ratio.  Both require the edges to agree, because
    stem matches ("abada" / "abadan") score high but are different words.
    """
    if not candidate or not _same_edges(headword, candidate):
        return False
    r = similarity(headword, candidate)
    if r >= VARIANT_SIM:
        return True
    sk = skeleton(headword)
    return bool(sk) and len(sk) >= 2 and sk == skeleton(candidate) and r >= 0.8


def geez_key(s: str) -> str:
    """Ge'ez comparison key: script only, whitespace removed."""
    return re.sub(r"\s+", "", s or "")


HAS_GEEZ = re.compile(r"[\u1200-\u137F]")


def is_geez_script(s: str) -> bool:
    return bool(s) and bool(HAS_GEEZ.search(s))


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load_index(path: Path = DEFAULT_INDEX) -> list[dict]:
    """Index headwords with every printed page number, deduped by normalize.

    The index repeats a headword when it spans pages; the first page is the
    entry's own page and is what a search should prefer.
    """
    seen: dict[str, dict] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "|" not in line:
            continue
        page, headword = line.split("|", 1)
        headword = headword.strip()
        if not headword:
            continue
        key = normalize(headword)
        row = seen.setdefault(key, {"headword": headword, "pages": []})
        p = int(page.strip())
        if p not in row["pages"]:
            row["pages"].append(p)
    for row in seen.values():
        row["pages"].sort()
    return sorted(seen.values(), key=lambda r: (r["pages"][0], r["headword"]))


def parse_geez_index(pages_dir: Path = DEFAULT_GEEZ_INDEX) -> dict[str, list[str]]:
    """Latin headword (squashed) -> Ge'ez script spellings from the index.

    The Ge'ez/Arabic index pages write ``Ge'ez Latin 'gloss'``; only the
    Ge'ez-script lines are useful here (the Arabic ones give no Ge'ez form).
    """
    out: dict[str, list[str]] = defaultdict(list)
    for path in sorted(Path(pages_dir).glob("page_1*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(
                r"^([\u1200-\u137F](?:[\u1200-\u137F\s]*[\u1200-\u137F])?)\s+(\S.*)$",
                line.strip(),
            )
            if not m:
                continue
            script, rest = m.group(1), m.group(2)
            latin = re.split(r"['‘]", rest, maxsplit=1)[0].strip()
            for form in re.split(r",\s*", latin):
                form = form.strip()
                if form:
                    out[squash(form)].append(geez_key(script))
    return dict(out)


def load_inventory(path: Path = DEFAULT_DATASET) -> list[dict]:
    """Dataset entries reduced to what matching needs."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data["entries"] if isinstance(data, dict) else data
    out = []
    for e in entries:
        headword = (e.get("headword") or "").strip()
        if not headword:
            continue
        senses = e.get("senses") or [{}]
        out.append({
            "id": e.get("id"),
            "headword": headword,
            "geez": (e.get("headword_geez") or "").strip(),
            "part_of_speech": e.get("part_of_speech"),
            "definition": (senses[0].get("definition") or "").strip(),
            "page": (e.get("source") or {}).get("page"),
            "norm": normalize(headword),
            "loose": loose(headword),
            "squash": squash(headword),
        })
    return out


def entry_text(e: dict) -> str:
    """Every readable string of one page entry, for phrase attestation."""
    parts = [e.get("headword") or "", e.get("part_of_speech") or "",
             e.get("phonetic_notes") or ""]
    for s in e.get("senses") or []:
        parts += [s.get("definition") or "", s.get("usage_notes") or ""]
        for x in s.get("examples") or []:
            parts += [x.get("text") or "", x.get("translation") or "",
                      x.get("literal_translation") or ""]
    et = e.get("etymology") or {}
    parts.append(et.get("notes") or "")
    for c in et.get("cognates") or []:
        for f in c.get("forms") or []:
            parts += [f.get("word") or "", f.get("meaning") or ""]
    for d in e.get("derived_forms") or []:
        parts += [d.get("form") or "", d.get("definition") or ""]
    for x in e.get("cross_references") or []:
        parts.append(x.get("target") or "" if isinstance(x, dict) else str(x))
    return " ".join(p for p in parts if p)


def load_book(pages_dir: Path = DEFAULT_PAGES) -> dict[int, list[dict]]:
    """Page number -> entries with their text, ready for searching."""
    book: dict[int, list[dict]] = {}
    for path in sorted(Path(pages_dir).glob("page_*.json")):
        m = re.search(r"(\d+)", path.name)
        if not m:
            continue
        page = int(m.group(1))
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data["entries"] if isinstance(data, dict) else data
        rows = []
        for e in entries:
            headword = (e.get("headword") or "").strip()
            senses = e.get("senses") or [{}]
            text = entry_text(e)
            # Leslau groups alternative spellings in one headword
            # ("irāz, ərāz"); each is the same entry, so each may attest.
            alts = {squash(x) for x in headword.split(",") if squash(x)}
            rows.append({
                "headword": headword,
                "alts": alts,
                "norm": normalize(headword),
                "loose": loose(headword),
                "squash": squash(headword),
                "part_of_speech": e.get("part_of_speech"),
                "definition": (senses[0].get("definition") or "").strip(),
                "text": text,
                "tokens": _tokens_with_norm(text),
            })
        book[page] = rows
    return book


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------

def _tokens_with_norm(text: str) -> list[tuple[str, str]]:
    """Raw tokens paired with their normalized form (1:1, no splitting)."""
    return [(t, normalize(t)) for t in (text or "").split()]


def find_phrase(tokens: list[tuple[str, str]], phrase: str) -> tuple[int, int] | None:
    """Token span of ``phrase`` in a token list, compared token by token."""
    want = [t for t in (normalize(w) for w in phrase.split()) if t]
    if not want:
        return None
    norm = [t[1] for t in tokens]
    n = len(want)
    for i in range(len(norm) - n + 1):
        if norm[i:i + n] == want:
            return i, i + n
    return None


def quote_around(tokens: list[tuple[str, str]], span: tuple[int, int]) -> str:
    """The book's own words around a match, with the match window trimmed."""
    toks = [t[0] for t in tokens]
    start, end = span
    lo = max(0, start - QUOTE_WINDOW)
    hi = min(len(toks), end + QUOTE_WINDOW)
    prefix = "..." if lo else ""
    suffix = "..." if hi < len(toks) else ""
    return prefix + " ".join(toks[lo:hi]) + suffix


def build_search(book: dict[int, list[dict]]) -> dict:
    """Flat entry list plus a first-token postings list.

    Why: phrase search over every entry for every missing headword is the
    hot loop; a phrase can only start where its first token occurs.
    """
    rows = [(page, e) for page in sorted(book) for e in book[page]]
    by_token: dict[str, list[int]] = defaultdict(list)
    for i, (_, e) in enumerate(rows):
        for t in {tok[1] for tok in e["tokens"]}:
            by_token[t].append(i)
    return {"rows": rows, "by_token": by_token}


def attestations(
    headword: str,
    search: dict,
    text: bool = True,
) -> list[dict]:
    """Every place the book has this form: entry headword or running text."""
    h_sq = squash(headword)
    out = []
    for page, e in search["rows"]:
        if h_sq in e["alts"] and len(h_sq) >= MIN_SQUASH_LEN:
            out.append({
                "page": page,
                "kind": "headword",
                "dictionary": page <= DICTIONARY_LAST_PAGE,
                "headword": e["headword"],
                "alts": sorted(e["alts"]),
                "part_of_speech": e["part_of_speech"],
                "definition": e["definition"],
                "quote": (e["headword"] + (" " + e["definition"] if e["definition"] else "")).strip(),
            })
    if not text or out:
        return out
    first = next((t for t in (normalize(w) for w in headword.split()) if t), None)
    if not first:
        return out
    for i in search["by_token"].get(first, []):
        page, e = search["rows"][i]
        span = find_phrase(e["tokens"], headword)
        if span:
            out.append({
                "page": page,
                "kind": "text",
                "dictionary": page <= DICTIONARY_LAST_PAGE,
                "headword": e["headword"],
                "part_of_speech": e["part_of_speech"],
                "definition": e["definition"],
                "quote": quote_around(e["tokens"], span),
            })
    return out


def _first_key(s: str) -> str:
    """Pruning class for the first character.

    Exact first characters are too strict: ``æxista`` and ``əxista`` are the
    same word but start with different vowel glyphs.  Vowel and h-type
    notation therefore share one class; everything else stays itself.
    """
    if not s:
        return ""
    c = s[0]
    if c in VOWELS:
        return "@vowel"
    if c in "hḥ":
        return "@h"
    return c


def _best(candidates: list[dict], headword: str, key: str = "loose") -> dict | None:
    """Highest-similarity candidate, with cheap pruning to stay linear-ish."""
    h_loose = loose(headword)
    if not h_loose:
        return None
    h_first = _first_key(h_loose)
    best, best_r = None, 0.0
    for c in candidates:
        other = c[key]
        if not other or _first_key(other) != h_first:
            continue
        if abs(len(other) - len(h_loose)) > 8:
            continue
        sm = SequenceMatcher(None, h_loose, other)
        if sm.quick_ratio() <= best_r:
            continue
        r = sm.ratio()
        if r > best_r:
            best, best_r = c, r
    if best is None:
        return None
    return {**best, "similarity": round(best_r, 3)}


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def _edge(c: str) -> str:
    """Edge class: all vowels are one class, a vowel vs a consonant is not.

    Why: "birkə" / "birka" differ only in the final vowel and are one word,
    while "abada" / "abadan" end in a vowel vs a consonant and are not.
    """
    return "@vowel" if c in VOWELS else c


def _same_edges(a: str, b: str) -> bool:
    """First and last edge classes agree.

    Why: a high similarity ratio alone matched a stem ("abada" vs "abadan");
    a variant of one word keeps its edges, a suffixed or different word does not.
    """
    x, y = loose(a), loose(b)
    return (bool(x) and bool(y)
            and _edge(x[0]) == _edge(y[0]) and _edge(x[-1]) == _edge(y[-1]))


def classify_one(
    headword: str,
    index_pages: list[int],
    inventory: list[dict],
    book: dict[int, list[dict]],
    geez_forms: dict[str, list[str]],
    search: dict | None = None,
    book_heads: list[dict] | None = None,
) -> dict:
    """One verdict for one missing index headword, from the strongest evidence.

    Precedence, strongest first:
    1. the dataset already has the word under a squash-equal spelling or the
       same Ge'ez script -> spelling_variant, named entry;
    2. the book attests the form as an entry headword and the dataset has no
       near-identical entry -> truly_missing with the book as evidence;
    3. the book attests it as a headword and the dataset has a near-identical
       entry -> spelling_variant of that entry;
    4. the book and dataset agree on a near-identical form -> spelling_variant
       (the index is the odd spelling out);
    5. the book has no trace but the dataset has a near-identical entry ->
       index_error (the index form is a misreading of an existing entry);
    6. nothing resembles it anywhere -> index_error;
    7. otherwise uncertain, with the best candidates attached.
    """
    search = search if search is not None else build_search(book)
    if book_heads is None:
        book_heads = [{"headword": e["headword"], "loose": e["loose"],
                       "page": p} for p, e in search["rows"]]

    h_sq = squash(headword)
    h_len = len(h_sq)
    script_forms = geez_forms.get(h_sq, []) if h_len >= MIN_SQUASH_LEN else []

    ds_exact = [e for e in inventory
                if h_len >= MIN_SQUASH_LEN and e["squash"] == h_sq]
    ds_geez = []
    for e in inventory:
        if not is_geez_script(e.get("geez")):
            continue
        ek = geez_key(e["geez"])
        for sf in script_forms:
            # Exact script only: a fuzzy match let በስሳስ name an entry whose
            # headword is unrelated, and the script is the strongest evidence
            # we have, so it must agree exactly.
            if ek == sf:
                ds_geez.append({**e, "geez_similarity": 1.0})
                break
    ds_geez.sort(key=lambda e: similarity(headword, e["headword"]), reverse=True)

    # Single letters match every running token, so text search needs a
    # minimum length to mean anything.
    atts = attestations(headword, search, text=h_len >= MIN_SQUASH_LEN)
    # The index pages repeat the headword list, so they are not independent
    # evidence; only dictionary pages can confirm an entry.
    head_atts = [a for a in atts if a["kind"] == "headword" and a["dictionary"]]
    text_atts = [a for a in atts if a["kind"] == "text" and a["dictionary"]]
    index_only = [a for a in atts if not a["dictionary"]]
    ds_best = _best(inventory, headword)
    book_best = _best(book_heads, headword)
    ds_sim = ds_best["similarity"] if ds_best else 0.0
    book_sim = book_best["similarity"] if book_best else 0.0

    row: dict = {
        "headword": headword,
        "index_pages": index_pages,
        "verdict": "uncertain",
        "confidence": "low",
        "matched_entry": None,
        "matched_via": None,
        "page": None,
        "quote": None,
        "proposed_entry": None,
        "book_candidates": [],
        "dataset_candidates": [],
        "note": None,
    }
    if ds_best:
        row["dataset_candidates"].append({
            "headword": ds_best["headword"], "id": ds_best["id"],
            "similarity": ds_best["similarity"],
        })
    if book_best:
        row["book_candidates"].append({
            "headword": book_best["headword"], "page": book_best["page"],
            "similarity": book_best["similarity"],
        })

    def variant(entry: dict, via: str, conf: str) -> dict:
        row.update({
            "verdict": "spelling_variant",
            "confidence": conf,
            "matched_entry": {
                "headword": entry["headword"], "id": entry.get("id"),
                "page": entry.get("page"),
                "similarity": (entry.get("similarity")
                               or entry.get("geez_similarity")
                               or round(similarity(headword, entry["headword"]), 3)),
            },
            "matched_via": via,
        })
        return row

    # 1. The dataset already has the word under another spelling.
    if ds_exact:
        conf = "high" if (head_atts or text_atts) else "medium"
        return variant(ds_exact[0], "squash", conf)
    if ds_geez:
        return variant(ds_geez[0], "geez", "high" if head_atts else "medium")

    # 2/3. The book attests the form as an entry headword.
    if head_atts:
        a = next((x for x in head_atts if x["page"] in index_pages), head_atts[0])
        # The book itself may list the alternative spelling ("irāz, ərāz");
        # if the dataset has one of the alternatives, this form is a variant.
        alt_matches = [e for e in inventory
                       for alt in a["alts"] if e["squash"] == alt]
        if alt_matches:
            return variant(alt_matches[0], "book alternative", "medium")
        sk = skeleton(headword)
        if (ds_best and likely_variant(headword, ds_best["headword"])
                or (ds_best and len(sk) >= 3
                    and sk == skeleton(ds_best["headword"]))):
            return variant(ds_best, "book+dataset", "medium")
        conf = ("high" if ds_sim < 0.75 else "medium" if ds_sim < VARIANT_SIM
                else "low")
        row.update({
            "verdict": "truly_missing",
            "confidence": conf if a["page"] in index_pages else "low",
            "page": a["page"],
            "quote": a["quote"],
            "proposed_entry": {
                "headword": a["headword"],
                "page": a["page"],
                "part_of_speech": a["part_of_speech"],
                "definition": a["definition"],
                "evidence": "entry headword in the book extraction",
            },
            "note": (f"closest dataset entry {ds_best['headword']!r} "
                     f"({ds_sim:.2f}); check it before adding"
                     if ds_best else None),
        })
        return row

    # 2b. The form occurs in running text only.
    if text_atts:
        a = next((x for x in text_atts if x["page"] in index_pages), text_atts[0])
        if ds_best and likely_variant(headword, ds_best["headword"]):
            return variant(ds_best, "dataset", "low")
        row.update({
            "page": a["page"],
            "quote": a["quote"],
            "note": ("occurs in running text but not as an entry headword; "
                     "no entry can be proposed from this alone"),
        })
        return row

    # 4. The book and the dataset agree on a near-identical form.
    if (book_best and ds_best and book_sim >= TRACE_SIM
            and squash(book_best["headword"]) == squash(ds_best["headword"])
            and likely_variant(headword, ds_best["headword"])):
        return variant(ds_best, "book+dataset", "medium")

    # 5. No book trace, but the dataset has a near-identical entry.
    if ds_best and ds_sim >= VARIANT_SIM and book_sim < TRACE_SIM:
        row.update({
            "verdict": "index_error",
            "confidence": "medium",
            "matched_entry": {
                "headword": ds_best["headword"], "id": ds_best["id"],
                "page": ds_best["page"], "similarity": ds_best["similarity"],
            },
            "note": ("the index form does not occur in the book; the dataset "
                     "has a near-identical entry, so the index reading is "
                     "probably wrong"),
        })
        return row

    # 6. Nothing resembles it anywhere.
    if book_sim < TRACE_SIM and ds_sim < TRACE_SIM:
        row.update({
            "verdict": "index_error",
            "confidence": "medium" if max(book_sim, ds_sim) < 0.7 else "low",
            "note": "no trace of this form in the book or the dataset",
        })
        return row

    # 7. Something close exists, but nothing proves identity.
    note = (
        f"closest book form {book_best['headword'] if book_best else None!r} "
        f"({book_sim:.2f}), closest dataset entry "
        f"{ds_best['headword'] if ds_best else None!r} ({ds_sim:.2f})"
    )
    if index_only:
        note += (f"; the only book attestation is on the index itself "
                 f"(p{index_only[0]['page']} {index_only[0]['headword']!r})")
    row["note"] = note
    return row


def build_gaps(
    index: list[dict],
    inventory: list[dict],
    book: dict[int, list[dict]],
    geez_forms: dict[str, list[str]],
) -> list[dict]:
    """Missing index headwords, each classified."""
    inv = {e["norm"] for e in inventory}
    search = build_search(book)
    book_heads = [{"headword": e["headword"], "loose": e["loose"], "page": p}
                  for p, e in search["rows"]]
    rows = []
    for item in index:
        if item["headword"] and normalize(item["headword"]) in inv:
            continue
        rows.append(classify_one(
            item["headword"], item["pages"], inventory, book, geez_forms,
            search=search, book_heads=book_heads))
    return rows


def summarize(rows: list[dict]) -> dict:
    """Counts per verdict and confidence, plus the index size."""
    verdicts: dict[str, int] = defaultdict(int)
    confidence: dict[str, int] = defaultdict(int)
    for r in rows:
        verdicts[r["verdict"]] += 1
        confidence[r["confidence"]] += 1
    return {
        "missing": len(rows),
        "verdicts": dict(sorted(verdicts.items())),
        "confidence": dict(sorted(confidence.items())),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    ap.add_argument("--geez-index", type=Path, default=DEFAULT_GEEZ_INDEX)
    ap.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    ap.add_argument("--pages", type=Path, default=DEFAULT_PAGES)
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = ap.parse_args(argv)

    index = load_index(args.index)
    geez_forms = parse_geez_index(args.geez_index)
    inventory = load_inventory(args.dataset)
    book = load_book(args.pages)
    rows = build_gaps(index, inventory, book, geez_forms)
    summary = summarize(rows)
    summary["index_headwords"] = len(index)
    summary["index_headwords_geez_forms"] = sum(
        1 for i in index if geez_forms.get(squash(i["headword"])))
    summary["dataset_entries"] = len(inventory)
    summary["book_pages"] = len(book)

    payload = {
        "source": {
            "index": str(args.index),
            "geez_index": str(args.geez_index),
            "dataset": str(args.dataset),
            "book_pages": str(args.pages),
        },
        "method": (
            "normalize() diff of the printed index against the dataset; "
            "whole-book attestation by headword and by phrase in entry text; "
            "squash/Ge'ez/similarity evidence decides each verdict"
        ),
        "counts": summary,
        "entries": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"index headwords: {len(index)}")
    print(f"missing        : {summary['missing']}")
    for k, v in summary["verdicts"].items():
        print(f"  {k:16s}: {v}")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
