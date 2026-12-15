"""Canonical part-of-speech taxonomy for the merged Harari dataset.

WHY: the eight source families spell the same category differently
("noun", "n.", "affirmative particle", "verb phrase").  A merge, an export or
a UI that groups by the raw string is wrong as soon as two sources disagree on
the spelling.  This module maps every raw label to one closed set of classes,
lists what it could not classify instead of guessing, and resolves per-lexeme
disagreements while keeping the losing classes on the record.

The run reads the merged dataset, the unified lexicon, the raw Leslau sample
pages and the Gey Sinan word list, and writes results/pos_normalization.json.
Nothing in the dataset or the lexicon is rewritten.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .normalize import normalize

DEFAULT_DATASET = (
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_LEXICON = "results/lexicon_v1.json"
DEFAULT_SAMPLE_PAGES = "data/sample_pages"
DEFAULT_GEY_SINAN = "data/external/gey_sinan_dictionary.csv"
DEFAULT_OUT = "results/pos_normalization.json"

# The closed taxonomy, in tie-break priority order.  The order is deliberate:
# lexical word classes first, then function-word classes, then labels that
# describe a unit's shape (phrase, affix, expression) and finally unknown.
# Within the first two blocks the order follows how often the merged dataset
# attests the class, so a tie prefers the more informative analysis.
TAXONOMY: tuple[str, ...] = (
    "noun",
    "verb",
    "adjective",
    "adverb",
    "pronoun",
    "numeral",
    "conjunction",
    "preposition",
    "interjection",
    "particle",
    "postposition",
    "phrase",
    "affix",
    "expression",
    "unknown",
)
PRIORITY = {name: rank for rank, name in enumerate(TAXONOMY)}

# Token -> class.  Tokens that only qualify a class ("affirmative", "proper",
# "plural", a domain tag such as "food") are deliberately absent: an unknown
# token carries no class and is ignored when another token does.
_CLASS_WORDS = {
    "noun": "noun",
    "n": "noun",
    "verb": "verb",
    "v": "verb",
    "adjective": "adjective",
    "adj": "adjective",
    "adverb": "adverb",
    "adv": "adverb",
    "pronoun": "pronoun",
    "pron": "pronoun",
    "numeral": "numeral",
    "num": "numeral",
    "number": "numeral",
    "ordinal": "numeral",
    "preposition": "preposition",
    "prep": "preposition",
    "postposition": "postposition",
    "postp": "postposition",
    "conjunction": "conjunction",
    "conj": "conjunction",
    "particle": "particle",
    "part": "particle",
    "interjection": "interjection",
    "interj": "interjection",
    "intj": "interjection",
    "exclamation": "interjection",
    "phrase": "phrase",
    "phr": "phrase",
    "expression": "expression",
    "expr": "expression",
    "affix": "affix",
    "suffix": "affix",
    "suff": "affix",
    "prefix": "affix",
    "copula": "verb",
    "demonstrative": "pronoun",
    "idiom": "expression",
}

# Labels that need a decision the tokens alone do not give.  Keys are written
# the way the sources write them; _OVERRIDES normalizes both sides with
# label_key after that function is defined.
_RAW_OVERRIDES: dict[str, tuple[str, ...]] = {
    # "affirmative" says what the particle does, not what it is.
    "affirmative particle": ("particle",),
    # The older name for interjection; the dataset uses both spellings.
    "exclamation": ("interjection",),
    # A copula is a verb subtype; a separate class would split the verb paradigm.
    "copula": ("verb",),
    # "proper" is a feature of a noun, not a different part of speech.
    "proper noun": ("noun",),
    # In this data a demonstrative is a pronoun.  "determiner" is not a class
    # the sources justify, so it is not invented here.
    "demonstrative": ("pronoun",),
    # A fixed multiword formula, which is what "expression" is for.
    "idiom": ("expression",),
    # Not parts of speech at all: a domain tag, a sentence function that can be
    # a pronoun, adverb or numeral, and a word-formation type.  Unknown and
    # listed is the honest answer.
    "food": ("unknown",),
    "interrogative": ("unknown",),
    "onom.": ("unknown",),
}

_UNMAPPED_REASONS = {
    "food": "semantic domain tag, not a part of speech",
    "interrogative": (
        "sentence function, not a class: the attested examples are question "
        "words spanning pronoun, adverb and numeral"
    ),
    "onom.": (
        "onomatopoeia is a word-formation type; it can surface as an "
        "interjection, adverb or adjective depending on use"
    ),
}

# Reasons for labels whose canonical set is a judgment call rather than a
# straightforward token match.  Kept next to the mapping so the artifact and
# the docs can quote the same wording.
_LABEL_NOTES = {
    "verb phrase": "phrase wins over the head class; the head (verb) is reported separately",
    "noun phrase": "phrase wins over the head class; the head (noun) is reported separately",
    "verbal phrase": "phrase wins over the head class; the head (verb) is reported separately",
    "v.phr.": "phrase wins over the head class; the head (verb) is reported separately",
    "noun/food": "the second element is a domain tag, not a part of speech",
    "noun/body": "the second element is a domain tag, not a part of speech",
    "noun/animal": "the second element is a domain tag, not a part of speech",
    "noun/medicine": "the second element is a domain tag, not a part of speech",
    "proper noun": "properness is a feature, not a separate class",
    "affirmative particle": "affirmative is a semantic modifier of the particle",
}

# Leslau's grammatical abbreviations that name a part of speech.  The other
# abbreviations in the dataset front matter (m., f., pl., sg., def., indef.)
# name features, not parts of speech, and are not fed in as labels.
_POS_ABBREVIATIONS = ("n.", "v.", "adj.", "adv.", "conj.", "prep.", "pron.", "intj.", "onom.")


def label_key(raw: str) -> str:
    """Case- and punctuation-insensitive key for a raw POS label.

    "Noun" / "N." / "n" all become "n"; "noun/adjective" becomes
    "noun / adjective" so a compound can be split without losing a class.
    """
    s = (raw or "").casefold().strip()
    s = s.replace("&", " and ")
    s = re.sub(r"[.,;:!?()\[\]{}]", " ", s)
    s = s.replace("/", " / ")
    return " ".join(s.split())


# Normalized lookup: "onom." and "onom" must hit the same override.
_OVERRIDES = {label_key(raw): classes for raw, classes in _RAW_OVERRIDES.items()}


def _classes_for_segment(segment: str) -> tuple[str, ...]:
    """Classes named by one side of a compound label."""
    tokens = segment.split()
    if not tokens:
        return ("unknown",)
    # "noun phrase" describes a phrase whose head is a noun; the unit's class
    # is phrase.  Keeping both would turn every phrase into a false conflict.
    if "phrase" in tokens or "phr" in tokens:
        return ("phrase",)
    found: list[str] = []
    for token in tokens:
        cls = _CLASS_WORDS.get(token)
        if cls and cls not in found:
            found.append(cls)
    if not found:
        return ("unknown",)
    return tuple(sorted(found, key=PRIORITY.__getitem__))


def canonical_classes(raw: str) -> tuple[str, ...]:
    """Every canonical class a raw label denotes, in priority order.

    A compound ("noun/adjective", "noun / conjunction / adverb") denotes all
    of its parts.  A side that carries no class (a domain tag, a qualifier) is
    dropped when another side does carry one; if nothing is classifiable the
    label is unknown rather than guessed.
    """
    key = label_key(raw)
    if key in _OVERRIDES:
        return _OVERRIDES[key]
    parts = [part.strip() for part in key.split(" / ") if part.strip()]
    if len(parts) > 1:
        found: list[str] = []
        for part in parts:
            for cls in _classes_for_segment(part):
                # A side that names no class (a domain tag, a qualifier) adds
                # nothing when another side does name one.
                if cls != "unknown" and cls not in found:
                    found.append(cls)
        if found:
            return tuple(sorted(found, key=PRIORITY.__getitem__))
        return ("unknown",)
    return _classes_for_segment(key)


def phrase_head(raw: str) -> str | None:
    """Head class of a phrase label ("verb phrase" -> verb), if any.

    The head is reported separately because the canonical class of a phrase is
    phrase: the information that it is a verb phrase must not be lost, but it
    must also not masquerade as the unit's part of speech.
    """
    if "phrase" not in canonical_classes(raw):
        return None
    for token in label_key(raw).replace("/", " ").split():
        cls = _CLASS_WORDS.get(token)
        if cls and cls != "phrase":
            return cls
    return None


def entry_pos_tags(entry: dict) -> list[str]:
    """Raw POS labels on an entry: the entry field plus every sense field."""
    tags: list[str] = []
    if entry.get("part_of_speech"):
        tags.append(entry["part_of_speech"])
    for sense in entry.get("senses") or []:
        if sense.get("part_of_speech"):
            tags.append(sense["part_of_speech"])
    return tags


def _source_label(entry: dict) -> str:
    source = entry.get("source") or {}
    return source.get("label") or source.get("method") or "unknown"


def resolve_lexemes(entries: list[dict]) -> dict[str, dict]:
    """Resolve every lexeme's canonical POS set from its entries.

    Entries are grouped by normalized headword, the same key the unified
    lexicon uses.  For each class we count *distinct source labels*, not
    entries: one source repeating itself is one source, while two independent
    sources agreeing is real evidence.  The primary class is the one with the
    most sources; a tie is broken by TAXONOMY order.  Everything else stays in
    ``secondary`` rather than being discarded.
    """
    grouped: dict[str, dict] = {}
    for entry in entries:
        headword = normalize(entry.get("headword") or "")
        if not headword:
            continue
        record = grouped.setdefault(headword, {"raw": set(), "sources": defaultdict(set)})
        source = _source_label(entry)
        for tag in entry_pos_tags(entry):
            record["raw"].add(tag)
            for cls in canonical_classes(tag):
                record["sources"][cls].add(source)

    resolved: dict[str, dict] = {}
    for headword, record in grouped.items():
        counts = {cls: len(srcs) for cls, srcs in record["sources"].items()}
        ordered = sorted(counts, key=lambda cls: (-counts[cls], PRIORITY[cls]))
        if not ordered:
            basis = "no_pos"
        elif len(ordered) == 1:
            basis = "single"
        elif counts[ordered[0]] > counts[ordered[1]]:
            basis = "source_majority"
        else:
            basis = "priority_tie"
        resolved[headword] = {
            "raw_pos": sorted(record["raw"]),
            "pos": ordered,
            "primary": ordered[0] if ordered else None,
            "secondary": ordered[1:],
            "source_counts": counts,
            "sources": {cls: sorted(record["sources"][cls]) for cls in ordered},
            "basis": basis,
        }
    return resolved


def _example(headword: str, record: dict) -> dict:
    return {
        "lexeme": headword,
        "raw_pos": record["raw_pos"],
        "pos": record["pos"],
        "primary": record["primary"],
        "secondary": record["secondary"],
        "source_counts": record["source_counts"],
        "sources": record["sources"],
    }


def conflict_summary(resolved: dict[str, dict], lexicon: dict, *, examples_cap: int = 10) -> dict:
    """Compare the raw lexicon conflicts with the canonical ones.

    A conflict is "resolved" only when one class has more distinct sources
    than every other.  A tie is not resolved: a primary is still elected by
    TAXONOMY order so downstream code has one value, but the record is flagged
    ``priority_tie`` for review.
    """
    before = {key: set(record.get("pos") or []) for key, record in lexicon.items()}
    before_multi = {key for key, classes in before.items() if len(classes) > 1}
    after_multi = {key for key, record in resolved.items() if len(record["pos"]) > 1}

    collapsed = sorted(before_multi - after_multi)
    introduced = sorted(after_multi - before_multi)
    by_majority = sorted(k for k in after_multi if resolved[k]["basis"] == "source_majority")
    by_tie = sorted(k for k in after_multi if resolved[k]["basis"] == "priority_tie")

    def examples(keys: list[str]) -> list[dict]:
        return [_example(k, resolved[k]) for k in keys[:examples_cap]]

    return {
        "multi_pos_before": len(before_multi),
        "multi_pos_after": len(after_multi),
        "collapsed_by_mapping": len(collapsed),
        "introduced_by_mapping": len(introduced),
        "primary_by_source_majority": len(by_majority),
        "primary_by_priority_tie": len(by_tie),
        "secondary_classes_flagged": sum(len(resolved[k]["secondary"]) for k in after_multi),
        "examples_collapsed": examples(collapsed),
        "examples_introduced": examples(introduced),
        "examples_resolved": examples(by_majority),
        "examples_flagged": examples(by_tie),
    }


def build_report(
    entries: list[dict],
    lexicon: dict,
    label_counts: dict[str, Counter],
    *,
    examples_cap: int = 10,
) -> dict:
    """Assemble the artifact from loaded records and raw label counts.

    ``label_counts`` maps a raw label to a Counter of origin -> occurrences.
    Origins are kept apart because they overlap (Gey Sinan words are also in
    the merged dataset); a single grand total would pretend they do not.
    """
    raw_labels: dict[str, dict] = {}
    for raw in sorted(label_counts, key=lambda r: (PRIORITY[canonical_classes(r)[0]], r.casefold())):
        counts = label_counts[raw]
        classes = canonical_classes(raw)
        item = {
            "canonical": list(classes),
            "counts": {origin: n for origin, n in sorted(counts.items()) if n},
            "documented_in": sorted(counts),
            "observed": any(counts.values()),
        }
        head = phrase_head(raw)
        if head:
            item["phrase_head"] = head
        if raw in _LABEL_NOTES:
            item["note"] = _LABEL_NOTES[raw]
        raw_labels[raw] = item

    canonical_counts: dict[str, Counter] = defaultdict(Counter)
    for raw, counts in label_counts.items():
        for cls in canonical_classes(raw):
            for origin, n in counts.items():
                canonical_counts[cls][origin] += n

    unmapped = [
        {
            "raw": raw,
            "canonical": ["unknown"],
            "counts": {o: n for o, n in sorted(label_counts[raw].items()) if n},
            "reason": _UNMAPPED_REASONS.get(raw, "no class token and no documented override"),
        }
        for raw in sorted(label_counts)
        if canonical_classes(raw) == ("unknown",)
    ]
    multi_class = [
        {
            "raw": raw,
            "canonical": list(canonical_classes(raw)),
            "counts": {o: n for o, n in sorted(label_counts[raw].items()) if n},
            "note": _LABEL_NOTES.get(raw),
        }
        for raw in sorted(label_counts)
        if len(canonical_classes(raw)) > 1
    ]
    phrase_labels = [
        {
            "raw": raw,
            "head": phrase_head(raw),
            "counts": {o: n for o, n in sorted(label_counts[raw].items()) if n},
        }
        for raw in sorted(label_counts)
        if canonical_classes(raw) == ("phrase",)
    ]

    resolved = resolve_lexemes(entries)
    conflicts = conflict_summary(resolved, lexicon, examples_cap=examples_cap)

    entries_with_pos = sum(1 for e in entries if entry_pos_tags(e))
    lexemes_with_pos = sum(1 for r in resolved.values() if r["pos"])
    return {
        "schema_version": "pos_normalization.v1",
        "generated_by": "harari_ctx.pos",
        "taxonomy": list(TAXONOMY),
        "priority_rule": (
            "A tie between classes attested by the same number of distinct "
            "sources is broken by TAXONOMY order: lexical classes first, then "
            "function classes, then structural labels, unknown last."
        ),
        "label_normalization": (
            "casefold; punctuation becomes a separator; '/' separates the "
            "classes of a compound label; whitespace collapsed"
        ),
        "corpus": {
            "entries": len(entries),
            "entries_with_pos": entries_with_pos,
            "entries_without_pos": len(entries) - entries_with_pos,
            "lexemes": len(resolved),
            "lexemes_with_pos": lexemes_with_pos,
        },
        "raw_label_count": len(label_counts),
        "observed_label_count": sum(1 for c in label_counts.values() if any(c.values())),
        "unmapped_label_count": len(unmapped),
        "multi_class_label_count": len(multi_class),
        "canonical_counts": {
            cls: {o: n for o, n in sorted(canonical_counts[cls].items()) if n}
            for cls in TAXONOMY
        },
        "raw_labels": raw_labels,
        "unmapped": unmapped,
        "multi_class_labels": multi_class,
        "phrase_labels": phrase_labels,
        "lexemes": conflicts,
    }


def _walk_part_of_speech(node, counts: Counter) -> None:
    """Collect every part_of_speech field in a sample page, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "part_of_speech" and isinstance(value, str) and value.strip():
                counts[value] += 1
            else:
                _walk_part_of_speech(value, counts)
    elif isinstance(node, list):
        for item in node:
            _walk_part_of_speech(item, counts)


def collect_label_counts(
    dataset: dict,
    lexicon: dict,
    *,
    sample_pages: Path | str = DEFAULT_SAMPLE_PAGES,
    gey_sinan: Path | str = DEFAULT_GEY_SINAN,
) -> dict[str, Counter]:
    """Count every raw label per origin, without merging the origins."""
    counts: dict[str, Counter] = defaultdict(Counter)

    for entry in dataset.get("entries") or []:
        for tag in entry_pos_tags(entry):
            counts[tag]["dataset_entries"] += 1

    for record in lexicon.values():
        for tag in record.get("pos") or []:
            counts[tag]["lexicon_v1"] += 1

    pages = Path(sample_pages)
    if not pages.is_dir():
        raise FileNotFoundError(f"sample pages directory not found: {pages}")
    page_counts: Counter = Counter()
    for path in sorted(pages.glob("*.json")):
        _walk_part_of_speech(json.loads(path.read_text(encoding="utf-8")), page_counts)
    for tag, n in page_counts.items():
        counts[tag]["sample_pages"] += n

    word_list = Path(gey_sinan)
    if not word_list.is_file():
        raise FileNotFoundError(f"Gey Sinan word list not found: {word_list}")
    with word_list.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            category = (row.get("category") or "").strip()
            if category:
                counts[category]["gey_sinan_csv"] += 1

    grammatical = (dataset.get("abbreviations") or {}).get("grammatical") or {}
    for abbreviation in _POS_ABBREVIATIONS:
        if abbreviation in grammatical:
            counts[abbreviation]["abbreviation_map"] += 0
    return counts


def run(
    dataset_path: Path | str = DEFAULT_DATASET,
    lexicon_path: Path | str = DEFAULT_LEXICON,
    out_path: Path | str = DEFAULT_OUT,
    *,
    sample_pages: Path | str = DEFAULT_SAMPLE_PAGES,
    gey_sinan: Path | str = DEFAULT_GEY_SINAN,
) -> dict:
    """Read the inputs, build the report and write it to ``out_path``."""
    dataset = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    lexicon = json.loads(Path(lexicon_path).read_text(encoding="utf-8"))["lexemes"]
    label_counts = collect_label_counts(
        dataset, lexicon, sample_pages=sample_pages, gey_sinan=gey_sinan
    )
    report = build_report(dataset.get("entries") or [], lexicon, label_counts)
    report["inputs"] = {
        "dataset": str(dataset_path),
        "lexicon": str(lexicon_path),
        "sample_pages": str(sample_pages),
        "gey_sinan": str(gey_sinan),
    }
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.pos",
        description="Normalize the dataset's raw part-of-speech labels to one taxonomy.",
    )
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON)
    parser.add_argument("--sample-pages", default=DEFAULT_SAMPLE_PAGES)
    parser.add_argument("--gey-sinan", default=DEFAULT_GEY_SINAN)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    report = run(
        args.dataset,
        args.lexicon,
        args.out,
        sample_pages=args.sample_pages,
        gey_sinan=args.gey_sinan,
    )
    lexemes = report["lexemes"]
    print(
        f"raw labels {report['raw_label_count']} "
        f"(observed {report['observed_label_count']}), "
        f"unmapped {report['unmapped_label_count']}, "
        f"multi-class {report['multi_class_label_count']}"
    )
    print(
        f"lexemes {report['corpus']['lexemes']}: "
        f"multi-POS {lexemes['multi_pos_before']} -> {lexemes['multi_pos_after']}, "
        f"resolved by majority {lexemes['primary_by_source_majority']}, "
        f"flagged ties {lexemes['primary_by_priority_tie']}"
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
