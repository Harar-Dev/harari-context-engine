"""Attested example bank: one deduplicated record per example, with provenance.

Why: example phrases and sentences live inside dictionary senses and, after the
parallel alignment, also as Harari<->English/Amharic pairs.  Downstream work
(the corpus platform, grammar checking, model training) needs them as one
clean, traceable stream instead of two unrelated artifacts.

The bank never invents data.  Source spelling is kept in ``text`` (plus a
``canonical`` deduplication key), and translations come only from the sources.
"""
from __future__ import annotations

import argparse
import json
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .dataset import load_dataset
from .normalize import normalize
from .translit import to_canonical

DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_PARALLEL = Path("results/parallel_corpus.jsonl")
DEFAULT_LEXICON = Path("results/lexicon_v1.json")
DEFAULT_OUT_DIR = Path("results")

EXAMPLE_BANK = "example_bank.jsonl"
EXAMPLE_REPORT = "example_report.json"

#: A text this many tokens or longer is treated as a sentence even without
#: final punctuation.  The corpus has almost no running text (only 11 examples
#: reach 6 tokens), so the threshold is deliberately low.
SENTENCE_TOKENS = 6

_TERMINAL = ".!?።፧‽"
_CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}

#: Characters that stay inside a token.  Harari writes clitics with hyphens
#: (``yirgābgi-ma``) and glottal stops with apostrophes, so splitting on them
#: would destroy the word the source attests.
_TOKEN_KEEP = frozenset("-'’ʼʾʔ")


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------


def _clean(s: str) -> str:
    """Collapse whitespace and drop invisible characters."""
    s = (s or "").replace("\u200b", "").replace("\ufeff", "")
    return " ".join(s.split())


def tokenize(text: str) -> list[str]:
    """Split into word tokens, keeping hyphens, apostrophes and combining marks.

    Why: the same tokenizer feeds classification (token count) and lexeme
    matching, so both use one documented notion of a word.
    """
    text = unicodedata.normalize("NFC", text or "")
    chars: list[str] = []
    for ch in text:
        if (
            ch.isalnum()
            or ch in _TOKEN_KEEP
            or ch.isspace()
            or unicodedata.category(ch).startswith("M")
            or 0x1200 <= ord(ch) <= 0x137F
        ):
            chars.append(ch)
        else:
            chars.append(" ")
    return "".join(chars).split()


def canonical_text(text: str) -> str:
    """Deduplication key: canonical transliteration, whitespace collapsed.

    Why: the same example is spelled ``x``/``ḫ``/``kh`` or ``ʾ``/``ʼ`` by
    different sources; ``translit.to_canonical`` unifies notation only.
    """
    return " ".join(to_canonical(_clean(text)).split())


def _has_ethiopic(text: str) -> bool:
    return any(0x1200 <= ord(ch) <= 0x137F for ch in text)


def _has_arabic(text: str) -> bool:
    return any(0x0600 <= ord(ch) <= 0x06FF or 0x0750 <= ord(ch) <= 0x077F
               for ch in text)


def _has_latin(text: str) -> bool:
    return any(unicodedata.name(ch, "").startswith("LATIN") for ch in text)


def translation_language(text: str, declared: str | None = None) -> str:
    """Language of a translation: declared field first, else script.

    Why script: only some sources mark the language.  Ethiopic glosses in this
    corpus are Amharic; Ge'ez would look the same, which is a known limit.
    """
    if declared in ("en", "am"):
        return declared
    text = _clean(text)
    if not text:
        return "unknown"
    if _has_ethiopic(text):
        return "am"
    if _has_arabic(text):
        return "other"
    if _has_latin(text):
        return "en"
    return "unknown"


def classify(text: str, hints: tuple[str, ...] | list[str] = ()) -> str:
    """Classify an example by form, with idiom/proverb only from a source hint.

    Why: token count and punctuation can tell a word from a phrase from a
    sentence, but cannot prove that a phrase is idiomatic or proverbial.  Those
    two classes therefore require an explicit label; when no source gives one
    they stay empty rather than being guessed.

    Thresholds:
    - terminal punctuation (``. ! ? ። ፧ ‽``) or >= ``SENTENCE_TOKENS`` -> sentence
    - one token -> word
    - two to five tokens -> phrase
    - no tokens -> unknown
    """
    hint = " ".join(h for h in hints if h).casefold()
    if "proverb" in hint:
        return "proverb"
    if "idiom" in hint:
        return "idiom"
    tokens = tokenize(text)
    if not tokens:
        return "unknown"
    stripped = _clean(text)
    if stripped and stripped[-1] in _TERMINAL:
        return "sentence"
    if len(tokens) >= SENTENCE_TOKENS:
        return "sentence"
    if len(tokens) == 1:
        return "word"
    return "phrase"


# ---------------------------------------------------------------------------
# Lexeme matching
# ---------------------------------------------------------------------------


class LexemeMatcher:
    """Longest-match lookup of inventory lexemes inside an example.

    Why longest: in ``gārā abāt`` the inventory contains both the compound and
    its parts; emitting all three would pretend the example attests three
    independent lexemes.  The longest surface span wins and consumes its
    tokens.
    """

    def __init__(self, lexemes) -> None:
        self._index: dict[tuple[str, ...], list[str]] = defaultdict(list)
        self._max = 0
        for lexeme in lexemes:
            tokens = tuple(t for t in (normalize(x) for x in tokenize(lexeme)) if t)
            if not tokens:
                continue
            self._index[tokens].append(lexeme)
            self._max = max(self._max, len(tokens))

    def match(self, text: str) -> list[str]:
        tokens = [t for t in (normalize(x) for x in tokenize(text)) if t]
        found: list[str] = []
        seen: set[str] = set()
        i = 0
        while i < len(tokens):
            for n in range(min(self._max, len(tokens) - i), 0, -1):
                key = tuple(tokens[i:i + n])
                if key in self._index:
                    for lexeme in self._index[key]:
                        if lexeme not in seen:
                            seen.add(lexeme)
                            found.append(lexeme)
                    i += n
                    break
            else:
                i += 1
        return found


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def _provenance(**fields) -> dict:
    """Provenance record without empty fields, so every key carries evidence."""
    return {k: v for k, v in fields.items() if v not in (None, "", [], {})}


def _dataset_provenance(entry: dict, locator: str) -> dict:
    source = entry.get("source") or {}
    method = source.get("method")
    return _provenance(
        kind="dataset_example",
        entry_id=entry.get("id"),
        headword=_clean(entry.get("headword") or "") or None,
        source=source.get("label") or method or "unknown",
        page=source.get("page"),
        locator=locator,
        method=method,
        # Imported fields are exact; vision/OCR fields may carry OCR noise.
        confidence="high" if method == "imported" else "medium",
    )


def _raw_record(text: str, translation: str | None,
                literal: str | None, lang: str | None,
                provenance: dict, type_hint: str | None = None,
                source_hint: str | None = None) -> dict:
    return {
        "text": text,
        "canonical": canonical_text(text),
        "translation": translation or None,
        "literal_translation": literal or None,
        "translation_lang": translation_language(translation or "", lang),
        "provenance": [provenance],
        "type_hint": type_hint,
        "source_hint": source_hint,
    }


def extract_dataset_examples(entries: list[dict]) -> tuple[list[dict], Counter]:
    """One raw record per example inside a dataset entry sense.

    Handles the keys that actually occur: ``text``, ``translation``,
    ``literal_translation`` (also spelled ``literal`` in a few entries), plus
    ``type`` as a classification hint.
    """
    records: list[dict] = []
    skipped: Counter = Counter()
    for entry in entries:
        sense_blocks = [
            (sn, sense) for sn, sense in enumerate(entry.get("senses") or [], 1)
        ]
        # Entry-level examples do not occur today, but keep the reader total.
        sense_blocks.append((0, {"examples": entry.get("examples") or []}))
        for sn, sense in sense_blocks:
            for xn, ex in enumerate(sense.get("examples") or [], 1):
                if not isinstance(ex, dict):
                    skipped["not_a_mapping"] += 1
                    continue
                text = _clean(ex.get("text") or "")
                if not text:
                    skipped["empty_text"] += 1
                    continue
                translation = _clean(ex.get("translation") or "")
                literal = _clean(
                    ex.get("literal_translation") or ex.get("literal") or ""
                )
                locator = (
                    f"entry {entry.get('id')} sense {sn} example {xn}"
                    if sn else f"entry {entry.get('id')} example {xn}"
                )
                source = (entry.get("source") or {})
                records.append(
                    _raw_record(
                        text,
                        translation,
                        literal,
                        None,
                        _dataset_provenance(entry, locator),
                        type_hint=ex.get("type"),
                        source_hint=source.get("label") or source.get("method"),
                    )
                )
    return records, skipped


def extract_parallel_examples(rows) -> tuple[list[dict], Counter]:
    """One raw record per aligned Harari<->parallel pair."""
    records: list[dict] = []
    skipped: Counter = Counter()
    for row in rows:
        text = _clean(row.get("harari") or "")
        if not text:
            skipped["empty_text"] += 1
            continue
        translation = _clean(row.get("parallel") or "")
        provenance = _provenance(
            kind="parallel_pair",
            source=row.get("source") or "unknown",
            locator=row.get("locator"),
            confidence=row.get("confidence"),
        )
        records.append(
            _raw_record(text, translation, None, row.get("lang"), provenance)
        )
    return records, skipped


def extract_examples(entries: list[dict],
                     parallel_rows) -> tuple[list[dict], Counter]:
    """Every example from both artifacts, before deduplication."""
    dataset_records, dataset_skipped = extract_dataset_examples(entries)
    parallel_records, parallel_skipped = extract_parallel_examples(parallel_rows)
    skipped = dataset_skipped + parallel_skipped
    return dataset_records + parallel_records, skipped


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------


def _richness(record: dict) -> tuple:
    """Order records for the merge: translation, literal, confidence, length.

    Why: the task's rule is "translation > no translation, more provenance
    wins"; each raw record has one provenance, so confidence and length break
    the remaining ties deterministically.
    """
    confidence = (record["provenance"][0] or {}).get("confidence")
    return (
        1 if record["translation"] else 0,
        1 if record["literal_translation"] else 0,
        -_CONFIDENCE_ORDER.get(confidence, 9),
        len(record["text"]),
    )


def _merge_group(group: list[dict], matcher: LexemeMatcher) -> dict:
    """Merge all raw records sharing one canonical text into one bank record.

    All provenance, spellings and translations are kept; the primary fields
    come from the richest record.  Nothing is rewritten.
    """
    group = sorted(group, key=lambda r: (_richness(r), r["text"]), reverse=True)
    base = group[0]

    variants = sorted({r["text"] for r in group})
    translations: list[dict] = []
    seen_translations: set[tuple[str, str]] = set()
    literals: list[str] = []
    seen_literals: set[str] = set()
    provenance: list[dict] = []
    seen_provenance: set[str] = set()

    for record in group:
        if record["translation"]:
            # A neutral key: the Harari transliteration rules do not apply to
            # English or Amharic translation text.
            key = (_clean(record["translation"]).casefold(),
                   record["translation_lang"])
            if key not in seen_translations:
                seen_translations.add(key)
                prov = record["provenance"][0]
                translations.append({
                    "text": record["translation"],
                    "lang": record["translation_lang"],
                    "source": prov.get("source", "unknown"),
                })
        if record["literal_translation"] and record["literal_translation"] not in seen_literals:
            seen_literals.add(record["literal_translation"])
            literals.append(record["literal_translation"])
        for prov in record["provenance"]:
            key = json.dumps(prov, sort_keys=True, ensure_ascii=False)
            if key not in seen_provenance:
                seen_provenance.add(key)
                provenance.append(prov)

    provenance.sort(key=lambda p: (p.get("kind", ""), p.get("source", ""),
                                   p.get("locator", "")))
    hints = [r.get("type_hint") for r in group] + [r.get("source_hint") for r in group]
    lexemes = sorted({lexeme for r in group for lexeme in matcher.match(r["text"])})

    record = {
        "text": base["text"],
        "canonical": base["canonical"],
        "type": classify(base["text"], hints),
        "token_count": len(tokenize(base["text"])),
        "translation": base["translation"],
        "translation_lang": base["translation_lang"],
        "literal_translation": base["literal_translation"],
        "translations": translations,
        "literal_translations": literals,
        "lexemes": lexemes,
        "sources": sorted({p.get("source", "unknown") for p in provenance}),
        "provenance": provenance,
        "duplicate_count": len(group),
    }
    if len(variants) > 1:
        record["variants"] = variants
    return record


def deduplicate(raw_records: list[dict],
                matcher: LexemeMatcher) -> list[dict]:
    """Group by canonical text and merge each group into one bank record."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for record in raw_records:
        if record["canonical"]:
            groups[record["canonical"]].append(record)
    records = [_merge_group(group, matcher) for group in groups.values()]
    records.sort(key=lambda r: (r["canonical"], r["text"]))
    return records


# ---------------------------------------------------------------------------
# Report and build
# ---------------------------------------------------------------------------


def build_report(records: list[dict], raw_count: int,
                 skipped: Counter, inputs: dict) -> dict:
    """Counts that make the bank auditable: types, languages, sources, dedupe."""
    by_type: dict[str, dict] = {}
    for name in ("word", "phrase", "sentence", "idiom", "proverb", "unknown"):
        members = [r for r in records if r["type"] == name]
        by_type[name] = {
            "total": len(members),
            "with_translation": sum(1 for r in members if r["translation"]),
            "without_translation": sum(1 for r in members if not r["translation"]),
        }

    by_language = Counter(r["translation_lang"] for r in records)
    by_source_records: Counter = Counter()
    by_source_provenance: Counter = Counter()
    for r in records:
        for source in r["sources"]:
            by_source_records[source] += 1
        for prov in r["provenance"]:
            by_source_provenance[prov.get("source", "unknown")] += 1

    ties = [r for r in records if r["duplicate_count"] > 1]
    longest = sorted(
        records,
        key=lambda r: (-r["token_count"], r["canonical"]),
    )
    capped = [
        {
            "text": r["text"],
            "type": r["type"],
            "token_count": r["token_count"],
            "translation": r["translation"],
            "sources": r["sources"],
        }
        for r in longest[:20]
    ]

    lexeme_hits = [len(r["lexemes"]) for r in records]
    return {
        "generated_by": "harari_ctx.examples",
        "inputs": inputs,
        "totals": {
            "raw_examples": raw_count,
            "unique_examples": len(records),
            "duplicates_collapsed": raw_count - len(records),
            "records_with_translation": sum(1 for r in records if r["translation"]),
            "records_without_translation": sum(1 for r in records if not r["translation"]),
            "records_with_literal_translation": sum(
                1 for r in records if r["literal_translation"]
            ),
            "records_with_lexemes": sum(1 for r in records if r["lexemes"]),
            "total_lexeme_matches": sum(lexeme_hits),
            "distinct_lexemes_matched": len(
                {lexeme for r in records for lexeme in r["lexemes"]}
            ),
        },
        "by_type": by_type,
        "by_translation_language": {
            lang: by_language.get(lang, 0)
            for lang in ("en", "am", "other", "unknown")
        },
        "by_source_records": dict(by_source_records.most_common()),
        "by_source_provenance": dict(by_source_provenance.most_common()),
        "dedupe": {
            "groups_with_multiple_records": len(ties),
            "records_with_multiple_provenance": sum(
                1 for r in records if len(r["provenance"]) > 1
            ),
            "records_with_spelling_variants": sum(1 for r in records if r.get("variants")),
            "records_with_multiple_translations": sum(
                1 for r in records if len(r["translations"]) > 1
            ),
            "largest_group": max((r["duplicate_count"] for r in records), default=0),
            "max_translations_on_one_record": max(
                (len(r["translations"]) for r in records), default=0
            ),
        },
        "skipped": dict(skipped),
        "classification": {
            "sentence_tokens_threshold": SENTENCE_TOKENS,
            "terminal_punctuation": _TERMINAL,
            "rules": [
                "source hint containing 'proverb' -> proverb",
                "source hint containing 'idiom' -> idiom",
                "terminal punctuation or >= threshold tokens -> sentence",
                "one token -> word",
                "two to five tokens -> phrase",
                "no tokens -> unknown",
            ],
        },
        "longest_examples": {"capped_at": 20, "items": capped},
    }


def build_example_bank(entries: list[dict], parallel_rows,
                       lexemes) -> tuple[list[dict], dict]:
    """Extract, match lexemes, deduplicate and count in one pass."""
    parallel_rows = list(parallel_rows)
    lexemes = list(lexemes)
    matcher = LexemeMatcher(lexemes)
    raw, skipped = extract_examples(entries, parallel_rows)
    records = deduplicate(raw, matcher)
    inputs = {
        "dataset_entries": len(entries),
        "parallel_pairs": len(parallel_rows),
        "lexemes": len(lexemes),
    }
    return records, build_report(records, len(raw), skipped, inputs)


def write_outputs(records: list[dict], report: dict,
                  out_dir: str | Path = DEFAULT_OUT_DIR) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bank_path = out / EXAMPLE_BANK
    with bank_path.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    report_path = out / EXAMPLE_REPORT
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return bank_path, report_path


def _read_jsonl(path: str | Path):
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.examples")
    parser.add_argument("--dataset", default=DEFAULT_DATASET,
                        help="dataset.slim.json")
    parser.add_argument("--parallel", default=str(DEFAULT_PARALLEL),
                        help="parallel_corpus.jsonl")
    parser.add_argument("--lexicon", default=str(DEFAULT_LEXICON),
                        help="lexicon_v1.json")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args(argv)

    entries = load_dataset(args.dataset)
    parallel_rows = list(_read_jsonl(args.parallel))
    lexicon = json.loads(Path(args.lexicon).read_text(encoding="utf-8"))
    lexemes = lexicon["lexemes"] if isinstance(lexicon, dict) else lexicon

    records, report = build_example_bank(entries, parallel_rows, lexemes)
    bank_path, report_path = write_outputs(records, report, args.out_dir)

    totals = report["totals"]
    print(
        f"examples: raw={totals['raw_examples']:,} "
        f"unique={totals['unique_examples']:,} "
        f"collapsed={totals['duplicates_collapsed']:,}"
    )
    print("by type: " + ", ".join(
        f"{name}={stats['total']:,}"
        for name, stats in report["by_type"].items()
    ))
    print("by language: " + ", ".join(
        f"{lang}={count:,}"
        for lang, count in report["by_translation_language"].items()
    ))
    print(f"wrote {bank_path} and {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
