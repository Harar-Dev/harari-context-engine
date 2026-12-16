"""Second-batch catalog logic: twin editions, Arabic quotations and lexemes.

Why this module exists: the first 2026 batch (``harari_ctx.catalog``) covered
files whose parallel structure sat *inside* one document.  The second batch is
different.  Two of its items are the same book printed twice, once in Latin
transliteration and once in Fidel, so the parallel is *across two files* and
has to be recovered from shared structure (the table of contents and the
sequence of numbered headings) rather than from adjacent lines.  A third item
is a Fidel tajwid with Arabic hadith quotations embedded in it, and a fourth is
Leslau's vocabulary analysis, which is prose that only occasionally states a
Harari form together with its gloss.

Nothing here embeds a dictionary or a model.  A pair is emitted only when the
source itself supplies the correspondence: the same ordered TOC entry, the same
numbered heading at the same ordinal position in both editions, an Arabic
quotation immediately followed by its Fidel translation, or a Harari form
written directly before a quoted gloss.
"""
from __future__ import annotations

import re
from pathlib import Path

from harari_ctx.catalog import (
    file_report,
    make_record,
    script_counts,
    script_profile,
    total_report,
    word_counts,
    write_jsonl,
)

# ---------------------------------------------------------------------------
# Twin editions (Latin transliteration vs Fidel)
# ---------------------------------------------------------------------------

_TOC_HEADING = re.compile(r"^\s*(LIHÂDÔT|ሊሓዶት)")
_BOOK_HEADING = re.compile(r"^\s*(BÔÔT|ቦኦ)", re.IGNORECASE)
_TOC_PAGE = re.compile(r"^(.*?)\s+([ivxlcdm]{1,6}|\d{1,4})\s*$", re.IGNORECASE)
_NUMBERED = re.compile(r"^\s*(\d+)\.\s+\S")
_SCRIPT_CHARS = re.compile(r"[A-Za-z\u1200-\u137F]")

# Lines that are only a page number or a roman-numeral page marker.
_PAGE_ONLY = re.compile(r"^\s*[ivxlcdm]{1,6}\s*$|^\s*\d{1,4}\s*$", re.IGNORECASE)


def parse_toc(lines: list[str]) -> list[str]:
    """Return the TOC entry titles of one edition, in printed order.

    Why stop at the second Bôôt: the first Bôôt is the TOC's own entry, the
    second one starts the introduction, so everything after it is body text
    (and would otherwise leak the colophon into the TOC list).  Wrapped TOC
    lines are not merged; they simply lose their tail, which is visible in the
    locator text rather than being guessed.
    """
    try:
        start = next(i for i, line in enumerate(lines) if _TOC_HEADING.match(line))
    except StopIteration:
        return []
    entries: list[str] = []
    book_seen = 0
    for line in lines[start + 1:]:
        text = line.strip()
        if _BOOK_HEADING.match(text):
            book_seen += 1
            if book_seen >= 2:
                break
        match = _TOC_PAGE.match(text)
        if not match:
            continue
        title = match.group(1).strip()
        if not title or not _SCRIPT_CHARS.search(title):
            continue
        if re.fullmatch(r"[ivxlcdm]+", title, re.IGNORECASE):
            continue
        entries.append(title)
    return entries


def numbered_anchors(lines: list[str]) -> list[int]:
    """Line indices of numbered headings/items, e.g. ``3. ASÂS HARFI``.

    Why these are anchors: both editions restart their numbering at the same
    points and use the same numbers, so the k-th item of one edition is the
    k-th item of the other.  The leading number is the evidence; nothing about
    the words is assumed.
    """
    return [
        i for i, line in enumerate(lines)
        if _NUMBERED.match(line) and _SCRIPT_CHARS.search(line)
    ]


def _anchor_number(line: str) -> int:
    return int(_NUMBERED.match(line).group(1))


def _region(lines: list[str], start: int, end: int) -> str:
    """Join a region's content lines, dropping blanks and page markers."""
    kept = [
        line.strip() for line in lines[start:end]
        if line.strip() and not _PAGE_ONLY.match(line.strip())
    ]
    return " ".join(kept)


def _cross_confidence(source: str, target: str,
                      source_script: str = "latin",
                      target_script: str = "fidel") -> str | None:
    """Grade a cross-script pair by target/source word ratio.

    Transliteration keeps the word count close, so a wildly different count
    means the two regions are not the same passage and the pair is dropped.
    """
    source_words = word_counts(source)[source_script]
    target_words = word_counts(target)[target_script]
    if source_words <= 0 or target_words <= 0:
        return None
    ratio = target_words / source_words
    if 0.5 <= ratio <= 2.0:
        return "high"
    if 0.25 <= ratio <= 4.0:
        return "medium"
    return None


def toc_records(source_lines: list[str], target_lines: list[str],
                locator_prefix: str, lang: str = "translit") -> list[dict]:
    """Pair TOC entries by index when both editions list the same count.

    Why index pairing is safe here: the TOC is an ordered list of the same
    sections, and the two editions were checked to have equal entry counts.
    Unequal counts mean a wrapped or missing entry, so nothing is paired.
    """
    source = parse_toc(source_lines)
    target = parse_toc(target_lines)
    # One edition may print the "Bôôt" TOC entry with its page number on a
    # separate line, so it is missing from that list.  It carries no content;
    # drop it from both sides before comparing counts.
    drop = re.compile(r"^\s*(Bôôt|ቦኦ)", re.IGNORECASE)
    source = [entry for entry in source if not drop.match(entry)]
    target = [entry for entry in target if not drop.match(entry)]
    if not source or len(source) != len(target):
        return []
    records: list[dict] = []
    for index, (left, right) in enumerate(zip(source, target), 1):
        # Skip entries where either side is not the expected script: a Latin
        # fragment or a page-number leftover is not a transliteration pair.
        if not script_counts(left)["latin"] or not script_counts(right)["fidel"]:
            continue
        records.append(make_record(
            right, left, lang, f"{locator_prefix}:TOC:{index}", "high",
        ))
    return records


def region_records(source_lines: list[str], target_lines: list[str],
                   locator_prefix: str, lang: str = "translit") -> list[dict]:
    """Pair the span between corresponding numbered anchors of two editions.

    Why whole regions: a numbered item often wraps onto following lines in one
    edition and not the other, so pairing only the heading line truncates it.
    The region from anchor k to anchor k+1 is the complete unit.  Anchors are
    paired index by index only while their numbers agree; at the first
    disagreement the walk stops rather than guessing.
    """
    source_anchors = numbered_anchors(source_lines)
    target_anchors = numbered_anchors(target_lines)
    records: list[dict] = []
    limit = min(len(source_anchors), len(target_anchors))
    for k in range(limit):
        a, c = source_anchors[k], target_anchors[k]
        if _anchor_number(source_lines[a]) != _anchor_number(target_lines[c]):
            break
        b = source_anchors[k + 1] if k + 1 < len(source_anchors) else len(source_lines)
        d = target_anchors[k + 1] if k + 1 < len(target_anchors) else len(target_lines)
        left = _region(source_lines, a, b)
        right = _region(target_lines, c, d)
        confidence = _cross_confidence(left, right)
        if confidence is None:
            continue
        records.append(make_record(
            right, left, lang,
            f"{locator_prefix}:R{k + 1}:L{a + 1}+L{c + 1}", confidence,
        ))
    return records


def intro_record(source_lines: list[str], target_lines: list[str],
                 locator_prefix: str, lang: str = "translit") -> list[dict]:
    """Pair the introduction block that precedes the first numbered anchor.

    The introductions are the same prose in both editions, but they are a
    single block, so the pair is graded by word ratio and capped at medium.
    """
    def body_start(lines: list[str]) -> int:
        seen = 0
        for i, line in enumerate(lines):
            if _BOOK_HEADING.match(line.strip()):
                seen += 1
                if seen >= 2:
                    return i
        return 0

    source_anchors = numbered_anchors(source_lines)
    target_anchors = numbered_anchors(target_lines)
    if not source_anchors or not target_anchors:
        return []
    left = _region(source_lines, body_start(source_lines), source_anchors[0])
    right = _region(target_lines, body_start(target_lines), target_anchors[0])
    if _cross_confidence(left, right) is None:
        return []
    return [make_record(
        right, left, lang, f"{locator_prefix}:INTRO", "medium",
    )]


# ---------------------------------------------------------------------------
# Leslau, "An Analysis of the Harari Vocabulary"
# ---------------------------------------------------------------------------

_GLOSS = re.compile(r"«([^»]+)»")
_TOKEN = re.compile(r"[\w\u00C0-\u024F\u1E00-\u1EFF'’ʾʿ\-.()*]+")

# Words that belong to the English prose around a form rather than to the form
# itself.  Stripped from the left of a candidate run, never from the right.
_JUNK_WORDS = {
    "or", "instance", "the", "a", "an", "of", "and", "is", "are", "was",
    "were", "see", "cf", "e.g", "i.e", "page", "annales", "d'éthiopie",
    "études", "harari", "root", "word", "perhaps", "also", "from", "with",
    "for", "to", "by", "as", "at", "on", "that", "this", "these", "those",
    "it", "its", "he", "she", "they", "we", "you", "not", "no", "but", "if",
    "when", "which", "who", "what", "how", "should", "be", "been", "being",
    "has", "have", "had", "do", "does", "did", "can", "could", "may",
    "might", "must", "will", "would", "forms", "form", "probably", "here",
    "there", "thus", "their", "language", "point", "noun", "such", "semitic",
    "ethiopic", "ethiopie", "borrowed", "arabic", "ar", "amharic", "galla",
    "geez", "gurage", "tigre", "tigrinya", "south", "north", "cushitic",
    "literally", "lit", "below", "languages", "amh", "syrian",
}
_LANGISH = re.compile(
    r"^(harari|amharic|gurage|semitic|cushitic|ethiopic|tigre|tigrinya|"
    r"geez|arabic|galla|sidamo|somali)[-)]?$", re.IGNORECASE,
)


def _is_junk(token: str) -> bool:
    if not re.search(r"[A-Za-z\u00C0-\u024F]", token):
        return True
    normal = token.lower().strip(".,:;()")
    if normal.startswith("harari-"):
        return True
    parts = [part for part in normal.split("-") if part]
    if len(parts) > 1 and all(
        _LANGISH.match(part) or part in {"south", "north"} for part in parts
    ):
        return True
    return normal in _JUNK_WORDS or bool(_LANGISH.match(normal))


def _flatten(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace but remember the original line of every character."""
    parts: list[str] = []
    line_of: list[int] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        normal = " ".join(line.split())
        if not normal:
            continue
        parts.append(normal + " ")
        line_of.extend([lineno] * (len(normal) + 1))
    return "".join(parts), line_of


def _form_before(text: str, end: int, max_tokens: int = 4) -> tuple[str, str]:
    """Return (form, boundary) for the word run that ends at ``end``.

    The run is read backwards, stopping at a clause boundary or a sentence
    period, then English prose words are stripped from its left.  This keeps
    ``bay baya`` together while turning ``the root qdr`` into ``qdr``.
    """
    tokens: list[str] = []
    pos = len(text[:end].rstrip())
    while len(tokens) < max_tokens and pos > 0:
        match = None
        for candidate in _TOKEN.finditer(text, max(0, pos - 100), pos):
            if candidate.end() == pos:
                match = candidate
        if not match:
            break
        tokens.insert(0, match.group(0))
        pos = len(text[:match.start()].rstrip())
        if pos > 0 and text[pos - 1] in ";:":
            break
        if match.group(0).endswith("."):
            break
    boundary = text[pos - 1] if 0 < pos <= len(text) else ""
    while tokens and not re.search(r"[A-Za-z\u00C0-\u024F]", tokens[-1]):
        tokens.pop()
    if boundary not in (";", "("):
        while tokens and _is_junk(tokens[0]):
            tokens.pop(0)
    else:
        while tokens and _LANGISH.match(tokens[0].lower().strip(".,:;()")):
            tokens.pop(0)
    return " ".join(tokens), boundary


def _valid_form(form: str) -> bool:
    """Reject fragments that still carry prose punctuation or a section label."""
    if not form or form.startswith(".") or "Harari-" in form:
        return False
    return form.count("(") == form.count(")")


def leslau_records(text: str) -> list[dict]:
    """Extract ``Harari form «gloss»`` pairs that the article states directly.

    Why only this shape: Leslau's prose compares languages freely, but a form
    immediately followed by a quoted gloss is an explicit statement about that
    form.  Nothing is inferred from a comparison such as ``qdr is found in
    Gurage``; paradigms are never reconstructed.
    """
    flat, line_of = _flatten(text)
    records: list[dict] = []
    for gloss in _GLOSS.finditer(flat):
        form, boundary = _form_before(flat, gloss.start())
        meaning = gloss.group(1).strip()
        if not form or not meaning or not _SCRIPT_CHARS.search(meaning):
            continue
        if not _valid_form(form):
            continue
        if all(_is_junk(word) for word in form.split()):
            continue
        confidence = "high" if (
            any(ord(ch) > 127 for ch in form) or boundary in (";", "(")
        ) else "medium"
        records.append(make_record(
            form, meaning, "en", f"L{line_of[gloss.start()]}", confidence,
        ))
    return records


# ---------------------------------------------------------------------------
# Tajwid (Fidel explanations with Arabic hadith quotations)
# ---------------------------------------------------------------------------


def _line_script(line: str) -> str | None:
    from harari_ctx.catalog import tag_line
    return tag_line(line)


def tajwid_records(lines: list[str]) -> list[dict]:
    """Pair an Arabic hadith quotation with the Fidel translation after it.

    Why the marker filter: later in the book Arabic letters and Quranic
    fragments are interleaved with the Fidel rule text in tables.  Only a
    quotation introduced by ``qala`` whose Fidel continuation contains the
    Harari reporting formula (``bāyu`` / ``yemberbeyu``) is clearly a hadith
    and its translation; everything else is left unaligned.
    """
    tags = [_line_script(line) for line in lines]
    records: list[dict] = []
    i, n, run = 0, len(lines), 0
    while i < n:
        if tags[i] != "arabic":
            i += 1
            continue
        start = i
        while i < n and (tags[i] == "arabic" or not lines[i].strip()):
            i += 1
        arabic_end = i
        fidel_start = i
        while i < n and (tags[i] == "fidel" or not lines[i].strip()):
            i += 1
        fidel_end = i
        run += 1
        arabic = " ".join(lines[start:arabic_end]).strip()
        fidel = " ".join(lines[fidel_start:fidel_end]).strip()
        if not fidel or "قَا َل" not in arabic:
            continue
        if "ባዩ" not in fidel or ("ረሱ" not in fidel and "የንበርበዩ" not in fidel):
            continue
        records.append(make_record(
            fidel, arabic, "ar",
            f"tajwid:A{run}:L{start + 1}+L{fidel_start + 1}", "medium",
        ))
    return records


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

CATALOG = Path("/home/hash/projects/harari/external_sources/catalog_2026_more")
REPORT = Path("results/catalog_more_report.json")


def build(catalog: Path = CATALOG, report_path: Path = REPORT) -> dict:
    """Extract the six PDFs and align them; returns the public report."""
    from harari_ctx.catalog import extract_pdf_text

    text_dir = catalog / "text"
    aligned_dir = catalog / "aligned"

    pdfs = [
        "harari_vocab_analysis_leslau",
        "asas_latin", "asas_sabi",
        "salat_latin", "salat_sabai",
        "tajwid_sabai",
    ]
    dumps: dict[str, str] = {}
    for name in pdfs:
        dumps[name] = extract_pdf_text(catalog / f"{name}.pdf", text_dir / f"{name}.txt")

    def lines(name: str) -> list[str]:
        return dumps[name].splitlines()

    # Cross-file twin alignments are recorded once, under the Fidel edition:
    # the pair schema puts the Harari (Fidel) side in `harari` and the Latin
    # side in `parallel`, so counting them twice would inflate the totals.
    asas_pairs = (
        toc_records(lines("asas_latin"), lines("asas_sabi"), "asas")
        + intro_record(lines("asas_latin"), lines("asas_sabi"), "asas")
        + region_records(lines("asas_latin"), lines("asas_sabi"), "asas")
    )
    salat_pairs = (
        toc_records(lines("salat_latin"), lines("salat_sabai"), "salat")
        + intro_record(lines("salat_latin"), lines("salat_sabai"), "salat")
        + region_records(lines("salat_latin"), lines("salat_sabai"), "salat")
    )
    leslau_pairs = leslau_records(dumps["harari_vocab_analysis_leslau"])
    tajwid_pairs = tajwid_records(lines("tajwid_sabai"))

    pairs_by_file = {
        "harari_vocab_analysis_leslau": leslau_pairs,
        "asas_latin": [],
        "asas_sabi": asas_pairs,
        "salat_latin": [],
        "salat_sabai": salat_pairs,
        "tajwid_sabai": tajwid_pairs,
    }
    for name, records in pairs_by_file.items():
        write_jsonl(aligned_dir / f"{name}.jsonl", records)
    # The cross-file alignments also get a combined file named for the pair.
    write_jsonl(aligned_dir / "asas_latin__asas_sabi.jsonl", asas_pairs)
    write_jsonl(aligned_dir / "salat_latin__salat_sabai.jsonl", salat_pairs)

    structures = {
        "harari_vocab_analysis_leslau": (
            "Prose analysis with lists of Harari forms, each followed by a "
            "quoted English gloss; no running parallel text."
        ),
        "asas_latin": (
            "Latin-transliterated primer; twin of asas_sabi (the same book in "
            "Fidel). The TOC and numbered headings correspond in order."
        ),
        "asas_sabi": (
            "Fidel primer; twin of asas_latin. Cross-file pairs are recorded "
            "here because the Fidel side is the `harari` field."
        ),
        "salat_latin": (
            "Latin-transliterated prayer/law book; twin of salat_sabai, with "
            "Arabic quotations quoted inline. Pairs are recorded under salat_sabai."
        ),
        "salat_sabai": (
            "Fidel prayer/law book; twin of salat_latin. TOC and 406 numbered "
            "items correspond one-to-one."
        ),
        "tajwid_sabai": (
            "Fidel tajwid with embedded Arabic hadith quotations and Arabic "
            "letter tables; each hadith is followed by its Fidel translation."
        ),
    }
    languages = {
        "harari_vocab_analysis_leslau": ["har", "en"],
        "asas_latin": ["har"],
        "asas_sabi": ["har"],
        "salat_latin": ["har", "ar"],
        "salat_sabai": ["har", "ar"],
        "tajwid_sabai": ["har", "ar"],
    }
    notes = {
        "asas_latin": (
            "Parallel side of asas_sabi; cross-file pairs are counted under "
            "asas_sabi (see aligned/asas_latin__asas_sabi.jsonl)."
        ),
        "salat_latin": (
            "Parallel side of salat_sabai; cross-file pairs are counted under "
            "salat_sabai (see aligned/salat_latin__salat_sabai.jsonl)."
        ),
        "harari_vocab_analysis_leslau": (
            "Only explicit `form «gloss»` statements are extracted; the "
            "comparative prose and etymologies are left as reading corpus."
        ),
        "tajwid_sabai": (
            "Letter tables mix Arabic glyphs with Fidel descriptions; they are "
            "script-mapping material but are not line-aligned."
        ),
    }

    files: dict[str, dict] = {}
    for name in pdfs:
        entry = file_report(
            dumps[name], languages[name], structures[name], pairs_by_file[name],
            note=notes.get(name),
        )
        # Per-line script style (fidel / latin_plain / latin_academic / arabic)
        # is what the aligners tag against; expose the tally in the report.
        entry["line_tags"] = script_profile(dumps[name])["line_tags"]
        files[name] = entry

    report = {
        "source_root": str(catalog),
        "files": files,
        "total": total_report(files),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        __import__("json").dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


if __name__ == "__main__":
    result = build()
    for name, entry in result["files"].items():
        print(name, entry["pairs_aligned"], entry["confidence"])
    print("TOTAL", result["total"]["pairs_aligned"], result["total"]["confidence"])
