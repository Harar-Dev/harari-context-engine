"""Split dictionary glosses into atomic references and flag likely typos.

Why: the English glosses in the merged dataset are comma-packed lists
("Item,device,equioment"), prose with parentheticals, and occasional
non-English text.  A dictionary reader and any word-glossing evaluation need
one meaning per reference, spelled correctly, with suspicious spellings called
out for a human instead of silently rewritten.

This module only proposes: it never edits the source dataset.  A typo flag is a
suspicion with a suggestion, never a correction.
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .dataset import load_dataset

DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_OUT = "results/clean_glosses.json"
DEFAULT_TYPOS_OUT = "results/gloss_typos.json"
DEFAULT_WORD_LIST = "/usr/share/dict/words"

# A separator only makes a new reference when it is really listing meanings.
_HARD_SEPARATORS = ",;/"
# Tokens that carry no meaning once a list has been split.
_PLACEHOLDERS = {"...", "…", "?", "-", "–", "—", "or", "and"}
# "or" is a list separator only when every fragment is short and parallel.
_OR_RE = re.compile(r"\s+or\s+", re.IGNORECASE)
_MAX_OR_FRAGMENT_WORDS = 4
_CONNECTIVES = {"", "or", "and", "either", "whether"}
_LETTER_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_ASCII_WORD_RE = re.compile(r"[A-Za-z]+")

# Suffixes that make a rare token a plausible form of a known word.  Used to
# avoid flagging "chapters" when "chapter" is known, not to correct anything.
_DERIVATIONAL_SUFFIXES = (
    "s", "es", "ed", "d", "ing", "ly", "er", "or", "est", "ion", "ation",
    "ness", "ment", "ful", "less", "able", "ible", "y", "r", "al", "ity",
    "ive", "ous",
)
_PREFIXES = ("un", "in", "im", "re", "dis", "pre", "non", "over", "under")


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------


def _mask_parentheticals(text: str) -> str:
    """Blank out parenthetical spans so separators inside them are invisible.

    The mask keeps the string length, so regex spans found on the mask apply
    directly to the original text.  An unbalanced "(" protects the rest of the
    string, which is the safe choice: never split what may be a note.
    """
    out = list(text)
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
            out[i] = "\0"
        elif ch == ")" and depth > 0:
            out[i] = "\0"
            depth -= 1
        elif depth > 0:
            out[i] = "\0"
    return "".join(out)


def _split_hard(text: str) -> list[str]:
    """Split on comma/semicolon/slash outside parentheses, keeping order."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if depth == 0 and ch in _HARD_SEPARATORS:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def _or_is_a_list(fragments: list[str]) -> bool:
    """Decide whether this "or" really enumerates meanings.

    Why conservative: "one another" and long prose ("a cloth ... or serving as
    a base") are not lists, while "frightened or startled" and "to or from"
    are.  Short parallel fragments are the signal we can defend.
    """
    norms = []
    for frag in fragments:
        words = _LETTER_RE.findall(frag)
        norms.append(" ".join(words).casefold())
    if any(n in _CONNECTIVES for n in norms):
        return False
    # "either ... or" / "whether ... or" are constructions, not enumerations.
    if any(n.endswith((" either", " whether")) for n in norms):
        return False
    return all(len(n.split()) <= _MAX_OR_FRAGMENT_WORDS for n in norms)


def _split_or(chunk: str) -> list[str]:
    """Split on standalone "or" outside parentheses when it enumerates."""
    masked = _mask_parentheticals(chunk)
    spans = [m.span() for m in _OR_RE.finditer(masked)]
    if not spans:
        return [chunk]
    fragments: list[str] = []
    last = 0
    for start, end in spans:
        fragments.append(chunk[last:start])
        last = end
    fragments.append(chunk[last:])
    return fragments if _or_is_a_list(fragments) else [chunk]


def split_references(definition: str) -> list[str]:
    """Raw reference strings for one definition, separators removed."""
    out: list[str] = []
    for chunk in _split_hard(definition):
        out.extend(_split_or(chunk))
    return out


def normalize_reference(reference: str) -> str:
    """Trim, lowercase and collapse whitespace; keep wording and parentheses."""
    ref = reference.strip().casefold()
    ref = " ".join(ref.split())
    return ref.strip(",;/|")


def is_placeholder(reference: str) -> bool:
    """True for a reference that carries no gloss after normalization."""
    if not reference or reference in _PLACEHOLDERS:
        return True
    return not any(ch.isalnum() for ch in reference)


def _outer_parenthetical(text: str) -> bool:
    """True when the whole text is one balanced parenthetical span."""
    s = text.strip()
    if not (s.startswith("(") and s.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i != len(s) - 1:
                return False
    return depth == 0


# ---------------------------------------------------------------------------
# Language checks
# ---------------------------------------------------------------------------


def has_non_latin_script(text: str) -> bool:
    """True when a letter comes from a script other than Latin.

    Uses Unicode names rather than code-point ranges because Harari's Latin
    transliteration (ṭ, š, ä) lives in Latin Extended blocks and must not be
    mistaken for Ethiopic or Arabic.
    """
    for ch in text:
        if ch.isalpha() and not unicodedata.name(ch, "").startswith("LATIN"):
            return True
    return False


def _looks_foreign(token: str) -> bool:
    """A Latin token with diacritics is probably a transliteration, not a typo."""
    return any(ord(ch) > 127 for ch in token)


def _script_letter_counts(text: str) -> tuple[int, int]:
    """(Latin letters, letters from every other script)."""
    latin = other = 0
    for ch in text:
        if not ch.isalpha():
            continue
        if unicodedata.name(ch, "").startswith("LATIN"):
            latin += 1
        else:
            other += 1
    return latin, other


def is_non_english(reference: str, english_vocab: set[str]) -> bool:
    """Conservative non-English flag: script or foreign diacritics.

    Why not "no English word": a single English typo also has no known word.
    Why not match headwords: many English gloss words are also headwords, so
    that would call half the dictionary foreign.  A mixed reference with one
    Ge'ez example inside English prose is kept English; the script has to
    dominate (or there has to be no English word at all) before we flag it.
    """
    tokens = [t.casefold() for t in _LETTER_RE.findall(reference)]
    latin, other = _script_letter_counts(reference)
    if other:
        has_english = any(t in english_vocab for t in tokens)
        return other >= latin or not has_english
    if not tokens:
        return False
    if any(t in english_vocab for t in tokens):
        return False
    # Every token must look foreign; one plain ASCII word may be English.
    return all(_looks_foreign(t) for t in tokens)


# ---------------------------------------------------------------------------
# Typo suspicion
# ---------------------------------------------------------------------------


def levenshtein(a: str, b: str) -> int:
    """Edit distance; small strings only, so the simple DP is enough."""
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        previous = current
    return previous[-1]


def _spelling_variants(token: str) -> list[str]:
    """Common orthographic variants (British/US, doubled letters)."""
    out = [token]
    if token.endswith("our"):
        out.append(token[:-3] + "or")
    if token.endswith("ise"):
        out.append(token[:-3] + "ize")
    if token.endswith("re"):
        out.append(token[:-2] + "er")
    if "ll" in token:
        out.append(token.replace("ll", "l"))
    if token.endswith("ogue"):
        out.append(token[:-4] + "og")
    return out


def _is_derived_from_known(token: str, known: set[str]) -> bool:
    """True when a suffix/prefix explains the token as a form of a known word."""
    for suffix in _DERIVATIONAL_SUFFIXES:
        if not token.endswith(suffix) or len(token) <= len(suffix):
            continue
        stem = token[: -len(suffix)]
        if len(stem) >= 3 and (stem in known or stem + "e" in known):
            return True
        if len(stem) >= 3 and stem[-1] == stem[-2] and stem[:-1] in known:
            return True
    for prefix in _PREFIXES:
        if token.startswith(prefix) and token[len(prefix):] in known:
            return True
    return False


def build_token_frequency(texts: list[str]) -> Counter:
    """Corpus token counts; the fallback English word list when no dict exists."""
    freq: Counter = Counter()
    for text in texts:
        for token in _ASCII_WORD_RE.findall(text):
            freq[token.casefold()] += 1
    return freq


def load_word_list(path: str | Path | None) -> set[str] | None:
    """Read a plain one-word-per-line list; None when the file is absent."""
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    words = set()
    for line in p.read_text(errors="ignore").splitlines():
        word = line.strip().casefold()
        if word and word.isalpha():
            words.add(word)
    return words or None


def known_words(freq: Counter, word_list: set[str] | None, min_frequency: int) -> set[str]:
    """Dictionary for suggestions: external list plus words the corpus repeats."""
    known = {t for t, c in freq.items() if c >= min_frequency}
    if word_list:
        known |= word_list
    return known


def suggest_typo(
    token: str,
    known: set[str],
    freq: Counter,
    max_distance: int | None = None,
) -> tuple[str, int] | None:
    """Closest known neighbour, or None.  Never used to rewrite the token."""
    if len(token) < 4 or not token.isalpha() or not token.isascii():
        return None
    limit = max_distance if max_distance is not None else (1 if len(token) < 8 else 2)
    best: tuple[int, int, str] | None = None
    for candidate in known:
        if candidate == token or candidate[0] != token[0]:
            continue
        if abs(len(candidate) - len(token)) > limit:
            continue
        distance = levenshtein(token, candidate)
        if distance > limit:
            continue
        rank = (distance, -freq.get(candidate, 0), candidate)
        if best is None or rank < best:
            best = rank
    if best is None:
        return None
    return best[2], best[0]


# ---------------------------------------------------------------------------
# Per-entry cleaning
# ---------------------------------------------------------------------------


def clean_definition(
    definition: str,
    known: set[str],
    freq: Counter,
    english_vocab: set[str],
    foreign_vocab: set[str],
    max_suspect_frequency: int = 1,
) -> dict:
    """One definition -> atomic references plus review flags."""
    raw = split_references(definition)
    references: list[str] = []
    seen: set[str] = set()
    dropped = 0
    duplicates = 0
    for piece in raw:
        ref = normalize_reference(piece)
        if is_placeholder(ref):
            dropped += 1
            continue
        if ref in seen:
            duplicates += 1
            continue
        seen.add(ref)
        references.append(ref)

    typos: list[dict] = []
    non_english: list[str] = []
    parenthetical: list[str] = []
    for ref in references:
        ref_non_english = is_non_english(ref, english_vocab)
        if ref_non_english:
            non_english.append(ref)
        if _outer_parenthetical(ref):
            parenthetical.append(ref)
        if ref_non_english:
            # Do not spell-check foreign text: its words are not English typos.
            continue
        for token in _LETTER_RE.findall(ref):
            token = token.casefold()
            if not token.isascii() or token in foreign_vocab:
                continue
            if token in known or freq[token] > max_suspect_frequency:
                continue
            if _is_derived_from_known(token, known):
                continue
            if any(v in known for v in _spelling_variants(token)):
                continue
            suggestion = suggest_typo(token, known, freq)
            if suggestion:
                typos.append(
                    {"token": token, "suggestion": suggestion[0], "distance": suggestion[1]}
                )

    # Same token may occur in two references of one definition.
    typos = list({(t["token"], t["suggestion"], t["distance"]): t for t in typos}.values())
    typos.sort(key=lambda t: (t["distance"], t["token"], t["suggestion"]))
    return {
        "references": references,
        "flags": {
            "multi_reference": len(references) > 1,
            "suspected_typo": typos,
            "non_english": non_english,
            "parenthetical_only": parenthetical,
        },
        "dropped": dropped,
        "duplicates": duplicates,
    }


def _entry_flags(senses: list[dict]) -> dict:
    """Union of sense flags, so an entry can be filtered without walking senses."""
    return {
        "multi_reference": any(s["flags"]["multi_reference"] for s in senses),
        "suspected_typo": any(s["flags"]["suspected_typo"] for s in senses),
        "non_english": any(s["flags"]["non_english"] for s in senses),
        "parenthetical_only": any(s["flags"]["parenthetical_only"] for s in senses),
    }


def _lexeme_by_entry(lexicon_path: str | Path | None) -> dict[str, str]:
    """entry id -> normalized lexeme key, when the unified lexicon is present."""
    if not lexicon_path:
        return {}
    path = Path(lexicon_path)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    mapping: dict[str, str] = {}
    for key, lexeme in (data.get("lexemes") or {}).items():
        for entry_id in lexeme.get("entry_ids") or []:
            mapping.setdefault(entry_id, key)
    return mapping


def build_report(
    entries: list[dict],
    word_list: set[str] | None = None,
    lexicon_path: str | Path | None = None,
    min_known_frequency: int = 3,
    max_suspect_frequency: int = 1,
    dataset_path: str | Path = DEFAULT_DATASET,
    word_list_path: str | Path | None = None,
) -> dict:
    """Clean every entry and return the two proposal artifacts."""
    definitions = [
        sense["definition"]
        for entry in entries
        for sense in (entry.get("senses") or [])
        if (sense.get("definition") or "").strip()
    ]
    freq = build_token_frequency(definitions)
    known = known_words(freq, word_list, min_known_frequency)
    # For the non-English flag, a word seen twice is English enough; being
    # stricter here would call every rare English word foreign.
    english_vocab = {t for t, c in freq.items() if c >= 2}
    if word_list:
        english_vocab |= word_list
    foreign_vocab: set[str] = set()
    for entry in entries:
        for field in ("headword", "headword_normalized"):
            for token in _LETTER_RE.findall(entry.get(field) or ""):
                foreign_vocab.add(token.casefold())

    lexemes = _lexeme_by_entry(lexicon_path)
    reference_counts: Counter = Counter()
    typo_index: dict[str, dict] = defaultdict(
        lambda: {"count": 0, "entry_ids": [], "references": []}
    )
    out_entries: dict[str, dict] = {}

    stats = Counter()
    stats["entries_scanned"] = len(entries)
    for entry in entries:
        entry_id = entry.get("id") or ""
        senses_out = []
        for sense in entry.get("senses") or []:
            definition = (sense.get("definition") or "").strip()
            if not definition:
                continue
            stats["definitions_scanned"] += 1
            cleaned = clean_definition(
                definition,
                known,
                freq,
                english_vocab,
                foreign_vocab,
                max_suspect_frequency,
            )
            references = cleaned["references"]
            flags = cleaned["flags"]
            stats["references_total"] += len(references)
            stats["references_dropped"] += cleaned["dropped"]
            stats["references_duplicate"] += cleaned["duplicates"]
            if not references:
                stats["definitions_without_references"] += 1
            if flags["multi_reference"]:
                stats["definitions_multi_reference"] += 1
            if flags["suspected_typo"]:
                stats["definitions_with_typo"] += 1
            stats["references_non_english"] += len(flags["non_english"])
            stats["references_non_english_script"] += sum(
                1 for ref in flags["non_english"] if has_non_latin_script(ref)
            )
            stats["references_non_english_latin"] += sum(
                1 for ref in flags["non_english"] if not has_non_latin_script(ref)
            )
            stats["references_parenthetical_only"] += len(flags["parenthetical_only"])
            for ref in references:
                reference_counts[ref] += 1
            for typo in flags["suspected_typo"]:
                record = typo_index[typo["token"]]
                record.update(
                    suggestion=typo["suggestion"],
                    distance=typo["distance"],
                )
                record["count"] += 1
                if entry_id not in record["entry_ids"]:
                    record["entry_ids"].append(entry_id)
                for ref in references:
                    ref_tokens = {
                        t.casefold() for t in _LETTER_RE.findall(ref) if t.isascii()
                    }
                    if typo["token"] in ref_tokens:
                        if ref not in record["references"]:
                            record["references"].append(ref)
                        break
            senses_out.append(
                {
                    "sense_number": sense.get("sense_number"),
                    "definition": definition,
                    "references": references,
                    "flags": flags,
                }
            )
        out_entries[entry_id] = {
            "headword": entry.get("headword"),
            "part_of_speech": entry.get("part_of_speech"),
            "lexeme": lexemes.get(entry_id),
            "flags": _entry_flags(senses_out),
            "senses": senses_out,
        }
        if not senses_out:
            stats["entries_without_definitions"] += 1
        if out_entries[entry_id]["flags"]["multi_reference"]:
            stats["entries_multi_reference"] += 1
        if out_entries[entry_id]["flags"]["suspected_typo"]:
            stats["entries_with_typo"] += 1
        if out_entries[entry_id]["flags"]["non_english"]:
            stats["entries_non_english"] += 1
        if out_entries[entry_id]["flags"]["parenthetical_only"]:
            stats["entries_parenthetical_only"] += 1

    stats["distinct_references"] = len(reference_counts)
    stats["typo_tokens_flagged"] = len(typo_index)
    stats["known_words"] = len(known)
    stats["corpus_vocabulary"] = len(freq)

    typos = []
    for token, record in typo_index.items():
        typos.append(
            {
                "token": token,
                "suggestion": record["suggestion"],
                "distance": record["distance"],
                "count": record["count"],
                "suggestion_corpus_frequency": freq.get(record["suggestion"], 0),
                "entry_ids": record["entry_ids"],
                "references": record["references"],
            }
        )
    typos.sort(
        key=lambda t: (
            -t["count"],
            -t["suggestion_corpus_frequency"],
            t["distance"],
            t["token"],
        )
    )

    clean_glosses = {
        "schema_version": "gloss_clean.v1",
        "generated_by": "harari_ctx.gloss_clean",
        "proposal_only": "This artifact never rewrites the source dataset.",
        "method": {
            "split": "comma, semicolon and slash outside parentheses; standalone 'or' only when every fragment is at most 4 words and none is a bare connective",
            "normalize": "trim, casefold, collapse whitespace, drop empty/placeholder tokens, deduplicate within one definition",
            "typo": "token is absent from the known-word dictionary and has a close neighbour; a flag is a suspicion with a suggestion, never a correction",
            "non_english": "non-Latin script, or no English token plus diacritic/headword evidence",
            "parenthetical_only": "the whole reference is one balanced parenthetical span",
            "reference_grouping": "identical normalized references are counted across all definitions",
        },
        "inputs": {
            "dataset": str(dataset_path),
            "lexicon": str(lexicon_path) if lexicon_path else None,
            "word_list": str(word_list_path) if word_list else None,
        },
        "dictionary_source": "word list + corpus" if word_list else "corpus frequency",
        "summary": dict(sorted(stats.items())),
        "entries": out_entries,
        "reference_counts": dict(
            sorted(reference_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ),
    }
    gloss_typos = {
        "schema_version": "gloss_typo.v1",
        "generated_by": "harari_ctx.gloss_clean",
        "dictionary_source": "word list + corpus" if word_list else "corpus frequency",
        "method": (
            "A token is flagged when it is rarer than the known-word threshold, "
            "is not explainable as a form of a known word, and has a close "
            "dictionary neighbour. Suggestions are proposals for review only."
        ),
        "summary": {
            "flagged_tokens": len(typos),
            "flagged_occurrences": sum(t["count"] for t in typos),
        },
        "typos": typos,
    }
    return {"clean_glosses": clean_glosses, "gloss_typos": gloss_typos}


def write_report(report: dict, out_path: str | Path, typos_out_path: str | Path) -> None:
    """Write both artifacts, creating parent directories."""
    for path, key in ((out_path, "clean_glosses"), (typos_out_path, "gloss_typos")):
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report[key], ensure_ascii=False, indent=1) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m harari_ctx.gloss_clean",
        description="Propose atomic references and typo flags for dictionary glosses.",
    )
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--typos-out", default=DEFAULT_TYPOS_OUT)
    parser.add_argument(
        "--word-list",
        default=None,
        help=f"English word list; defaults to {DEFAULT_WORD_LIST} when it exists",
    )
    parser.add_argument("--min-known-frequency", type=int, default=3)
    parser.add_argument("--max-suspect-frequency", type=int, default=1)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    entries = load_dataset(args.dataset)
    word_list_path = args.word_list or DEFAULT_WORD_LIST
    word_list = load_word_list(word_list_path)
    report = build_report(
        entries,
        word_list=word_list,
        lexicon_path=args.lexicon,
        min_known_frequency=args.min_known_frequency,
        max_suspect_frequency=args.max_suspect_frequency,
        dataset_path=args.dataset,
        word_list_path=word_list_path if word_list else None,
    )
    write_report(report, args.out, args.typos_out)
    if not args.quiet:
        summary = report["clean_glosses"]["summary"]
        print(
            f"entries={summary['entries_scanned']} "
            f"definitions={summary['definitions_scanned']} "
            f"references={summary['references_total']} "
            f"multi_reference={summary['definitions_multi_reference']} "
            f"typos={summary['typo_tokens_flagged']}"
        )
        print(f"wrote {args.out} and {args.typos_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
