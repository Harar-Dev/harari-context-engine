"""Extraction and structural alignment for the external Harari catalog.

Why this module exists: the 2026 acquisitions are a mixed bag of PDFs and one
HTML excerpt, written in Fidel, Latin transliteration and Arabic script.  The
useful pairs are not sentence-aligned translations; they are lines that the
source itself places next to each other (a Fidel riddle above its Latin
transliteration, a Harari line above its English gloss, a two-column song
table).  This module therefore only pairs blocks whose *position* is an
explicit structural signal, scores how plausible the pair is from script and
length, and reports everything else as unaligned instead of guessing.

Nothing here embeds a model or a dictionary: extraction is pdftotext/HTML, and
alignment is adjacency plus a length-ratio sanity check.
"""
from __future__ import annotations

import json
import re
import subprocess
import unicodedata
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

# ---------------------------------------------------------------------------
# Scripts
# ---------------------------------------------------------------------------

FIDEL = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]")
ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]")
_FIDEL_WORD = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]+")
_ARABIC_WORD = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+")
_LATIN_WORD = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+")
_SCRIPT_ORDER = ("fidel", "arabic", "latin")


def clean(text: str) -> str:
    """Collapse whitespace and drop zero-width/control noise from a line."""
    text = (text or "").replace("\u200b", "").replace("\ufeff", "").replace("\u200e", "")
    return " ".join(text.split()).strip()


def script_counts(text: str) -> dict[str, int]:
    """Count characters per script so callers can judge which one dominates."""
    return {
        "fidel": len(FIDEL.findall(text or "")),
        "arabic": len(ARABIC.findall(text or "")),
        "latin": len(LATIN.findall(text or "")),
    }


def word_counts(text: str) -> dict[str, int]:
    """Count script-bearing words, used for transliteration length ratios."""
    return {
        "fidel": len(_FIDEL_WORD.findall(text or "")),
        "arabic": len(_ARABIC_WORD.findall(text or "")),
        "latin": len(_LATIN_WORD.findall(text or "")),
    }


def dominant_script(text: str) -> str | None:
    """Return the script with most characters, breaking ties in a fixed order."""
    counts = script_counts(text)
    best = max(_SCRIPT_ORDER, key=lambda s: (counts[s], -_SCRIPT_ORDER.index(s)))
    return best if counts[best] else None


def latin_style(text: str) -> str:
    """Split Latin into plain ASCII vs academic transliteration with diacritics.

    Why: the catalog uses both an everyday Latin orthography and a scholarly
    one (ḥ, š, ā ...).  They need different downstream handling, and a page
    can mix them.
    """
    for ch in text or "":
        if ord(ch) < 128:
            continue
        if unicodedata.name(ch, "").startswith("LATIN"):
            return "latin_academic"
    return "latin_plain"


def tag_line(line: str) -> str | None:
    """Tag one line as fidel, arabic, latin_plain or latin_academic.

    A line is assigned to the script with the most characters; this keeps a
    Fidel riddle with one stray Latin letter on the Fidel side and vice versa.
    """
    script = dominant_script(line)
    if script == "fidel":
        return "fidel"
    if script == "arabic":
        return "arabic"
    if script == "latin":
        return latin_style(line)
    return None


def tag_lines(lines: list[str]) -> list[str | None]:
    """Tag every line in a document, preserving line count."""
    return [tag_line(line) for line in lines]


def script_profile(text: str) -> dict:
    """Summarise a dumped document: size, script totals and per-line tags."""
    lines = (text or "").splitlines()
    nonempty = [line for line in lines if line.strip()]
    counts = script_counts(text)
    tags = Counter(t for t in tag_lines(nonempty) if t)
    return {
        "chars": len(text or ""),
        "lines": len(lines),
        "nonempty_lines": len(nonempty),
        "scripts": {k: v for k, v in counts.items() if v},
        "line_tags": dict(tags),
    }


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def pdf_has_text_layer(path: str | Path, min_chars: int = 200) -> bool:
    """True when pdftotext returns real text; scans return almost nothing."""
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True, text=True, check=False,
        )
    except FileNotFoundError:
        return False
    return len("".join(out.stdout.split())) >= min_chars


def extract_pdf_text(path: str | Path, out: str | Path) -> str:
    """Run pdftotext -layout and write the dump; returns the text.

    Layout mode keeps columns and interleaved verse lines in their original
    order, which is exactly the structure the aligners rely on.
    """
    result = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        capture_output=True, text=True, check=False,
    )
    text = result.stdout
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return text


class _MainContentParser(HTMLParser):
    """Collect the text of content blocks, ignoring navigation and scripts.

    Why a class name instead of <main>: Squarespace pages wrap the useful
    prose in ``div.sqs-html-content`` and put menus, footers and tracking
    scripts around it.  Matching that block keeps the excerpt clean.
    """

    BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self, class_contains: str):
        super().__init__(convert_charrefs=True)
        self.class_contains = class_contains
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_d = dict(attrs)
        if tag == "div" and self.class_contains in (attrs_d.get("class") or ""):
            self.depth = 1 if self.depth == 0 else self.depth + 1
        elif self.depth and tag == "div":
            self.depth += 1
        if self.depth and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag in self.BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "div" and self.depth:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.parts.append(data)


class _RootContentParser(HTMLParser):
    """Collect everything inside <main>/<article>, skipping chrome tags.

    Why this fallback: real pages are often malformed (an unclosed caption div
    can swallow the rest of the article), so class-based extraction may miss
    the prose.  The semantic root plus a skip list is more forgiving.
    """

    BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self, root: str = "main",
                 skip: tuple[str, ...] = ("script", "style", "nav", "footer", "header")):
        super().__init__(convert_charrefs=True)
        self.root = root
        self.skip = set(skip)
        self.depth = 0
        self.skip_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == self.root:
            self.depth += 1
        elif self.depth:
            if tag in self.skip:
                self.skip_depth += 1
            if tag in self.BLOCK_TAGS:
                self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag in self.skip and self.skip_depth:
            self.skip_depth -= 1
        if tag == self.root and self.depth:
            self.depth -= 1
        elif self.depth and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.depth and not self.skip_depth:
            self.parts.append(data)


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(html: str, class_contains: str = "sqs-html-content") -> str:
    """Extract the main content of an HTML page as readable text.

    Two strategies are tried and the longer result wins: named content blocks
    first, then the semantic <main>/<article> root.  The longer-wins rule is
    what keeps a malformed page from losing its article while still excluding
    navigation and footer chrome.
    """
    parser = _MainContentParser(class_contains)
    parser.feed(html)
    by_class = _tidy("".join(parser.parts))

    root = _RootContentParser("main")
    root.feed(html)
    by_root = _tidy("".join(root.parts))
    if len(by_root) < 40:
        root = _RootContentParser("article")
        root.feed(html)
        by_root = _tidy("".join(root.parts))
    return by_class if len(by_class) >= len(by_root) else by_root


# ---------------------------------------------------------------------------
# Alignment
# ---------------------------------------------------------------------------


def make_record(harari: str, parallel: str, lang: str, locator: str,
                confidence: str) -> dict:
    """Build the shared pair schema used by the report and the JSONL files."""
    return {
        "harari": clean(harari),
        "parallel": clean(parallel),
        "lang": lang,
        "locator": locator,
        "confidence": confidence,
    }


def _ratio_confidence(source_words: int, target_words: int) -> str | None:
    """Grade a pair by target/source word ratio; None means too implausible.

    Transliteration and literal glosses stay close to 1, so wide ratios are a
    sign that two unrelated blocks were glued together by an empty line.
    """
    if source_words <= 0 or target_words <= 0:
        return None
    ratio = target_words / source_words
    if 0.5 <= ratio <= 2.0:
        return "high"
    if 0.25 <= ratio <= 4.0:
        return "medium"
    return None


def align_adjacent_blocks(
    lines: list[str],
    source: str = "fidel",
    target: str = "latin",
    lang: str = "translit",
    max_target_lines: int = 3,
    locator_prefix: str = "L",
) -> list[dict]:
    """Pair runs of ``source`` lines with the ``target`` run right after them.

    This is the riddle/transliteration shape: one or more Fidel lines,
    immediately followed by one or more Latin lines.  A target run longer
    than ``max_target_lines`` is treated as a new section, not a translation,
    so an introduction is never paired with a whole Latin glossary.
    """
    records: list[dict] = []
    numbered = re.compile(r"^\s*\d+[.)]\s")
    i = 0
    n = len(lines)
    while i < n:
        if tag_line(lines[i]) != source:
            i += 1
            continue
        start = i
        src: list[str] = []
        while i < n and tag_line(lines[i]) == source:
            # A numbered item starts a new riddle; keep a preceding section
            # heading out of it so the heading is not glued to the first pair.
            if src and numbered.match(lines[i]):
                break
            src.append(lines[i])
            i += 1
        tgt: list[str] = []
        while i < n and tag_line(lines[i]) in ("latin_plain", "latin_academic"):
            # A Latin line carrying several Fidel characters is a citation or
            # a mixed heading, not a transliteration of the Fidel above it.
            if script_counts(lines[i])["fidel"] > 1:
                break
            tgt.append(lines[i])
            i += 1
        if not tgt or len(tgt) > max_target_lines:
            continue
        source_words = word_counts(" ".join(src))[source]
        target_words = word_counts(" ".join(tgt))["latin"]
        confidence = _ratio_confidence(source_words, target_words)
        if confidence is None:
            continue
        records.append(make_record(
            " ".join(src), " ".join(tgt), lang,
            f"{locator_prefix}{start + 1}-{i}", confidence,
        ))
    return records


def align_two_column_table(lines: list[str], min_gap: int = 2,
                           locator_prefix: str = "L") -> list[dict]:
    """Pair the two columns of an explicit table, joining wrapped cells.

    Why: the history song is laid out as Harari on the left and English on the
    right, but a long gloss wraps onto following lines that only occupy the
    right column.  Keeping the first cell as the anchor and appending the
    continuations reconstructs the intended row instead of splitting it.
    """
    gap = re.compile(r"\s{%d,}" % min_gap)
    rows: list[dict] = []
    for lineno, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        parts = gap.split(raw.strip(), maxsplit=1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            rows.append({"left": parts[0].strip(), "right": parts[1].strip(),
                         "locator": f"{locator_prefix}{lineno}"})
        elif len(parts) == 1 and rows and raw[:1].isspace():
            rows[-1]["right"] = (rows[-1]["right"] + " " + parts[0].strip()).strip()
    return rows


def align_equal_blocks(source_lines: list[str], target_lines: list[str],
                       lang: str, locator: str,
                       confidence: str = "high") -> list[dict]:
    """Pair two blocks line by line when the source's structure says they match.

    Only call this when the block counts are known to correspond (for example
    a six-line Masnoy stanza and its six-line English translation); it does
    not try to discover that correspondence.
    """
    if len(source_lines) != len(target_lines):
        return []
    return [
        make_record(s, t, lang, f"{locator}:{i + 1}", confidence)
        for i, (s, t) in enumerate(zip(source_lines, target_lines))
    ]


def align_by_anchor(source_groups: list[str], target_groups: list[str],
                    lang: str, locator: str,
                    confidence: str = "medium") -> list[dict]:
    """Pair two ordered group lists one-to-one when an anchor count matches.

    Used for the Kitab al-Fara'id, whose Latin and English versions repeat the
    same four-part "God said ..." structure.  Equal group counts are the only
    evidence used; no text similarity is fabricated.
    """
    if len(source_groups) != len(target_groups):
        return []
    return [
        make_record(s, t, lang, f"{locator}:{i + 1}", confidence)
        for i, (s, t) in enumerate(zip(source_groups, target_groups))
    ]


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def summarize_records(records: list[dict]) -> dict:
    """Count pairs per target language and per confidence bucket."""
    by_lang = Counter(r["lang"] for r in records)
    by_conf = Counter(r["confidence"] for r in records)
    return {
        "pairs_aligned": dict(sorted(by_lang.items())),
        "confidence": dict(sorted(by_conf.items())),
    }


def cap_examples(records: list[dict], cap: int = 5) -> list[dict]:
    """Take at most ``cap`` examples, round-robin across languages.

    Why round-robin: a file with hundreds of transliteration pairs would
    otherwise hide its two English pairs from the report.
    """
    buckets: dict[str, list[dict]] = {}
    for record in records:
        buckets.setdefault(record["lang"], []).append(record)
    out: list[dict] = []
    index = 0
    while len(out) < cap and any(index < len(v) for v in buckets.values()):
        for lang in sorted(buckets):
            if index < len(buckets[lang]) and len(out) < cap:
                out.append(buckets[lang][index])
        index += 1
    return out


def file_report(text: str, languages: list[str], parallel_structure: str,
                records: list[dict], note: str | None = None) -> dict:
    """Build the per-file report entry required by the catalog report."""
    profile = script_profile(text)
    report = {
        "chars": profile["chars"],
        "lines": profile["lines"],
        "scripts": profile["scripts"],
        "languages": languages,
        "parallel_structure": parallel_structure,
        **summarize_records(records),
        "examples": cap_examples(records),
    }
    if note:
        report["note"] = note
    return report


def total_report(files: dict[str, dict]) -> dict:
    """Aggregate the per-file reports into one catalog total."""
    pairs: Counter = Counter()
    confidence: Counter = Counter()
    chars = lines = 0
    scripts: Counter = Counter()
    for entry in files.values():
        chars += entry["chars"]
        lines += entry["lines"]
        scripts.update(entry["scripts"])
        pairs.update(entry["pairs_aligned"])
        confidence.update(entry["confidence"])
    return {
        "chars": chars,
        "lines": lines,
        "scripts": dict(scripts),
        "pairs_aligned": dict(sorted(pairs.items())),
        "confidence": dict(sorted(confidence.items())),
        "files": len(files),
    }


def write_jsonl(path: str | Path, records: list[dict]) -> None:
    """Write one JSON record per line, creating the parent directory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
