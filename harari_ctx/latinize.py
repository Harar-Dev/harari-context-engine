"""Latin-with-diacritics representation of Harari, and the Fidel round trip.

Why this module exists: the MT A/B asks whether NLLB learns Harari better when
the Harari side is written in Latin with diacritics instead of Fidel. Ethiopic
is an abugida (one character per consonant+vowel), so a Fidel string is short
but each character carries a lot of information; Latin is longer in characters
but usually cheaper per token. The only honest way to decide is to measure the
round trip (Fidel -> Latin -> Fidel) on the real dictionary and the character
cost on the real MT rows, then run the A/B.

How the conversion works: ``data/script_maps/har-latn2ethi.map`` is a
bidirectional TECkit map. Its Ethiopic side is decoded back into the abugida
structure (consonant row + vowel order + optional length mark), which is the
reverse of what the map's forward rules do. The canonical transliteration in
``harari_ctx.translit`` is applied last so the output uses the project's
spelling (``ā`` for length, ``ḥ`` vs ``h``, ``š``, ``č``, ...). Gemination stays
as a doubled consonant because the map writes it as a doubled syllable
(``dabbal`` -> ደብበል) and the 6th order is vowel-less.

Everything here is stdlib plus sibling project modules; nothing needs a model,
a GPU or a tokenizer. Token counts are therefore never reported - only
characters, words and the round-trip rates that were measured locally.
"""
from __future__ import annotations

import argparse
import json
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .phonology import CONSONANTS
from .scripts import normalize_ethiopic, parse_teckit_map
from .translit import to_canonical

DEFAULT_MAP = Path("data/script_maps/har-latn2ethi.map")
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_MT_DIR = Path("data/mt_sent_v2")
DEFAULT_MT_LAT_DIR = Path("data/mt_sent_v2_lat")
DEFAULT_RESULTS = Path("results/latinization.json")

ETHIOPIC_FIRST = 0x1200
ETHIOPIC_LAST_SYLLABLE = 0x1357
ETHIOPIC_EXTENDED_FIRST = 0x2D80
ETHIOPIC_EXTENDED_LAST = 0x2DBF
COMBINING_ACUTE = 0x0301
VOWEL_LENGTH_MARK = 0x135E

#: Ethiopic punctuation -> ASCII.  The TECkit map has these as reverse rules;
#: keeping them here makes the Latin side genuinely Latin.
PUNCTUATION = {
    0x1361: " ",  # wordspace
    0x1362: ".",  # full stop
    0x1363: ",",  # comma
    0x1364: ";",  # semicolon
    0x1365: ":",  # colon
    0x1366: ":",  # preface colon
    0x1367: "?",  # question mark
    0x1368: ".",  # paragraph mark
}

#: Vowel by Ethiopic order.  The TECkit map uses the 1st order for short /a/,
#: the 4th for long /ā/, and the combining acute (or U+135E) for the other long
#: vowels; the 6th order is vowel-less (clusters and the first half of a
#: geminate).  The 8th order is the rare labialized form (ጿ = ṣʷa).
VOWELS = ("a", "u", "i", "ā", "e", "", "o", "ʷa")
LONG_VOWEL = {"a": "ā", "e": "ē", "i": "ī", "o": "ō", "u": "ū", "ā": "ā"}

#: Canonical Latin -> the map's own Latin.  The map spells ሀ as ``ḣ`` and ሐ as
#: ``h`` (the opposite of the canonical scheme), uses dot-above letters for the
#: ejective/lateral rows, and circumflex for length.  Longest keys first.
CANONICAL_TO_MAP = (
    ("ṣ́", "dh"),
    ("č̣", "c"),
    ("č", "ch"),
    ("š", "sh"),
    ("ž", "zh"),
    ("ñ", "gn"),
    ("ǧ", "j"),
    ("ḍ", "xh"),
    ("ṭ", "x"),
    ("ḥ", "h"),
    ("h", "ḣ"),
    ("ṣ", "ṡ"),
    ("ś", "ṫ"),
    ("ʿ", "ȧ"),
    ("ṗ", "ḋ"),
    ("x", "kh"),
    ("ā", "â"),
    ("ē", "ê"),
    ("ī", "î"),
    ("ō", "ô"),
    ("ū", "û"),
)


def _row_latin() -> dict[int, str]:
    """Ethiopic consonant row -> canonical Latin, from the phonology inventory.

    Why the extra rows: the inventory records what the dataset attests, but the
    TECkit map also writes ሠ (lateral sibilant), ጰ and ፀ, which have no (or
    almost no) dataset evidence.  They get explicit, documented fallbacks
    instead of being silently dropped.
    """
    rows: dict[int, str] = {}
    for consonant in CONSONANTS:
        for row in consonant.get("fidel_rows") or []:
            rows.setdefault(ord(row), consonant["latin"][0])
    rows.setdefault(0x1220, "ś")  # ሠ, the lateral sibilant kept apart from s
    rows.setdefault(0x1330, "ṗ")  # ጰ, no phonology entry
    rows.setdefault(0x1340, "ṣ́")  # ፀ, the emphatic sibilant
    rows.setdefault(0x2DB0, "ž")  # ⶰ, the extended ZZA row used by the map
    return rows


ROW_LATIN = _row_latin()


def _is_standard_syllable(cp: int) -> bool:
    return ETHIOPIC_FIRST <= cp <= ETHIOPIC_LAST_SYLLABLE


def _is_extended_syllable(cp: int) -> bool:
    return ETHIOPIC_EXTENDED_FIRST <= cp <= ETHIOPIC_EXTENDED_LAST


def _split_syllable(cp: int) -> tuple[int, int]:
    """Return (row start, order) for a standard or extended syllable."""
    base = ETHIOPIC_FIRST if _is_standard_syllable(cp) else ETHIOPIC_EXTENDED_FIRST
    offset = cp - base
    return cp - offset % 8, offset % 8


def _extended_vowel(cp: int) -> str:
    """Vowel of an extended syllable, read from its Unicode name.

    The extended block uses a different order list (A U I AA EE E O) than the
    main block, so the standard order table would mislabel it.  Only a handful
    of these characters occur at all.
    """
    name = unicodedata.name(chr(cp), "")
    tail = name.rsplit(" ", 1)[-1]
    for suffix, vowel in (
        ("AA", "ā"),
        ("EE", "ē"),
        ("A", "a"),
        ("U", "u"),
        ("I", "i"),
        ("E", "e"),
        ("O", "o"),
    ):
        if tail.endswith(suffix):
            return vowel
    return ""


def _syllable_latin(cp: int, *, acute: bool = False, length_mark: bool = False) -> str:
    """Canonical Latin for one Ethiopic syllable plus its length marks.

    Why the glottal special case: the vowel carrier itself writes the glottal
    stop, so አ is Latin ``a`` and እ (6th order) is ``ʼ``.  Writing ``ʼa`` for አ
    would round-trip to እአ, because the map reads ``ʼ`` as the 6th order.
    """
    row, order = _split_syllable(cp)
    if _is_extended_syllable(cp):
        consonant = ROW_LATIN.get(row, "")
        vowel = _extended_vowel(cp)
    else:
        consonant = ROW_LATIN.get(row, "")
        vowel = VOWELS[order]
        if row == 0x12A0:  # አ: the vowel writes the glottal stop
            consonant = "" if vowel else "ʼ"
    if length_mark:
        if order == 0:
            vowel = "ā"
        else:
            acute = True
    if acute and vowel:
        vowel = LONG_VOWEL.get(vowel, vowel)
    return consonant + vowel


def ethiopic_to_latin(text: str) -> str:
    """Fidel -> Latin-with-diacritics, before canonicalization.

    Why walk syllables instead of applying the TECkit rules right-to-left: the
    map's Ethiopic side is many-to-one (the same syllable is written by several
    Latin rules), so a literal reverse table would pick an arbitrary spelling.
    The abugida structure is the intended reading and is what the forward rules
    encode; the map is still parsed and used for the forward direction.
    """
    text = unicodedata.normalize("NFC", text or "")
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        cp = ord(char)
        if _is_standard_syllable(cp) or _is_extended_syllable(cp):
            acute = length_mark = False
            look = index + 1
            while look < len(text) and ord(text[look]) in (COMBINING_ACUTE, VOWEL_LENGTH_MARK):
                if ord(text[look]) == VOWEL_LENGTH_MARK:
                    length_mark = True
                else:
                    acute = True
                look += 1
            out.append(_syllable_latin(cp, acute=acute, length_mark=length_mark))
            index = look
            continue
        if cp in PUNCTUATION:
            out.append(PUNCTUATION[cp])
        else:
            out.append(char)
        index += 1
    return "".join(out)


def latinize(text: str) -> str:
    """Fidel -> canonical Latin-with-diacritics (the MT Harari side)."""
    return to_canonical(ethiopic_to_latin(text))


class _ForwardMap:
    """Latin -> Ethiopic longest match built from the TECkit forward rules."""

    def __init__(self, map_path: str | Path):
        table: dict[str, str] = {}
        for rule in parse_teckit_map(map_path):
            if rule.direction not in (">", "<>"):
                continue
            table.setdefault(rule.left, rule.right)
        self.table = table
        self.max_key = max((len(key) for key in table), default=0)

    def convert(self, text: str) -> str:
        out: list[str] = []
        index = 0
        while index < len(text):
            for size in range(min(self.max_key, len(text) - index), 0, -1):
                key = text[index : index + size]
                if key in self.table:
                    out.append(self.table[key])
                    index += size
                    break
            else:
                out.append(text[index])
                index += 1
        return "".join(out)


_FORWARD_CACHE: dict[str, _ForwardMap] = {}


def _forward_map(map_path: str | Path) -> _ForwardMap:
    key = str(map_path)
    if key not in _FORWARD_CACHE:
        _FORWARD_CACHE[key] = _ForwardMap(map_path)
    return _FORWARD_CACHE[key]


def _to_map_latin(text: str) -> str:
    """Canonical Latin -> the map's Latin, longest match."""
    text = to_canonical(text)
    keys = sorted(CANONICAL_TO_MAP, key=lambda pair: len(pair[0]), reverse=True)
    out: list[str] = []
    index = 0
    while index < len(text):
        for source, target in keys:
            if text.startswith(source, index):
                out.append(target)
                index += len(source)
                break
        else:
            out.append(text[index])
            index += 1
    return "".join(out)


def fidelize(text: str, map_path: str | Path = DEFAULT_MAP) -> str:
    """Canonical Latin -> Fidel, for display next to the Latin MT side.

    The map's own orthography is restored first (ḥ -> h, h -> ḣ, ṭ -> x, ...);
    then the forward TECkit rules are applied with longest match, the same order
    TECkit uses.
    """
    return _forward_map(map_path).convert(_to_map_latin(text))


def _is_latin_letter(char: str) -> bool:
    return char.isalpha() and unicodedata.name(char, "").startswith("LATIN")


def convert_latin_runs(text: str, map_path: str | Path = DEFAULT_MAP) -> str:
    """Turn Latin stand-ins inside a Fidel field into Fidel.

    Why: many sources could not type Fidel and wrote ``a``, ``š``, ``i`` for
    አ, ሽ, ኢ.  The project's canonicalization does the same before comparing
    (``harari_ctx.scripts.canonicalize_geez_field``), so the round-trip check
    must clean the reference the same way or it would score the noise.
    """
    out: list[str] = []
    index = 0
    while index < len(text):
        if _is_latin_letter(text[index]):
            end = index
            while end < len(text) and (_is_latin_letter(text[end]) or text[end] in "- "):
                end += 1
            out.append(fidelize(text[index:end], map_path))
            index = end
        else:
            out.append(text[index])
            index += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Round trip over the real dictionary
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RoundTrip:
    """Counts and rates for Fidel -> Latin -> Fidel on the real headwords."""

    entries_total: int
    entries_checked: int
    entries_without_fidel: int
    exact_raw: int
    exact_cleaned: int
    normalized: int

    def as_dict(self) -> dict:
        checked = self.entries_checked

        def rate(count: int) -> float | None:
            return round(count / checked, 4) if checked else None

        return {
            "dataset_entries": self.entries_total,
            "entries_with_fidel_and_latin": checked,
            "entries_without_fidel": self.entries_without_fidel,
            "exact_raw": self.exact_raw,
            "exact_raw_rate": rate(self.exact_raw),
            "exact_after_latin_run_cleanup": self.exact_cleaned,
            "exact_after_latin_run_cleanup_rate": rate(self.exact_cleaned),
            "normalized": self.normalized,
            "normalized_rate": rate(self.normalized),
            "method": (
                "Fidel -> latinize() -> fidelize(), compared with the raw field "
                "(exact_raw), the field with embedded Latin runs converted by the "
                "same map (exact_cleaned), and normalize_ethiopic() on both "
                "(normalized, the project's own comparison)"
            ),
        }


def _load_entries(dataset_path: str | Path) -> tuple[int, list[dict]]:
    data = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        entries = data.get("entries") or []
    else:
        entries = data
    return len(entries), entries


def roundtrip(dataset_path: str | Path = DEFAULT_DATASET, map_path: str | Path = DEFAULT_MAP) -> RoundTrip:
    """Convert every headword's Fidel to Latin and back, and count matches."""
    total, entries = _load_entries(dataset_path)
    checked = exact_raw = exact_cleaned = normalized = 0
    for entry in entries:
        headword = (entry.get("headword") or "").strip()
        fidel = (entry.get("headword_geez") or "").strip()
        if not headword or not fidel:
            continue
        checked += 1
        original = unicodedata.normalize("NFC", fidel)
        cleaned = convert_latin_runs(original, map_path)
        back = fidelize(latinize(original), map_path)
        if back == original:
            exact_raw += 1
        if back == cleaned:
            exact_cleaned += 1
        if normalize_ethiopic(back) == normalize_ethiopic(cleaned):
            normalized += 1
    return RoundTrip(
        entries_total=total,
        entries_checked=checked,
        entries_without_fidel=total - checked,
        exact_raw=exact_raw,
        exact_cleaned=exact_cleaned,
        normalized=normalized,
    )


# ---------------------------------------------------------------------------
# Character cost on the MT rows
# ---------------------------------------------------------------------------


def text_stats(lines: list[str]) -> dict:
    """Characters and words for one side of a split.

    ``chars`` counts every code point (including the single spaces between
    words); ``letters`` excludes spaces; ``chars_per_word`` is the number the
    token-cost argument uses.  No tokenizer is available offline, so no token
    count is reported.
    """
    chars = sum(len(line) for line in lines)
    letters = sum(len(line.replace(" ", "")) for line in lines)
    words = sum(len(line.split()) for line in lines)
    return {
        "lines": len(lines),
        "words": words,
        "chars": chars,
        "chars_without_spaces": letters,
        "chars_per_word": round(chars / words, 4) if words else None,
        "chars_without_spaces_per_word": round(letters / words, 4) if words else None,
    }


# ---------------------------------------------------------------------------
# Building the Latin MT splits
# ---------------------------------------------------------------------------


SPLITS = ("train", "dev", "eval")


def build_mt(
    src_dir: str | Path = DEFAULT_MT_DIR,
    out_dir: str | Path = DEFAULT_MT_LAT_DIR,
    *,
    dataset_path: str | Path = DEFAULT_DATASET,
    map_path: str | Path = DEFAULT_MAP,
) -> dict:
    """Write the v2 splits with only the Harari (src) side latinized.

    The translation side (tgt) and the direction labels are copied byte for
    byte: the A/B changes one variable, the Harari script, and nothing else.
    """
    src_dir = Path(src_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    trip = roundtrip(dataset_path, map_path)

    split_report: dict[str, dict] = {}
    for split in SPLITS:
        src_path = src_dir / f"{split}.src"
        if not src_path.is_file():
            continue
        source_lines = src_path.read_text(encoding="utf-8").splitlines()
        latin_lines = [latinize(line) for line in source_lines]
        (out_dir / f"{split}.src").write_text(
            "\n".join(latin_lines) + "\n", encoding="utf-8"
        )
        for suffix in ("tgt", "direction"):
            original = src_dir / f"{split}.{suffix}"
            if original.is_file():
                (out_dir / f"{split}.{suffix}").write_bytes(original.read_bytes())
        before = text_stats(source_lines)
        after = text_stats(latin_lines)
        split_report[split] = {
            "rows": len(source_lines),
            "harari_before": before,
            "harari_after": after,
            "char_ratio": round(after["chars"] / before["chars"], 4)
            if before["chars"]
            else None,
        }

    manifest = {
        "generated_by": "harari_ctx.latinize",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": str(src_dir),
        "conversion": {
            "harari_side": "src",
            "unchanged": ["tgt", "direction"],
            "fidel_to_latin": "harari_ctx.latinize.latinize (TECkit map read as an abugida, then harari_ctx.translit.to_canonical)",
            "latin_to_fidel_display": "harari_ctx.latinize.fidelize",
            "map": str(map_path),
            "long_vowels": "macron in canonical Latin; the map writes ā as the 4th order and ē/ī/ō/ū as the 5th/3rd/7th/2nd order plus U+0301; U+135E in the source is honoured",
            "gemination": "doubled syllable in Fidel -> doubled consonant in Latin (the 6th order is vowel-less)",
        },
        "round_trip": trip.as_dict(),
        "splits": split_report,
        "totals": {
            "rows": sum(item["rows"] for item in split_report.values()),
            "harari_chars_before": sum(
                item["harari_before"]["chars"] for item in split_report.values()
            ),
            "harari_chars_after": sum(
                item["harari_after"]["chars"] for item in split_report.values()
            ),
            "harari_words": sum(
                item["harari_before"]["words"] for item in split_report.values()
            ),
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harari_ctx.latinize")
    parser.add_argument("--map", default=str(DEFAULT_MAP))
    sub = parser.add_subparsers(dest="command", required=True)

    convert = sub.add_parser("convert", help="convert one string")
    convert.add_argument("text")
    convert.add_argument("--to", choices=("latin", "fidel"), default="latin")

    trip = sub.add_parser("roundtrip", help="Fidel -> Latin -> Fidel over the dictionary")
    trip.add_argument("--dataset", default=str(DEFAULT_DATASET))
    trip.add_argument("--out", default=str(DEFAULT_RESULTS))

    build = sub.add_parser("build-mt", help="write data/mt_sent_v2_lat")
    build.add_argument("--src-dir", default=str(DEFAULT_MT_DIR))
    build.add_argument("--out-dir", default=str(DEFAULT_MT_LAT_DIR))
    build.add_argument("--dataset", default=str(DEFAULT_DATASET))

    args = parser.parse_args(argv)

    if args.command == "convert":
        if args.to == "latin":
            print(latinize(args.text))
        else:
            print(fidelize(args.text, args.map))
        return 0

    if args.command == "roundtrip":
        result = roundtrip(args.dataset, args.map).as_dict()
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(
            f"checked={result['entries_with_fidel_and_latin']:,} "
            f"exact={result['exact_raw_rate']:.1%} "
            f"exact_cleaned={result['exact_after_latin_run_cleanup_rate']:.1%} "
            f"normalized={result['normalized_rate']:.1%}"
        )
        print(f"wrote {out}")
        return 0

    manifest = build_mt(args.src_dir, args.out_dir, dataset_path=args.dataset, map_path=args.map)
    print(
        f"rows={manifest['totals']['rows']:,} "
        f"chars {manifest['totals']['harari_chars_before']:,} -> "
        f"{manifest['totals']['harari_chars_after']:,}"
    )
    print(f"round-trip normalized={manifest['round_trip']['normalized_rate']:.1%}")
    print(f"wrote {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
