"""Deterministic parallel-text alignment for Harari.

The Harari material is mostly lexicographic rather than running text, so the
alignment is built from sources that have an *explicit* translation structure:

* ``text/HarariDictionary-quraseh.txt`` - Harari-Oromo-Amharic dictionary.
  Every entry is a block: Harari headword (+ POS), Oromo gloss, Amharic gloss.
* ``corpus/harari_oromo_amharic.jsonl`` - one Harari phrase per record with
  Amharic (and Oromo) glosses.
* ``dataset.slim.json`` - merged dictionary.  Headword -> gloss pairs, plus the
  example phrases that carry an explicit ``translation``.

No pair is produced by guessing: a line is only paired when the source's own
structure says it is the translation of the preceding Harari line.  Everything
else is reported as unalignable.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------------------
# Scripts and small helpers
# ---------------------------------------------------------------------------

ETHIOPIC = re.compile(r"[\u1200-\u137F]")
LATIN = re.compile(r"[A-Za-z]")

CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}


def _clean(s: str) -> str:
    """Collapse whitespace and strip invisible/control noise."""
    s = (s or "").replace("\u200b", "").replace("\ufeff", "")
    return " ".join(s.split()).strip()


def _latin_heavy(s: str) -> bool:
    return len(LATIN.findall(s)) > len(ETHIOPIC.findall(s))


def _key(s: str) -> str:
    """Deduplication key: whitespace/case/punctuation-insensitive, diacritics kept."""
    return _clean(s).strip(" .;:,።፣").casefold()


def _record(harari: str, parallel: str, lang: str, source: str,
            locator: str, confidence: str) -> dict:
    return {
        "harari": _clean(harari),
        "parallel": _clean(parallel),
        "lang": lang,
        "source": source,
        "locator": locator,
        "confidence": confidence,
    }


def _dedupe(records: list[dict]) -> list[dict]:
    """Drop duplicate (harari, parallel, lang) triples, keeping the best one."""
    kept: dict[tuple[str, str, str], dict] = {}
    for r in records:
        k = (_key(r["harari"]), _key(r["parallel"]), r["lang"])
        if not k[0] or not k[1]:
            continue
        old = kept.get(k)
        if old is None or CONFIDENCE_ORDER[r["confidence"]] < CONFIDENCE_ORDER[old["confidence"]]:
            kept[k] = r
    return list(kept.values())


def _finish(records: list[dict], dropped: Counter) -> list[dict]:
    """Drop identity pairs (a gloss equal to its headword) then deduplicate."""
    before = len(records)
    records = [r for r in records if _key(r["harari"]) != _key(r["parallel"])]
    dropped["identity_pair"] += before - len(records)
    return _dedupe(records)


# ---------------------------------------------------------------------------
# HarariDictionary-quraseh.txt
# ---------------------------------------------------------------------------

# Part-of-speech tags used by the dictionary after the Harari headword.
_QURASEH_POS = (
    r"(ስ|ግ|ቅ|ተ\.ግ|ተ\.ስ|ቃ\.አ|ቃ\.ኣ|መ\.ፃ|መ\.ዋ|መ\.ግ|መ|ቅ\.ተ|ስ/ግ|ግ/ስ)"
)
_QURASEH_START = re.compile(r"^\s*(.+?)\s*\(" + _QURASEH_POS + r"\)\s*$")
_QURASEH_HEADERS = (
    re.compile(r"ሐረሪ\s+ሪትማ\s+ባሕሲዋ"),
    re.compile(r"ሉሕ\s*/\s*fuula"),
    re.compile(r"novaPDF"),
)


def _is_quraseh_header(line: str) -> bool:
    return (not line.strip()) or any(h.search(line) for h in _QURASEH_HEADERS)


def align_quraseh(path: str | Path) -> tuple[list[dict], dict]:
    """Align the Harari-Oromo-Amharic dictionary entry by entry.

    An entry start is a Harari headword ending in an Ethiopic POS tag.  A real
    entry is followed by an Oromo line (Latin script), which distinguishes it
    from an Amharic gloss that happens to end in parentheses.  Everything
    Ethiopic after the start belongs to the Amharic gloss; Latin lines are the
    Oromo gloss (kept only as a structural signal, since ``lang`` is en/am).
    """
    text_path = Path(path)
    source = _rel_source(text_path)
    lines = text_path.read_text(encoding="utf-8", errors="replace").splitlines()

    candidates = [i for i, line in enumerate(lines) if _QURASEH_START.match(line)]
    starts: list[int] = []
    for i in candidates:
        j = i + 1
        while j < len(lines) and _is_quraseh_header(lines[j]):
            j += 1
        # A genuine entry is followed by its Oromo gloss.
        if j < len(lines) and _latin_heavy(lines[j]):
            starts.append(i)

    records: list[dict] = []
    dropped = Counter()
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        head = _QURASEH_START.match(lines[i]).group(1)
        block = [_clean(l) for l in lines[i + 1:end] if not _is_quraseh_header(l)]
        oro = [l for l in block if not ETHIOPIC.search(l) and LATIN.search(l)]
        am = [l for l in block if ETHIOPIC.search(l)]
        harari, amharic = _clean(head), _clean(" ".join(am))
        if not amharic:
            dropped["no_amharic_gloss"] += 1
            continue
        if len(amharic) > 800:
            # A trailing number/name table, not a gloss.
            dropped["table_fragment"] += 1
            continue
        if not oro:
            dropped["no_oromo_signal"] += 1
        records.append(_record(harari, amharic, "am", source,
                               f"line {i + 1}", "high"))

    records = _finish(records, dropped)
    return records, {
        "kind": "Harari-Oromo-Amharic dictionary (Ritma Academy)",
        "languages": ["har", "om", "am"],
        "aligned_languages": ["am"],
        "method": "entry-block line alignment (Harari headword, Oromo line, Amharic gloss)",
        "confidence": "high",
        "pair_type": "lexical",
        "extracted_pairs": dict(Counter(r["lang"] for r in records)),
        "dropped": dict(dropped),
    }


# ---------------------------------------------------------------------------
# corpus/harari_oromo_amharic.jsonl
# ---------------------------------------------------------------------------


def align_harari_oromo_amharic(path: str | Path) -> tuple[list[dict], dict]:
    """One record per (Harari phrase, Amharic gloss) in the trilingual JSONL."""
    text_path = Path(path)
    source = _rel_source(text_path)
    records: list[dict] = []
    dropped = Counter()
    rows = 0
    for line in text_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        rows += 1
        harari = _clean(row.get("harari", ""))
        if not harari:
            dropped["empty_harari"] += 1
            continue
        page = row.get("page")
        for gloss in row.get("amharic") or []:
            gloss = _clean(gloss)
            if not gloss:
                dropped["empty_gloss"] += 1
                continue
            records.append(_record(harari, gloss, "am", source,
                                   f"page {page}", "high"))
    records = _finish(records, dropped)
    return records, {
        "kind": "Harari-Oromo-Amharic phrase list",
        "languages": ["har", "om", "am"],
        "aligned_languages": ["am"],
        "method": "record-level fields (harari -> amharic[])",
        "confidence": "high",
        "pair_type": "lexical",
        "records_read": rows,
        "extracted_pairs": dict(Counter(r["lang"] for r in records)),
        "dropped": dict(dropped),
    }


# ---------------------------------------------------------------------------
# dataset.slim.json
# ---------------------------------------------------------------------------

_AM_SOURCE_MARKERS = ("Harari-Amharic", "trilingual")


def _dataset_is_am_source(entry: dict) -> bool:
    label = (entry.get("source") or {}).get("label") or ""
    return any(m in label for m in _AM_SOURCE_MARKERS)


def align_dataset(path: str | Path) -> tuple[list[dict], dict]:
    """Headword glosses plus explicitly translated examples from the dataset.

    Headword glosses are lexical pairs (confidence medium).  Example phrases
    that carry a ``translation`` are real sentence/phrase pairs (confidence
    high).  The language of a gloss is read from the source family: the
    Harari-Amharic and trilingual sources gloss in Amharic when the definition
    is Ethiopic, all other sources gloss in English (Leslau's English entries
    may cite Ethiopic cognates, so script alone is not enough for them).
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data["entries"] if isinstance(data, dict) and "entries" in data else data
    source = "dataset.slim.json"
    records: list[dict] = []
    dropped = Counter()
    head_pairs = Counter()
    example_pairs = Counter()

    for entry in entries:
        headword = _clean(entry.get("headword", ""))
        eid = entry.get("id", "")
        if not headword:
            dropped["empty_headword"] += 1
            continue
        am_source = _dataset_is_am_source(entry)
        for sn, sense in enumerate(entry.get("senses") or [], 1):
            definition = _clean(sense.get("definition", ""))
            if definition:
                lang = "am" if (am_source and ETHIOPIC.search(definition)) else "en"
                records.append(_record(headword, definition, lang, source,
                                       f"entry {eid} sense {sn}", "medium"))
                head_pairs[lang] += 1
            for qn, ex in enumerate(sense.get("examples") or [], 1):
                text = _clean(ex.get("text", ""))
                translation = _clean(ex.get("translation", ""))
                if not text or not translation:
                    dropped["example_without_translation"] += 1
                    continue
                lang = "am" if ETHIOPIC.search(translation) else "en"
                records.append(_record(text, translation, lang, source,
                                       f"entry {eid} sense {sn} example {qn}", "high"))
                example_pairs[lang] += 1

    records = _finish(records, dropped)
    return records, {
        "kind": "merged Harari dictionary (English and Amharic gloss sources)",
        "languages": ["har", "en", "am"],
        "aligned_languages": ["en", "am"],
        "method": "headword -> sense gloss; explicit example text -> translation",
        "confidence": "medium for headword glosses, high for translated examples",
        "pair_type": "lexical + example phrases",
        "extracted_pairs": dict(Counter(r["lang"] for r in records)),
        "headword_pairs": dict(head_pairs),
        "example_pairs": dict(example_pairs),
        "dropped": dict(dropped),
    }


# ---------------------------------------------------------------------------
# Inventory of sources that are not parallel
# ---------------------------------------------------------------------------


def _rel_source(path: Path) -> str:
    """Stable source name relative to the external_sources root when possible."""
    p = path.resolve()
    for parent in p.parents:
        if parent.name == "external_sources":
            return str(p.relative_to(parent))
    return p.name


_UNALIGNABLE = {
    # English translation, no Harari side
    "corpus/fath_madinat_harar_english.txt":
        "English translation of an Arabic chronicle; the file contains no Harari source text.",
    "ia/fath_madinat_harar_djvu.txt":
        "Duplicate of corpus/fath_madinat_harar_english.txt: English translation of an Arabic chronicle, no Harari side.",
    # German translations / German editorial matter
    "corpus/wagner_harari_texte.txt":
        "Harari text in Arabic script with a German translation; German is not a target language (en/am).",
    "ia/rosettaproject_har_vertxt-1_djvu.txt":
        "Duplicate of corpus/wagner_harari_texte.txt: Harari text with German translation.",
    "corpus/wagner_harari_texte_detail.txt":
        "German introduction to Wagner's Harari texts; no parallel Harari-English/Amharic pairs.",
    "ia/rosettaproject_har_detail-2_djvu.txt":
        "Duplicate of corpus/wagner_harari_texte_detail.txt: German introduction.",
    "ia/rosettaproject_har_references-1_djvu.txt":
        "German bibliography/reference list; no parallel text.",
    # English scholarly works with embedded examples
    "corpus/leslau_verb_in_harari.txt":
        "English monograph on Harari verbs; examples are embedded in prose and the OCR is degraded, with no line-delimited translation structure.",
    "ia/verbinhararisout00lesl_djvu.txt":
        "Duplicate of corpus/leslau_verb_in_harari.txt: English monograph, examples embedded in prose.",
    "text/rose-harari_language.txt":
        "English linguistics article; Harari forms appear in prose paradigms with glosses, not as line-aligned sentence pairs, and the file has OCR noise.",
    "text/Gleanings-in-Harari-Grammar-I-Leslau.txt":
        "English linguistics article; Harari examples are embedded in running prose with glosses, without a deterministic line structure.",
    "text/BreakdownHarariGrammerEH.txt":
        "English grammar of Harari; Harari examples are scattered through the text in Ethiopic and custom-font encodings, with no line-delimited translations.",
    "text/HarariphonologyExecutiveSummary.txt":
        "English executive summary with a Harari title; no parallel text.",
    # English-only / non-Harari
    "text/3anmaw.txt": "English public-health article; not a Harari text.",
    "text/DELWANBARAEH.txt": "English historical article; not parallel.",
    "text/GidirMagala.txt": "English social-science article; not parallel.",
    "text/Khatchewernonchewer.txt": "English research article; not parallel.",
    "text/Harari-Sausage-and-Harari-Sweet-Ahmed.txt":
        "English ethnographic article with Harari loanwords; no translated Harari text.",
    "text/Two-Harari-Songs-Mohammed.txt":
        "English translations of two Harari songs; the Harari originals are absent, so no pair can be formed.",
    "text/masaliq.txt": "Arabic-only historical text; no Harari side.",
    "text/QMuday3eh.txt": "Placeholder text ('Everything Harar' repeated); no Harari content.",
    "text/QMuday5eh.txt": "Placeholder text ('Everything Harar' repeated); no Harari content.",
    "text/geygarwm.txt": "Placeholder text ('EVERYTHINGHARAR' repeated); no Harari content.",
    # Harari monolingual books and dictionaries
    "text/ECAwachach.txt": "Harari-language book; no parallel translation.",
    "text/ECBHararisong.txt":
        "Amharic biography of a Harari musician with occasional Harari song quotations; no aligned translation.",
    "text/ECBMISHIA2.txt":
        "Monolingual Harari dictionary; definitions and examples are in Harari, with only occasional English/Amharic terms.",
    "text/ECeleewaleeme.txt": "Harari-language book; no parallel translation.",
    "text/ECM__.txt":
        "Harari book with some Amharic sections; passages are interleaved without a deterministic pair structure.",
    "text/MEDEBEL.txt":
        "Amharic compilation of Harari historical texts; Harari passages and Amharic editorial matter are interleaved with no deterministic pair structure.",
    "text/Mitology-1.txt":
        "Amharic book on Harari mythology; Harari words are quoted only, without paired translations.",
    "text/sophomore_harari_Ali_and_Amir_805928391.txt":
        "Harari grammar textbook written in Harari; English appears only as isolated terminology.",
    # Script-parallel but not translated
    "text/HIBIRI_WA_GIBERY.txt":
        "Harari riddle collection; the Latin lines are transliterations of the Ethiopic riddles, not translations.",
    "text/nibarot_mininta_with_Latin.txt":
        "Harari proverbs with a Latin transliteration; no English or Amharic translation.",
    # Harari periodicals (inline Amharic/Arabic terms only)
    "text/Shahan-amat-25-hilqee-1-Final-April-23-201011.txt":
        "Harari periodical; Amharic and Arabic terms appear as inline glosses only, with no parallel translation blocks.",
    "text/dil-Shahan-amat-3-hilqee-1-June-2009-Final-Release-final-080620091.txt":
        "Harari periodical; inline terminology glosses only, no parallel translation blocks.",
    "text/dil-Shahan-amat2-hilqee-1-Geez-Final-Code-21012008-Part-2.txt":
        "Harari periodical; inline terminology glosses only, no parallel translation blocks.",
    "text/dil-Shahan-amat2-hilqee-2-Geez-BW-RV-05.txt":
        "Harari periodical; inline terminology glosses only, no parallel translation blocks.",
    "text/dil_Shahan_amat1_hilqee_1_Geez.txt":
        "Harari periodical; inline terminology glosses only, no parallel translation blocks.",
    # Structured corpus files that are monolingual or not text
    "corpus/hararibooks_lines.json":
        "Harari dictionary entries with Harari definitions; no English or Amharic glosses.",
    "corpus/harari_sentences.tsv":
        "Harari-only sentences extracted from books (source, sentence, ethiopic_ratio); no translations.",
    "corpus/harari_sentences_all.tsv":
        "Harari-only sentences extracted from books (source, sentence); no translations.",
    "corpus/harari_lexicon_sentences.tsv":
        "Harari-only sentences extracted from the lexicon (source, sentence, share); no translations.",
    "corpus/harari_short_forms.jsonl":
        "Harari-only short forms; the gloss field is empty.",
    "corpus/harari_short_forms_snap.jsonl":
        "Harari-only short forms with snap metadata; the gloss field is empty.",
    "corpus/harari_fidel_lexicon.json":
        "Harari word-frequency lexicon, not parallel text.",
    "corpus/harari_latin_lexicon.json":
        "Harari word-frequency list, not parallel text.",
    "corpus/amharic_fidel_lexicon.json":
        "Amharic word list used for language detection, not parallel text.",
}


def unalignable_sources(external_root: str | Path,
                        aligned: set[str]) -> list[dict]:
    """Every text/corpus source that did not contribute pairs, with a reason."""
    root = Path(external_root)
    out: list[dict] = []
    for sub in ("text", "ia", "corpus"):
        for p in sorted((root / sub).glob("*")):
            if not p.is_file():
                continue
            rel = str(p.relative_to(root))
            if rel in aligned:
                continue
            reason = _UNALIGNABLE.get(
                rel, "Monolingual or non-parallel after inspection; no explicit translation structure.")
            out.append({"source": rel, "reason": reason})
    return out


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build_parallel_corpus(external_root: str | Path, dataset_path: str | Path) -> tuple[list[dict], dict]:
    """Run all aligners, deduplicate, and assemble the report."""
    root = Path(external_root)
    dataset_path = Path(dataset_path)

    jobs = [
        align_quraseh(root / "text" / "HarariDictionary-quraseh.txt"),
        align_harari_oromo_amharic(root / "corpus" / "harari_oromo_amharic.jsonl"),
        align_dataset(dataset_path),
    ]

    per_source: dict[str, dict] = {}
    raw: list[dict] = []
    for records, stats in jobs:
        raw.extend(records)
        per_source[records[0]["source"]] = stats

    final = _dedupe(raw)

    # Re-count what each source kept after the cross-source deduplication.
    kept_by_source: dict[str, Counter] = {s: Counter() for s in per_source}
    for r in final:
        kept_by_source[r["source"]][r["lang"]] += 1
    for src, stats in per_source.items():
        stats["pairs"] = dict(kept_by_source[src])
        stats["dedup_removed"] = {
            lang: stats["extracted_pairs"].get(lang, 0) - kept_by_source[src].get(lang, 0)
            for lang in set(stats["extracted_pairs"]) | set(kept_by_source[src])
        }

    per_language = Counter(r["lang"] for r in final)
    aligned = set(per_source)
    report = {
        "per_source": per_source,
        "per_language": dict(per_language),
        "unalignable": unalignable_sources(root, aligned),
        "total_pairs": len(final),
    }
    return final, report


def write_outputs(records: list[dict], report: dict, out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "parallel_corpus.jsonl").open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out / "parallel_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
