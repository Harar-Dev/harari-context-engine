"""Review the machine-flagged parallel pairs against the whole corpus.

Why this module exists: ``external_sources/audit_parallels.py`` flags pairs
with cheap heuristics (identical sides, no vowel in the translation, a
placeholder, ...).  A flag is a review candidate, not proof: an English gloss
such as ``dry`` has no ``aeiou`` but is perfectly good, and a shared loanword
legitimately has the same form on both sides.  This module re-checks every
flagged record against the lexicon and every parallel source, decides
``keep`` / ``fix`` / ``drop`` / ``uncertain``, and writes a review report.  It
never edits the sources, the seeds or the dataset.

The decision is reproducible: each verdict is justified by evidence recorded
with the pair (lexicon attestation, gloss overlap, script/language detection,
the source's AM/OM context, and the line position in the source files).

Verdict semantics:
  keep       the record is a genuine correspondence; the flag is not an error
  fix        one side is wrong and a same-language counterpart exists in the
             sources (the replacement is always quoted, never invented)
  drop       the record is not usable as a parallel pair (placeholder, or an
             identity pair, which ``parallel.py`` already removes by design)
  uncertain  the evidence does not decide
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .normalize import normalize

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FLAGS = Path("/home/hash/projects/harari/external_sources/audit/parallels_flags.jsonl")
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_SOURCES = Path("/home/hash/projects/harari/external_sources")
DEFAULT_CORPUS = ROOT / "results" / "parallel_corpus.jsonl"
DEFAULT_OUTPUT = ROOT / "results" / "pairs_review.json"

VERDICTS = ("keep", "fix", "drop", "uncertain")

FIDEL = re.compile(r"[\u1200-\u137F]")
LATIN = re.compile(r"[A-Za-z]")
# The same placeholder definition the audit uses: punctuation only.
PLACEHOLDER = re.compile(r"^[\s?.…\-–—_]*$")
TOKEN = re.compile(r"\w+", re.UNICODE)


# ---------------------------------------------------------------------------
# Small text helpers
# ---------------------------------------------------------------------------

def tokens(text: str) -> list[str]:
    """Word tokens; Ethiopic and Latin are both ``\\w`` in Python."""
    return TOKEN.findall(text or "")


def loose(text: str) -> str:
    """Normalized with punctuation folded to spaces, for containment tests."""
    return " ".join(re.sub(r"[^\w\s]", " ", normalize(text)).split())


def script(text: str) -> str:
    """Which writing system the string is in."""
    fidel = len(FIDEL.findall(text or ""))
    latin = len(LATIN.findall(text or ""))
    if fidel and latin:
        return "mixed"
    if fidel:
        return "ethiopic"
    if latin:
        return "latin"
    return "none"


def is_placeholder(text: str) -> bool:
    """True for '?', '...', '-', '????????' and friends."""
    return bool(PLACEHOLDER.match(text or ""))


def target_language(language_pair: str) -> str:
    """'har-am' -> 'am'; the side a translation should be written in."""
    parts = (language_pair or "").split("-")
    return parts[1] if len(parts) == 2 else ""


def _short(text: str, limit: int = 70) -> str:
    """One-line quote for evidence strings."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# Lexicon (the merged dataset)
# ---------------------------------------------------------------------------

class Lexicon:
    """Normalized lookup over dataset.slim.json.

    Headwords and glosses are kept separately: a Harari side is checked
    against headwords, a translation against the glosses the dictionary
    actually gives.  ``amharic_words`` is the independent Amharic word list
    used only for language evidence, never for a verdict.
    """

    def __init__(self, entries: list[dict], amharic_words=()) -> None:
        self.entries: dict[str, list[dict]] = defaultdict(list)
        self.headword_tokens: set[str] = set()
        self.glosses: dict[str, list[dict]] = defaultdict(list)
        self.gloss_tokens: set[str] = set()
        self.amharic_words = set(amharic_words)
        for entry in entries:
            headword = entry.get("headword") or ""
            key = normalize(headword)
            if key:
                self.entries[key].append(entry)
            self.headword_tokens.update(tokens(headword))
            for sense in entry.get("senses") or []:
                definition = (sense.get("definition") or "").strip()
                if not definition:
                    continue
                self.glosses[normalize(definition)].append(entry)
                self.gloss_tokens.update(tokens(definition))

    def attest(self, form: str) -> dict:
        """How well a Harari form is attested as a dictionary headword."""
        key = normalize(form)
        if key and key in self.entries:
            return {"match": "exact", "entries": self.entries[key], "coverage": 1.0}
        toks = tokens(form)
        known = [t for t in toks if t in self.headword_tokens]
        coverage = len(known) / len(toks) if toks else 0.0
        return {
            "match": "tokens" if coverage >= 0.5 else "none",
            "entries": [],
            "coverage": coverage,
        }

    def gloss_attest(self, gloss: str) -> dict:
        """Whether a translation is a gloss the dictionary actually uses."""
        key = normalize(gloss)
        if key and key in self.glosses:
            return {"match": "exact", "headwords": self.glosses[key], "coverage": 1.0}
        toks = tokens(gloss)
        known = [t for t in toks if t in self.gloss_tokens]
        coverage = len(known) / len(toks) if toks else 0.0
        return {
            "match": "tokens" if coverage >= 0.5 else "none",
            "headwords": [],
            "coverage": coverage,
        }

    def best_entry(self, translation: str,
                   entries: list[dict]) -> tuple[dict | None, float, str]:
        """The entry whose gloss best matches the translation.

        A normalized headword can have several homonyms (``i`` is both
        'what?' and 'yes'); quoting the first one would misdescribe the pair.
        """
        best = (entries[0] if entries else None, 0.0, "")
        for entry in entries:
            score, gloss = self.gloss_overlap(translation, entry)
            if score > best[1]:
                best = (entry, score, gloss)
        return best

    def gloss_overlap(self, translation: str, entry: dict) -> tuple[float, str]:
        """Best token overlap between a translation and one entry's senses."""
        wanted = set(tokens(translation))
        if not wanted:
            return 0.0, ""
        senses = [
            (s.get("definition") or "").strip()
            for s in entry.get("senses") or []
            if (s.get("definition") or "").strip()
        ]
        if not senses:
            return 0.0, ""
        combined = " ".join(senses)
        best = (0.0, "")
        for gloss in senses + [combined]:
            have = set(tokens(gloss))
            score = len(wanted & have) / len(wanted)
            lt, lg = loose(translation), loose(gloss)
            if lt and lg and (lt in lg or lg in lt):
                score = max(score, 0.95)
            if score > best[0]:
                best = (score, gloss)
        return best

    def amharic_coverage(self, text: str) -> float:
        """Share of tokens in the Amharic word list (language evidence only)."""
        toks = tokens(text)
        if not toks or not self.amharic_words:
            return 0.0
        return sum(1 for t in toks if t in self.amharic_words) / len(toks)


def _entry_summary(entries: list[dict], limit: int = 2) -> str:
    """Headword, glosses and source label of the best attested entry."""
    entry = entries[0]
    glosses = [
        (s.get("definition") or "").strip()
        for s in entry.get("senses") or []
        if (s.get("definition") or "").strip()
    ]
    source = ((entry.get("source") or {}).get("label") or "").strip()
    bits = [f"headword {entry.get('headword')!r}"]
    if glosses:
        bits.append("gloss " + "; ".join(_short(g, 40) for g in glosses[:limit]))
    if source:
        bits.append(f"source {source}")
    return ", ".join(bits)


# ---------------------------------------------------------------------------
# Parallel sources (positions and counterpart search)
# ---------------------------------------------------------------------------

class SourceIndex:
    """Every translation the parallel sources give for a Harari form.

    Loaded from ``seeds/parallels*.jsonl`` and the Harari-Oromo-Amharic JSONL.
    ``positions`` records the line of every seed key so a review can point at
    the source file, and ``by_harari`` answers "does a counterpart exist?".
    """

    def __init__(self) -> None:
        self.records: list[dict] = []
        self.by_harari: dict[str, list[dict]] = defaultdict(list)
        self.by_translation: dict[str, list[dict]] = defaultdict(list)
        self.positions: dict[str, list[dict]] = defaultdict(list)

    def add(self, harari: str, translation: str, lang: str, file: str,
            line: int, source_ref: str = "", meta=None, seed_key: str = "") -> None:
        if not harari or not translation:
            return
        record = {
            "harari": harari,
            "translation": translation,
            "lang": lang,
            "file": file,
            "line": line,
            "source_ref": source_ref,
            "meta": meta,
            "seed_key": seed_key,
        }
        self.records.append(record)
        self.by_harari[normalize(harari)].append(record)
        self.by_translation[normalize(translation)].append(record)
        if seed_key:
            self.positions[seed_key].append({"file": file, "line": line})

    def counterparts(self, harari: str, lang: str | None = None) -> list[dict]:
        """Distinct translations of a Harari form, optionally one language."""
        seen: set[tuple[str, str]] = set()
        out = []
        for record in self.by_harari.get(normalize(harari), []):
            if lang is not None and record["lang"] != lang:
                continue
            key = (normalize(record["translation"]), record["lang"])
            if key in seen:
                continue
            seen.add(key)
            out.append(record)
        return out

    def harari_forms(self, translation: str, lang: str | None = None) -> list[dict]:
        """Distinct Harari forms that carry a translation."""
        seen: set[tuple[str, str]] = set()
        out = []
        for record in self.by_translation.get(normalize(translation), []):
            if lang is not None and record["lang"] != lang:
                continue
            key = (normalize(record["harari"]), record["lang"])
            if key in seen:
                continue
            seen.add(key)
            out.append(record)
        return out

    def count_harari(self, harari: str) -> int:
        """Distinct source rows for a form, not the combined+per-source copies."""
        records = self.by_harari.get(normalize(harari), [])
        keys = {
            r["seed_key"] or f"{r['file']}:{r['line']}:{r['translation']}"
            for r in records
        }
        return len(keys)


def load_sources(source_root: Path) -> SourceIndex:
    """Read the parallel seed files and the Harari-Oromo-Amharic JSONL."""
    index = SourceIndex()
    for path in sorted(source_root.glob("seeds/parallels*.jsonl")):
        with path.open(encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                harari = (row.get("harariText") or "").strip()
                translation = (row.get("translation") or "").strip()
                lang = target_language(row.get("languagePair") or "")
                index.add(harari, translation, lang, path.name, line_no,
                          row.get("sourceRef") or "", row.get("meta"),
                          row.get("seedKey") or "")
    quraseh = source_root / "corpus" / "harari_oromo_amharic.jsonl"
    if quraseh.exists():
        with quraseh.open(encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                harari = (row.get("harari") or "").strip()
                for gloss in row.get("amharic") or []:
                    index.add(harari, (gloss or "").strip(), "am", quraseh.name,
                              line_no, f"page {row.get('page')}")
                for gloss in row.get("oromo") or []:
                    index.add(harari, (gloss or "").strip(), "om", quraseh.name,
                              line_no, f"page {row.get('page')}")
    return index


# ---------------------------------------------------------------------------
# Loading and grouping the flagged records
# ---------------------------------------------------------------------------

def load_flagged(path: Path) -> list[dict]:
    """One JSON record per line; the audit writes ``file`` and ``flags``."""
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def unique_pairs(records: list[dict]) -> list[dict]:
    """Collapse the same pair repeated in several seed files.

    The audit reads every ``seeds/parallels*.jsonl``, so one pair normally
    appears twice (the combined file and its per-source file).  The review is
    per pair, not per copy; the copies are kept in ``files``.
    """
    pairs: dict[str, dict] = {}
    order: list[str] = []
    for record in records:
        key = record.get("seedKey") or "|".join([
            record.get("languagePair") or "",
            record.get("harariText") or "",
            record.get("translation") or "",
        ])
        pair = pairs.get(key)
        if pair is None:
            pair = pairs[key] = {
                "seed_key": key,
                "record": record,
                "records": [],
                "flags": [],
            }
            order.append(key)
        pair["records"].append(record)
        for flag in record.get("flags") or []:
            if flag not in pair["flags"]:
                pair["flags"].append(flag)
    return [pairs[key] for key in order]


def group_by_reason(pairs: list[dict]) -> dict[str, list[str]]:
    """Flag reason -> seed keys; a pair with two flags is in both groups."""
    groups: dict[str, list[str]] = defaultdict(list)
    for pair in pairs:
        for flag in pair["flags"]:
            groups[flag].append(pair["seed_key"])
    return dict(groups)


# ---------------------------------------------------------------------------
# The review of one pair
# ---------------------------------------------------------------------------

def _context_parts(meta) -> tuple[str, str]:
    """Split the Ritma ``AM: ... | OM: ...`` context into its two glosses."""
    context = (meta or {}).get("context") or ""
    match = re.match(r"AM:\s*(.*?)\s*\|\s*OM:\s*(.*)$", context, re.S)
    if not match:
        return "", ""
    return match.group(1).strip(), match.group(2).strip()


def _position_evidence(positions: list[dict]) -> str:
    if not positions:
        return "position: not found in the seed files"
    shown = ", ".join(f"{p['file']}:{p['line']}" for p in positions[:4])
    return f"position: {shown}"


def review_pair(pair: dict, lexicon: Lexicon, sources: SourceIndex,
                corpus_pairs: set[tuple[str, str]] | None = None) -> dict:
    """Decide one flagged pair and record why.

    The rules are ordered by the strongest defect first: a placeholder makes
    the pair unusable whatever else is flagged; an identical pair is not a
    parallel pair even when both words are real; the vowel and single-char
    checks are then treated as suspects that the lexicon can clear.
    """
    record = pair["record"]
    harari = (record.get("harariText") or "").strip()
    translation = (record.get("translation") or "").strip()
    language_pair = (record.get("languagePair") or "").strip()
    target = target_language(language_pair)
    flags = pair["flags"]
    positions = sources.positions.get(pair["seed_key"], [])

    evidence: list[str] = []
    tags: list[str] = []
    fix = None
    verdict = "uncertain"

    harari_att = lexicon.attest(harari)
    gloss_att = lexicon.gloss_attest(translation)
    harari_script = script(harari)
    translation_script = script(translation)

    # -- shared evidence -------------------------------------------------
    if harari_att["match"] == "exact":
        entry, overlap, gloss = lexicon.best_entry(translation, harari_att["entries"])
        evidence.append(f"Harari side {harari!r}: {_entry_summary([entry])}")
        if overlap:
            evidence.append(
                f"gloss overlap with the entry: {overlap:.2f} ({_short(gloss, 50)!r})")
    elif harari_att["match"] == "tokens":
        evidence.append(
            f"Harari side {harari!r}: only {harari_att['coverage']:.0%} of its tokens "
            "are dataset headwords (phrase, not an exact entry)")
    else:
        evidence.append(f"Harari side {harari!r}: not attested as a dataset headword")

    evidence.append(
        f"script: Harari {harari_script}, translation {translation_script} "
        f"(pair {language_pair or 'untagged'})")
    evidence.append(_position_evidence(positions))

    def attested_gloss_note() -> None:
        if gloss_att["match"] != "exact":
            return
        heads = gloss_att["headwords"]
        forms = ", ".join(sorted({e.get("headword") or "" for e in heads})[:4])
        evidence.append(
            f"translation {translation!r} is a gloss the dataset really uses "
            f"({len(heads)} entr{'y' if len(heads) == 1 else 'ies'}: {forms})")

    # -- placeholder: nothing to translate ------------------------------
    if "placeholder translation" in flags:
        tags.append("placeholder")
        evidence.append(
            f"translation {translation!r} is punctuation only - the audit's "
            "placeholder pattern matches, and no reader can use it")
        alternatives = [
            r for r in sources.counterparts(harari, lang=target)
            if not is_placeholder(r["translation"])
            and normalize(r["translation"]) != normalize(translation)
        ]
        if alternatives:
            best = alternatives[0]
            verdict = "fix"
            fix = {
                "side": "translation",
                "from": translation,
                "to": best["translation"],
                "language": target,
                "source_ref": best["source_ref"],
                "reason": "same Harari form has a real translation in the sources",
            }
            evidence.append(
                f"fix: {best['translation']!r} exists for the same Harari form "
                f"({best['source_ref'] or best['file']}:{best['line']})")
        else:
            verdict = "drop"
            evidence.append(
                f"no {target or 'target-language'} counterpart for {harari!r} exists "
                "in the parallel sources, so the record cannot be repaired")
        other = [r for r in sources.counterparts(harari) if r["lang"] != target]
        if other:
            shown = ", ".join(
                f"{r['lang']}:{_short(r['translation'], 30)!r}" for r in other[:3])
            evidence.append(
                f"the form is not lost: other-language counterparts exist ({shown}); "
                f"they do not make a {language_pair or 'parallel'} pair")

    # -- translation in the wrong language ------------------------------
    elif "har-en translation has no Latin" in flags:
        tags.append("language-mismatch")
        evidence.append(
            f"language: a har-en translation must be English/Latin, but "
            f"{translation!r} is {translation_script}")
        alternatives = [
            r for r in sources.counterparts(harari, lang="en")
            if not is_placeholder(r["translation"])
            and normalize(r["translation"]) != normalize(translation)
        ]
        if alternatives:
            best = alternatives[0]
            verdict = "fix"
            fix = {
                "side": "translation",
                "from": translation,
                "to": best["translation"],
                "language": "en",
                "source_ref": best["source_ref"],
                "reason": "English counterpart of the same Harari form",
            }
            evidence.append(
                f"fix: English {best['translation']!r} exists "
                f"({best['source_ref'] or best['file']}:{best['line']})")
        else:
            verdict = "drop"
            evidence.append("no English counterpart exists in the sources")

    # -- the 'no vowel' check is only about aeiou ------------------------
    elif "translation has no vowel" in flags:
        tags.append("suspect:vowel")
        has_y = bool(re.search(r"[yY]", translation))
        if translation_script in ("ethiopic", "mixed"):
            verdict = "keep"
            tags.append("false-positive")
            evidence.append(
                "the check only looks at Latin letters, and this side contains "
                "Ethiopic - an Ethiopic syllable always carries its vowel, so "
                "the Latin fragment cannot condemn the whole translation")
        elif has_y:
            verdict = "keep"
            tags.append("false-positive")
            evidence.append(
                "the check has no aeiou, but 'y' is a vowel in these English "
                "glosses (dry, fly, cry, spy, myrrh, why) and the audit's VOWEL "
                "regex omits it")
        else:
            verdict = "uncertain"
            evidence.append("Latin translation without a vowel and without y - possibly garbled")
        attested_gloss_note()

    # -- one Latin letter is only garbage if it is not a word -------------
    elif "single-char Harari side" in flags:
        tags.append("suspect:short")
        uses = sources.count_harari(harari)
        if harari_att["match"] == "exact":
            entry, _, _ = lexicon.best_entry(translation, harari_att["entries"])
            glosses = "; ".join(
                s.get("definition") or "" for s in entry.get("senses") or [])
            verdict = "keep"
            tags.append("false-positive")
            evidence.append(
                f"single char, but it is an exact dataset headword with gloss "
                f"{_short(glosses, 40)!r} and it occurs in {uses} parallel record(s)")
        else:
            verdict = "uncertain"
            evidence.append(
                f"single char and not a dataset headword; {uses} parallel record(s)")

    # -- identity: a real shared form, but not a parallel pair -----------
    elif "identical sides" in flags:
        tags.append("identity")
        if harari_att["match"] == "exact":
            am, om = _context_parts(record.get("meta"))
            if am:
                same = normalize(am) == normalize(harari)
                evidence.append(
                    "source context: " +
                    ("AM repeats the headword" if same else "AM differs")
                    + (f", OM gives {_short(om, 40)!r}" if om else ""))
                if same and om and normalize(om) != normalize(harari):
                    evidence.append(
                        "the identity is the source's own Amharic gloss for a "
                        "shared form (loanword or cognate) - not a swapped field")
            am_cov = lexicon.amharic_coverage(translation)
            if am_cov >= 0.5:
                evidence.append(
                    f"language: the translation is Ethiopic and {am_cov:.0%} of "
                    "its tokens are in the Amharic word list, consistent with "
                    "an Amharic gloss")
            else:
                evidence.append(
                    f"language: the translation is Ethiopic but only {am_cov:.0%} "
                    "of its tokens are in the Amharic word list; that list is "
                    "incomplete for loans, so this is weak evidence, not a "
                    "contradiction")
        in_corpus = corpus_pairs is not None and (harari, translation) in corpus_pairs
        evidence.append(
            "identity pair: the two sides are the same string, so there is no "
            "translation signal; parallel.py removes identity pairs"
            + (f" and this pair is {'present' if in_corpus else 'absent'} from "
               "results/parallel_corpus.jsonl" if corpus_pairs is not None else ""))
        verdict = "drop" if harari_att["match"] == "exact" else "uncertain"

    else:
        evidence.append(f"no review rule for flags {flags!r}")

    return {
        "pair_id": "",
        "seed_key": pair["seed_key"],
        "flags": flags,
        "language_pair": language_pair,
        "harari": harari,
        "translation": translation,
        "source_ref": record.get("sourceRef") or "",
        "files": [r.get("file") for r in pair["records"]],
        "positions": positions,
        "record": record,
        "verdict": verdict,
        "tags": tags,
        "evidence": evidence,
        "fix": fix,
    }


# ---------------------------------------------------------------------------
# Building the report
# ---------------------------------------------------------------------------

def _load_corpus_pairs(path: Path) -> set[tuple[str, str]]:
    """The final parallel corpus, to check whether a flagged pair survived."""
    pairs: set[tuple[str, str]] = set()
    if not path.exists():
        return pairs
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        pairs.add((row.get("harari") or "", row.get("parallel") or ""))
    return pairs


def build_report(flags_path: Path = DEFAULT_FLAGS,
                 dataset_path: Path = DEFAULT_DATASET,
                 sources_root: Path = DEFAULT_SOURCES,
                 corpus_path: Path = DEFAULT_CORPUS) -> dict:
    """Load everything, review every unique pair, and count the outcomes."""
    records = load_flagged(flags_path)
    pairs = unique_pairs(records)
    dataset = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    entries = dataset["entries"] if isinstance(dataset, dict) else dataset
    amharic_path = Path(sources_root) / "corpus" / "amharic_fidel_lexicon.json"
    amharic_words = (
        json.loads(amharic_path.read_text(encoding="utf-8"))
        if amharic_path.exists() else []
    )
    lexicon = Lexicon(entries, amharic_words)
    sources = load_sources(Path(sources_root))
    corpus_pairs = _load_corpus_pairs(Path(corpus_path))

    reviewed = []
    for number, pair in enumerate(pairs, 1):
        item = review_pair(pair, lexicon, sources, corpus_pairs)
        item["pair_id"] = f"p{number:04d}"
        reviewed.append(item)

    by_reason = group_by_reason(pairs)
    by_reason_verdict: dict[str, Counter] = defaultdict(Counter)
    for item in reviewed:
        for flag in item["flags"]:
            by_reason_verdict[flag][item["verdict"]] += 1

    return {
        "generated_by": "harari_ctx.pairs_review",
        "inputs": {
            "flags": str(flags_path),
            "dataset": str(dataset_path),
            "sources": str(sources_root),
            "corpus": str(corpus_path),
        },
        "counts": {
            "input_rows": len(records),
            "unique_pairs": len(pairs),
            "by_reason": {k: len(v) for k, v in sorted(by_reason.items())},
            "by_reason_rows": dict(sorted(Counter(
                flag for record in records for flag in record.get("flags") or []
            ).items())),
            "by_verdict": dict(sorted(Counter(i["verdict"] for i in reviewed).items())),
            "by_reason_verdict": {
                reason: dict(sorted(counts.items()))
                for reason, counts in sorted(by_reason_verdict.items())
            },
        },
        "pairs": reviewed,
    }


def write_report(report: dict, path: Path = DEFAULT_OUTPUT) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.pairs_review",
        description="Review the machine-flagged parallel pairs")
    parser.add_argument("--flags", default=str(DEFAULT_FLAGS))
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--sources", default=str(DEFAULT_SOURCES))
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args(argv)

    report = build_report(Path(args.flags), Path(args.dataset),
                          Path(args.sources), Path(args.corpus))
    path = write_report(report, Path(args.out))
    counts = report["counts"]
    print(f"rows={counts['input_rows']} unique_pairs={counts['unique_pairs']}")
    print(f"by_reason={counts['by_reason']}")
    print(f"by_verdict={counts['by_verdict']}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
