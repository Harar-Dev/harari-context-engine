"""Cross-language cognate and parallel-lexeme linking for the Harari lexicon.

WHY: Leslau's dictionary records cognates and loan sources in prose inside each
entry ("from Ar. bila", "G. ʾabra 'be dry'").  Those citations are the only
etymological evidence we have, but they are not machine-checkable as prose.
This module lifts every citation into one record per (Harari lexeme, parallel
form), adds the consonant skeleton and gloss match, and keeps the source
locator so each link can be audited instead of trusted.

Two kinds of evidence are used, and they are never mixed silently:

* etymology citations from ``dataset.slim.json`` -> ``cognate`` / ``loanword``
* explicit translation pairs from the parallel corpus -> ``translation_equivalent``

A form is never invented.  If the source only gives a translation, the link is
labelled as a translation; if a citation cannot be used, it is ``rejected``
with the reason.  Consonant-skeleton comparison ignores vowels and applies a
small, documented set of Semitic/Harari correspondences; uncertainty is stated
in the evidence string and reflected in the confidence.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths and vocabulary
# ---------------------------------------------------------------------------

DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_PARALLEL = Path("results/parallel_corpus.jsonl")
DEFAULT_OROMO = Path(
    "/home/hash/projects/harari/external_sources/corpus/harari_oromo_amharic.jsonl"
)

TARGET_LANGS = ("ar", "gez", "am", "ti", "om")

LANG_NAMES = {
    "ar": "Arabic",
    "gez": "Ge'ez",
    "am": "Amharic",
    "ti": "Tigrinya",
    "om": "Oromo",
}

# Leslau mixes short and long labels for the same language.  Tigre (Te.) is
# deliberately absent: it is not Tigrinya and must not be folded into it.
LANG_LABELS = {
    "ar": {"Ar.", "Ar", "Arabic"},
    "gez": {"G.", "Geez", "Ge'ez", "Eth.", "Ethiopic"},
    "am": {"Amh.", "Amh", "Amharic"},
    "ti": {"Tna.", "Tna", "Tigrinya"},
    "om": {"Ga.", "Ga", "Galla", "Oromo", "Orom."},
}

# Labels that name a language only generically.  They are still usable, but a
# link built on one must not claim high confidence.
GENERIC_LABELS = {"Eth.", "Ethiopic"}

LANG_FROM_LABEL = {
    label: code for code, labels in LANG_LABELS.items() for label in labels
}

RELATIONS = ("cognate", "loanword", "translation_equivalent", "rejected")
CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}

PLACEHOLDER_WORDS = {"", "-", "?", "??", "...", "…", "etc.", "cf."}

# ---------------------------------------------------------------------------
# Consonant skeletons
# ---------------------------------------------------------------------------

# Characters that carry a consonant identity but are not plain ASCII letters.
# Vowels are mapped to None: the skeleton is about consonants only.
_CHAR_MAP = {
    # glottal / pharyngeal
    "ʾ": "ʔ", "ʼ": "ʔ", "ʔ": "ʔ", "'": "ʔ", "`": "ʔ",
    "ʿ": "ʕ", "ʻ": "ʕ", "ʕ": "ʕ",
    "ḥ": "H", "ħ": "H", "Ḥ": "H",
    "ḫ": "x", "χ": "x", "х": "x",
    # gutturals / velars
    "ġ": "G", "ğ": "G", "ǧ": "G", "ḡ": "G",
    "ḳ": "K",
    # sibilants and affricates
    "š": "S", "ʃ": "S", "ś": "S", "Š": "S",
    "č": "c", "ç": "c", "ć": "c", "Č": "c",
    "ż": "Z", "ž": "Z", "Ž": "Z",
    # emphatics
    "ṭ": "T", "ṯ": "T", "ť": "T", "Ṭ": "T",
    "ḍ": "D", "ḏ": "D", "đ": "D", "ð": "D", "ď": "D", "Ḍ": "D",
    # nasals / liquids
    "ñ": "n", "ň": "n", "ṅ": "n", "ŋ": "n", "ṇ": "n",
    "ḷ": "L", "ł": "L", "ḻ": "L",
    "ṛ": "r", "ṟ": "r", "ʀ": "r",
    "ḇ": "b", "ḃ": "b",
    # vowels (explicit, so diacritic forms never leak into the skeleton)
    "ä": None, "ā": None, "á": None, "à": None, "â": None, "å": None,
    "ã": None, "ą": None, "ă": None, "ɛ": None, "ɔ": None, "ə": None,
    "ĕ": None, "ē": None, "é": None, "è": None, "ê": None, "ë": None,
    "ĩ": None, "ī": None, "í": None, "ì": None, "î": None, "ï": None,
    "ō": None, "ó": None, "ò": None, "ô": None, "õ": None, "ö": None,
    "ŏ": None, "ū": None, "ú": None, "ù": None, "û": None, "ü": None,
    "ŭ": None, "ẹ": None, "ạ": None, "ọ": None, "ị": None, "ụ": None,
    "ě": None, "ę": None, "ı": None, "ø": None, "œ": None,
}

_ASCII_VOWELS = set("aeiou")

# Ethiopic fidel are consonant+vowel syllables; the consonant is the index of
# the syllable inside its eight-row block.  This is the traditional order.
_ETHIOPIC_ORDER = "hlHmsrSqbtxnʔkwʕzydGgTcSDFp"

# Correspondence classes used only when *comparing* skeletons.  They encode
# regular Semitic correspondences plus sound changes known for Harari.  They
# are heuristic, so a match through a class is reported in the evidence.
_CORRESPONDENCE = [("s", "S"), ("t", "T"), ("d", "D"), ("z", "Z"),
                   ("k", "K", "x"), ("g", "G"), ("l", "r"), ("p", "f")]
_CLASS = {}
for _group in _CORRESPONDENCE:
    for _member in _group:
        _CLASS[_member] = _group[0]

_LARYNGEALS = set("hHʕʔ")
_EMPHATIC = {"t": "T", "s": "S", "d": "D", "z": "Z", "k": "K", "h": "H",
             "l": "L", "n": "N", "r": "R", "g": "G"}


def _ethiopic_consonant(ch: str) -> str | None:
    """Return a Latin consonant token for one Ethiopic syllable, or None."""
    cp = ord(ch)
    if not (0x1200 <= cp <= 0x137F):
        return None
    index = (cp - 0x1200) // 8
    if index >= len(_ETHIOPIC_ORDER):
        return None
    return _ETHIOPIC_ORDER[index]


def consonant_skeleton(form: str) -> str:
    """Extract the consonant skeleton of a form, dropping vowels.

    WHY: Semitic cognates share consonants and vary in vowels, so comparing
    skeletons is the standard first filter.  Emphatic and plain consonants are
    kept distinct here; they are only merged (and the merge reported) during
    comparison.
    """
    if not form:
        return ""
    text = unicodedata.normalize("NFC", form)
    out: list[str] = []
    for ch in text:
        if unicodedata.combining(ch):
            # A combining dot/macron below marks an emphatic in Leslau's
            # transcription; apply it to the consonant just emitted.
            if out and ch in ("\u0323", "\u0331"):
                out[-1] = _EMPHATIC.get(out[-1], out[-1])
            elif out and ch == "\u0307":
                out[-1] = {"g": "G", "z": "Z"}.get(out[-1], out[-1])
            elif out and ch == "\u030c":
                out[-1] = {"s": "S", "z": "Z", "g": "G"}.get(out[-1], out[-1])
            continue
        mapped = _CHAR_MAP.get(ch, ch)
        if mapped is None:
            continue
        if ch.isascii() and ch.isalpha():
            mapped = ch.lower()
        if mapped in _ASCII_VOWELS:
            continue
        if mapped.isalpha() and mapped not in _ASCII_VOWELS:
            out.append(mapped)
            continue
        eth = _ethiopic_consonant(ch)
        if eth:
            out.append(eth)
    return "".join(out)


def canonical_skeleton(skeleton: str) -> str:
    """Fold a skeleton to the comparison alphabet.

    Laryngeals are dropped because Harari loses or weakens them; the other
    folds are the documented correspondence classes.  This is intentionally
    permissive - it proposes matches, it does not prove them.
    """
    out = []
    for ch in skeleton:
        if ch in _LARYNGEALS:
            continue
        out.append(_CLASS.get(ch, ch))
    return "".join(out)


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (0 if ca == cb else 1)))
        prev = cur
    return prev[-1]


def _lcs(a: str, b: str) -> str:
    """Longest common subsequence - the shared consonant core of two forms."""
    table = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                table[i][j] = table[i - 1][j - 1] + 1
            else:
                table[i][j] = max(table[i - 1][j], table[i][j - 1])
    out = []
    i, j = len(a), len(b)
    while i and j:
        if a[i - 1] == b[j - 1]:
            out.append(a[i - 1])
            i -= 1
            j -= 1
        elif table[i - 1][j] >= table[i][j - 1]:
            i -= 1
        else:
            j -= 1
    return "".join(reversed(out))


def _correspondence_notes(raw_har: str, raw_par: str) -> list[str]:
    """Name the correspondence classes actually used by a match."""
    notes = []
    pairs = [("x", "k", "Harari x ~ k"), ("S", "s", "s ~ š"),
             ("T", "t", "t ~ ṭ"), ("D", "d", "d ~ ḍ"), ("Z", "z", "z ~ ẓ"),
             ("G", "g", "g ~ ġ"), ("r", "l", "l ~ r"), ("w", "b", "b ~ w"),
             ("f", "p", "p ~ f")]
    for a, b, label in pairs:
        if (a in raw_har and b in raw_par) or (b in raw_har and a in raw_par):
            notes.append(label)
    if any(c in _LARYNGEALS for c in raw_har + raw_par):
        notes.append("laryngeals dropped")
    return notes


def skeleton_agreement(harari: str, parallel: str) -> dict:
    """Compare two forms by consonant skeleton and grade the agreement."""
    raw_h = consonant_skeleton(harari)
    raw_p = consonant_skeleton(parallel)
    can_h = canonical_skeleton(raw_h)
    can_p = canonical_skeleton(raw_p)
    shared = _lcs(can_h, can_p)
    distance = _levenshtein(can_h, can_p)
    notes = _correspondence_notes(raw_h, raw_p)

    # Display the shared root with the actual consonants, not the canonical
    # class letters: r/l are one class for matching, but "b-r" is the honest
    # root when both forms have r.
    plain_h = "".join(c for c in raw_h if c not in _LARYNGEALS)
    plain_p = "".join(c for c in raw_p if c not in _LARYNGEALS)
    display = _lcs(plain_h, plain_p) or shared

    if raw_h and raw_h == raw_p and len(raw_h) >= 2:
        confidence = "high"
    elif len(shared) >= 2 and distance == 0:
        confidence = "high"
    elif len(shared) >= 2 and distance <= 1:
        confidence = "medium"
    elif len(shared) >= 1 and distance <= 2:
        confidence = "low"
    else:
        confidence = "low"
    if len(shared) < 1:
        notes.append("no shared consonant; link rests on the source citation")

    return {
        "harari_skeleton": raw_h,
        "parallel_skeleton": raw_p,
        "harari_canonical": can_h,
        "parallel_canonical": can_p,
        "shared": shared,
        "display_root": display,
        "distance": distance,
        "confidence": confidence,
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Small text helpers
# ---------------------------------------------------------------------------

def _clean(text) -> str:
    return " ".join(str(text or "").replace("\u200b", "").split()).strip()


def _fold(form: str) -> str:
    """Light dedupe key: case/diacritic/punctuation-insensitive, vowels kept.

    Vowels are kept on purpose so that two genuinely different citations of the
    same language are not merged just because their skeletons coincide.
    """
    text = unicodedata.normalize("NFD", form or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    for mark in ("ʾ", "ʿ", "ʼ", "ʔ", "ʻ", "`", "'"):
        text = text.replace(mark, "")
    return re.sub(r"[^a-z0-9\u1200-\u137f]+", "", text)


def _fidel_only(text: str) -> str:
    return "".join(ch for ch in (text or "") if "\u1200" <= ch <= "\u137f")


def language_code(label) -> str | None:
    """Map a Leslau language label to ar/gez/am/ti/om, or None."""
    if not label:
        return None
    return LANG_FROM_LABEL.get(_clean(label))


def group_entries(entries) -> dict:
    """Group entries by normalized headword - one group is one lexeme.

    WHY: the merged dataset contains the same word several times (different
    sources, homographs split by OCR).  Cognate evidence for a lexeme is the
    union over its entries, so grouping has to come first.
    """
    groups = defaultdict(list)
    for entry in entries:
        key = entry.get("headword_normalized") or _fold(entry.get("headword", ""))
        if key:
            groups[key].append(entry)
    return dict(groups)


def _group_headword(entries) -> str:
    forms = [_clean(e.get("headword")) for e in entries if _clean(e.get("headword"))]
    if not forms:
        return ""
    counts = Counter(forms)

    def rank(form: str):
        # Prefer the Latin-script headword: it is the working orthography and
        # the one the consonant skeleton is defined over.
        fidel = any("\u1200" <= ch <= "\u137f" for ch in form)
        return (1 if fidel else 0, form.count("("), -counts[form], len(form), form)

    return sorted(forms, key=rank)[0]


def _entry_locator(entry) -> str:
    eid = entry.get("id") or entry.get("headword") or "?"
    page = (entry.get("source") or {}).get("page")
    return f"dataset.slim.json {eid}" + (f" p.{page}" if page else "")


def _sense_glosses(entries) -> list[str]:
    glosses = []
    for entry in entries:
        for sense in entry.get("senses") or []:
            text = _clean(sense.get("definition"))
            if text:
                glosses.append(text)
    return glosses


def gloss_match(meaning, glosses) -> str | None:
    """Return the Harari gloss that shares a content word with the citation.

    This is a lexical-overlap check, not a semantic model: a match is positive
    evidence, a miss is not negative evidence (cognates routinely shift sense).
    """
    meaning = _clean(meaning)
    if not meaning:
        return None
    mtokens = {t for t in re.findall(r"[a-z]{3,}", meaning.lower())}
    if not mtokens:
        return None
    for gloss in glosses:
        gtokens = {t for t in re.findall(r"[a-z]{3,}", gloss.lower())}
        if mtokens & gtokens:
            return gloss
    return None


def _root_display(skeleton: str) -> str:
    return "-".join(skeleton) if skeleton else ""


def _boost(confidence: str) -> str:
    return {"low": "medium", "medium": "high", "high": "high"}[confidence]


# ---------------------------------------------------------------------------
# Etymology links
# ---------------------------------------------------------------------------

def _hedge_cap(notes: str) -> str | None:
    """Cap confidence when the source itself hedges.

    WHY: "probably from Ar." is weaker evidence than "from Ar.", and the output
    should not look equally certain.
    """
    text = (notes or "").lower()
    if any(word in text for word in ("doubtful", "not confirmed", "uncertain")):
        return "low"
    if any(word in text for word in ("probably", "perhaps", "possibly",
                                    "may be", "might be", "rather than")):
        return "medium"
    return None


def _classify_etymology(harari, code, label, word, meaning, family, origin,
                        loan, glosses, locator, source_notes="") -> dict:
    """Build one cognate/loanword record (or a rejection) from a citation."""
    agreement = skeleton_agreement(harari, word)
    match = gloss_match(meaning, glosses)
    loan_lang = language_code((loan or {}).get("language"))
    loan_word = _clean((loan or {}).get("word"))

    is_loan = origin == "loanword_source"
    if not is_loan and loan_lang == code and loan_word:
        # Same word cited both as a cognate and as a loan source: the loan
        # claim is the more specific one, so label it as such.
        if _fold(loan_word) == _fold(word) or (
            canonical_skeleton(consonant_skeleton(loan_word))
            == agreement["parallel_canonical"]
            and len(agreement["shared"]) >= 2
        ):
            is_loan = True

    root = (agreement["display_root"] or agreement["parallel_canonical"]
            or agreement["parallel_skeleton"])
    confidence = agreement["confidence"]
    if is_loan:
        if _fold(loan_word) == _fold(word) and loan_word:
            confidence = "high"
    elif match and len(agreement["shared"]) >= 2:
        confidence = _boost(confidence)
    cap = _hedge_cap(source_notes)
    if cap and CONFIDENCE_ORDER[cap] > CONFIDENCE_ORDER[confidence]:
        confidence = cap
    if (label in GENERIC_LABELS
            and CONFIDENCE_ORDER[confidence] < CONFIDENCE_ORDER["medium"]):
        confidence = "medium"

    notes = list(agreement["notes"])
    if family:
        notes.append(f"cited under {family}")
    if cap and CONFIDENCE_ORDER[cap] >= CONFIDENCE_ORDER[confidence]:
        notes.append("source hedges, confidence capped")
    if label in GENERIC_LABELS:
        notes.append("generic Ethiopic label, treated as Ge'ez")

    parts = [f"har {harari} [{agreement['harari_skeleton'] or '-'}]"]
    if is_loan:
        parts.append(f"<- {label} {word} [{agreement['parallel_skeleton'] or '-'}]"
                     f" (loan direction {code}->har")
        if loan_word:
            parts[-1] += f", loan source {loan_word}"
        parts[-1] += ")"
    else:
        parts.append(f"~ {label} {word} [{agreement['parallel_skeleton'] or '-'}]")
    parts.append(f"skeleton {_root_display(root)}")
    if match:
        parts.append(f"gloss match: {match!r}")
    elif meaning:
        parts.append(f"gloss differs: {meaning!r}")
    else:
        parts.append("gloss: none cited")
    if notes:
        parts.append("; ".join(notes))
    parts.append(f"source: {locator}")

    return {
        "harari": harari,
        "parallel": word,
        "lang": code,
        "relation": "loanword" if is_loan else "cognate",
        "root": _root_display(root),
        "evidence": "; ".join(parts),
        "confidence": confidence,
    }


def etymology_links(headword: str, entries, counters: Counter) -> list[dict]:
    """Collect cognate/loanword links for one lexeme, deduplicated."""
    glosses = _sense_glosses(entries)
    best: dict[tuple, dict] = {}

    for entry in entries:
        etymology = entry.get("etymology") or {}
        locator = _entry_locator(entry)
        loan = etymology.get("loanword_source") or {}
        source_notes = _clean(etymology.get("notes"))

        citations = []
        for group in etymology.get("cognates") or []:
            family = group.get("language_family")
            group_notes = _clean(group.get("notes"))
            for form in group.get("forms") or []:
                citations.append((form.get("language"), form.get("word"),
                                  form.get("meaning"), family, "cognate_group",
                                  group_notes))
        if loan.get("language") or loan.get("word"):
            citations.append((loan.get("language"), loan.get("word"),
                              loan.get("meaning"), loan.get("language_family"),
                              "loanword_source", source_notes))

        for label, word, meaning, family, origin, group_notes in citations:
            code = language_code(label)
            if not code:
                if label:
                    counters[f"label:{_clean(label)}"] += 1
                continue
            word = _clean(word)
            if word in PLACEHOLDER_WORDS:
                record = _rejected(headword, code, label, word,
                                   "empty or placeholder citation", locator)
                _keep(best, record, counters)
                continue
            if not consonant_skeleton(word):
                record = _rejected(headword, code, label, word,
                                   "citation has no consonant skeleton", locator)
                _keep(best, record, counters)
                continue
            record = _classify_etymology(
                headword, code, label, word, meaning, family, origin,
                loan, glosses, locator,
                source_notes=" ".join(filter(None, (source_notes, group_notes))))
            _keep(best, record, counters)

    return list(best.values())


def _rejected(headword, code, label, word, reason, locator) -> dict:
    return {
        "harari": headword,
        "parallel": word,
        "lang": code,
        "relation": "rejected",
        "root": "",
        "evidence": (f"har {headword} / {label} {word}; rejected: {reason}; "
                     f"source: {locator}"),
        "confidence": "low",
    }


def _keep(best: dict, record: dict, counters: Counter) -> None:
    """Keep the strongest record per (lang, form), preferring loanword."""
    key = (record["lang"], _fold(record["parallel"]))
    old = best.get(key)
    if old is None:
        best[key] = record
        return
    counters["duplicate_citation"] += 1
    old_rank = (CONFIDENCE_ORDER[old["confidence"]],
                0 if old["relation"] == "loanword" else 1)
    new_rank = (CONFIDENCE_ORDER[record["confidence"]],
                0 if record["relation"] == "loanword" else 1)
    if new_rank < old_rank:
        best[key] = record


# ---------------------------------------------------------------------------
# Translation equivalents
# ---------------------------------------------------------------------------

def _fidel_index(entries) -> dict:
    index = defaultdict(set)
    for entry in entries:
        fidel = _clean(entry.get("headword_geez"))
        key = entry.get("headword_normalized")
        if fidel and key:
            index[fidel].add(key)
    return dict(index)


def _single_ethiopic(token: str) -> bool:
    token = (token or "").strip()
    return bool(token) and re.fullmatch(
        r"[\u1200-\u137f\u1380-\u139f\u2d80-\u2ddf]+", token) is not None


def _single_latin(token: str) -> bool:
    token = (token or "").strip()
    return bool(token) and re.fullmatch(r"[A-Za-z'’\-]+", token) is not None


def _translation_pool(rows, lang, single, fidel_index, counters):
    """Map glosses to lexemes for one translation source.

    Only single-token glosses are kept: a multi-word gloss is a definition,
    not a parallel lexeme.  Ambiguous fidel spellings (one spelling, several
    homographs) are skipped rather than attached to the wrong lexeme.
    """
    pool = defaultdict(list)
    for row in rows:
        harari = _clean(row.get("harari"))
        keys = fidel_index.get(harari)
        if not keys:
            counters[f"{lang}:unmatched_harari"] += 1
            continue
        if len(keys) > 1:
            counters[f"{lang}:ambiguous_harari"] += 1
            continue
        key = next(iter(keys))
        for gloss in row.get("glosses") or []:
            gloss = _clean(gloss)
            if not single(gloss):
                counters[f"{lang}:phrase_gloss"] += 1
                continue
            pool[key].append((gloss, row.get("source"), row.get("locator"), harari))
    return pool


def translation_links(headword, key, entries, pools, etymology_langs,
                      max_per_lang, counters) -> list[dict]:
    """Add translation equivalents where no etymological link exists.

    WHY the cap and the skip: a translation makes no etymological claim, so it
    should add coverage without drowning the cognate evidence.  One or two
    shortest glosses per language are enough to record that a parallel exists.
    """
    out = []
    fidel_forms = {_fidel_only(_clean(e.get("headword_geez")))
                   for e in entries if _clean(e.get("headword_geez"))}
    fidel_forms.discard("")
    head_fold = _fold(headword)

    for lang in ("am", "om"):
        if lang in etymology_langs:
            continue
        candidates = sorted(pools.get(lang, {}).get(key, []),
                            key=lambda item: (len(item[0]), item[0]))
        kept = 0
        seen = set()
        for gloss, source, locator, fidel in candidates:
            folded = _fold(gloss)
            if folded in seen:
                continue
            seen.add(folded)
            if len(gloss) <= 1:
                out.append(_rejected(headword, lang, LANG_NAMES[lang], gloss,
                                     "single-syllable gloss; likely grammatical, not a lexeme",
                                     f"{source} {locator}"))
                continue
            identity = (folded in {_fold(f) for f in fidel_forms}
                        if lang == "am" else folded == head_fold)
            if identity:
                out.append(_rejected(headword, lang, LANG_NAMES[lang], gloss,
                                     "identical form; borrowing direction undetermined",
                                     f"{source} {locator}"))
                continue
            if kept >= max_per_lang:
                counters[f"{lang}:over_cap"] += 1
                continue
            kept += 1
            out.append({
                "harari": headword,
                "parallel": gloss,
                "lang": lang,
                "relation": "translation_equivalent",
                "root": "",
                "evidence": (f"har {headword} [{fidel}] = {LANG_NAMES[lang]} {gloss}; "
                             f"translation equivalent only (no etymological claim); "
                             f"source: {source} {locator}"),
                "confidence": "medium" if len(gloss) > 1 else "low",
            })
    return out


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def load_dataset(path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("entries") or []
    return data


def _load_jsonl(path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def _parallel_rows(path) -> list[dict]:
    out = []
    for row in _load_jsonl(path):
        if row.get("lang") != "am":
            continue
        out.append({"harari": row.get("harari"), "glosses": [row.get("parallel")],
                    "source": Path(path).name, "locator": row.get("locator") or ""})
    return out


def _oromo_rows(path) -> list[dict]:
    out = []
    for row in _load_jsonl(path):
        out.append({"harari": row.get("harari"),
                    "glosses": row.get("oromo") or [],
                    "source": Path(path).name,
                    "locator": f"page {row.get('page')}" if row.get("page") else ""})
    return out


def _capped_examples(links, cap=3) -> dict:
    examples = defaultdict(list)
    for record in links:
        if record["relation"] == "rejected":
            continue
        bucket = f"{record['lang']}:{record['relation']}"
        if len(examples[bucket]) >= cap:
            continue
        examples[bucket].append({
            "harari": record["harari"],
            "parallel": record["parallel"],
            "root": record["root"],
            "confidence": record["confidence"],
            "evidence": record["evidence"][:280],
        })
    return dict(sorted(examples.items()))


def build_cognates(dataset_path=DEFAULT_DATASET,
                   parallel_path=DEFAULT_PARALLEL,
                   oromo_path=DEFAULT_OROMO,
                   max_translations: int = 2) -> tuple[list[dict], dict]:
    entries = load_dataset(dataset_path)
    groups = group_entries(entries)
    fidel_index = _fidel_index(entries)
    counters: Counter = Counter()

    pools = defaultdict(lambda: defaultdict(list))
    if parallel_path and Path(parallel_path).exists():
        am_pool = _translation_pool(_parallel_rows(parallel_path), "am",
                                    _single_ethiopic, fidel_index, counters)
        for key, items in am_pool.items():
            pools["am"][key].extend(items)
    else:
        counters["am:source_missing"] += 1
    if oromo_path and Path(oromo_path).exists():
        om_pool = _translation_pool(_oromo_rows(oromo_path), "om",
                                    _single_latin, fidel_index, counters)
        for key, items in om_pool.items():
            pools["om"][key].extend(items)
    else:
        counters["om:source_missing"] += 1

    links: list[dict] = []
    lexemes_with_link = set()
    lexemes_with_etymology = set()
    lexemes_with_translation = set()

    for key in sorted(groups):
        group = groups[key]
        headword = _group_headword(group)
        etym = etymology_links(headword, group, counters)
        trans = translation_links(headword, key, group, pools,
                                  {r["lang"] for r in etym if r["relation"] != "rejected"},
                                  max_translations, counters)
        for record in etym + trans:
            links.append(record)
            if record["relation"] != "rejected":
                lexemes_with_link.add(key)
                if record["relation"] in ("cognate", "loanword"):
                    lexemes_with_etymology.add(key)
                elif record["relation"] == "translation_equivalent":
                    lexemes_with_translation.add(key)

    links.sort(key=lambda r: (_fold(r["harari"]), r["lang"], r["relation"],
                              _fold(r["parallel"])))
    report = _report(links, len(groups), len(entries), lexemes_with_link,
                     lexemes_with_etymology, lexemes_with_translation, counters,
                     dataset_path, parallel_path, oromo_path)
    return links, report


def _report(links, lexemes_total, entries_total, with_link, with_etym,
            with_trans, counters, dataset_path, parallel_path, oromo_path) -> dict:
    by_relation = Counter(r["relation"] for r in links)
    by_lang = Counter(r["lang"] for r in links)
    by_lang_relation = Counter((r["lang"], r["relation"]) for r in links)
    rejected = Counter()
    for record in links:
        if record["relation"] == "rejected":
            reason = record["evidence"].split("rejected:", 1)[-1].split(";", 1)[0].strip()
            rejected[reason] += 1

    other_labels = Counter()
    family_labels = Counter()
    for item, count in counters.items():
        if item.startswith("label:"):
            label = item.split(":", 1)[1]
            if label in {"Semitic", "Sem.", "Cushitic", "Cush.", "Omotic",
                         "Gurage", "Gur.", "South Arabic", "South Arabian",
                         "Semitic and Ethiopic", "South Semitic",
                         "Indo-European", "Other", "other", "Hamitic",
                         "Ham.", "Agaw"}:
                family_labels[label] += count
            else:
                other_labels[label] += count

    skipped = {k: v for k, v in sorted(counters.items())
               if not k.startswith("label:")}

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset_path),
        "sources": {
            "dataset": str(dataset_path),
            "parallel": str(parallel_path) if parallel_path else None,
            "oromo": str(oromo_path) if oromo_path else None,
        },
        "entries_total": entries_total,
        "lexemes_total": lexemes_total,
        "links_total": len(links),
        "counts": {
            "by_relation": dict(sorted(by_relation.items())),
            "by_lang": dict(sorted(by_lang.items())),
            "by_lang_relation": {lang: {rel: by_lang_relation[(lang, rel)]
                                        for rel in RELATIONS
                                        if by_lang_relation[(lang, rel)]}
                                 for lang in TARGET_LANGS},
        },
        "coverage": {
            "lexemes_with_any_link": len(with_link),
            "lexemes_with_etymology_link": len(with_etym),
            "lexemes_with_translation_only": len(with_trans - with_etym),
            "fraction_any_link": round(len(with_link) / lexemes_total, 4) if lexemes_total else 0.0,
            "fraction_etymology_link": round(len(with_etym) / lexemes_total, 4) if lexemes_total else 0.0,
        },
        "examples": _capped_examples(links),
        "rejected_reasons": dict(sorted(rejected.items())),
        "skipped": skipped,
        "other_language_citations": dict(other_labels.most_common(20)),
        "family_labels": dict(family_labels.most_common(20)),
        "uncertainties": [
            "Consonant skeletons ignore vowels: a skeleton match is necessary but not sufficient for cognacy.",
            "Harari laryngeals (ʔ, ʕ, h, ḥ) are often lost, so they are dropped before comparison; short words can then look alike.",
            "Heuristic correspondences applied during comparison: k~x, s~š, t~ṭ, d~ḍ, z~ẓ, g~ġ, l~r, b~w, p~f.",
            "Language labels follow Leslau's abbreviations; Tigre (Te.) is not Tigrinya and is excluded.",
            "Translation equivalents come only from single-token glosses and make no etymological claim.",
            "Forms are reproduced as printed; OCR damage in the source is not repaired.",
            "The loanword direction is the source language into Harari, as stated by loanword_source.",
        ],
    }


def write_outputs(links, report, out_dir) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    links_path = out / "cognate_links.jsonl"
    report_path = out / "cognate_report.json"
    with links_path.open("w", encoding="utf-8") as handle:
        for record in links:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    return links_path, report_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m harari_ctx.cognates",
        description="Link Harari lexemes to Arabic/Ge'ez/Amharic/Tigrinya/Oromo parallels.")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--parallel", default=str(DEFAULT_PARALLEL))
    parser.add_argument("--oromo", default=str(DEFAULT_OROMO))
    parser.add_argument("--out", default="results")
    parser.add_argument("--max-translations", type=int, default=2)
    args = parser.parse_args(argv)

    if not Path(args.dataset).exists():
        print(f"dataset not found: {args.dataset}", file=sys.stderr)
        return 2
    links, report = build_cognates(
        args.dataset, args.parallel, args.oromo, args.max_translations)
    links_path, report_path = write_outputs(links, report, args.out)
    counts = report["counts"]["by_lang_relation"]
    print(f"wrote {len(links)} links to {links_path}")
    print(f"wrote report to {report_path}")
    for lang in TARGET_LANGS:
        if counts.get(lang):
            print(f"  {lang}: " + ", ".join(f"{k}={v}" for k, v in counts[lang].items()))
    cov = report["coverage"]
    print(f"  coverage: {cov['lexemes_with_any_link']}/{report['lexemes_total']} "
          f"lexemes ({cov['fraction_any_link']:.1%}), "
          f"etymology {cov['lexemes_with_etymology_link']} "
          f"({cov['fraction_etymology_link']:.1%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
