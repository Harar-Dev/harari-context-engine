"""Mine the hararibooks archive for Harari language data.

Why this module exists: the archive is one of the largest raw text resources
we have, but it mixes Harari, Amharic, Oromo, English and Arabic across PDFs
and pdftotext dumps with no separation.  This module inventories every source,
classifies each line by script and language with documented heuristics, keeps
Harari lines with file/line provenance, pairs a Harari line with an adjacent
translated line where one exists, and writes a capped JSONL plus a report.

It is stdlib-only and never uses vision.  PDFs are read with ``pdftotext`` and
only when they already carry a usable text layer; a scanned page is reported as
not text-extractable instead of being guessed at.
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
# Defaults (the archive is read-only input, the results land in the repo)
# ---------------------------------------------------------------------------

DEFAULT_ARCHIVE = Path("/home/hash/projects/harari/external_sources/hararibooks")
DEFAULT_CORPUS = Path("/home/hash/projects/harari/external_sources/corpus")
DEFAULT_HARARI_FIDEL = DEFAULT_CORPUS / "harari_fidel_lexicon.json"
DEFAULT_AMHARIC_FIDEL = DEFAULT_CORPUS / "amharic_fidel_lexicon.json"
DEFAULT_HARARI_LATIN = DEFAULT_CORPUS / "harari_latin_lexicon.json"
DEFAULT_PREVIOUS = DEFAULT_CORPUS / "hararibooks_lines.json"
DEFAULT_OUT = Path("results/hararibooks_harari.jsonl")
DEFAULT_REPORT = Path("results/hararibooks_report.json")

MAX_RECORDS = 50_000
MIN_TEXT_LAYER_CHARS = 1_000   # below this a "text layer" is just a cover page
PDF_TIMEOUT = 300

# ---------------------------------------------------------------------------
# Scripts and tokens
# ---------------------------------------------------------------------------

ETHIOPIC = "ethiopic"
LATIN = "latin"
ARABIC = "arabic"

_ETHIOPIC_RANGES = ((0x1200, 0x139F), (0x2D80, 0x2DDF), (0xAB00, 0xAB2F))
_ARABIC_RANGES = ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF),
                  (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))
_LATIN_RANGES = ((0x0041, 0x005A), (0x0061, 0x007A), (0x00C0, 0x024F),
                 (0x1E00, 0x1EFF))

ETHIOPIC_RE = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF]+")
ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+")
LATIN_RE = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+(?:['\u2019\u02BC][A-Za-z\u00C0-\u024F]+)*")


def _in_ranges(ch: str, ranges: tuple[tuple[int, int], ...]) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in ranges)


def script_counts(text: str) -> dict[str, int]:
    """Count letters per script so a mixed line can be judged by dominance."""
    counts = {ETHIOPIC: 0, LATIN: 0, ARABIC: 0}
    for ch in text:
        if _in_ranges(ch, _ETHIOPIC_RANGES):
            counts[ETHIOPIC] += 1
        elif _in_ranges(ch, _ARABIC_RANGES):
            counts[ARABIC] += 1
        elif _in_ranges(ch, _LATIN_RANGES):
            counts[LATIN] += 1
    return counts


def detect_script(text: str) -> str:
    """Dominant script of a line (ties go Ethiopic, then Arabic, then Latin).

    Why dominance: dictionary and bilingual lines often carry a short gloss in
    another script; the language of the line is the language of its bulk.
    """
    counts = script_counts(text)
    if not any(counts.values()):
        return "none"
    order = (ETHIOPIC, ARABIC, LATIN)
    return max(order, key=lambda name: (counts[name], -order.index(name)))


def clean_text(line: str) -> str:
    """NFC, no form feeds/control noise, single spaces.  Keeps real spelling."""
    line = unicodedata.normalize("NFC", line)
    line = line.replace("\f", " ").replace("\u00a0", " ")
    line = "".join(ch for ch in line if ch == "\t" or not unicodedata.category(ch).startswith("C"))
    return " ".join(line.split()).strip()


def iter_lines(text: str):
    """Yield ``(line_no, raw_line, page_no)``; line numbers match the file.

    Splits on newlines only (not on form feeds) so ``line`` is the same number
    an editor or ``wc -l`` shows for the source file; a form feed advances the
    page for the following line.
    """
    page = 1
    for line_no, raw in enumerate(text.split("\n"), 1):
        yield line_no, raw, page
        if "\f" in raw:
            page += 1


# ---------------------------------------------------------------------------
# Language lexicons and markers
# ---------------------------------------------------------------------------

# Suffixes are the agglutinative endings that hide a known stem.  Only endings
# that are themselves diagnostic of the language are used, and a stem must be
# at least three letters, so "ቤ" alone cannot turn every word into a hit.
HARARI_SUFFIXES = ("ዞ", "ቤ", "ዋ", "ንታ", "ዛል", "ኩት", "ሌ", "ቺ", "ች", "ም", "ታ", "ና")
AMHARIC_SUFFIXES = ("ው", "ን", "ም", "ት", "ች", "ና", "በት", "ለት", "ነው", "ናት", "ኦች", "ዎች")

# Whole-token marker words.  They are few on purpose: the lexicons do the bulk
# of the work and a marker is only here when it is unambiguous in practice.
HARARI_MARKERS = {
    "ሀረሪ": 1, "ሐረሪ": 1, "ጌይ": 1, "ኡምመት": 1, "ሲናን": 1, "ባይቲ": 1,
    "ኡስጡ": 1, "ሩሕ": 1, "ሐፍ": 1, "ጠብ": 1, "ዛል": 1, "ንታ": 1, "ኩት": 1,
}
AMHARIC_MARKERS = {
    "ነው": 2, "ናት": 2, "ግን": 2, "ስለ": 2, "ውስጥ": 2, "ነበር": 2, "እና": 2,
    "ወደ": 2, "ይህ": 2, "ላይ": 1, "ነት": 1, "ዎች": 1, "ኦች": 1,
}

# Multi-character endings that are much more diagnostic than a bare "ች".
HARARI_STRONG_SUFFIXES = ("ዞ", "ቤ", "ንታ", "ዛል", "ኩት", "ማ", "ሽ")
AMHARIC_STRONG_SUFFIXES = ("ነው", "ናት", "ቸው", "ናቸው", "በት", "ለት", "ዎች", "ኦች")

ENGLISH_STOP = frozenset("""
the and of to in is that was for with this from by not are as on be or it at an
which but they have has were their there been will would can could should more
than when what who also into other its if no may these such only some two between
during after before under over about all one he she we you his her them our your
my me do did does so up out then now very most many much each any because while
where how why us am
""".split())

OROMO_MARKERS = frozenset("""
fi kan kana waan akka inni isa isheen jira bara guddaa keessa irraa hin hojii
nama qofa garuu itti dura booda jedhe jedhan qabu ta'e ta'uu godhe dha dhaan
oota malee jechuun keessatti irratti hunda tokko lama sadii afaan oromoo naannoo
magaalaa bulchiinsa mootummaa dargaggoota dubartoota ijoollee warra ammoo yoo
hanga erga ture turte turan kootu kee keenya keessan isaan isin nutti dhaaf
mirga seera qabeenya
""".split())

# Harari transliteration is recognisable by its long-vowel circumflexes, its
# apostrophe and a handful of high-frequency grammatical words.  The Latin
# Harari lexicon is noisy (it contains English glosses too), so it only adds
# weak support for words that are long or carry non-ASCII letters.
HARARI_LATIN_MARKERS = frozenset("""
wâ zâ bê zô allâ ayâtâch zâl bôzâl yî yi ta na mâ tâ gâ khâna yit yik yir yif
yim yin yis yig yid yih zit hud mat mokh gar nâr suwâl jawâb hîyâ xôg qôr
rahmat
""".split())

PAIRABLE_LANGS = frozenset({"amh", "eng", "oro", "ara", "lat_other"})
CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}


@dataclass
class Lexicons:
    harari_fidel: set[str] = field(default_factory=set)
    amharic_fidel: set[str] = field(default_factory=set)
    harari_latin: set[str] = field(default_factory=set)
    previous_headwords: int = 0


def _read_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _fidel_words(payload) -> set[str]:
    if isinstance(payload, dict):
        return {str(k) for k in payload}
    return {str(w) for w in payload}


def load_lexicons(harari_fidel: str | Path | None = DEFAULT_HARARI_FIDEL,
                  amharic_fidel: str | Path | None = DEFAULT_AMHARIC_FIDEL,
                  harari_latin: str | Path | None = DEFAULT_HARARI_LATIN,
                  previous: str | Path | None = DEFAULT_PREVIOUS) -> Lexicons:
    """Load the word lists; missing files simply leave that lexicon empty."""
    lex = Lexicons()
    for path, attr in ((harari_fidel, "harari_fidel"),
                       (amharic_fidel, "amharic_fidel"),
                       (harari_latin, "harari_latin")):
        if path and Path(path).is_file():
            setattr(lex, attr, _fidel_words(_read_json(path)))
    if previous and Path(previous).is_file():
        added = 0
        payload = _read_json(previous)
        entries = payload.get("entries", payload) if isinstance(payload, dict) else payload
        for entry in entries:
            geez = (entry.get("headword_geez") or "").strip()
            if geez and ETHIOPIC_RE.search(geez) and geez not in lex.harari_fidel:
                lex.harari_fidel.add(geez)
                added += 1
        lex.previous_headwords = added
    return lex


# ---------------------------------------------------------------------------
# Line classification
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Classification:
    lang: str
    confidence: str   # high | medium | low
    script: str
    scores: dict


def _weight(token: str) -> float:
    """Longer words are more diagnostic than two-letter particles."""
    if len(token) >= 4:
        return 1.0
    if len(token) == 3:
        return 0.75
    return 0.5


def _hit(token: str, lexicon: set[str], suffixes: tuple[str, ...]) -> bool:
    if not lexicon:
        return False
    if token in lexicon:
        return True
    for suffix in suffixes:
        stem = token[: -len(suffix)]
        if token.endswith(suffix) and len(stem) >= 3 and stem in lexicon:
            return True
    return False


def classify_ethiopic(text: str,
                      harari_lexicon: set[str],
                      amharic_lexicon: set[str],
                      harari_markers: dict[str, float] | None = None,
                      amharic_markers: dict[str, float] | None = None) -> Classification:
    """Harari vs Amharic inside the shared Ethiopic script.

    Why this shape: both languages use the same fidel, so script alone cannot
    decide.  Each word that is only in the Harari lexicon votes Harari, each
    word only in the Amharic lexicon votes Amharic, shared words vote for
    neither, and a small set of marker words adds a bonus.  Two votes and a
    70/30 margin are required; everything else stays uncertain with low
    confidence rather than being forced into a label.
    """
    harari_markers = HARARI_MARKERS if harari_markers is None else harari_markers
    amharic_markers = AMHARIC_MARKERS if amharic_markers is None else amharic_markers
    tokens = [t for t in ETHIOPIC_RE.findall(text) if len(t) >= 2]

    # Lexicon votes are kept separate from markers: a place name such as
    # "ሀረሪ" alone must not turn an Amharic line into Harari.
    harari_hits = [t for t in tokens if _hit(t, harari_lexicon, HARARI_SUFFIXES)]
    amharic_hits = [t for t in tokens if _hit(t, amharic_lexicon, AMHARIC_SUFFIXES)]
    lexical_harari = sum(_weight(t) for t in harari_hits)
    lexical_amharic = sum(_weight(t) for t in amharic_hits)
    morph_harari = sum(0.5 for t in tokens if len(t) >= 4
                       and any(t.endswith(s) for s in HARARI_STRONG_SUFFIXES))
    morph_amharic = sum(0.5 for t in tokens if len(t) >= 4
                        and any(t.endswith(s) for s in AMHARIC_STRONG_SUFFIXES))

    harari = (lexical_harari + morph_harari
              + sum(harari_markers.get(t, 0) for t in tokens))
    amharic = (lexical_amharic + morph_amharic
               + sum(amharic_markers.get(t, 0) for t in tokens))
    scores = {"harari": round(harari, 2), "amharic": round(amharic, 2),
              "lexical_harari": round(lexical_harari, 2),
              "lexical_amharic": round(lexical_amharic, 2),
              "hits_harari": len(harari_hits), "hits_amharic": len(amharic_hits),
              "tokens": len(tokens)}

    total = harari + amharic
    if total == 0:
        return Classification("eth_uncertain", "low", ETHIOPIC, scores)
    ratio = harari / total
    # At least two lexical/morphological votes are required; markers only
    # break ties between lines that already have real evidence.
    harari_ok = len(harari_hits) + morph_harari >= 2
    amharic_ok = len(amharic_hits) + morph_amharic >= 2
    if harari_ok and ratio >= 0.7:
        conf = "high" if harari >= 4 else "medium"
        return Classification("har", conf, ETHIOPIC, scores)
    if amharic_ok and ratio <= 0.3:
        conf = "high" if amharic >= 4 else "medium"
        return Classification("amh", conf, ETHIOPIC, scores)
    return Classification("eth_uncertain", "low", ETHIOPIC, scores)


def classify_latin(text: str, harari_latin: set[str] | None = None) -> Classification:
    """English vs Oromo vs Harari transliteration vs other, from Latin script.

    Why markers instead of a lexicon: the Latin Harari list also contains
    English glosses, and Oromo and English overlap in everyday words.  Function
    words and Harari orthography (circumflex long vowels, apostrophe, -zâl
    endings) separate the three far more reliably than raw membership.
    """
    words = [w.casefold() for w in LATIN_RE.findall(text)]
    if not words:
        return Classification("none", "low", LATIN, {"tokens": 0})

    english = sum(1 for w in words if w in ENGLISH_STOP)
    oromo = sum(1 for w in words if w in OROMO_MARKERS)
    harari = sum(1 for w in words if w in HARARI_LATIN_MARKERS)
    if any(ch in text for ch in "âêîôû"):
        harari += 2
    if "\u02bc" in text or "\u2019" in text or "\u02be" in text:
        harari += 1
    if harari_latin:
        strong = sum(1 for w in words
                     if w in harari_latin and (len(w) >= 5 or not w.isascii()))
        harari += min(strong, 3) * 0.5

    scores = {"english": english, "oromo": oromo, "harari": round(harari, 2),
              "tokens": len(words)}
    total = english + oromo + harari
    if total == 0:
        return Classification("lat_other", "low", LATIN, scores)
    if english >= 2 and english / total >= 0.6:
        return Classification("eng", "high" if english >= 4 else "medium", LATIN, scores)
    if oromo >= 2 and oromo / total >= 0.6:
        return Classification("oro", "high" if oromo >= 4 else "medium", LATIN, scores)
    if harari >= 3 and harari / total >= 0.6:
        return Classification("har", "high" if harari >= 6 else "medium", LATIN, scores)
    return Classification("lat_other", "low", LATIN, scores)


def classify_arabic(text: str) -> Classification:
    """Arabic script is treated as Arabic; Harari in Arabic script is rare here.

    Why the blunt rule: the task groups Arabic script under Arabic, and without
    a reliable Arabic-script Harari lexicon any finer split would be a guess.
    """
    tokens = ARABIC_RE.findall(text)
    if not tokens:
        return Classification("ara", "low", ARABIC, {"tokens": 0})
    return Classification("ara", "high", ARABIC, {"tokens": len(tokens)})


_DOT_LEADER = re.compile(r"\.{6,}")


def is_layout_noise(text: str) -> bool:
    """Table-of-contents leaders, page numbers and similar non-prose lines.

    Why: a TOC line mixes a name, dots and a page number, and the name alone
    can look like Harari lexicon evidence.  It is layout, not language data.
    """
    letters = sum(1 for ch in text if ch.isalpha())
    digits = sum(1 for ch in text if ch.isdigit())
    return letters < 2 or _DOT_LEADER.search(text) is not None or digits >= letters


def classify_line(text: str, lexicons: Lexicons) -> Classification:
    """Classify one cleaned line by its dominant script."""
    if not text or is_layout_noise(text):
        return Classification("none", "low", "none", {})
    script = detect_script(text)
    if script == ETHIOPIC:
        return classify_ethiopic(text, lexicons.harari_fidel, lexicons.amharic_fidel)
    if script == ARABIC:
        return classify_arabic(text)
    if script == LATIN:
        return classify_latin(text, lexicons.harari_latin)
    return Classification("none", "low", "none", {})


def compute_file_prior(classifications: list[Classification],
                       min_decided: int = 50, margin: float = 2.0) -> str | None:
    """Dominant language of a document, or None when it is genuinely mixed.

    Why a prior at all: in a clearly Harari book many ordinary lines use words
    the lexicon does not know yet.  The document's own decided lines are better
    evidence than nothing, but a bilingual dictionary (Harari entries with
    Amharic glosses) must not get one, hence the margin requirement.
    """
    har = sum(1 for c in classifications if c.lang == "har" and c.confidence != "low")
    amh = sum(1 for c in classifications if c.lang == "amh" and c.confidence != "low")
    if har >= min_decided and har >= margin * max(amh, 1):
        return "har"
    if amh >= min_decided and amh >= margin * max(har, 1):
        return "amh"
    return None


def apply_prior(cls: Classification, prior: str | None) -> Classification:
    """Use the document prior to promote or demote weak line evidence.

    Promotion: an uncertain line with only prior-language evidence becomes that
    language at medium confidence.  Demotion: a medium line in the *other*
    language with fewer than three lexical votes is more likely lexicon noise
    in a document that is overwhelmingly one language, so it goes back to
    uncertain instead of being forced.
    """
    if not prior:
        return cls
    harari = cls.scores.get("harari", 0)
    amharic = cls.scores.get("amharic", 0)
    lex_harari = cls.scores.get("lexical_harari", 0)
    if cls.lang == "eth_uncertain":
        if prior == "har" and harari > 0 and amharic == 0:
            return Classification("har", "medium", cls.script, cls.scores)
        if prior == "amh" and amharic > 0 and harari == 0:
            return Classification("amh", "medium", cls.script, cls.scores)
    elif cls.confidence != "high":
        # Only the non-prior language is demoted: an Amharic gloss inside a
        # Harari book is usually a real translation and useful for pairing.
        if prior == "amh" and cls.lang == "har" and lex_harari < 3:
            return Classification("eth_uncertain", "low", cls.script, cls.scores)
    return cls


def filter_isolated(lines: list[tuple[int, int, str, Classification]],
                    prior: str | None, window: int = 2) -> list[tuple[int, int, str, Classification]]:
    """Drop isolated Harari-looking lines from an Amharic-prior document.

    Why: in a long Amharic book a single line can score Harari because of a
    place name or a shared root.  Genuine Harari quotations come in runs, so a
    line survives when a Harari neighbour is within ``window`` lines or it has
    strong lexical evidence (>=4).  No filtering happens without an Amharic
    prior, so bilingual dictionaries keep their isolated Harari headwords.
    """
    if prior != "amh":
        return lines
    harari_idx = [i for i, (_, _, text, cls) in enumerate(lines)
                  if text and cls.lang == "har" and cls.confidence != "low"]
    keep: set[int] = set()
    for i in harari_idx:
        strong = lines[i][3].scores.get("lexical_harari", 0) >= 4
        has_neighbour = any(j != i and abs(j - i) <= window for j in harari_idx)
        if strong or has_neighbour:
            keep.add(i)
    out = []
    for i, entry in enumerate(lines):
        if i in harari_idx and i not in keep:
            no, page, text, cls = entry
            entry = (no, page, text,
                     Classification("eth_uncertain", "low", cls.script, cls.scores))
        out.append(entry)
    return out


# ---------------------------------------------------------------------------
# Pairing a Harari line with an adjacent translation
# ---------------------------------------------------------------------------


def _word_count(text: str) -> int:
    return len(re.findall(r"\w+", text, flags=re.UNICODE))


def _is_pair_noise(text: str) -> bool:
    """Reject verse numbers, page numbers and other non-prose neighbours."""
    letters = sum(1 for ch in text if ch.isalpha())
    digits = sum(1 for ch in text if ch.isdigit())
    return letters < 4 or digits >= letters


def _pair_ok(harari: str, other: str) -> bool:
    """Length guard: a one-word line is not a translation of a paragraph."""
    if _is_pair_noise(other):
        return False
    a, b = _word_count(harari), _word_count(other)
    if min(a, b) < 2:
        return False
    return min(a, b) / max(a, b) >= 0.2


def pair_lines(lines: list[tuple[int, int, str, Classification]]) -> dict[int, tuple[str, str]]:
    """Pair each Harari line with its immediately adjacent translated line.

    Rule (documented in docs/hararibooks.md): look at the next physical line
    first, then the previous one, on the same page; blank lines are not
    skipped because a translation sits next to its source.  The neighbour must
    be a pariable language with medium/high confidence, contain real prose
    (letters, not a verse or page number) and have a word count within a 5:1
    ratio.  A page break or a Harari neighbour ends the search.  Each Harari
    line gets at most one pair; the same translation may serve a neighbour on
    the other side.
    """
    pairs: dict[int, tuple[str, str]] = {}
    for index, (line_no, page, text, cls) in enumerate(lines):
        if not text or cls.lang != "har" or cls.confidence == "low":
            continue
        for neighbour in (index + 1, index - 1):
            if neighbour < 0 or neighbour >= len(lines):
                continue
            _n_no, n_page, n_text, n_cls = lines[neighbour]
            if not n_text or n_page != page:
                continue
            if n_cls.lang not in PAIRABLE_LANGS or n_cls.confidence == "low":
                continue
            if not _pair_ok(text, n_text):
                continue
            pairs[line_no] = (n_text, n_cls.lang)
            break
    return pairs


# ---------------------------------------------------------------------------
# Inventory and text sources
# ---------------------------------------------------------------------------


@dataclass
class TextSource:
    rel: str          # provenance path inside the archive
    text: str
    origin: str       # text_dump | pdftotext | text_dump_orphan


def is_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def has_text_layer(text: str) -> bool:
    """A real text layer has prose, not just a cover line or two."""
    letters = sum(1 for ch in text if ch.isalpha())
    return letters >= MIN_TEXT_LAYER_CHARS


def pdf_to_text(path: Path, timeout: int = PDF_TIMEOUT) -> tuple[str | None, str | None]:
    """Run pdftotext on a PDF; return (text, reason).  Never renders pages."""
    try:
        proc = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
            capture_output=True, timeout=timeout,
        )
    except FileNotFoundError:
        return None, "pdftotext not installed"
    except subprocess.TimeoutExpired:
        return None, f"pdftotext timed out after {timeout}s"
    text = proc.stdout.decode("utf-8", "replace")
    if proc.returncode != 0 and not text.strip():
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        return None, "pdftotext failed: " + (err[0][:120] if err else "unknown error")
    if not has_text_layer(text):
        return None, f"no usable text layer ({len(text.strip())} chars)"
    return text, None


def match_text_source(name: str, available: set[str]) -> str | None:
    """Find the text dump that belongs to a binary document name."""
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    candidates = [name + ".txt", name]
    if stem != name:
        candidates += [stem + ".txt", stem + ".pdf.txt"]
    else:
        candidates.append(name + ".pdf.txt")
    for candidate in candidates:
        if candidate in available:
            return candidate
    return None


def collect_sources(archive: str | Path,
                    extract: bool = True,
                    pdf_reader=pdf_to_text,
                    limit_files: int | None = None
                    ) -> tuple[list[TextSource], list[dict]]:
    """Inventory the archive and return usable text sources plus file records.

    Why the two-stage match: the text/ dumps are named either ``<id>.txt`` or
    ``<name>.pdf.txt`` depending on when they were made, so a document is
    matched by trying both layouts before paying for pdftotext.
    """
    archive = Path(archive)
    text_dir = archive / "text"
    files_dir = archive / "files"
    available = {p.name: p for p in sorted(text_dir.iterdir()) if p.is_file()} \
        if text_dir.is_dir() else {}
    used: set[str] = set()
    sources: list[TextSource] = []
    inventory: list[dict] = []

    binary_files = sorted(p for p in files_dir.iterdir() if p.is_file()) \
        if files_dir.is_dir() else []
    if limit_files is not None:
        binary_files = binary_files[:limit_files]

    for path in binary_files:
        rel = f"files/{path.name}"
        record = {"path": rel, "kind": "pdf" if is_pdf(path) else "binary",
                  "bytes": path.stat().st_size, "text_source": None,
                  "extractable": False, "reason": None}
        match = match_text_source(path.name, available)
        if match:
            used.add(match)
            text_path = available[match]
            sources.append(TextSource(f"text/{match}",
                                      text_path.read_text(encoding="utf-8", errors="replace"),
                                      "text_dump"))
            record.update(text_source=f"text/{match}", extractable=True)
        elif not is_pdf(path):
            record["reason"] = "not a PDF and no text dump"
        elif not extract:
            record.update(extractable=None, reason="extraction disabled")
        else:
            text, reason = pdf_reader(path)
            if text:
                sources.append(TextSource(rel, text, "pdftotext"))
                record.update(extractable=True, text_source=rel)
            else:
                record.update(extractable=False, reason=reason or "no text")
        inventory.append(record)

    # Text dumps without a matching binary file are still mineable text.
    for name, path in sorted(available.items()):
        if name in used:
            continue
        sources.append(TextSource(f"text/{name}",
                                  path.read_text(encoding="utf-8", errors="replace"),
                                  "text_dump_orphan"))
        inventory.append({"path": f"text/{name}", "kind": "text_dump",
                          "bytes": path.stat().st_size, "text_source": f"text/{name}",
                          "extractable": True, "reason": "orphan text dump"})
    return sources, inventory


# ---------------------------------------------------------------------------
# Mining one source and the whole archive
# ---------------------------------------------------------------------------


def mine_source(source: TextSource, lexicons: Lexicons) -> tuple[list[dict], dict]:
    """Classify, pair and extract the Harari records of one text source."""
    lines: list[tuple[int, int, str, Classification]] = []
    for line_no, raw, page in iter_lines(source.text):
        text = clean_text(raw)
        lines.append((line_no, page, text, classify_line(text, lexicons)))

    prior = compute_file_prior([entry[3] for entry in lines])
    if prior:
        lines = [(no, page, text, apply_prior(cls, prior))
                 for no, page, text, cls in lines]
    lines = filter_isolated(lines, prior)

    pairs = pair_lines(lines)
    records: list[dict] = []
    languages = Counter()
    harari_confidence = Counter()
    for line_no, _page, text, cls in lines:
        languages[cls.lang] += 1
        if cls.lang == "har":
            harari_confidence[cls.confidence] += 1
        if cls.lang != "har" or cls.confidence == "low" or not text:
            continue
        pair = pairs.get(line_no)
        records.append({
            "text": text,
            "lang": "har",
            "source_file": source.rel,
            "line": line_no,
            "paired_translation": pair[0] if pair else None,
            "translation_lang": pair[1] if pair else None,
            "_confidence": cls.confidence,
        })

    stats = {
        "path": source.rel,
        "origin": source.origin,
        "chars": len(source.text),
        "lines": len(lines),
        "languages": dict(languages),
        "harari": harari_confidence.get("high", 0)
        + harari_confidence.get("medium", 0) + harari_confidence.get("low", 0),
        "harari_by_confidence": dict(harari_confidence),
        "pairs": sum(1 for entry in records if entry["paired_translation"] is not None),
        "prior": prior,
    }
    return records, stats


def dedupe_key(text: str, lang: str) -> str:
    """Dedupe key.

    Why not always ``normalize``: it strips macrons and dots, which are
    phonemic in Harari Latin transliteration.  Ethiopic and Arabic have no
    such contrast loss, so they use the shared normalizer; Latin only folds
    case and whitespace.
    """
    if lang == "har" and detect_script(text) == LATIN:
        return " ".join(unicodedata.normalize("NFC", text).casefold().split())
    return normalize(text)


def dedupe_records(records: list[dict]) -> tuple[list[dict], int]:
    seen: set[str] = set()
    unique: list[dict] = []
    duplicates = 0
    for record in records:
        key = dedupe_key(record["text"], record["lang"])
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(record)
    return unique, duplicates


def cap_records(records: list[dict], cap: int = MAX_RECORDS
                ) -> tuple[list[dict], int]:
    """Keep the most confident records, then restore source order.

    Why confidence first: when the archive yields more than the cap, a
    high-confidence line is worth more than a medium one, and source order
    keeps the result reproducible.
    """
    ranked = sorted(records, key=lambda r: (CONFIDENCE_RANK.get(r["_confidence"], 3),
                                           r["source_file"], r["line"]))
    kept = ranked[:cap]
    dropped = len(records) - len(kept)
    kept.sort(key=lambda r: (r["source_file"], r["line"]))
    for record in kept:
        record.pop("_confidence", None)
    return kept, dropped


def mine(archive: str | Path = DEFAULT_ARCHIVE,
         lexicons: Lexicons | None = None,
         cap: int = MAX_RECORDS,
         extract: bool = True,
         pdf_reader=pdf_to_text,
         limit_files: int | None = None) -> tuple[list[dict], dict]:
    """Mine the archive and return (capped records, report)."""
    lexicons = lexicons or load_lexicons()
    sources, inventory = collect_sources(archive, extract=extract,
                                        pdf_reader=pdf_reader,
                                        limit_files=limit_files)
    all_records: list[dict] = []
    per_file: list[dict] = []
    totals = Counter()
    language_totals = Counter()
    for source in sources:
        records, stats = mine_source(source, lexicons)
        all_records.extend(records)
        per_file.append(stats)
        language_totals.update(stats["languages"])
        totals["harari_lines"] += stats["harari"]
        totals["pairs"] += stats["pairs"]
        for conf, count in stats["harari_by_confidence"].items():
            totals[f"harari_{conf}"] += count

    unique, duplicates = dedupe_records(all_records)
    kept, dropped = cap_records(unique, cap)

    not_extractable = [
        {"path": item["path"], "bytes": item["bytes"], "reason": item["reason"]}
        for item in inventory if item.get("extractable") is False
    ]
    text_dumps = sum(1 for source in sources if source.origin.startswith("text_dump"))
    documents = sum(1 for item in inventory if item["kind"] in ("pdf", "binary"))
    report = {
        "generated_by": "harari_ctx.hararibooks",
        "archive": str(archive),
        "max_records": cap,
        "inventory": {
            "files_inventoried": documents + text_dumps,
            "text_dumps": text_dumps,
            "documents": documents,
            "text_sources": len(sources),
            "by_origin": dict(Counter(s.origin for s in sources)),
            "files": inventory,
        },
        "totals": {
            "lines_read": sum(s["lines"] for s in per_file),
            "languages": dict(language_totals),
            "harari_lines": totals["harari_lines"],
            "harari_by_confidence": {
                "high": totals["harari_high"],
                "medium": totals["harari_medium"],
                "low": totals["harari_low"],
            },
            "harari_records_before_dedupe": len(all_records),
            "harari_records_after_dedupe": len(unique),
            "records_written": len(kept),
            "pairs": sum(1 for r in kept if r["paired_translation"] is not None),
            "duplicates": duplicates,
            "cap_dropped": dropped,
        },
        "not_text_extractable": not_extractable,
        "per_file": per_file,
        "lexicons": {
            "harari_fidel": len(lexicons.harari_fidel),
            "amharic_fidel": len(lexicons.amharic_fidel),
            "harari_latin": len(lexicons.harari_latin),
            "previous_headwords_added": lexicons.previous_headwords,
        },
        "heuristics": {
            "script": "dominant letter count; ties go Ethiopic, then Arabic, then Latin",
            "layout_noise": "dot leaders, page numbers and lines where digits outnumber letters are labelled none, not a language",
            "ethiopic": "Harari-only lexicon words vote Harari, Amharic-only words vote Amharic, shared words vote neither, morphology and marker words add a bonus; >=2 lexical/morphological votes and a 70/30 margin decide, otherwise low-confidence eth_uncertain",
            "latin": "English function words vs Oromo markers vs Harari orthography (circumflex long vowels, apostrophe, -zâl words); >=2 votes and a 60% share decide, otherwise lat_other",
            "arabic": "Arabic script is labelled Arabic",
            "prior": "a document promotes uncertain lines and demotes weak contrary lines only when it has >=50 decided lines and a 2x margin; in an Amharic-prior document an isolated Harari-looking line is dropped unless it has >=4 lexical votes or a Harari neighbour within 2 lines",
            "pairing": "immediately adjacent line on the same page, next before previous; neighbour must be amh/eng/oro/ara/lat_other with medium/high confidence, real prose (not a verse/page number) and a word-count ratio >= 0.2",
            "confidence": "high = >=4 votes; medium = >=2 votes (or a document prior); low = uncertain, never written to the JSONL",
            "dedupe": "harari_ctx.normalize for Ethiopic/Arabic, casefold only for Latin Harari (diacritics are phonemic)",
        },
        "notes": [
            "Heuristics are noisy: Harari and Amharic share the Ethiopic script and many roots, so some lines are misclassified in both directions.",
            "Arabic script is labelled Arabic by rule; Harari in Arabic script would be lost to that bucket.",
            "Scanned PDFs are reported, never rendered or OCRed with vision.",
            "Only the capped Harari records are written; the archive text itself is not copied into the repo.",
        ],
    }
    return kept, report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.hararibooks")
    parser.add_argument("--archive", default=str(DEFAULT_ARCHIVE))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--max-records", type=int, default=MAX_RECORDS)
    parser.add_argument("--harari-fidel", default=str(DEFAULT_HARARI_FIDEL))
    parser.add_argument("--amharic-fidel", default=str(DEFAULT_AMHARIC_FIDEL))
    parser.add_argument("--harari-latin", default=str(DEFAULT_HARARI_LATIN))
    parser.add_argument("--previous", default=str(DEFAULT_PREVIOUS))
    parser.add_argument("--no-previous", action="store_true",
                        help="ignore the earlier hararibooks_lines.json")
    parser.add_argument("--no-extract", action="store_true",
                        help="use existing text dumps only, do not run pdftotext")
    parser.add_argument("--limit-files", type=int, default=None,
                        help="inventory only the first N binary documents")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    lexicons = load_lexicons(
        args.harari_fidel, args.amharic_fidel, args.harari_latin,
        None if args.no_previous else args.previous,
    )
    records, report = mine(args.archive, lexicons, cap=args.max_records,
                          extract=not args.no_extract,
                          limit_files=args.limit_files)
    _write_jsonl(Path(args.out), records)
    _write_json(Path(args.report), report)

    if not args.quiet:
        totals = report["totals"]
        print(f"records: {totals['records_written']:,} "
              f"(harari lines {totals['harari_lines']:,}, "
              f"pairs {totals['pairs']:,}, duplicates {totals['duplicates']:,}, "
              f"cap dropped {totals['cap_dropped']:,})")
        print(f"text sources: {report['inventory']['text_sources']} "
              f"of {report['inventory']['files_inventoried']} files; "
              f"not extractable: {len(report['not_text_extractable'])}")
        print(f"wrote {args.out} and {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
