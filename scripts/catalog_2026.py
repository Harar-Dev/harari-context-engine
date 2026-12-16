#!/usr/bin/env python3
"""Rebuild the 2026 catalog text dumps, alignments and public report.

Why a script: the material lives outside this repo and will grow.  Keeping the
batch logic here (instead of in one-off shell history) makes the extraction
and the honesty of each pair reproducible.  The alignment helpers themselves
live in ``harari_ctx.catalog`` and are unit-tested without the real files.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from harari_ctx.catalog import (
    align_adjacent_blocks,
    align_by_anchor,
    align_equal_blocks,
    align_two_column_table,
    extract_pdf_text,
    file_report,
    html_to_text,
    make_record,
    pdf_has_text_layer,
    total_report,
    write_jsonl,
)

CATALOG = Path("/home/hash/projects/harari/external_sources/catalog_2026")
TEXT = CATALOG / "text"
ALIGNED = CATALOG / "aligned"
REPORT = Path("results/catalog_report.json")

PDFS = [
    "riddles_hibiri_wa_gibery.pdf",
    "harfi_kitab.pdf",
    "2010_literature_of_harar.pdf",
    "history_of_harar_and_harari.pdf",
    "garad_wagner_1998_excerpt.pdf",
]


def dump_text() -> dict[str, str]:
    """Extract every PDF and the HTML excerpt once; return name -> text."""
    TEXT.mkdir(parents=True, exist_ok=True)
    dumps: dict[str, str] = {}
    for name in PDFS:
        pdf = CATALOG / name
        out = TEXT / f"{pdf.stem}.txt"
        dumps[pdf.stem] = extract_pdf_text(pdf, out)
    html = CATALOG / "hamzazafer_old_harari.html"
    text = html_to_text(html.read_text(encoding="utf-8", errors="replace"))
    (TEXT / "hamzazafer_old_harari.txt").write_text(text + "\n", encoding="utf-8")
    dumps["hamzazafer_old_harari"] = text
    return dumps


def lines_of(text: str) -> list[str]:
    return text.splitlines()


def index_containing(lines: list[str], needle: str, start: int = 0) -> int:
    """Find the first line containing ``needle``; fail loudly instead of guessing."""
    for i in range(start, len(lines)):
        if needle in lines[i]:
            return i
    raise ValueError(f"anchor not found: {needle!r}")


def strip_number(line: str) -> str:
    return re.sub(r"^\s*\d+\s+", "", line).strip()


# ---------------------------------------------------------------------------
# Per-file aligners
# ---------------------------------------------------------------------------


def riddle_pairs(text: str) -> list[dict]:
    """Fidel riddle runs immediately followed by their Latin transliteration."""
    return align_adjacent_blocks(lines_of(text), locator_prefix="riddles:L")


def literature_pairs(text: str) -> list[dict]:
    """Align the three explicit Harari/English blocks in Banti's article."""
    lines = lines_of(text)
    records: list[dict] = []

    # Masnoy: a six-line transliterated stanza followed by six English lines.
    i = index_containing(lines, "Aw ḫaš yanbarlašā, awbe āyu")
    source = [strip_number(line) for line in lines[i:i + 6]]
    english: list[str] = []
    current = ""
    for line in lines[i + 6:]:
        s = line.strip()
        if strip_number(s).lstrip("“").startswith("May "):
            if current:
                english.append(current)
            current = strip_number(s)
        elif current and s and not s.startswith("This manuscript"):
            current += " " + s
            if s.endswith("”.") or s.endswith("”"):
                english.append(current)
                current = ""
        if len(english) == 6:
            break
    if current and len(english) < 6:
        english.append(current)
    records += align_equal_blocks(source, english, "en", "Masnoy p.165")

    # Song of the Four Caliphs: two Harari lines, two English sentences.
    i = index_containing(lines, "Ṣiddīq ṣadaq bāya")
    source = [lines[i].strip(), lines[i + 1].strip()]
    english_text = " ".join(line.strip() for line in lines[i + 2:i + 6])
    english_text = english_text.strip().strip("“”")
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", english_text) if s.strip()]
    records += align_equal_blocks(source, sentences, "en", "Song of the four Caliphs p.160")

    # Kitab al-Fara'id: four Harari groups anchored by «Ši’štibe and four
    # English paragraphs anchored by "God said".
    start = index_containing(lines, "«Ši’štibe")
    stop = index_containing(lines, "God said", start)
    source_groups: list[str] = []
    current_lines: list[str] = []
    for line in lines[start:stop]:
        if line.lstrip().startswith("«Ši’štibe") and current_lines:
            source_groups.append(" ".join(current_lines))
            current_lines = []
        current_lines.append(line.strip())
    if current_lines:
        source_groups.append(" ".join(current_lines))

    english_groups: list[str] = []
    current_lines = []
    for line in lines[stop:]:
        s = line.strip()
        if not s:
            continue
        if re.match(r"^[“\"]?God said", s) and current_lines:
            english_groups.append(" ".join(current_lines))
            current_lines = []
        current_lines.append(s)
        if s.endswith("’”.") or s.endswith("me’!”"):
            english_groups.append(" ".join(current_lines))
            current_lines = []
            break
    if current_lines:
        english_groups.append(" ".join(current_lines))
    records += align_by_anchor(source_groups, english_groups, "en", "Kitab al-Fara'id p.171-172")

    # Colophon: Latin transcription and its English translation.
    i = index_containing(lines, "Hāḏā Kitāb alfarāyiḍ")
    latin = [line.strip() for line in lines[i:i + 5] if line.strip()]
    j = index_containing(lines, "This is the Book of duties", i)
    english = []
    for line in lines[j:]:
        s = line.strip()
        if not s:
            break
        english.append(s)
        if s.endswith("” .") or s.endswith('”.'):
            break
    records += align_by_anchor([" ".join(latin)], [" ".join(english)], "en",
                               "Colophon p.172-173", confidence="medium")
    return records


def history_pairs(text: str) -> list[dict]:
    """Align the Harari/English song table; the rest is English prose."""
    lines = lines_of(text)
    i = index_containing(lines, "Aye Fatuma Liji")
    rows = align_two_column_table(lines[i:i + 7])
    return [
        make_record(row["left"], row["right"], "en", f"history:{row['locator']}", "high")
        for row in rows
        if not re.match(r"^\d+\.", row["left"])
    ]


def html_pairs(text: str) -> list[dict]:
    """Align the three stacked blocks of the Kitab al-Fara'id web excerpt."""
    lines = [line for line in lines_of(text) if line.strip()]
    a = index_containing(lines, "Harla Text:")
    b = index_containing(lines, "Transliteration:")
    c = index_containing(lines, "Translation:")
    arabic = lines[a + 1:b]
    latin = lines[b + 1:c]
    english = lines[c + 1:]
    english = [line for line in english if not line.startswith("Back to Top")]
    records = align_equal_blocks(arabic, latin, "translit", "hamzazafer:Fara'id", "high")
    records += align_equal_blocks(latin, english, "en", "hamzazafer:Fara'id", "high")
    return records


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def build() -> dict:
    dumps = dump_text()
    struct = {
        "riddles_hibiri_wa_gibery": (
            "Fidel riddle line(s) immediately followed by Latin transliteration "
            "line(s); later sections are Latin-only word lists."
        ),
        "harfi_kitab": (
            "Sectioned, not interleaved: Latin primer (p.1-38), Fidel primer "
            "(p.39-111), Arabic-script primer (p.112+); the alphabet chart maps "
            "Latin letter rows to Fidel syllable rows."
        ),
        "2010_literature_of_harar": (
            "Embedded parallel blocks: Masnoy stanza (6 Harari lines + 6 English), "
            "Song of the Four Caliphs (2+2), Kitab al-Fara'id (4 anchored Harari "
            "groups + 4 English paragraphs, plus colophon)."
        ),
        "history_of_harar_and_harari": (
            "Two-column Harari/English song table (printed p.181, PDF p.194); the rest is English prose."
        ),
        "garad_wagner_1998_excerpt": (
            "Intended as Harari texts with German translation, but the PDF is an "
            "image-only reading sample: no text layer."
        ),
        "hamzazafer_old_harari": (
            "Three stacked blocks: Arabic-script Harari, Latin transliteration, "
            "English translation."
        ),
    }
    langs = {
        "riddles_hibiri_wa_gibery": ["har"],
        "harfi_kitab": ["har"],
        "2010_literature_of_harar": ["har", "ar", "en", "it"],
        "history_of_harar_and_harari": ["en", "har"],
        "garad_wagner_1998_excerpt": ["har", "de"],
        "hamzazafer_old_harari": ["har", "en"],
    }
    notes = {}
    if not pdf_has_text_layer(CATALOG / "garad_wagner_1998_excerpt.pdf"):
        notes["garad_wagner_1998_excerpt"] = (
            "Image-only scan: pdftotext returns only the bookseller cover text. "
            "Reported as unextractable; no vision was used."
        )
    notes["harfi_kitab"] = (
        "No line-level translation parallel: the three script sections teach the "
        "same primer but are laid out separately."
    )

    aligners = {
        "riddles_hibiri_wa_gibery": riddle_pairs,
        "harfi_kitab": lambda text: [],
        "2010_literature_of_harar": literature_pairs,
        "history_of_harar_and_harari": history_pairs,
        "garad_wagner_1998_excerpt": lambda text: [],
        "hamzazafer_old_harari": html_pairs,
    }

    files: dict[str, dict] = {}
    for name in aligners:
        text = dumps[name]
        records = aligners[name](text)
        write_jsonl(ALIGNED / f"{name}.jsonl", records)
        files[name] = file_report(text, langs[name], struct[name], records,
                                  note=notes.get(name))

    report = {
        "source_root": str(CATALOG),
        "files": files,
        "total": total_report(files),
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    return report


if __name__ == "__main__":
    result = build()
    for name, entry in result["files"].items():
        print(name, entry["pairs_aligned"], entry["confidence"])
    print("TOTAL", result["total"]["pairs_aligned"], result["total"]["confidence"])
