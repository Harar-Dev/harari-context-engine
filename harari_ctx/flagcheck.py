"""A stricter checker for parallel Harari pairs.

Why this module exists
----------------------
``external_sources/audit_parallels.py`` flagged 604 rows (302 unique pairs)
with cheap heuristics, and ``results/pairs_review.json`` reviewed them: 286
drop, 16 keep, 0 fix.  Two of its rules were mostly false alarms - an English
gloss whose only vowel is ``y`` (``dry``, ``fly``, ``myrrh``) and a one-letter
Harari headword such as ``i`` ("yes") - while its identity flag was right for a
different reason than it claimed: the sides are genuine duplicates (loans or
cognates), not swapped fields.  Because the audit only ever looked at the rows
it flagged, the clean pairs were never checked at all.

This module checks every unique pair in the parallel sources, deduplicates the
copies that the combined and per-source files repeat, and compares its result
with the old flags using the review's verdict as the tiebreaker where one
exists.

A flag is a suspicion, not a verdict
-----------------------------------
Every rule below is a reason to look at a pair, never proof that it is wrong.
The lexicon is a merged dictionary, not a native speaker: a valid inflected
form can be missing from it, and a long definition for a short headword is
normal.  The report states the rule and the evidence, and a human decides.

What counts as a parallel pair
-----------------------------
A seed row of type ``PARALLEL`` or ``WORD`` with a declared ``languagePair``,
plus every Amharic and Oromo gloss in ``corpus/harari_oromo_amharic.jsonl``.
The ``SENTENCE`` files and ``archive_restore.jsonl`` (monolingual Harari with an
empty translation) are not parallel pairs and are excluded; including them
would flag 159 empty sides that were never pairs.

Reproduce::

    python -m harari_ctx.flagcheck
    python -m unittest tests.test_flagcheck
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .normalize import normalize

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SEEDS = Path("/home/hash/projects/harari/external_sources/seeds")
DEFAULT_CORPUS = Path(
    "/home/hash/projects/harari/external_sources/corpus/harari_oromo_amharic.jsonl"
)
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_OLD_FLAGS = Path(
    "/home/hash/projects/harari/external_sources/audit/parallels_flags.jsonl"
)
DEFAULT_REVIEW = ROOT / "results" / "pairs_review.json"
DEFAULT_OUTPUT = ROOT / "results" / "flagcheck_report.json"

#: Seed row types that carry a pair.  ``SENTENCE`` rows are a different
#: product (the parallel.py corpus) and archive rows have no translation.
PAIR_TYPES = ("PARALLEL", "WORD")

FIDEL = re.compile(r"[\u1200-\u137F]")
LATIN = re.compile(r"[A-Za-z]")
ARABIC = re.compile(r"[\u0600-\u06FF]")
TOKEN = re.compile(r"\w+", re.UNICODE)
#: Any Unicode letter.  Digits and punctuation alone are not a gloss.
LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
VOWEL = re.compile(r"[aeiouyAEIOUY]")
#: Characters that no Harari orthography uses.  ``+`` (morphology) and ``?``
#: (the glottal stop in Leslau's transliteration) are deliberately allowed.
GARBLED = re.compile(r"[@¢\d]")
MARKUP = re.compile(r"[<>|]")
PARENS = re.compile(r"\([^)]*\)|（[^）]*）")

#: The documented flag set.  The order is the report order.
FLAG_SPECS: dict[str, str] = {
    "empty_side": (
        "The Harari side or the translation is empty.  A pair needs two sides."
    ),
    "placeholder_gloss": (
        "The translation has no letter at all ('?', '...', '-', '75)').  A "
        "numeral-only gloss is flagged too: a bare number can translate a "
        "numeral, but it cannot translate a word."
    ),
    "identical_sides": (
        "Harari side == translation.  The review found these are genuine "
        "shared forms (loans/cognates), but they carry no translation signal "
        "and parallel.py already drops identity pairs."
    ),
    "identity_after_parenthetical": (
        "After removing parenthetical variants the two sides are the same "
        "word, and the translation is the shorter one.  The gloss adds no "
        "meaning beyond the headword."
    ),
    "translation_fragment": (
        "The normalized translation is a proper substring of the Harari side "
        "(one variant of a multi-word headword, or a truncated gloss).  It may "
        "not cover the whole headword."
    ),
    "harari_not_attested": (
        "The Harari side is neither a lexicon headword nor >=50% known "
        "headword tokens, after trying the ? = ʾ and % = ʿ notation variants.  "
        "Could still be a valid inflected form missing from the lexicon."
    ),
    "harari_garbled": (
        "The Harari side contains '@', '¢' or a digit.  These are not part of "
        "any Harari orthography or transliteration; they look like OCR or "
        "concatenation damage (some also occur in the lexicon, so the damage "
        "may be upstream of the pair)."
    ),
    "translation_markup": (
        "The translation contains '<', '>' or '|'.  These are markup or a "
        "separator, not gloss text."
    ),
    "unbalanced_parentheses": (
        "A side has an unmatched '(' or ')'.  A dangling parenthesis usually "
        "means the gloss was cut off."
    ),
    "mixed_script_translation": (
        "An Amharic (Ethiopic) translation contains a Latin run of 3+ letters "
        "outside parentheses.  A short parenthetical such as '(even number)' "
        "is fine; a bare Latin run is Oromo/English contamination."
    ),
    "translation_language_mismatch": (
        "The translation is in the wrong script for the declared target: "
        "Ethiopic-only for har-en/har-om, or Latin-only for har-am."
    ),
    "implausible_length_ratio": (
        "The alphanumeric length ratio is above 25 (translation far longer) "
        "or the Harari side is more than 8x longer (possible truncation).  "
        "Long definitions are legitimate, so this is a low-confidence flag."
    ),
    "no_vowel_latin_gloss": (
        "A purely Latin translation of length > 2 has no a, e, i, o, u or y.  "
        "This is the old vowel rule with 'y' counted, so it no longer fires "
        "on 'dry', 'fly' or 'myrrh'."
    ),
    "single_char_harari": (
        "The Harari side is one character AND the lexicon does not attest it.  "
        "The old rule flagged every one-letter side; 'i' and 'ኢ' are real "
        "headwords, so attestation is required now."
    ),
    "language_tag_conflict": (
        "The same Harari+translation content is tagged with two different "
        "target languages in the sources.  At least one tag is wrong."
    ),
}


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def script(text: str) -> str:
    """Which writing system a string uses (no language identification)."""
    fidel = bool(FIDEL.search(text or ""))
    latin = bool(LATIN.search(text or ""))
    arabic = bool(ARABIC.search(text or ""))
    kinds = sum((fidel, latin, arabic))
    if kinds > 1:
        return "mixed"
    if fidel:
        return "ethiopic"
    if latin:
        return "latin"
    if arabic:
        return "arabic"
    return "none"


def strip_parentheticals(text: str) -> str:
    """Remove '( ... )' and its fullwidth form, for identity comparison."""
    return PARENS.sub(" ", text or "")


def notation_variants(text: str) -> str:
    """Map the OCR transliteration ``?``/``%`` to glottal stop / ayin.

    Leslau's transliteration writes ʾ and ʿ; some OCR text writes ``?`` and
    ``%``.  ``normalize`` already folds ʾ/ʿ, so mapping first lets
    ``ma?at`` match ``ma'at``.  Only Latin-script forms are mapped: in
    Ethiopic text ``?`` is an ordinary question mark.
    """
    if FIDEL.search(text or ""):
        return text or ""
    return (text or "").replace("?", "ʾ").replace("%", "ʿ")


def alnum_length(text: str) -> int:
    """Length in letters/digits, ignoring spaces and punctuation."""
    return len(re.findall(r"\w", text or ""))


def target_language(language_pair: str) -> str:
    """'har-am' -> 'am'; the language the translation is supposed to be in."""
    parts = (language_pair or "").split("-")
    return parts[1] if len(parts) == 2 else ""


def pair_key(harari: str, translation: str, lang: str) -> tuple[str, str, str]:
    """Content key: the same pair repeated in several files collapses to one."""
    return (lang, normalize(harari), normalize(translation))


# ---------------------------------------------------------------------------
# Lexicon attestation
# ---------------------------------------------------------------------------

class Lexicon:
    """Normalized headword lookup over dataset.slim.json.

    Only headwords are kept: a Harari side is checked against words the
    dictionary records, not against its glosses.  ``tokens`` lets a phrase be
    scored by the share of its tokens that are headwords.
    """

    def __init__(self, headwords=()) -> None:
        self.headwords: set[str] = set()
        self.tokens: set[str] = set()
        for headword in headwords:
            key = normalize(headword)
            if key:
                self.headwords.add(key)
            self.tokens.update(TOKEN.findall(headword or ""))

    @classmethod
    def from_dataset(cls, path: Path) -> "Lexicon":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = data.get("entries", data if isinstance(data, list) else [])
        return cls([e.get("headword") or "" for e in entries])

    def attest(self, form: str) -> str:
        """exact | notation | tokens | none, strongest evidence first."""
        key = normalize(form)
        if key and key in self.headwords:
            return "exact"
        variant = normalize(notation_variants(form))
        if variant and variant in self.headwords:
            return "notation"
        toks = TOKEN.findall(form or "")
        known = [t for t in toks if t in self.tokens]
        coverage = len(known) / len(toks) if toks else 0.0
        return "tokens" if coverage >= 0.5 else "none"

    def coverage(self, form: str) -> float:
        """Share of a phrase's tokens that are headwords."""
        toks = TOKEN.findall(form or "")
        if not toks:
            return 0.0
        return sum(1 for t in toks if t in self.tokens) / len(toks)


# ---------------------------------------------------------------------------
# The flags for one pair
# ---------------------------------------------------------------------------

def flag_pair(harari: str, translation: str, lang: str, lexicon: Lexicon,
              tag_conflict: bool = False) -> list[str]:
    """All suspicions for one pair, in FLAG_SPECS order.

    ``lang`` is the target language of the translation (``am``/``en``/``om``),
    ``tag_conflict`` says another copy of the same content carries a different
    language tag.  Each rule is independent; a pair can carry several flags.
    """
    harari = (harari or "").strip()
    translation = (translation or "").strip()
    found: set[str] = set()

    if not harari or not translation:
        return ["empty_side"]

    if not LETTER.search(translation):
        found.add("placeholder_gloss")

    if harari == translation:
        found.add("identical_sides")
    else:
        head = normalize(strip_parentheticals(harari))
        gloss = normalize(strip_parentheticals(translation))
        if head and head == gloss and len(translation) < len(harari):
            found.add("identity_after_parenthetical")
        else:
            nh, nt = normalize(harari), normalize(translation)
            if nh and nt and nt != nh and nt in nh:
                found.add("translation_fragment")

    if lexicon.attest(harari) == "none":
        found.add("harari_not_attested")
    if GARBLED.search(harari):
        found.add("harari_garbled")
    if MARKUP.search(translation):
        found.add("translation_markup")
    if (translation.count("(") != translation.count(")")
            or translation.count("（") != translation.count("）")
            or harari.count("(") != harari.count(")")):
        found.add("unbalanced_parentheses")

    # Amharic is Ethiopic; a bare Latin run inside it is another language.
    if lang == "am" and re.search(r"[A-Za-z]{3,}", strip_parentheticals(translation)):
        found.add("mixed_script_translation")

    if lang in ("en", "om"):
        if FIDEL.search(translation) and not LATIN.search(translation):
            found.add("translation_language_mismatch")
    elif lang == "am":
        if LATIN.search(translation) and not FIDEL.search(translation):
            found.add("translation_language_mismatch")

    har, tra = alnum_length(harari), alnum_length(translation)
    if har and tra and (max(har, tra) / min(har, tra) > 25 or har / tra > 8):
        found.add("implausible_length_ratio")

    if (LATIN.search(translation) and not FIDEL.search(translation)
            and not VOWEL.search(translation) and len(translation) > 2):
        found.add("no_vowel_latin_gloss")

    if len(harari) == 1 and lexicon.attest(harari) == "none":
        found.add("single_char_harari")

    if tag_conflict:
        found.add("language_tag_conflict")

    return [flag for flag in FLAG_SPECS if flag in found]


# ---------------------------------------------------------------------------
# Loading the sources
# ---------------------------------------------------------------------------

def _add_pair(index: dict, harari: str, translation: str, lang: str,
              source: str) -> None:
    """Insert one row, merging copies of the same content."""
    harari = (harari or "").strip()
    translation = (translation or "").strip()
    key = pair_key(harari, translation, lang)
    pair = index.get(key)
    if pair is None:
        index[key] = {
            "harari": harari,
            "translation": translation,
            "lang": lang,
            "sources": [source],
        }
        return
    if source not in pair["sources"]:
        pair["sources"].append(source)


def load_pairs(seeds: Path, corpus: Path) -> tuple[dict, dict]:
    """Every unique parallel pair and the row counts that produced it."""
    index: dict[tuple[str, str, str], dict] = {}
    files: dict[str, dict] = {}
    seed_rows = pair_rows = corpus_rows = corpus_glosses = 0

    for path in sorted(Path(seeds).glob("*.jsonl")):
        counts = {"rows": 0, "pair_rows": 0}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            counts["rows"] += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("type") not in PAIR_TYPES:
                continue
            lang = target_language(row.get("languagePair") or "")
            if not lang:
                continue
            counts["pair_rows"] += 1
            _add_pair(index, row.get("harariText"), row.get("translation"),
                      lang, path.name)
        files[path.name] = counts
        seed_rows += counts["rows"]
        pair_rows += counts["pair_rows"]

    for line in Path(corpus).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        corpus_rows += 1
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        harari = row.get("harari")
        for gloss in row.get("amharic") or []:
            corpus_glosses += 1
            _add_pair(index, harari, gloss, "am", Path(corpus).name)
        for gloss in row.get("oromo") or []:
            corpus_glosses += 1
            _add_pair(index, harari, gloss, "om", Path(corpus).name)

    stats = {
        "seed_rows": seed_rows,
        "seed_pair_rows": pair_rows,
        "corpus_rows": corpus_rows,
        "corpus_glosses": corpus_glosses,
        "files": files,
    }
    return index, stats


def language_conflicts(pairs: dict) -> dict[tuple[str, str], list[str]]:
    """(Harari, translation) content that is tagged with more than one language."""
    by_content: dict[tuple[str, str], set[str]] = defaultdict(set)
    for lang, harari, translation in pairs:
        by_content[(harari, translation)].add(lang)
    return {k: sorted(v) for k, v in by_content.items() if len(v) > 1}


def load_old_flags(path: Path) -> tuple[dict, int]:
    """The old audit's flags, grouped by content key."""
    meta: dict[tuple[str, str, str], dict] = {}
    rows = 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows += 1
        row = json.loads(line)
        key = pair_key(row.get("harariText"), row.get("translation"),
                       target_language(row.get("languagePair")))
        slot = meta.setdefault(key, {"flags": set(), "seed_keys": set()})
        slot["flags"].update(row.get("flags") or [])
        if row.get("seedKey"):
            slot["seed_keys"].add(row["seedKey"])
    return meta, rows


def load_review_verdicts(path: Path) -> dict[str, str]:
    """seedKey -> keep/fix/drop/uncertain from the review report."""
    if not Path(path).exists():
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {
        pair["seed_key"]: pair["verdict"]
        for pair in data.get("pairs", [])
        if pair.get("seed_key") and pair.get("verdict")
    }


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def _example(pair: dict, flags: list[str], old: bool) -> dict:
    """One capped example row, with the reason names attached."""
    return {
        "language_pair": f"har-{pair['lang']}",
        "harari": pair["harari"],
        "translation": pair["translation"],
        "flags": flags,
        "old_flag": old,
        "sources": pair["sources"][:3],
    }


def build_report(pairs: dict, lexicon: Lexicon, old_meta: dict,
                 review: dict[str, str], inputs: dict, stats: dict,
                 old_rows: int = 0, example_cap: int = 5) -> dict:
    """Flag every pair, then compare with the old audit and the review."""
    conflicts = language_conflicts(pairs)
    flagged: dict[tuple[str, str, str], list[str]] = {}
    for key, pair in pairs.items():
        lang, harari, translation = key
        flags = flag_pair(pair["harari"], pair["translation"], lang, lexicon,
                          tag_conflict=(harari, translation) in conflicts)
        if flags:
            flagged[key] = flags

    old_keys = set(old_meta)
    new_keys = set(flagged) - old_keys
    agreed = set(flagged) & old_keys
    clean = old_keys - set(flagged)

    def verdicts(key: tuple[str, str, str]) -> dict[str, int]:
        found = Counter(
            review[seed] for seed in old_meta[key]["seed_keys"] if seed in review
        )
        return dict(sorted(found.items()))

    per_old_reason: dict[str, dict] = {}
    for key, meta in old_meta.items():
        for reason in meta["flags"]:
            slot = per_old_reason.setdefault(reason, {
                "pairs": 0, "agreed": 0, "considered_clean": 0,
                "review_verdicts": Counter(), "now_flagged_as": Counter(),
            })
            slot["pairs"] += 1
            slot["review_verdicts"].update(verdicts(key))
            if key in flagged:
                slot["agreed"] += 1
                slot["now_flagged_as"].update(flagged[key])
            else:
                slot["considered_clean"] += 1
    for slot in per_old_reason.values():
        slot["review_verdicts"] = dict(sorted(slot["review_verdicts"].items()))
        slot["now_flagged_as"] = dict(sorted(slot["now_flagged_as"].items()))

    flags_report: dict[str, dict] = {}
    for name, description in FLAG_SPECS.items():
        hits = sorted(k for k, fs in flagged.items() if name in fs)
        examples = [
            _example(pairs[k], flagged[k], old=k in old_keys)
            for k in hits[:example_cap]
        ]
        flags_report[name] = {
            "description": description,
            "count": len(hits),
            "new_since_old": sum(1 for k in hits if k not in old_keys),
            "examples": examples,
        }

    new_by_flag: Counter = Counter()
    for key in new_keys:
        new_by_flag.update(flagged[key])

    return {
        "generated_by": "harari_ctx.flagcheck",
        "inputs": inputs,
        "universe": {
            "seed_rows": stats.get("seed_rows", 0),
            "seed_pair_rows": stats.get("seed_pair_rows", 0),
            "corpus_rows": stats.get("corpus_rows", 0),
            "corpus_glosses": stats.get("corpus_glosses", 0),
            "unique_pairs": len(pairs),
            "by_language": dict(sorted(Counter(k[0] for k in pairs).items())),
            "files": stats.get("files", {}),
        },
        "flags": flags_report,
        "cross_pair": {
            "language_tag_conflicts": [
                {"harari": h, "translation": t, "languages": langs}
                for (h, t), langs in sorted(conflicts.items())
            ],
        },
        "comparison": {
            "old_flag_rows": old_rows,
            "old_flagged_pairs": len(old_keys),
            "agreed_pairs": len(agreed),
            "old_flags_considered_clean": len(clean),
            "old_clean_review_verdicts": dict(sorted(Counter(
                verdict for key in clean for verdict in verdicts(key)
            ).items())),
            "new_suspicious_pairs": len(new_keys),
            "new_by_flag": dict(sorted(new_by_flag.items())),
            "per_old_reason": dict(sorted(per_old_reason.items())),
        },
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Check every parallel Harari pair and compare with the old audit."
    )
    parser.add_argument("--seeds", default=str(DEFAULT_SEEDS))
    parser.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--old-flags", default=str(DEFAULT_OLD_FLAGS))
    parser.add_argument("--review", default=str(DEFAULT_REVIEW))
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args(argv)

    seeds, corpus = Path(args.seeds), Path(args.corpus)
    dataset, old_flags = Path(args.dataset), Path(args.old_flags)
    review_path, out = Path(args.review), Path(args.out)

    pairs, stats = load_pairs(seeds, corpus)
    lexicon = Lexicon.from_dataset(dataset)
    old_meta, old_rows = load_old_flags(old_flags)
    review = load_review_verdicts(review_path)

    inputs = {
        "seeds": str(seeds),
        "corpus": str(corpus),
        "dataset": str(dataset),
        "old_flags": str(old_flags),
        "review": str(review_path),
    }
    report = build_report(pairs, lexicon, old_meta, review, inputs, stats,
                          old_rows=old_rows)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")

    print(f"checked {len(pairs)} unique pairs")
    for name, slot in report["flags"].items():
        if slot["count"]:
            print(f"  {slot['count']:6d}  {name} ({slot['new_since_old']} new)")
    comp = report["comparison"]
    print(f"old flagged {comp['old_flagged_pairs']}: "
          f"{comp['agreed_pairs']} still flagged, "
          f"{comp['old_flags_considered_clean']} considered clean")
    print(f"new suspicious pairs the old checker missed: "
          f"{comp['new_suspicious_pairs']}")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
