"""Attested concordance: which lexemes occur in running text, and how often.

WHY: the unified lexicon has 19,131 lexemes, but most come from dictionary
headwords, not from running text.  Frequency and attestation decide what the
corpus platform should surface first and which entries are dubious, so this
module counts real occurrences instead of trusting the inventory.

The matching ladder is deliberately narrow and documented:

1. ``exact`` - the token, normalized with :func:`harari_ctx.normalize.normalize`,
   equals a lexeme key or one of the lexicon's Latin/Ge'ez script forms.
2. ``canonical`` - the token's canonical transliteration
   (:func:`harari_ctx.translit.to_canonical`) equals a Latin form's canonical
   transliteration.  This only unifies notation (x/kh, ʾ/' , č/ch, ...).
3. ``lemma`` - the token is an inflected form listed in
   ``results/lemma_links.jsonl`` and its base is a lexeme.  Applied only when
   1 and 2 fail, and labelled ``lemma`` in the output.

Nothing else is merged.  A token that matches several lexemes equally well is
counted as ``ambiguous`` (reported, never guessed); a token with no entry is
``unmatched``.  Neither is forced onto a lexeme.
"""
from __future__ import annotations

import argparse
import json
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .normalize import normalize
from .translit import to_canonical

DEFAULT_LEXICON = Path("results/lexicon_v1.json")
DEFAULT_LEMMA = Path("results/lemma_links.jsonl")
DEFAULT_OUT = Path("results/concordance.jsonl")
DEFAULT_REPORT = Path("results/concordance_report.json")

#: (short name, path, field that holds the Harari text).  The short name is the
#: key used in every per-source count.
DEFAULT_SOURCES: tuple[tuple[str, Path, str], ...] = (
    ("hararibooks_harari", Path("results/hararibooks_harari.jsonl"), "text"),
    ("example_bank", Path("results/example_bank.jsonl"), "text"),
    ("parallel_corpus", Path("results/parallel_corpus.jsonl"), "harari"),
)

MATCH_LEVELS = ("exact", "canonical", "lemma")
_LEVEL_RANK = {level: rank for rank, level in enumerate(MATCH_LEVELS)}

EXAMPLES_PER_LEXEME = 3
TOP_N = 100
MAX_NGRAM = 6

#: Apostrophes are part of a Harari word (glottal stop), so they stay inside a
#: token even at the edge: the lexicon has headwords such as ``'ddd ahli``.
_APOSTROPHES = frozenset("'’ʼʾʔʻʿ‘ˀ")


# ---------------------------------------------------------------------------
# Tokenization
# ---------------------------------------------------------------------------


def _is_ethiopic(ch: str) -> bool:
    """Ethiopic syllable or combining mark; Ethiopic punctuation is excluded."""
    cp = ord(ch)
    return 0x1200 <= cp <= 0x135A or 0x135D <= cp <= 0x135F


def _is_latin_letter(ch: str) -> bool:
    return ch.isalpha() and unicodedata.name(ch, "").startswith("LATIN")


def tokenize(text: str) -> list[str]:
    """Split text into Ethiopic and Latin word runs, dropping punctuation.

    WHY: the corpus mixes Ge'ez-script text with Latin transliteration, and
    Ethiopic punctuation (``፣ ፡ ።``) is not part of a word.  Apostrophes stay
    because they write the glottal stop; a hyphen stays only between word
    characters so a stray dash does not become a token.  Digits, Arabic
    script and other symbols are separators - the concordance only counts the
    two scripts the Harari text is written in.
    """
    text = unicodedata.normalize("NFC", text or "")
    chars = list(text)
    tokens: list[str] = []
    cur: list[str] = []
    cur_script: str | None = None

    def flush() -> None:
        if cur:
            tokens.append("".join(cur))
            cur.clear()

    for i, ch in enumerate(chars):
        if _is_ethiopic(ch):
            if cur and cur_script != "eth":
                flush()
            cur_script = "eth"
            cur.append(ch)
        elif _is_latin_letter(ch):
            if cur and cur_script != "lat":
                flush()
            cur_script = "lat"
            cur.append(ch)
        elif unicodedata.category(ch).startswith("M") and cur:
            # Combining mark belongs to the letter before it.
            cur.append(ch)
        elif ch in _APOSTROPHES:
            # Keep the apostrophe even at the start: it may be the first
            # character of a headword.
            if not cur:
                cur_script = "lat"
            cur.append(ch)
        elif (
            ch == "-"
            and cur
            and i + 1 < len(chars)
            and (_is_latin_letter(chars[i + 1]) or _is_ethiopic(chars[i + 1]))
        ):
            cur.append(ch)
        else:
            flush()
            cur_script = None
    flush()
    return tokens


# ---------------------------------------------------------------------------
# The lexeme index and the matching ladder
# ---------------------------------------------------------------------------

#: Sentinel returned when a span matches more than one lexeme equally well.
AMBIGUOUS = object()


class LexemeIndex:
    """Exact, canonical and lemma lookups over the lexicon plus lemma links.

    A lookup value is a set of lexeme keys because homographs exist (the Ge'ez
    form ``ል`` belongs to ``-al``, ``-lə``, ``agal`` and ``al-``).  When the
    normalized span is itself a lexeme key that key wins (a direct hit is
    stronger than a script-form hit); otherwise a multi-candidate span is
    ambiguous and is not assigned.
    """

    def __init__(self, lexemes: dict, lemma_links: list[dict] | None = None):
        self.lexemes = lexemes
        self.keys = set(lexemes)
        self.exact: dict[str, set[str]] = defaultdict(set)
        self.canonical: dict[str, set[str]] = defaultdict(set)
        self.lemma: dict[str, set[str]] = defaultdict(set)

        for key, record in lexemes.items():
            self._add_exact(key, key)
            self._add_canonical(key, key)
            scripts = record.get("scripts") or {}
            for form in scripts.get("latin") or []:
                self._add_exact(form.get("form") or "", key)
                self._add_canonical(form.get("form") or "", key)
            for form in scripts.get("geez") or []:
                self._add_exact(form.get("form") or "", key)

        for link in lemma_links or []:
            headword = normalize(link.get("headword") or "")
            base = normalize(link.get("base_headword") or "")
            if not headword or not base or headword == base:
                continue
            # The base must be a real lexeme; a dangling base is not a target.
            for key in self._exact_candidates(base):
                if key != headword:
                    self.lemma[headword].add(key)

    def _add_exact(self, form: str, key: str) -> None:
        norm = normalize(form)
        if norm:
            self.exact[norm].add(key)

    def _add_canonical(self, form: str, key: str) -> None:
        canon = to_canonical(form)
        if canon:
            self.canonical[canon].add(key)

    def _exact_candidates(self, span: str) -> set[str]:
        return self.exact.get(span, set())

    @staticmethod
    def _resolve(span: str, candidates: set[str], direct: bool) -> str | object:
        """Pick one lexeme, or say the span is ambiguous."""
        if not candidates:
            return AMBIGUOUS
        if direct and span in candidates:
            return span
        if len(candidates) == 1:
            return next(iter(candidates))
        return AMBIGUOUS

    def _longest(
        self,
        tokens: list[str],
        start: int,
        index: dict[str, set[str]],
        transform,
        direct: bool,
    ) -> tuple[str | object, int] | None:
        limit = min(MAX_NGRAM, len(tokens) - start)
        for n in range(limit, 0, -1):
            span = transform(" ".join(tokens[start:start + n]))
            candidates = index.get(span)
            if candidates:
                return self._resolve(span, candidates, direct), n
        return None

    def match_at(self, tokens: list[str], start: int) -> tuple[str | None, str | object | None, int]:
        """Best match for the span at ``start``.

        Returns ``(level, lexeme_or_AMBIGUOUS_or_None, length)``.  The ladder is
        tried in order and the longest span wins inside each step, so an exact
        unigram beats a canonical bigram but an exact bigram beats an exact
        unigram.
        """
        hit = self._longest(tokens, start, self.exact, normalize, direct=True)
        if hit:
            return "exact", hit[0], hit[1]
        hit = self._longest(tokens, start, self.canonical, to_canonical, direct=False)
        if hit:
            return "canonical", hit[0], hit[1]
        hit = self._longest(tokens, start, self.lemma, normalize, direct=False)
        if hit:
            return "lemma", hit[0], hit[1]
        return None, None, 1


# ---------------------------------------------------------------------------
# Counting
# ---------------------------------------------------------------------------


def _new_record(key: str) -> dict:
    return {
        "lexeme": key,
        "count": 0,
        "lines": set(),
        "sources": Counter(),
        "examples": [],
        "match": None,
    }


def _add_match(records: dict, key: str, level: str, source: str, text: str) -> None:
    record = records.setdefault(key, _new_record(key))
    record["count"] += 1
    record["lines"].add((source, text))
    record["sources"][source] += 1
    if record["match"] is None or _LEVEL_RANK[level] < _LEVEL_RANK[record["match"]]:
        record["match"] = level
    if len(record["examples"]) < EXAMPLES_PER_LEXEME and {
        "text": text,
        "source": source,
    } not in record["examples"]:
        record["examples"].append({"text": text, "source": source})


def build_concordance(
    sources: list[tuple[str, list[str]]],
    index: LexemeIndex,
) -> tuple[dict[str, dict], dict]:
    """Count matches, ambiguity and unmatched tokens over all source lines.

    ``sources`` is ``[(name, lines)]`` so tests can pass inline fixtures.  Lines
    are counted as distinct by ``(source, text)``; occurrences count every
    match, so one line can contribute several occurrences of a lexeme.
    """
    records: dict[str, dict] = {}
    unmatched: Counter = Counter()
    ambiguous: Counter = Counter()
    by_source: dict[str, dict] = {}
    by_level: Counter = Counter()

    for name, lines in sources:
        stats = by_source.setdefault(
            name,
            {
                "lines": 0,
                "tokens": 0,
                "matched_tokens": 0,
                "unmatched_tokens": 0,
                "ambiguous_tokens": 0,
                "matches": 0,
                "lexemes": set(),
            },
        )
        for text in lines:
            stats["lines"] += 1
            tokens = tokenize(text)
            stats["tokens"] += len(tokens)
            i = 0
            while i < len(tokens):
                level, key, length = index.match_at(tokens, i)
                if level is not None and key is not AMBIGUOUS:
                    _add_match(records, key, level, name, text)
                    stats["matches"] += 1
                    stats["matched_tokens"] += length
                    stats["lexemes"].add(key)
                    by_level[level] += 1
                    i += length
                elif level is not None:  # ambiguous span
                    for token in tokens[i:i + length]:
                        ambiguous[normalize(token)] += 1
                    stats["ambiguous_tokens"] += length
                    i += length
                else:
                    unmatched[normalize(tokens[i])] += 1
                    stats["unmatched_tokens"] += 1
                    i += 1

    summary = {
        "by_source": by_source,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "by_level": by_level,
    }
    return records, summary


def _public_record(record: dict) -> dict:
    return {
        "lexeme": record["lexeme"],
        "count": record["count"],
        "lines": len(record["lines"]),
        "sources": dict(sorted(record["sources"].items())),
        "examples": record["examples"],
        "match": record["match"],
    }


# ---------------------------------------------------------------------------
# Loading and output
# ---------------------------------------------------------------------------


def load_lexemes(path: str | Path = DEFAULT_LEXICON) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))["lexemes"]


def load_lemma_links(path: str | Path = DEFAULT_LEMMA) -> list[dict]:
    if not Path(path).exists():
        return []
    with Path(path).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_sources(
    sources: tuple[tuple[str, Path, str], ...] = DEFAULT_SOURCES,
) -> list[tuple[str, list[str]]]:
    loaded: list[tuple[str, list[str]]] = []
    for name, path, field in sources:
        lines: list[str] = []
        with Path(path).open(encoding="utf-8") as handle:
            for raw in handle:
                if not raw.strip():
                    continue
                text = (json.loads(raw).get(field) or "").strip()
                if text:
                    lines.append(text)
        loaded.append((name, lines))
    return loaded


def _count_buckets(counts: list[int]) -> dict[str, int]:
    buckets = {"1": 0, "2": 0, "3-5": 0, "6-10": 0, "11-50": 0, "51-100": 0, ">100": 0}
    for count in counts:
        if count == 1:
            buckets["1"] += 1
        elif count == 2:
            buckets["2"] += 1
        elif count <= 5:
            buckets["3-5"] += 1
        elif count <= 10:
            buckets["6-10"] += 1
        elif count <= 50:
            buckets["11-50"] += 1
        elif count <= 100:
            buckets["51-100"] += 1
        else:
            buckets[">100"] += 1
    return buckets


def build_report(
    records: dict[str, dict],
    summary: dict,
    lexicon_size: int,
    inputs: dict | None = None,
) -> dict:
    """The report artifact: attestation, hapax, top frequencies and coverage."""
    ordered = sorted(records.values(), key=lambda r: (-r["count"], r["lexeme"]))
    counts = [r["count"] for r in ordered]

    by_source = {}
    for name, stats in sorted(summary["by_source"].items()):
        tokens = stats["tokens"]
        by_source[name] = {
            "lines": stats["lines"],
            "tokens": tokens,
            "matches": stats["matches"],
            "matched_tokens": stats["matched_tokens"],
            "unmatched_tokens": stats["unmatched_tokens"],
            "ambiguous_tokens": stats["ambiguous_tokens"],
            "attested_lexemes": len(stats["lexemes"]),
            "token_coverage": round(stats["matched_tokens"] / tokens, 4) if tokens else 0.0,
        }

    total_tokens = sum(s["tokens"] for s in summary["by_source"].values())
    matched_tokens = sum(s["matched_tokens"] for s in summary["by_source"].values())
    unmatched_tokens = sum(s["unmatched_tokens"] for s in summary["by_source"].values())
    ambiguous_tokens = sum(s["ambiguous_tokens"] for s in summary["by_source"].values())

    return {
        "schema_version": 1,
        "generated_by": "harari_ctx.concordance",
        "inputs": inputs or {},
        "method": {
            "tokenization": "Ethiopic syllable runs and Latin letter runs; punctuation and digits are separators; apostrophes stay inside a token, hyphens only between word characters",
            "matching_ladder": [
                "exact: normalize(token) equals a lexeme key or a Latin/Ge'ez script form",
                "canonical: to_canonical(token) equals to_canonical(a Latin form)",
                "lemma: token is an inflected form in lemma_links.jsonl and its base is a lexeme (only when exact and canonical fail)",
            ],
            "span": f"greedy longest match, at most {MAX_NGRAM} tokens",
            "ambiguity": "a span matching several lexemes is counted as ambiguous and not assigned to any",
        },
        "lexicon_lexemes": lexicon_size,
        "attested_lexemes": len(records),
        "unattested_lexemes": lexicon_size - len(records),
        "hapax_legomena": sum(1 for c in counts if c == 1),
        "tokens": {
            "total": total_tokens,
            "matched": matched_tokens,
            "unmatched": unmatched_tokens,
            "ambiguous": ambiguous_tokens,
            "token_coverage": round(matched_tokens / total_tokens, 4) if total_tokens else 0.0,
            "by_source": by_source,
        },
        "matches_by_level": {
            level: summary["by_level"].get(level, 0) for level in MATCH_LEVELS
        },
        "count_distribution": _count_buckets(counts),
        "top_100": [
            {
                "lexeme": r["lexeme"],
                "count": r["count"],
                "lines": len(r["lines"]),
                "match": r["match"],
            }
            for r in ordered[:TOP_N]
        ],
        "unmatched_top": [
            {"token": token, "count": count}
            for token, count in summary["unmatched"].most_common(TOP_N)
        ],
        "ambiguous_top": [
            {"token": token, "count": count}
            for token, count in summary["ambiguous"].most_common(TOP_N)
        ],
        "notes": [
            "Only attested lexemes get a concordance record; unattested ones are counted here, not written as empty lines.",
            "A token that matches several lexemes is ambiguous rather than being assigned to all of them.",
            "Spelling noise and missing inflection links mean some real occurrences stay unmatched; no fuzzy match is attempted.",
        ],
    }


def write_outputs(
    records: dict[str, dict],
    report: dict,
    out_path: str | Path = DEFAULT_OUT,
    report_path: str | Path = DEFAULT_REPORT,
) -> None:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for record in sorted(records.values(), key=lambda r: (-r["count"], r["lexeme"])):
            handle.write(json.dumps(_public_record(record), ensure_ascii=False) + "\n")
    report_out = Path(report_path)
    report_out.parent.mkdir(parents=True, exist_ok=True)
    report_out.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.concordance")
    parser.add_argument("--lexicon", default=str(DEFAULT_LEXICON))
    parser.add_argument("--lemma-links", default=str(DEFAULT_LEMMA))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args(argv)

    lexemes = load_lexemes(args.lexicon)
    index = LexemeIndex(lexemes, load_lemma_links(args.lemma_links))
    sources = load_sources()
    records, summary = build_concordance(sources, index)
    report = build_report(
        records,
        summary,
        len(lexemes),
        inputs={
            "lexicon": args.lexicon,
            "lemma_links": args.lemma_links,
            "sources": {name: str(path) for name, path, _ in DEFAULT_SOURCES},
        },
    )
    write_outputs(records, report, args.out, args.report)

    tokens = report["tokens"]
    print(
        f"attested={report['attested_lexemes']:,} "
        f"hapax={report['hapax_legomena']:,} "
        f"tokens={tokens['total']:,} "
        f"matched={tokens['matched']:,} "
        f"ambiguous={tokens['ambiguous']:,} "
        f"unmatched={tokens['unmatched']:,}"
    )
    print("by level:", report["matches_by_level"])
    print("top 5:", [(r["lexeme"], r["count"]) for r in report["top_100"][:5]])
    print(f"wrote {args.out} and {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
