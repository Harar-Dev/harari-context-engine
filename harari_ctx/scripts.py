"""Cross-script canonicalization: Latin <-> Ge'ez <-> Arabic.

Why this module exists: the merged dataset stores headwords in three scripts
coming from many sources with different conventions. Before an entry can be
adjudicated we need one machine-checkable answer to "does this Latin headword
correspond to this Ge'ez / Arabic spelling?". The mapping is built only from
attested conversion data - never invented - and every pair remembers which
resource(s) attested it (``file`` or ``file:line`` strings).

Resource formats (inspected on the real files under external_sources/):

- ``enabling_har-latn2ethi.map`` / ``enabling_har-latn2arab.map``: TECkit rule
  files. A rule is either a codepoint sequence (``U+0062 U+0061 <> U+1260``) or
  a quoted word exception (``'harari' <> 'هَرَرِ'``); ``>`` is forward
  (Latin -> target), ``<`` reverse and ``<>`` both. Only forward rules whose
  left side consists of Latin letters are harvested - punctuation and context
  rules do not describe headword spelling. The Arabic file is incomplete on
  disk: it stops after the consonant-cluster section ("; dʼdh") and never
  defines single letters, so its coverage is inherently narrow.

- ``harari_fidel_lexicon.json``: ``{geez_word: frequency}`` from a Harari
  corpus. ``amharic_fidel_lexicon.json``: ``[geez_word, ...]`` from Amharic.
  They cannot map Latin by themselves, so they are used as attestation for the
  Ge'ez side of a pair: the target string occurs inside at least one lexicon
  word.
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .dataset import load_dataset

DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_EXTERNAL = Path("/home/hash/projects/harari/external_sources")
DEFAULT_OUTPUT = Path("results/script_alignment.json")

ETHI_MAP_NAME = "enabling_har-latn2ethi.map"
ARAB_MAP_NAME = "enabling_har-latn2arab.map"
HARARI_LEXICON_NAME = "harari_fidel_lexicon.json"
AMHARIC_LEXICON_NAME = "amharic_fidel_lexicon.json"

SCRIPTS = ("geez", "arabic")
SCRIPT_FIELDS = {"geez": "headword_geez", "arabic": "headword_arabic"}

# The Latin alphabet the TECkit maps actually spell Harari with, after the
# maps' own case folding: ASCII letters, long vowels as circumflex, the
# dot-above letters (ȧ ḋ ḣ ṡ ṫ ż) and the modifier apostrophe.
LATIN_ALPHABET = frozenset("abcdefghijklmnopqrstuvwxyzâêîôûȧḋḣṡṫżʼ")

_MACRON_TO_LENGTH = {"ā": "â", "ē": "ê", "ī": "î", "ō": "ô", "ū": "û"}
_APOSTROPHES = {"’": "ʼ", "'": "ʼ", "ʾ": "ʼ", "ʔ": "ʼ", "ˀ": "ʼ"}
_SIMPLE_FOLD = {"ı": "i", "ʷ": "w"}
_SCHWA = {"ə", "ǝ"}

_GLOTTAL_ROWS = (0x12A0, 0x12D0)  # አ and ዐ series (vowel carriers)
_VOWEL_LENGTH_MARK = 0x135E  # ETHIOPIC COMBINING VOWEL LENGTH MARK
_ALEF_FORMS = {0x0622, 0x0623, 0x0625, 0x0671}
_TATWEEL = 0x0640
MIN_SOURCE_ENTRIES = 10  # below this a source label is folded into "(other)"

_U_RULE = re.compile(
    r"^\s*((?:U\+[0-9A-Fa-f]{4,6}[ \t]*)+)\t?([<>]{1,2})\t?((?:U\+[0-9A-Fa-f]{4,6}[ \t]*)+)"
)
_QUOTED_RULE = re.compile(
    r"^\s*'((?:[^']|'')*)'\s*(?:/\s*[A-Za-z_]+\s*)?([<>]{1,2})\s*'((?:[^']|'')*)'"
)
_CODEPOINT = re.compile(r"U\+([0-9A-Fa-f]{4,6})")


# ---------------------------------------------------------------------------
# TECkit parsing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TeckitRule:
    """One conversion rule as written in a .map file."""

    left: str
    right: str
    direction: str  # ">", "<" or "<>"
    line: int


def _codepoints_to_text(seq: str) -> str:
    return "".join(chr(int(cp, 16)) for cp in _CODEPOINT.findall(seq))


def _unescape_quoted(text: str) -> str:
    # TECkit doubles a quote to escape it inside a quoted string.
    return text.replace("''", "'")


def parse_teckit_map(path: str | Path) -> list[TeckitRule]:
    """Parse codepoint and quoted-word rules out of a TECkit .map file.

    Why not a full TECkit implementation: the maps only need their conversion
    rules here, and class/context/punctuation rules are irrelevant for whole
    headwords, so everything that is not a plain sequence rule is skipped.
    """
    rules: list[TeckitRule] = []
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        match = _U_RULE.match(line)
        if match:
            rules.append(
                TeckitRule(
                    left=_codepoints_to_text(match.group(1)),
                    right=_codepoints_to_text(match.group(3)),
                    direction=match.group(2),
                    line=lineno,
                )
            )
            continue
        match = _QUOTED_RULE.match(line)
        if match:
            rules.append(
                TeckitRule(
                    left=_unescape_quoted(match.group(1)),
                    right=_unescape_quoted(match.group(3)),
                    direction=match.group(2),
                    line=lineno,
                )
            )
    return rules


# ---------------------------------------------------------------------------
# Folding and normalization
# ---------------------------------------------------------------------------


def fold_latin(text: str) -> str:
    """Fold a headword into the alphabet the TECkit maps are written in.

    Why: the maps spell long vowels with a circumflex (â) while the dataset
    uses macrons (ā), and the dataset mixes transliteration letters the maps
    never use (ḥ, ṣ, š, ä, ...). Macron -> circumflex keeps length information;
    everything else is reduced to its base letter via NFD so ḥ matches the
    map's h. Letters the maps do know (ȧ ḋ ḣ ṡ ṫ ż ʼ) stay untouched. Schwa is
    dropped because the Ethiopic map already encodes the epenthetic vowel as
    the bare (6th order) consonant.
    """
    text = unicodedata.normalize("NFC", text or "").lower()
    out: list[str] = []
    for ch in text:
        ch = _MACRON_TO_LENGTH.get(ch, ch)
        ch = _APOSTROPHES.get(ch, ch)
        ch = _SIMPLE_FOLD.get(ch, ch)
        if ch in _SCHWA:
            continue
        if ch in LATIN_ALPHABET:
            out.append(ch)
            continue
        # Unknown letter (ḥ, ṣ, ä, ...): strip its combining marks.
        out.append(
            "".join(
                c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)
            )
        )
    return "".join(out)


def normalize_ethiopic(text: str) -> str:
    """Canonical Ge'ez form for comparison.

    Why: existing fields mix precomposed syllables, a combining vowel-length
    mark (U+135E) that the TECkit map writes as a 3rd-order vowel, and stray
    Latin letters. Keep only Ethiopic-block characters and rewrite
    <first-order syllable> + U+135E as the long-vowel (3rd order) syllable so
    both spellings compare equal.
    """
    text = unicodedata.normalize("NFC", text or "")
    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if cp == _VOWEL_LENGTH_MARK and out:
            prev = ord(out[-1])
            if 0x1200 <= prev <= 0x1357 and (prev - 0x1200) % 8 == 0:
                out[-1] = chr(prev + 3)
            continue
        if 0x1200 <= cp <= 0x137F:
            out.append(ch)
    return "".join(out)


def normalize_arabic(text: str) -> str:
    """Canonical Arabic form for comparison.

    Why: the TECkit map emits fully vocalized Arabic (harakat, shadda, hamza
    seats) while the dataset stores unvocalized skeleton spellings. Drop marks
    and fold orthographic variants (alef forms, alef maksura, ta marbuta) so
    agreement is judged on consonants, not on vowelling style.
    """
    text = unicodedata.normalize("NFC", text or "")
    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if cp == _TATWEEL or unicodedata.category(ch).startswith("M"):
            continue
        if cp in _ALEF_FORMS:
            out.append("ا")
            continue
        if cp == 0x0649:  # alef maksura -> yeh
            out.append("ي")
            continue
        if cp == 0x0629:  # ta marbuta -> heh
            out.append("ه")
            continue
        if 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F or 0x08A0 <= cp <= 0x08FF:
            out.append(ch)
    return "".join(out)


_NORMALIZERS = {"geez": normalize_ethiopic, "arabic": normalize_arabic}


def _is_target_char(script: str, ch: str) -> bool:
    cp = ord(ch)
    if script == "geez":
        return 0x1200 <= cp <= 0x137F
    return 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F or 0x08A0 <= cp <= 0x08FF


# ---------------------------------------------------------------------------
# Unified mapping
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MappedForm:
    """A target-script spelling plus the resources that attest it."""

    text: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Transliteration:
    """Result of running one Latin word through one script's mapping."""

    text: str
    ok: bool  # every alphabetic character was covered
    misses: tuple[str, ...]


class ScriptMapping:
    """Latin -> {Ge'ez, Arabic} longest-match mapping with provenance."""

    def __init__(self, table: dict[str, dict[str, MappedForm]], max_key_len: int):
        self._table = table
        self._max_key_len = max_key_len

    def pair(self, latin: str, script: str) -> MappedForm | None:
        return self._table.get(latin, {}).get(script)

    def transliterate(self, word: str, script: str) -> Transliteration:
        """Greedily convert ``word`` with the longest matching key.

        Greedy longest match mirrors TECkit's own matching order, e.g. "ba"
        is በ (one rule) rather than ብ + አ.
        """
        folded = fold_latin(word)
        table = self._table
        out: list[str] = []
        misses: list[str] = []
        i = 0
        while i < len(folded):
            for size in range(min(self._max_key_len, len(folded) - i), 0, -1):
                form = table.get(folded[i : i + size], {}).get(script)
                if form is not None:
                    out.append(form.text)
                    i += size
                    break
            else:
                ch = folded[i]
                if ch.isalpha():
                    misses.append(ch)
                else:
                    out.append(ch)
                i += 1
        return Transliteration("".join(out), ok=not misses, misses=tuple(misses))

    def stats(self, samples: int = 20) -> dict:
        """Compact description of the mapping for the results file."""
        keys = sorted(self._table)
        with_geez = [k for k in keys if "geez" in self._table[k]]
        with_arabic = [k for k in keys if "arabic" in self._table[k]]
        both = [k for k in keys if len(self._table[k]) == 2]
        provenance: dict[str, Counter] = {s: Counter() for s in SCRIPTS}
        for forms in self._table.values():
            for script, form in forms.items():
                for src in form.sources:
                    provenance[script][src.split(":")[0]] += 1
        step = max(1, len(keys) // samples) if keys else 1
        sample_keys = keys[::step][:samples]
        return {
            "latin_keys": len(keys),
            "keys_with_geez": len(with_geez),
            "keys_with_arabic": len(with_arabic),
            "keys_with_both": len(both),
            "max_key_len": self._max_key_len,
            "provenance": {s: dict(sorted(provenance[s].items())) for s in SCRIPTS},
            "sample_pairs": [self._pair_summary(k) for k in sample_keys],
        }

    def _pair_summary(self, key: str) -> dict:
        forms = self._table[key]
        return {
            "latin": key,
            "geez": forms["geez"].text if "geez" in forms else None,
            "arabic": forms["arabic"].text if "arabic" in forms else None,
            "provenance": {s: list(forms[s].sources) for s in SCRIPTS if s in forms},
        }


def load_fidel_lexicon(path: str | Path) -> list[str]:
    """Load either lexicon shape - {word: frequency} or [word, ...].

    Frequencies are not needed for attestation, so both shapes reduce to the
    word list.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return list(data)
    if isinstance(data, list):
        return [w for w in data if isinstance(w, str)]
    raise ValueError(f"unexpected fidel lexicon shape in {path}: {type(data).__name__}")


def _attested_substrings(words: list[str], max_len: int) -> set[str]:
    """All substrings up to ``max_len`` of the lexicon words."""
    attested: set[str] = set()
    for word in words:
        for size in range(1, min(max_len, len(word)) + 1):
            for start in range(len(word) - size + 1):
                attested.add(word[start : start + size])
    return attested


def build_mapping(
    ethi_map: str | Path,
    arab_map: str | Path,
    harari_lexicon: list[str] | None = None,
    amharic_lexicon: list[str] | None = None,
) -> tuple[ScriptMapping, dict]:
    """Build Latin -> {Ge'ez, Arabic} from the four resources.

    Returns the mapping plus per-resource parse statistics, so the results
    file can show what was actually harvested from each file.
    """
    lexicon_words = {
        HARARI_LEXICON_NAME: harari_lexicon or [],
        AMHARIC_LEXICON_NAME: amharic_lexicon or [],
    }
    resources: dict[str, dict] = {}
    table: dict[str, dict[str, MappedForm]] = {}
    duplicates = 0

    parsed: dict[str, tuple[Path, str, list[TeckitRule]]] = {}
    for path, script in ((Path(ethi_map), "geez"), (Path(arab_map), "arabic")):
        parsed[script] = (path, path.name, parse_teckit_map(path))

    # Attestation is a substring test, so precompute each lexicon once with the
    # longest target the rules can produce (recomputing per rule would be
    # quadratic in the number of rules).
    max_geez_target = max(
        (
            len(normalize_ethiopic(r.right))
            for r in parsed["geez"][2]
            if r.direction in (">", "<>")
        ),
        default=0,
    )
    attested = {
        name: _attested_substrings(words, max_geez_target)
        for name, words in lexicon_words.items()
        if words
    }

    for script in SCRIPTS:
        _, source, rules = parsed[script]
        forward = [r for r in rules if r.direction in (">", "<>")]
        usable = 0
        for rule in forward:
            left = fold_latin(rule.left)
            if not left or any(ch not in LATIN_ALPHABET for ch in left):
                continue
            target = _NORMALIZERS[script](rule.right)
            if not target:
                continue
            sources = [f"{source}:{rule.line}"]
            if script == "geez":
                for name, words in attested.items():
                    if target in words:
                        sources.append(name)
            slot = table.setdefault(left, {})
            if script in slot:
                duplicates += 1
                continue
            slot[script] = MappedForm(target, tuple(sources))
            usable += 1
        resources[source] = {
            "rules_parsed": len(rules),
            "forward_rules": len(forward),
            "usable_rules": usable,
        }
    for name, words in lexicon_words.items():
        resources[name] = {"words": len(words)}

    max_key_len = max((len(k) for k in table), default=0)
    return ScriptMapping(table, max_key_len), {
        "resources": resources,
        "duplicate_rules_skipped": duplicates,
    }


# ---------------------------------------------------------------------------
# Dataset alignment
# ---------------------------------------------------------------------------


def _strip_initial_vowel(geez: str) -> str:
    """Drop one word-initial glottal vowel carrier (አ/ዐ series).

    Why: several dataset sources omit the carrier fidel of a word-initial
    vowel ("ab" stored as ብ instead of አብ). This lenient comparison measures
    agreement modulo that one convention without weakening the strict number.
    """
    if geez and any(start <= ord(geez[0]) <= start + 7 for start in _GLOTTAL_ROWS):
        return geez[1:]
    return geez


def _source_label(entry: dict) -> str:
    src = entry.get("source") or {}
    return (src.get("label") or src.get("method") or "")[:60]


def align_entries(
    entries: list[dict],
    mapping: ScriptMapping,
    *,
    max_examples: int = 100,
    harari_lexicon: list[str] | None = None,
) -> dict:
    """Check every entry's existing Ge'ez/Arabic fields against the mapping.

    Each entry gets one verdict per script: agree, conflict, missing existing
    script, or not comparable (no full Latin transliteration). Conflict
    examples are capped so the result file stays reviewable.
    """
    lexicon_words = set(harari_lexicon or [])
    stats: dict[str, Counter] = {s: Counter() for s in SCRIPTS}
    by_source: dict[str, dict[str, Counter]] = {s: {} for s in SCRIPTS}
    examples: dict[str, list[dict]] = {s: [] for s in SCRIPTS}
    no_mapping_reasons: dict[str, Counter] = {s: Counter() for s in SCRIPTS}

    for entry in entries:
        headword = entry.get("headword") or ""
        for script in SCRIPTS:
            st = stats[script]
            st["entries"] += 1
            raw = entry.get(SCRIPT_FIELDS[script]) or ""
            existing = _NORMALIZERS[script](raw)

            if raw and not existing:
                st["existing_unusable"] += 1
            if existing and any(
                ch.isalpha() and not _is_target_char(script, ch) for ch in raw
            ):
                st["existing_mixed_script"] += 1

            result = mapping.transliterate(headword, script)
            mapped = _NORMALIZERS[script](result.text) if result.ok else ""
            if result.ok:
                st["full_mapping"] += 1

            if not existing:
                st["missing_existing"] += 1
                if mapped:
                    st["mapped_but_existing_missing"] += 1
                continue
            st["with_existing"] += 1
            if not mapped:
                st["no_mapping"] += 1
                if any(_is_target_char(script, ch) for ch in headword):
                    no_mapping_reasons[script]["headword_in_target_script"] += 1
                elif result.misses:
                    no_mapping_reasons[script][f"unmapped_letter:{result.misses[0]}"] += 1
                else:
                    no_mapping_reasons[script]["empty_headword"] += 1
                continue

            st["entries_checked"] += 1
            if mapped in lexicon_words:
                st["mapped_word_in_harari_lexicon"] += 1
            label = _source_label(entry)
            src = by_source[script].setdefault(
                label, Counter({"checked": 0, "agree": 0, "conflict": 0})
            )
            src["checked"] += 1
            if existing == mapped:
                st["agree"] += 1
                src["agree"] += 1
            elif script == "geez" and _strip_initial_vowel(existing) == _strip_initial_vowel(mapped):
                st["agree_ignoring_initial_vowel"] += 1
                src["conflict"] += 1
            else:
                st["conflict"] += 1
                src["conflict"] += 1
                if len(examples[script]) < max_examples:
                    examples[script].append(
                        {
                            "id": entry.get("id"),
                            "headword": entry.get("headword"),
                            "existing": existing,
                            "mapped": mapped,
                            "source": label,
                        }
                    )

    summary: dict[str, dict] = {}
    for script in SCRIPTS:
        st = stats[script]
        checked = st["entries_checked"]
        # Long-tail source labels are noisy (some are whole definitions), so
        # only sources with enough comparable entries are listed individually.
        kept: dict[str, dict] = {}
        other = Counter({"checked": 0, "agree": 0, "conflict": 0})
        for label, counts in sorted(by_source[script].items()):
            if counts["checked"] >= MIN_SOURCE_ENTRIES:
                kept[label] = dict(counts)
            else:
                other.update(counts)
        if other["checked"]:
            kept["(other sources)"] = dict(other)
        summary[script] = {
            "entries": st["entries"],
            "entries_with_existing": st["with_existing"],
            "entries_missing_existing": st["missing_existing"],
            "existing_unusable": st["existing_unusable"],
            "existing_mixed_script": st["existing_mixed_script"],
            "entries_with_full_mapping": st["full_mapping"],
            "entries_checked": checked,
            "agree": st["agree"],
            "conflict": st["conflict"],
            "agree_ignoring_initial_vowel": st["agree_ignoring_initial_vowel"],
            "agree_rate": round(st["agree"] / checked, 4) if checked else None,
            "no_mapping": st["no_mapping"],
            "no_mapping_reasons": dict(no_mapping_reasons[script].most_common(10)),
            "mapped_but_existing_missing": st["mapped_but_existing_missing"],
            "mapped_word_in_harari_lexicon": st["mapped_word_in_harari_lexicon"],
            "by_source": kept,
        }
    return {"scripts": summary, "conflicts": examples}


def build_report(
    entries: list[dict],
    mapping: ScriptMapping,
    mapping_meta: dict,
    dataset_path: str | Path,
    *,
    max_examples: int = 100,
    harari_lexicon: list[str] | None = None,
) -> dict:
    """Assemble the full script_alignment.json payload."""
    stats = mapping.stats()
    stats.update(mapping_meta)
    aligned = align_entries(
        entries, mapping, max_examples=max_examples, harari_lexicon=harari_lexicon
    )
    notes = [
        "mapping pairs come only from the TECkit maps; the fidel lexicons attest Ge'ez targets, they never invent Latin keys",
        "existing fields are compared after canonicalization: Ethiopic vowel-length marks are rewritten as 3rd-order syllables, Latin letters inside the field are ignored, Arabic marks and orthographic variants are folded",
        "agree_ignoring_initial_vowel counts strict conflicts that disappear when one word-initial glottal carrier (አ/ዐ series) is dropped from both sides",
    ]
    arab = aligned["scripts"]["arabic"]
    if arab["entries_checked"] == 0:
        notes.append(
            "Arabic could not be checked: enabling_har-latn2arab.map is truncated after its consonant-cluster section and defines no single-letter rules, so no headword gets a full Arabic transliteration"
        )
    elif arab["agree"] == 0:
        notes.append(
            f"Arabic is only mappable for {arab['entries_with_full_mapping']} entries (the map has no single-letter rules) and none of the {arab['entries_checked']} comparable ones agreed"
        )
    if aligned["scripts"]["geez"]["no_mapping_reasons"].get("headword_in_target_script"):
        notes.append(
            "most unmatched Ge'ez entries have headwords already written in Ethiopic script, so a Latin mapping cannot apply to them"
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": str(dataset_path),
        "entries_total": len(entries),
        "mapping": stats,
        "scripts": aligned["scripts"],
        "conflicts": aligned["conflicts"],
        "notes": notes,
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """Run the alignment on the real dataset and write the results file."""
    parser = argparse.ArgumentParser(prog="harari_ctx.scripts")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--external", default=str(DEFAULT_EXTERNAL))
    parser.add_argument("--out", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--max-examples", type=int, default=100)
    args = parser.parse_args(argv)

    external = Path(args.external)
    entries = load_dataset(args.dataset)
    harari = load_fidel_lexicon(external / "corpus" / HARARI_LEXICON_NAME)
    amharic = load_fidel_lexicon(external / "corpus" / AMHARIC_LEXICON_NAME)
    mapping, meta = build_mapping(
        external / "github" / ETHI_MAP_NAME,
        external / "github" / ARAB_MAP_NAME,
        harari,
        amharic,
    )
    report = build_report(
        entries,
        mapping,
        meta,
        args.dataset,
        max_examples=args.max_examples,
        harari_lexicon=harari,
    )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"entries={report['entries_total']:,}")
    m = report["mapping"]
    print(
        f"mapping: latin_keys={m['latin_keys']} geez={m['keys_with_geez']} "
        f"arabic={m['keys_with_arabic']} both={m['keys_with_both']}"
    )
    for script in SCRIPTS:
        s = report["scripts"][script]
        rate = "-" if s["agree_rate"] is None else f"{s['agree_rate']:.1%}"
        print(
            f"{script}: checked={s['entries_checked']:,} agree={s['agree']:,} "
            f"conflict={s['conflict']:,} missing={s['entries_missing_existing']:,} "
            f"agree_rate={rate}"
        )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
