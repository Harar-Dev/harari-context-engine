"""Sentence-level alignment of the bilingual Harari book material.

Why this module exists: ``hararibooks`` pairs a Harari line with the line next
to it.  That is too conservative for bilingual books, where a translation is
often a block of lines after a stanza, a column of a table, or a gloss in
parentheses.  This module reads a whole source, recognises those structures,
and aligns Harari with English/Amharic/Oromo at the block level.

Nothing is translated by a model and nothing is guessed.  Each emitted pair
carries a structural justification (dictionary entry block, table column, a
shared name/number anchor between a quoted block and its translation, or an
explicit gloss marker).  Blocks that look bilingual but cannot be justified
are written to the ``ambiguous`` list in the report instead of being paired.

Entry dictionary alignment is lexical (headword -> multi-line gloss) rather
than sentential; it is reported separately from the running-text aligners so
the two kinds of pair are never confused.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import normalize

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

EXTERNAL_ROOT = Path("/home/hash/projects/harari/external_sources")
DEFAULT_ARCHIVE = EXTERNAL_ROOT / "hararibooks"
DEFAULT_CORPUS = EXTERNAL_ROOT / "corpus"
DEFAULT_OUT = Path("results")
DEFAULT_PAIRS = DEFAULT_OUT / "sentence_pairs.jsonl"
DEFAULT_REPORT = DEFAULT_OUT / "sentence_report.json"
DEFAULT_EXISTING = (
    DEFAULT_OUT / "parallel_corpus.jsonl",
    DEFAULT_OUT / "example_bank.jsonl",
    DEFAULT_OUT / "hararibooks_harari.jsonl",
)

TARGET_LANGS = ("en", "am", "om")
LANG_NAMES = {"en": "English", "am": "Amharic", "om": "Oromo"}
CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}

# ---------------------------------------------------------------------------
# Scripts and small helpers
# ---------------------------------------------------------------------------

ETHIOPIC = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]")
LATIN = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]")
ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
WORD = re.compile(r"[^\s]+")
ETHIOPIC_WORD = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]+")
LATIN_WORD = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+(?:['\u2019\u02BC][A-Za-z\u00C0-\u024F]+)*")
NUMBER = re.compile(r"\d+")

POS_TAGS = frozenset({"ስ", "ግ", "ቅ", "ተ.ግ", "ተ.ስ", "ቃ.አ", "ቃ.ኣ", "መ.ፃ", "መ.ዋ",
                      "መ.ግ", "መ", "ቅ.ተ", "ስ/ግ", "ግ/ስ"})
# A parenthetical shorter than this and without a space is a grammar label, not
# a translation ("(ግ)", "(n)", "(pl.)").
_MIN_GLOSS_CHARS = 3


def clean_text(text: str) -> str:
    """NFC, no control noise, single spaces.  Never rewrites spelling."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("\f", " ").replace("\u00a0", " ")
    text = "".join(ch for ch in text if ch == "\t" or not unicodedata.category(ch).startswith("C"))
    return " ".join(text.split()).strip()


def script_of(text: str) -> str:
    """Dominant script of a string (ties: Ethiopic, Arabic, Latin)."""
    counts = {"ethiopic": len(ETHIOPIC.findall(text)),
              "arabic": len(ARABIC.findall(text)),
              "latin": len(LATIN.findall(text))}
    if not any(counts.values()):
        return "none"
    order = ("ethiopic", "arabic", "latin")
    return max(order, key=lambda name: (counts[name], -order.index(name)))


def word_count(text: str) -> int:
    return len(WORD.findall(text or ""))


def _dedupe_key(text: str) -> str:
    """Comparison key: case/space/punctuation folded, diacritics kept."""
    return normalize(text).strip(" .;:,።፣")


def _is_identity(a: str, b: str) -> bool:
    return bool(a) and _dedupe_key(a) == _dedupe_key(b)


def _preview(text: str, limit: int = 120) -> str:
    text = clean_text(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# Lexicon evidence (optional, inline fixtures in tests, corpus JSON in the CLI)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Lexicons:
    """Word lists used to tell Harari and Amharic apart inside one script."""
    harari: frozenset[str] = frozenset()
    amharic: frozenset[str] = frozenset()


def _read_wordlist(path: str | Path | None) -> frozenset[str]:
    if not path or not Path(path).is_file():
        return frozenset()
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return frozenset(str(k) for k in payload)
    return frozenset(str(w) for w in payload)


def load_lexicons(harari_path: str | Path | None = None,
                  amharic_path: str | Path | None = None) -> Lexicons:
    """Load the fidel lexicons; a missing file simply leaves that side empty."""
    harari_path = harari_path or DEFAULT_CORPUS / "harari_fidel_lexicon.json"
    amharic_path = amharic_path or DEFAULT_CORPUS / "amharic_fidel_lexicon.json"
    return Lexicons(_read_wordlist(harari_path), _read_wordlist(amharic_path))


HARARI_SUFFIXES = ("ዞ", "ቤ", "ዋ", "ንታ", "ዛል", "ኩት", "ሌ", "ቺ", "ች", "ም", "ታ", "ና", "ዪ", "ኽ", "ኹ")
AMHARIC_SUFFIXES = ("ው", "ን", "ም", "ት", "ች", "ና", "በት", "ለት", "ነው", "ናት", "ኦች", "ዎች", "ያች")

# Marker words are few on purpose: the lexicons do the bulk of the work and a
# marker is only here when it is unambiguous in practice.
HARARI_MARKERS = frozenset("""
ዚ ዚት ዛል ንታ ኩት ዞ ቤ ማ ሌ ባ ዋ ዪ ኽ ዅ ጪ ጨ ኹ ጌ ታ ና ኡስጡ ሩሕ ሐፍ
""".split())
AMHARIC_MARKERS = frozenset("""
ነው ናት የ በ እና ስለ ወደ ይህ ነበር ግን ላይ ውስጥ ሆነ ሆኖ ያለ ሲሆን ተብሎ ይህን
ነገር በመሆኑ ደግሞ ማለት ውስጥ ምክንያት ነበሩ ብሎ ያለው
""".split())

ENGLISH_STOP = frozenset("""
the and of to in is that was for with this from by not are as on be or it at an
which but they have has were their there been will would can could should more
than when what who also into other its if no may these such only some two between
during after before under over about all one he she we you his her them our your
my me do did does so up out then now very most many much each any because while
where how why us am i
""".split())

OROMO_MARKERS = frozenset("""
fi kan kana waan akka inni isa isheen jira bara guddaa keessa irraa hin hojii
nama qofa garuu itti dura booda jedhe jedhan qabu ta'e ta'uu godhe dha dhaan
oota malee jechuun keessatti irratti hunda tokko lama sadii afaan oromoo naannoo
magaalaa bulchiinsa mootummaa dargaggoota dubartoota ijoollee warra ammoo yoo
hanga erga ture turte turan kootu kee keenya keessan isaan isin nutti dhaaf
mirga seera qabeenya
""".split())

HEADING_WORDS = frozenset("""
conversation reading english amharic harari oromo page contents introduction
preface chapter section lesson unit exercise vocabulary grammar
""".split())


def _hit(token: str, lexicon: frozenset[str], suffixes: tuple[str, ...]) -> bool:
    if not lexicon:
        return False
    if token in lexicon:
        return True
    for suffix in suffixes:
        stem = token[: -len(suffix)]
        if token.endswith(suffix) and len(stem) >= 3 and stem in lexicon:
            return True
    return False


# ---------------------------------------------------------------------------
# One classified line
# ---------------------------------------------------------------------------


@dataclass
class Line:
    no: int
    text: str
    script: str
    lang: str            # har | amh | eng | oro | ara | und | none
    confidence: str      # high | medium | low
    scores: dict = field(default_factory=dict)
    raw: str = ""        # column spacing preserved for table alignment
    strong: bool = False  # Harari beyond reasonable doubt (set at read time)

    @property
    def is_blank(self) -> bool:
        return not self.text


def _marker_hits(tokens: list[str], markers: frozenset[str]) -> int:
    return sum(1 for t in tokens if t in markers)


def _morph_hits(tokens: list[str], suffixes: tuple[str, ...]) -> int:
    return sum(1 for t in tokens if len(t) >= 4 and any(t.endswith(s) for s in suffixes))


def classify_text(text: str, lexicons: Lexicons | None = None) -> tuple[str, str, str, dict]:
    """Return (lang, confidence, script, scores) for one cleaned line.

    Why exclusive lexicon hits: Harari and Amharic share the Ethiopic script and
    many roots.  A word present in *both* lexicons is no evidence; only words
    exclusive to one side, plus a few unambiguous markers, are counted.
    """
    lexicon = lexicons or Lexicons()
    text = clean_text(text)
    if not text:
        return "none", "low", "none", {}
    script = script_of(text)

    if script == "ethiopic":
        tokens = [t for t in ETHIOPIC_WORD.findall(text) if len(t) >= 2]
        har_excl = sum(1 for t in tokens
                       if _hit(t, lexicon.harari, HARARI_SUFFIXES)
                       and not _hit(t, lexicon.amharic, AMHARIC_SUFFIXES))
        am_excl = sum(1 for t in tokens
                      if _hit(t, lexicon.amharic, AMHARIC_SUFFIXES)
                      and not _hit(t, lexicon.harari, HARARI_SUFFIXES))
        har_mark = _marker_hits(tokens, HARARI_MARKERS)
        am_mark = _marker_hits(tokens, AMHARIC_MARKERS)
        har_morph = _morph_hits(tokens, ("ዛል", "ንታ", "ኩት", "ዞ", "ቤ"))
        am_morph = _morph_hits(tokens, ("ነው", "ናት", "ቸው", "ናቸው", "በት", "ለት", "ዎች", "ኦች"))
        harari = har_excl + 0.5 * har_mark + 0.5 * har_morph
        amharic = am_excl + 0.5 * am_mark + 0.5 * am_morph
        scores = {"har_excl": har_excl, "am_excl": am_excl,
                  "har_mark": har_mark, "am_mark": am_mark,
                  "harari": round(harari, 2), "amharic": round(amharic, 2),
                  "tokens": len(tokens)}
        if harari >= 2 and harari >= 1.5 * max(amharic, 1):
            conf = "high" if har_excl >= 3 else "medium"
            return "har", conf, script, scores
        if amharic >= 2 and amharic >= 1.5 * max(harari, 1):
            conf = "high" if am_excl >= 3 else "medium"
            return "amh", conf, script, scores
        return "und", "low", script, scores

    if script == "latin":
        words = [w.casefold() for w in LATIN_WORD.findall(text)]
        english = sum(1 for w in words if w in ENGLISH_STOP)
        oromo = sum(1 for w in words if w in OROMO_MARKERS)
        harari = 0
        if any(ch in text for ch in "âêîôû"):
            harari += 2
        if any(ch in text for ch in "\u02bc\u2019\u02be"):
            harari += 1
        harari += sum(1 for w in words if w.endswith(("zâl", "zal", "nta", "khu", "kh")))
        scores = {"english": english, "oromo": oromo, "harari": harari,
                  "tokens": len(words)}
        total = english + oromo + harari
        if english >= 2 and english / max(total, 1) >= 0.6:
            return "eng", "high" if english >= 4 else "medium", script, scores
        if oromo >= 2 and oromo / max(total, 1) >= 0.6:
            return "oro", "high" if oromo >= 4 else "medium", script, scores
        if harari >= 2 and harari / max(total, 1) >= 0.6:
            return "har", "medium", script, scores
        return "und", "low", script, scores

    if script == "arabic":
        return "ara", "high", script, {"tokens": len(ARABIC.findall(text))}
    return "none", "low", script, {}


def read_lines(text: str, lexicons: Lexicons | None = None) -> list[Line]:
    """Split on newlines only, keeping the source line numbers editors show.

    ``text`` is whitespace-collapsed for language decisions, while ``raw`` keeps
    the original column spacing: a table's columns are only visible in the
    spacing, and collapsing it would merge Harari and English into one cell.
    """
    out: list[Line] = []
    for no, raw in enumerate(text.split("\n"), 1):
        raw_line = unicodedata.normalize("NFC", raw).replace("\f", " ").replace("\u00a0", " ")
        raw_line = "".join(ch for ch in raw_line if ch == "\t" or not unicodedata.category(ch).startswith("C"))
        cleaned = " ".join(raw_line.split()).strip()
        lang, conf, script, scores = classify_text(cleaned, lexicons)
        out.append(Line(no, cleaned, script, lang, conf, scores, raw_line.rstrip(),
                        _strong_scores(cleaned, script, scores)))
    return out


# ---------------------------------------------------------------------------
# Pair records
# ---------------------------------------------------------------------------


def make_record(harari: str, parallel: str, lang: str, source_file: str,
                locator: str, confidence: str) -> dict:
    return {
        "harari": clean_text(harari),
        "parallel": clean_text(parallel),
        "lang": lang,
        "source_file": source_file,
        "locator": locator,
        "confidence": confidence,
    }


def pair_key(record: dict) -> tuple[str, str, str]:
    return (_dedupe_key(record["harari"]), _dedupe_key(record["parallel"]), record["lang"])


def dedupe_records(records: list[dict]) -> list[dict]:
    """Drop duplicate triples and identity pairs, keeping the best confidence."""
    kept: dict[tuple[str, str, str], dict] = {}
    for record in records:
        h, p = record["harari"], record["parallel"]
        if not h or not p or _is_identity(h, p):
            continue
        key = pair_key(record)
        old = kept.get(key)
        if old is None or CONFIDENCE_ORDER[record["confidence"]] < CONFIDENCE_ORDER[old["confidence"]]:
            kept[key] = record
    return list(kept.values())


def load_existing_pairs(paths) -> dict[tuple[str, str], set[str]]:
    """Index existing pairs by (harari, parallel) key -> languages.

    Both ``parallel_corpus.jsonl`` (harari/parallel/source) and
    ``hararibooks_harari.jsonl`` (text/paired_translation) are understood, as is
    ``example_bank.jsonl`` (text/translation).
    """
    index: dict[tuple[str, str], set[str]] = {}
    for path in paths:
        p = Path(path)
        if not p.is_file():
            continue
        for raw in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                continue
            harari = row.get("harari") or row.get("text") or ""
            parallel = row.get("parallel") or row.get("paired_translation") or row.get("translation") or ""
            if not harari or not parallel:
                continue
            lang = row.get("lang") or row.get("translation_lang") or row.get("translation_lang") or ""
            index.setdefault((_dedupe_key(harari), _dedupe_key(parallel)), set()).add(lang)
    return index


# ---------------------------------------------------------------------------
# Anchors: shared names, numbers and loanwords between two languages
# ---------------------------------------------------------------------------


def _content_tokens(text: str) -> list[str]:
    tokens = ETHIOPIC_WORD.findall(text) + LATIN_WORD.findall(text) + NUMBER.findall(text)
    out = []
    for token in tokens:
        low = token.casefold()
        if len(low) < 3 and not low.isdigit():
            continue
        if low in ENGLISH_STOP or low in HARARI_MARKERS or low in AMHARIC_MARKERS:
            continue
        out.append(low)
    return out


def shared_anchors(a: str, b: str) -> list[str]:
    """Tokens that survive in both languages: proper names, numbers, loans.

    Why this is the justification: a translation may change every ordinary
    word, but it normally keeps the names and numbers of the original.  A
    shared content token is therefore positive evidence that the two blocks
    say the same thing, not just that they are neighbours.
    """
    ta, tb = Counter(_content_tokens(a)), Counter(_content_tokens(b))
    return sorted(t for t in ta if t in tb)


# ---------------------------------------------------------------------------
# Alignment result container
# ---------------------------------------------------------------------------


@dataclass
class AlignResult:
    strategy: str
    records: list[dict] = field(default_factory=list)
    sections: int = 0
    ambiguous: list[dict] = field(default_factory=list)


def _ambiguous(source_file: str, locator: str, reason: str, lang: str,
               harari: str, candidate: str) -> dict:
    return {"source_file": source_file, "locator": locator, "reason": reason,
            "lang": lang, "harari": _preview(harari),
            "candidate": _preview(candidate)}


# ---------------------------------------------------------------------------
# Strategy 1: entry dictionary blocks (Harari headword -> multi-line gloss)
# ---------------------------------------------------------------------------

_ENTRY_POS = r"(ስ|ግ|ቅ|ተ\.ግ|ተ\.ስ|ቃ\.አ|ቃ\.ኣ|መ\.ፃ|መ\.ዋ|መ\.ግ|መ|ቅ\.ተ|ስ/ግ|ግ/ስ)"
ENTRY_START = re.compile(r"^\s*(.+?)\s*\(" + _ENTRY_POS + r"\)\s*/?\s*$")
POS_ONLY = re.compile(r"^\s*\(" + _ENTRY_POS + r"\)\s*$")
_HEADER = (
    re.compile(r"ሉሕ\s*/\s*fuula"),
    re.compile(r"ሐረሪ\s+ሪትማ\s+ባሕሲዋ"),
    re.compile(r"ሐረሪ\s+ሪትማ\s+በሕሲዋ"),
    re.compile(r"novaPDF"),
)


def _is_dictionary_header(line: str) -> bool:
    return (not line.strip()) or bool(POS_ONLY.match(line)) or any(h.search(line) for h in _HEADER)


def _entry_heads(lines: list[Line]) -> list[int]:
    """Indices of headword lines, including "headword" + POS on the next line.

    Why the second form: the Harari-Amharic dictionaries often put the
    part-of-speech tag on its own line, and requiring it on the head line would
    silently drop half the dictionary.
    """
    heads: list[int] = []
    for i, line in enumerate(lines):
        if ENTRY_START.match(line.text):
            heads.append(i)
            continue
        # The POS tag may sit on its own line, sometimes after a blank line.
        j = i + 1
        while j < len(lines) and not lines[j].text:
            j += 1
        if (j < len(lines) and POS_ONLY.match(lines[j].text)
                and ETHIOPIC.search(line.text) and not POS_ONLY.match(line.text)):
            heads.append(i)
    return heads


def _head_text(lines: list[Line], index: int) -> str:
    match = ENTRY_START.match(lines[index].text)
    return match.group(1).strip() if match else lines[index].text.strip()


def _entry_head_ok(head: str) -> bool:
    """Reject a gloss line that happens to end in a POS-like parenthesis."""
    if not head or len(head) > 80:
        return False
    if "(" in head or ")" in head:
        return False
    if re.search(r"\d\.\s*$", head):
        return False
    if "፡፡" in head or "::" in head:
        return False
    return len(ETHIOPIC.findall(head)) >= 2


def align_entry_dictionary(lines: list[Line], source_file: str,
                           lexicons: Lexicons | None = None) -> AlignResult:
    """Align each dictionary entry: Harari head -> Oromo and Amharic glosses.

    The source must actually be a bilingual dictionary.  A Harari-only
    dictionary also has "headword (POS)" lines, but its definitions are Harari,
    so calling them Amharic would be an invented translation.  Two gates are
    used: a trilingual dictionary must have Oromo function words in its Latin
    column, and a two-language dictionary must have glosses that are
    overwhelmingly Amharic rather than Harari.  The pair is headword -> whole
    gloss, i.e. a sentence-to-multi-line block alignment.
    """
    result = AlignResult("entry_dictionary")
    starts = _entry_heads(lines)
    entries: list[tuple[str, str, str, str]] = []
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        head = _head_text(lines, start)
        if not _entry_head_ok(head):
            continue
        block = [l.text for l in lines[start + 1:end] if not _is_dictionary_header(l.text)]
        amharic = " ".join(t for t in block if ETHIOPIC.search(t))
        oromo = " ".join(t for t in block if LATIN.search(t) and not ETHIOPIC.search(t))
        last = lines[end - 1].no if end - 1 < len(lines) else lines[start].no
        if amharic or oromo:
            entries.append((head, amharic, oromo, f"lines {lines[start].no}-{last}"))

    glossed = [e for e in entries if e[1] or e[2]]
    if not glossed:
        return result
    # Trilingual means the Latin column really is Oromo, not a page number, an
    # English heading or a Harari transliteration.  Oromo function words are
    # the structural proof; a Harari-only dictionary has none.
    oromo_marked = 0
    for _head, _amharic, oromo, _loc in entries:
        words = [w.casefold() for w in LATIN_WORD.findall(oromo)]
        if any(w in OROMO_MARKERS for w in words):
            oromo_marked += 1
    trilingual = oromo_marked >= max(5, len(glossed) // 10)

    # A two-language Harari-Amharic dictionary is accepted only when the
    # Ethiopic glosses are overwhelmingly Amharic, not Harari definitions.
    am_entries = har_entries = 0
    for _head, amharic, _oromo, _loc in entries:
        if not amharic:
            continue
        lang = classify_text(amharic, lexicons)[0]
        am_entries += lang == "amh"
        har_entries += lang == "har"
    amharic_dictionary = (am_entries >= 3 and am_entries >= 2 * max(har_entries, 1)
                          and am_entries >= len(glossed) // 4)

    for head, amharic, oromo, locator in entries:
        if amharic and (trilingual or amharic_dictionary):
            confidence = "high" if (trilingual or classify_text(amharic, lexicons)[0] == "amh") else "medium"
            result.sections += 1
            result.records.append(make_record(head, amharic, "am", source_file, locator, confidence))
        if oromo and trilingual:
            result.sections += 1
            result.records.append(make_record(head, oromo, "om", source_file, locator, "high"))
    return result


# ---------------------------------------------------------------------------
# Strategy 2: table columns (same-line or next-line cells)
# ---------------------------------------------------------------------------


def _fields(line: str) -> list[str]:
    return [f.strip() for f in re.split(r"\s{2,}", line.strip()) if f.strip()]


def _latin_words(text: str) -> list[str]:
    return [w.casefold() for w in LATIN_WORD.findall(text)]


def _english_cell(text: str, allow_single: bool = False) -> bool:
    """True for a cell that reads as English, not as Harari transliteration.

    Why the extra Harari check: the phrasebook puts the Latin transliteration
    of Harari next to the English column, and a bare stop-word count would
    happily call "Akha eferkumekh" English.  A single word is only trusted when
    the caller has row-level evidence (``allow_single``), because "tayou." is a
    transliteration while "Hi" is a translation.
    """
    words = _latin_words(text)
    if not words:
        return False
    if any(w in HEADING_WORDS for w in words) and len(words) <= 3:
        return False
    if len(words) == 1:
        if not allow_single:
            return False
        word = words[0]
        if any(ch in word for ch in "âêîôû") or word.endswith(("khu", "kh", "gn", "nta", "be")):
            return False
        return word.isalpha()
    stops = sum(1 for w in words if w in ENGLISH_STOP)
    return stops >= 1 and stops / len(words) >= 0.25


def _harari_cell(text: str) -> bool:
    if ETHIOPIC.search(text):
        return True
    words = _latin_words(text)
    return any(any(ch in w for ch in "âêîôû") or w.endswith(("zal", "zâl", "nta", "khu", "kh", "gn"))
               for w in words)


def _strip_numbering(text: str) -> str:
    """Remove a table row number ("12. ") from a cell; it is layout, not content."""
    return re.sub(r"^\s*\d+\.\s*", "", text).strip()


def _row_fields(line: Line) -> list[str]:
    """Split a line into table cells on its original column spacing."""
    return _fields(line.raw or line.text)


def _join_english_continuation(lines: list[Line], index: int, last_field: str) -> tuple[str, int]:
    """Append a wrapped English cell from following lines; return (text, used)."""
    if last_field.rstrip().endswith((".", "?", "!")):
        return last_field, 0
    used = 0
    text = last_field
    j = index + 1
    while j < len(lines) and used < 2:
        nxt = lines[j].text
        if not nxt:
            break
        fields = _row_fields(lines[j])
        if len(fields) != 1 or not _english_cell(fields[0], allow_single=True) or ETHIOPIC.search(nxt):
            break
        if _harari_cell(fields[0]):
            break
        text = f"{text} {fields[0]}".strip()
        used += 1
        j += 1
        if text.endswith((".", "?", "!")):
            break
    return text, used


def align_table_columns(lines: list[Line], source_file: str) -> AlignResult:
    """Align Harari and English cells of a table.

    Two layouts are handled:
    * one line holds Harari (Ethiopic and/or transliteration) and English;
    * a Harari row is followed by its English row with the same cell count.
    A row is only used when every English cell really is English and the
    Harari side passes the Harari check; otherwise it is left alone.
    """
    result = AlignResult("table_columns")
    i = 0
    while i < len(lines):
        line = lines[i]
        fields = _row_fields(line)
        if len(fields) < 2:
            i += 1
            continue

        english = [f for f in fields if _english_cell(f)]
        harari = [f for f in fields if f not in english and _harari_cell(f)]

        # Layout A: Harari and English on the same line.
        if len(english) == 1 and harari:
            harari_text = next((f for f in harari if ETHIOPIC.search(f)), harari[0])
            english_text, used = _join_english_continuation(lines, i, english[0])
            confidence = "high" if len(_latin_words(english_text)) >= 3 else "medium"
            result.sections += 1
            result.records.append(make_record(_strip_numbering(harari_text), english_text, "en", source_file,
                                              f"lines {line.no}-{lines[i + used].no}", confidence))
            i += 1 + used
            continue

        # Layout B: the next line is the English row of this Harari row.
        if i + 1 < len(lines) and harari and not english:
            nxt = _row_fields(lines[i + 1])
            if len(nxt) == len(fields) and nxt and all(_english_cell(f, allow_single=True) for f in nxt):
                for src, tgt in zip(fields, nxt):
                    if not _harari_cell(src):
                        continue
                    confidence = "high" if len(_latin_words(tgt)) >= 2 else "medium"
                    result.records.append(make_record(_strip_numbering(src), tgt, "en", source_file,
                                                      f"lines {lines[i].no}-{lines[i + 1].no}",
                                                      confidence))
                result.sections += 1
                i += 2
                continue
            if nxt and harari and len(nxt) != len(fields) and all(_english_cell(f, allow_single=True) for f in nxt):
                result.ambiguous.append(_ambiguous(
                    source_file, f"lines {lines[i].no}-{lines[i + 1].no}",
                    "Harari row followed by an English row with a different cell count",
                    "en", " | ".join(fields), " | ".join(nxt)))
        i += 1
    return result


# ---------------------------------------------------------------------------
# Strategy 3: quoted/parallel blocks with anchors
# ---------------------------------------------------------------------------


HARARI_MORPHEMES = ("ዚት", "ዚ", "ዪ", "ዛል", "ንታ", "ኩት", "ዞ", "ቤ", "ሌ", "ማ", "ባ", "ዋ")


def _harari_signature(text: str) -> tuple[int, int]:
    """Count Harari morpheme endings and Amharic marker words in a line.

    Why both: a shared Ethiopic root can make an Amharic line look Harari, but
    the grammatical endings do not lie as often.  Amharic markers are
    subtracted so a line like "ጅብሪልን እዛው ሄደው ..." cannot pass as Harari.
    """
    tokens = ETHIOPIC_WORD.findall(text)
    sig = sum(1 for t in tokens if len(t) >= 3 and t.endswith(HARARI_MORPHEMES))
    amk = sum(1 for t in tokens if t in AMHARIC_MARKERS)
    return sig, amk


def _strong_scores(text: str, script: str, scores: dict) -> bool:
    """Harari test on already-computed classification scores."""
    if script == "ethiopic":
        har, am = scores.get("har_excl", 0), scores.get("am_excl", 0)
        sig, amk = _harari_signature(text)
        score = har + 0.5 * sig - am - 0.5 * amk
        return har >= 1 and am <= har and score >= 2
    if script == "latin":
        return (scores.get("harari", 0) >= 3 and scores.get("english", 0) == 0
                and scores.get("oromo", 0) == 0)
    return False


def _strong_harari(text: str, lexicons: Lexicons | None = None) -> bool:
    """Whether a line is Harari beyond reasonable doubt, for quote alignment."""
    _lang, _conf, script, scores = classify_text(text, lexicons)
    return _strong_scores(text, script, scores)


def _is_harari_line(line: Line) -> bool:
    """Strict Harari evidence, because a shared Ethiopic root is not evidence."""
    return bool(line.text) and line.strong


def _target_of(line: Line) -> str | None:
    """Target language of a line, only when the evidence is unambiguous."""
    scores = line.scores or {}
    if line.lang == "amh":
        am, har = scores.get("am_excl", 0), scores.get("har_excl", 0)
        return "am" if am >= 2 and am >= 2 * max(har, 1) else None
    if line.lang == "eng":
        if line.script != "latin":
            return None
        words = _latin_words(line.text)
        stops = sum(1 for w in words if w in ENGLISH_STOP)
        long_words = sum(1 for w in words if len(w) >= 3)
        if stops >= 3 and long_words >= 2 and not line.strong:
            return "en"
    if line.lang == "oro" and scores.get("oromo", 0) >= 2:
        return "om"
    return None


def _runs(items: list[int]) -> list[tuple[int, int]]:
    """Maximal consecutive runs in a sorted index list, as (start, end) inclusive."""
    if not items:
        return []
    runs = []
    start = prev = items[0]
    for x in items[1:]:
        if x == prev + 1:
            prev = x
            continue
        runs.append((start, prev))
        start = prev = x
    runs.append((start, prev))
    return runs


_CUE = re.compile(r"(ማለት|ትርጉሙ|ትርጉም|ማለቱ|meaning|translation|in\s+English|=)", re.IGNORECASE)


def align_quote_blocks(lines: list[Line], source_file: str, window: int = 4) -> AlignResult:
    """Align a Harari run with a nearby translated run when an anchor proves it.

    Why anchors: adjacency alone is exactly what the old line pairer got wrong.
    A quoted Harari stanza and an Amharic/English paragraph after it are only
    paired when they share a proper name, number or loanword (>=1 anchor), or
    when the target block is explicitly introduced as a translation.  Two
    anchors, or an equal line count with a number anchor, raise confidence.
    """
    result = AlignResult("quote_block")
    harari_runs = _runs([i for i, l in enumerate(lines) if _is_harari_line(l)])
    used_targets: set[int] = set()
    for start, end in harari_runs:
        # A run of one short line is usually a stray name; still consider it
        # but it needs an anchor to survive.
        harari_text = " ".join(l.text for l in lines[start:end + 1])
        if word_count(harari_text) < 2:
            continue
        candidates = []
        j = end + 1
        blanks = 0
        while j < len(lines) and j <= end + window + 2:
            if not lines[j].text:
                blanks += 1
                j += 1
                continue
            lang = _target_of(lines[j])
            if lang is None:
                break
            k = j
            while k < len(lines) and _target_of(lines[k]) == lang:
                k += 1
            candidates.append((j, k - 1, lang))
            break
        # Translation may also precede the quotation (facing-page layouts).
        j = start - 1
        while j >= 0 and j >= start - window - 2:
            if not lines[j].text:
                j -= 1
                continue
            lang = _target_of(lines[j])
            if lang is not None:
                k = j
                while k >= 0 and _target_of(lines[k]) == lang:
                    k -= 1
                candidates.append((k + 1, j, lang))
            break
        if not candidates:
            continue
        if len({c[2] for c in candidates}) > 1:
            result.ambiguous.append(_ambiguous(
                source_file, f"lines {lines[start].no}-{lines[end].no}",
                "Harari block has candidate translations in more than one language",
                "?", harari_text, ""))
            continue
        t_start, t_end, lang = candidates[0]
        if any(t_start <= u <= t_end for u in used_targets):
            continue
        target_text = " ".join(l.text for l in lines[t_start:t_end + 1])
        anchors = shared_anchors(harari_text, target_text)
        cue = any(_CUE.search(l.text) for l in lines[max(0, t_start - 1):t_start + 1])
        har_len, tgt_len = len(harari_text), len(target_text)
        ratio = min(har_len, tgt_len) / max(har_len, tgt_len, 1)
        source_lines = end - start + 1
        target_lines = t_end - t_start + 1
        same_shape = abs(source_lines - target_lines) <= 1
        block = source_lines >= 2 or target_lines >= 2

        if anchors:
            if cue:
                confidence = "high" if len(anchors) >= 2 else "medium"
            elif block and same_shape and len(anchors) >= 2:
                # Facing-page / stanza shape plus two shared names or numbers.
                confidence = "low"
            elif lang == "en" and not block and lines[start].script == "latin":
                # Latin Harari beside clean English is a glossary line, not prose.
                confidence = "low"
            else:
                confidence = None
        elif cue and ratio >= 0.3:
            confidence = "medium"
        else:
            confidence = None
        if confidence is None:
            result.ambiguous.append(_ambiguous(
                source_file,
                f"lines {lines[start].no}-{lines[end].no} / {lines[t_start].no}-{lines[t_end].no}",
                "Harari block followed by a target block but no shared anchor or translation cue",
                lang, harari_text, target_text))
            continue

        if ratio < 0.15:
            result.ambiguous.append(_ambiguous(
                source_file,
                f"lines {lines[start].no}-{lines[end].no} / {lines[t_start].no}-{lines[t_end].no}",
                "length ratio too extreme for a translation", lang, harari_text, target_text))
            continue

        used_targets.update(range(t_start, t_end + 1))
        result.sections += 1
        result.records.append(make_record(
            harari_text, target_text, lang, source_file,
            f"lines {lines[start].no}-{lines[end].no} / {lines[t_start].no}-{lines[t_end].no}",
            confidence))
    return result


# ---------------------------------------------------------------------------
# Strategy 4: inline parenthetical glosses
# ---------------------------------------------------------------------------

_PAREN = re.compile(r"\(([^()]*)\)")


def _logical_lines(lines: list[Line]) -> list[tuple[int, int, str]]:
    """Join lines while a parenthesis is still open (glosses wrap in PDF dumps)."""
    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(lines):
        text = lines[i].text
        start, end = lines[i].no, lines[i].no
        depth = text.count("(") - text.count(")")
        j = i
        while depth > 0 and j + 1 < len(lines) and j - i < 2:
            j += 1
            text = f"{text} {lines[j].text}".strip()
            end = lines[j].no
            depth = text.count("(") - text.count(")")
        out.append((start, end, text))
        i = j + 1
    return out


def _inner_lang(inner: str, lexicons: Lexicons | None) -> str | None:
    lang, _, script, scores = classify_text(inner, lexicons)
    if script == "latin":
        if lang == "eng":
            return "en"
        return None
    if lang == "amh":
        return "am"
    if lang == "har":
        return "har"
    return None


def align_inline_gloss(lines: list[Line], source_file: str, lexicons: Lexicons | None = None) -> AlignResult:
    """Align a parenthetical gloss with the text it glosses.

    Only glosses that are marked as translations are used: the outer text is
    quoted, a translation cue precedes the parenthesis, or the two sides are in
    different scripts and the inner side is a real English phrase.  A bare
    grammar label such as "(ግ)" is never a pair.
    """
    result = AlignResult("inline_gloss")
    for start, end, text in _logical_lines(lines):
        for match in _PAREN.finditer(text):
            inner = clean_text(match.group(1))
            if len(inner) < _MIN_GLOSS_CHARS or inner in POS_TAGS:
                continue
            outer = clean_text((text[:match.start()] + " " + text[match.end():]))
            if word_count(outer) < 2 or word_count(inner) < 1:
                continue
            inner_lang = _inner_lang(inner, lexicons)
            if inner_lang is None:
                continue
            outer_class = classify_text(outer, lexicons)
            outer_lang, outer_conf, outer_script, outer_scores = outer_class
            prefix = text[:match.start()].rstrip()
            # A quoted gloss may be immediately before the parenthesis:
            #   “Harari line” (Amharic translation)
            # or the quote may still be open:
            #   “Harari line (Amharic translation)
            quoted = bool(re.search(r"[“\"'‘][^”\"'’]*[”\"'’]\s*$", prefix)
                           or re.search(r"[“\"'‘][^”\"'’]*$", prefix))
            cue = bool(_CUE.search(prefix[-24:]))
            cross_script = outer_script != script_of(inner)
            inner_stops = sum(1 for w in _latin_words(inner) if w in ENGLISH_STOP)

            if _strong_harari(outer, lexicons) and inner_lang in TARGET_LANGS:
                justified = quoted or cue or (cross_script and inner_stops >= 2)
                if not justified:
                    continue
                harari, parallel, lang = outer, inner, inner_lang
            elif _strong_harari(inner, lexicons) and outer_lang in ("amh", "eng", "oro"):
                # A parenthetical Harari phrase inside an Amharic/English text is
                # a gloss by construction; require a phrase, not a lone word.
                if word_count(inner) < 2:
                    continue
                parallel = outer
                lang = "am" if outer_lang == "amh" else "en" if outer_lang == "eng" else "om"
                harari = inner
            else:
                continue
            confidence = "high" if (quoted or cue) else "medium"
            result.sections += 1
            result.records.append(make_record(harari, parallel, lang, source_file,
                                              f"lines {start}-{end}", confidence))
    return result


# ---------------------------------------------------------------------------
# File and corpus orchestration
# ---------------------------------------------------------------------------


def _lang_counts(lines: list[Line]) -> dict[str, int]:
    return dict(Counter(l.lang for l in lines if l.lang not in ("none", "und")))


def align_source(name: str, text: str, lexicons: Lexicons | None = None) -> tuple[list[dict], dict]:
    """Run every strategy on one source and summarise the file."""
    lines = read_lines(text, lexicons)
    results = [
        align_entry_dictionary(lines, name, lexicons),
        align_table_columns(lines, name),
        align_quote_blocks(lines, name),
        align_inline_gloss(lines, name, lexicons),
    ]
    records: list[dict] = []
    pairs: dict[str, dict[str, int]] = {}
    ambiguous: list[dict] = []
    sections = 0
    strategy_sections: dict[str, int] = {}
    for result in results:
        records.extend(result.records)
        sections += result.sections
        strategy_sections[result.strategy] = result.sections
        ambiguous.extend(result.ambiguous)
        for record in result.records:
            bucket = pairs.setdefault(record["lang"], {"high": 0, "medium": 0, "low": 0, "total": 0})
            bucket[record["confidence"]] += 1
            bucket["total"] += 1
    unique = dedupe_records(records)
    langs = _lang_counts(lines)
    # "Monolingual" means one side is absent, not that the classifier's lang
    # label was empty: a Latin Harari line can be strong evidence without
    # being labelled "har" by the Ethiopic-oriented classifier.
    harari_lines = sum(1 for l in lines if l.strong)
    target_lines = sum(1 for l in lines if _target_of(l) is not None)
    report = {
        "path": name,
        "lines_read": len(lines),
        "chars": len(text),
        "languages": langs,
        "harari_lines": harari_lines,
        "target_lines": target_lines,
        "strategies": [r.strategy for r in results if r.sections or r.ambiguous],
        "bilingual_sections": sections,
        "sections_by_strategy": strategy_sections,
        "pairs": pairs,
        "pairs_total": len(unique),
        "ambiguous": ambiguous,
        "ambiguous_count": len(ambiguous),
        "monolingual": ((harari_lines == 0 or target_lines == 0)
                        and sections == 0 and not unique),
    }
    return unique, report


def _text_sources(archive: Path, extra_roots: list[Path]) -> list[tuple[str, Path]]:
    sources: list[tuple[str, Path]] = []
    archive = Path(archive)
    text_dir = archive / "text"
    dumps: set[str] = set()
    if text_dir.is_dir():
        for path in sorted(text_dir.glob("*.txt")):
            sources.append((f"text/{path.name}", path))
            dumps.add(path.name)
    # PDFs without a text dump are extracted on the fly; a PDF that already has
    # a dump is not read twice.
    files_dir = archive / "files"
    if files_dir.is_dir():
        for pdf in sorted(files_dir.glob("*.pdf")):
            stem = pdf.name[:-4]
            if {pdf.name + ".txt", pdf.name, stem + ".txt", stem + ".pdf.txt"} & dumps:
                continue
            sources.append((f"files/{pdf.name}", pdf))
    for root in extra_roots:
        root = Path(root)
        for sub in ("text", "ia", "corpus"):
            folder = root / sub if (root / sub).is_dir() else (root if root.name == sub else None)
            if folder is None or not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.txt")):
                rel = f"{sub}/{path.name}" if folder.name == sub else path.name
                sources.append((rel, path))
    # Deduplicate identical files referenced through two roots.
    seen: set[Path] = set()
    unique = []
    for rel, path in sources:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append((rel, path))
    return unique


def _read_source(path: Path, timeout: int = 300) -> str | None:
    """Read a text dump, or extract a PDF's text layer with pdftotext."""
    if path.suffix.lower() != ".pdf":
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    try:
        proc = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, timeout=timeout,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.decode("utf-8", "replace")


def build(archive: str | Path = DEFAULT_ARCHIVE,
          extra_roots: list[str | Path] | None = None,
          lexicons: Lexicons | None = None,
          existing_paths=DEFAULT_EXISTING) -> tuple[list[dict], dict, list[dict]]:
    """Align every text source and compare the output with existing pairs."""
    extra_roots = [Path(p) for p in (extra_roots or [])]
    lexicons = lexicons if lexicons is not None else Lexicons()
    existing = load_existing_pairs(existing_paths)

    all_records: list[dict] = []
    per_file: dict[str, dict] = {}
    for name, path in _text_sources(Path(archive), extra_roots):
        text = _read_source(path)
        if text is None:
            continue
        records, report = align_source(name, text, lexicons)
        all_records.extend(records)
        per_file[name] = report

    final = dedupe_records(all_records)
    for record in final:
        record["_existing"] = (pair_key(record)[:2] in existing)

    per_language = Counter(r["lang"] for r in final)
    per_confidence = Counter(r["confidence"] for r in final)
    overlap = Counter(r["lang"] for r in final if r["_existing"])
    new = Counter(r["lang"] for r in final if not r["_existing"])
    for record in final:
        record.pop("_existing", None)

    reproduced = {(pair_key(r)[0], pair_key(r)[1]) for r in final
                  if (pair_key(r)[0], pair_key(r)[1]) in existing}
    per_existing: dict[str, dict] = {}
    for path in existing_paths:
        index = load_existing_pairs([path])
        per_existing[str(path)] = {"indexed": len(index),
                                   "reproduced": len(set(index) & reproduced)}
    monolingual = sorted(name for name, rep in per_file.items() if rep["monolingual"])
    report = {
        "generated_by": "harari_ctx.sentalign",
        "archive": str(archive),
        "extra_roots": [str(p) for p in extra_roots],
        "sources": per_file,
        "totals": {
            "files_read": len(per_file),
            "lines_read": sum(r["lines_read"] for r in per_file.values()),
            "bilingual_sections": sum(r["bilingual_sections"] for r in per_file.values()),
            "pairs": len(final),
            "pairs_by_language": dict(per_language),
            "pairs_by_confidence": dict(per_confidence),
            "ambiguous_blocks": sum(r["ambiguous_count"] for r in per_file.values()),
        },
        "overlap_with_existing": {
            "existing_pairs_indexed": len(existing),
            "existing_pairs_reproduced": len(reproduced),
            "overlapping_pairs_by_language": dict(overlap),
            "new_pairs_by_language": dict(new),
            "per_existing_file": per_existing,
        },
        "monolingual_files": monolingual,
        "alignable_files": sorted(n for n, r in per_file.items() if not r["monolingual"]),
        "limitations": [
            "Language identification inside the Ethiopic script is heuristic: Harari and Amharic share roots.",
            "Only structures that justify a pair are aligned; unanchored neighbour blocks are reported as ambiguous.",
            "PDFs without a text dump are re-extracted with pdftotext; a scanned PDF with no text layer cannot be read.",
        ],
    }
    ambiguous = [a for r in per_file.values() for a in r["ambiguous"]]
    return final, report, ambiguous


def write_outputs(records: list[dict], report: dict, out_dir: str | Path = DEFAULT_OUT) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "sentence_pairs.jsonl").open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    (out / "sentence_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.sentalign")
    parser.add_argument("--archive", default=str(DEFAULT_ARCHIVE))
    parser.add_argument("--extra-root", action="append", default=[],
                        help="additional external_sources-style root (text/ia/corpus)")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--harari-fidel", default=str(DEFAULT_CORPUS / "harari_fidel_lexicon.json"))
    parser.add_argument("--amharic-fidel", default=str(DEFAULT_CORPUS / "amharic_fidel_lexicon.json"))
    parser.add_argument("--existing", action="append", default=None,
                        help="existing JSONL to deduplicate against (repeatable)")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    lexicons = load_lexicons(args.harari_fidel, args.amharic_fidel)
    existing = args.existing if args.existing is not None else [str(p) for p in DEFAULT_EXISTING]
    records, report, _ = build(args.archive, args.extra_root, lexicons, existing)
    write_outputs(records, report, args.out)
    if not args.quiet:
        totals = report["totals"]
        print(f"pairs: {totals['pairs']:,} {totals['pairs_by_language']} "
              f"confidence {totals['pairs_by_confidence']}")
        print(f"files: {totals['files_read']}, bilingual sections: {totals['bilingual_sections']:,}, "
              f"ambiguous blocks: {totals['ambiguous_blocks']:,}")
        print(f"existing reproduced: {report['overlap_with_existing']['existing_pairs_reproduced']:,}")
        print(f"wrote {Path(args.out) / 'sentence_pairs.jsonl'} and {Path(args.out) / 'sentence_report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
