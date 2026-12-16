"""Heuristic language and script-style tags for the sentence-pair corpus.

Why this module exists: the sentence pairs mix sources and conventions -
Amharic, Oromo and English translations, Latin transliterations of Harari with
or without academic diacritics, and occasional Arabic-script material.  An
untagged split silently mixes them, so every pair gets a *heuristic* target
language and a Harari script style.  A tag is evidence with a confidence, not a
certainty; ``evidence`` always says which cue fired.

Rules (documented again in ``docs/sent_tags.md``):

* script first: Arabic-script text -> ``ar``; Ethiopic -> Amharic unless the
  token share of Harari fidel/suffixes is high (then ``other``, i.e. Harari);
  Latin -> a function-word profile for English, German and Oromo.
* mixed Ethiopic+Latin text stays ``other`` unless one script clearly
  dominates (>= 3x the other), because a balanced mix is not one language.
* the Harari side's style is ``fidel``, ``latin_plain``, ``latin_academic``
  (diacritic letters or macrons), ``arabic`` or ``mixed``.

The module is stdlib-only and deterministic.  ``python -m harari_ctx.langtag``
tags the pairs, rebuilds ``data/mt_sent`` with the existing splitter and writes
the tag report.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_PAIRS = ROOT / "results" / "sentence_pairs.jsonl"
DEFAULT_TAGGED = ROOT / "results" / "sentence_pairs_tagged.jsonl"
DEFAULT_SPLITS = ROOT / "data" / "mt_sent"
DEFAULT_REPORT = ROOT / "results" / "sent_tags_report.json"

LANGUAGES = ("en", "am", "om", "de", "ar", "other", "unknown")
SCRIPT_STYLES = ("fidel", "latin_plain", "latin_academic", "arabic", "mixed")
SUPPORTED = frozenset({"am", "en", "om"})

# ---------------------------------------------------------------------------
# Script detection
# ---------------------------------------------------------------------------
# Same broad ranges the sentence splitter uses, so the two modules agree about
# what counts as Ethiopic text.
_ETHIOPIC = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]")
_LATIN = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]")
_ARABIC = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]"
)

# Academic Latin Harari marks: underdotted/underlined consonants, carons,
# macrons and the phonetic letters Leslau and Wagner use.
_ACADEMIC_CHARS = frozenset(
    "ḥṭṣḫǧščḍẓġḇḏḵṗṯẖāēīōūâêîôûəɛʾʿχ"
)


def _script_counts(text: str) -> dict[str, int]:
    return {
        "ethiopic": len(_ETHIOPIC.findall(text)),
        "latin": len(_LATIN.findall(text)),
        "arabic": len(_ARABIC.findall(text)),
    }


def _has_academic_mark(text: str) -> bool:
    """True for precomposed academic letters or combining macrons."""
    if any(ch in _ACADEMIC_CHARS for ch in text):
        return True
    decomposed = unicodedata.normalize("NFD", text)
    return "\u0304" in decomposed  # combining macron


def harari_script_style(text: str) -> str:
    """Dominant writing style of a Harari-side string.

    ``mixed`` is also the fallback for text with no recognised letters: it
    claims nothing about a script that is not there.
    """
    counts = _script_counts(text or "")
    ethiopic = counts["ethiopic"]
    latin = counts["latin"]
    arabic = counts["arabic"]
    present = [name for name, value in counts.items() if value]

    if not present:
        return "mixed"
    if len(present) > 1:
        return "mixed"
    if ethiopic:
        return "fidel"
    if arabic:
        return "arabic"
    return "latin_academic" if _has_academic_mark(text) else "latin_plain"


# ---------------------------------------------------------------------------
# Harari-lexicon proxy for Ethiopic text
# ---------------------------------------------------------------------------
# A compact marker set, not a full lexicon: Harari writes fidel Amharic rarely
# uses (ኸ ጨ ዺ ኀ ...) and has characteristic verb endings.  The share is only a
# screening heuristic; a real lexicon lookup would need the dataset.
_HARARI_FIDEL = frozenset("ኸጨዺዻዼጘጙኀ")
_HARARI_SUFFIXES = ("ዛል", "ኩት", "ኩሙት", "ዞ", "ኺ", "ኸ", "ኹ", "ኻ", "ኽ", "ኾ")
_HARARI_SHARE_THRESHOLD = 0.5


def harari_lexicon_share(text: str) -> float:
    """Fraction of Ethiopic tokens that look Harari by fidel or suffix.

    This is a *proxy*: it recognises markers, so it can miss Harari written
    with plain Amharic fidel and can over-count an Amharic token that happens to
    contain ጨ.  It is used only to avoid calling clearly Harari text Amharic.
    """
    tokens = [token for token in (text or "").split() if _ETHIOPIC.search(token)]
    if not tokens:
        return 0.0
    hits = 0
    for token in tokens:
        if any(ch in _HARARI_FIDEL for ch in token) or token.endswith(_HARARI_SUFFIXES):
            hits += 1
    return hits / len(tokens)


# ---------------------------------------------------------------------------
# Latin-script language profiles
# ---------------------------------------------------------------------------
# Function words, not content words, carry the signal.  A word listed in more
# than one profile (e.g. German "was" and English "was") gets fractional weight
# so one ambiguous token cannot decide the language.
_EN_WORDS = frozenset(
    "the and of to is are was were that it for with as on be this by at from or "
    "not have has had but they you we he she his her their our your my me him "
    "them us i do does did can will would should could there here what who when "
    "where why how if then than so no yes all one two very more most some any "
    "out up down about into over after before because just like know think want "
    "go get make say see am an these those shall may man in a".split()
)
_DE_WORDS = frozenset(
    "der die das und ist nicht ein eine einen einem einer zu mit von den dem des "
    "sich auf für als wird sind im er sie es hat haben werden aus bei nach wie "
    "über durch oder aber nur noch ich du wir ihr mein dein sein ihre war wurde "
    "zum zur am kann muss soll will dass wenn auch um da hier dort mehr sehr man "
    "ja nein keine kein was in an am so".split()
)
_OM_WORDS = frozenset(
    "fi kan akka waan hin jira yoo isa isheen isaan ani nuti isin kana sana koo "
    "kee isaa ishii tti dhaan dha jedhe jette ture turte egaa garuu amma bara "
    "nama mana hojii guddaa xixiqqaa gaarii badaa dhufe deeme argame qaba qabna "
    "jirti jirtu jirtii malee osoo hamma inni nu kootu keessan isaanii kanaaf "
    "sanaaf irra keessa gubbaa jala dura booda waliin bira wal itti tan yeroo "
    "warra bakka harka godhe abbaa qabu guyyaa gosa afaan tokko aadaa irraa "
    "meeshaa dhabuu magaalaa gama keessaa faayidaa karaa dhalaa hedduu mataa "
    "huccuu walaloo haala baasuu fuula baase bishaan godhu qabeenya yaada as "
    "e haa of make if danda'e eeggatte eege beeki dhiibaa dhiibuu rakkisuu "
    "iddoof boonaa atan tuuliin walitti".split()
)


def _word_languages() -> dict[str, frozenset[str]]:
    table: dict[str, set[str]] = defaultdict(set)
    for name, words in (("en", _EN_WORDS), ("de", _DE_WORDS), ("om", _OM_WORDS)):
        for word in words:
            table[word].add(name)
    return {word: frozenset(langs) for word, langs in table.items()}


_WORD_LANGS = _word_languages()


def _latin_tokens(text: str) -> list[str]:
    """Lowercase, accent-folded word tokens (apostrophe kept inside a word)."""
    decomposed = unicodedata.normalize("NFD", text or "")
    folded = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    folded = unicodedata.normalize("NFC", folded).casefold()
    return re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", folded)


def _orthographic_cues(text: str) -> dict[str, float]:
    """Weak spelling cues: Oromo doubled vowels/digraphs, German umlauts."""
    lowered = (text or "").casefold()
    return {
        "om": min(
            3.0,
            len(re.findall(r"dh|ny|ph", lowered))
            + 0.5 * len(re.findall(r"aa|ii|uu", lowered))
            + 0.25 * len(re.findall(r"ee|oo", lowered))
            + 0.5 * len(re.findall(r"\bq|\bx", lowered)),
        ),
        "de": min(
            3.0,
            len(re.findall(r"[äöüß]", lowered))
            + 0.5 * len(re.findall(r"sch", lowered))
            + 0.5 * len(re.findall(r"(?:ung|keit|heit)\b", lowered)),
        ),
        "en": min(3.0, 0.3 * len(re.findall(r"th|wh", lowered))),
    }


def _latin_lang(text: str) -> dict:
    tokens = _latin_tokens(text)
    if not tokens:
        return {"lang": "unknown", "confidence": 0.0, "evidence": ["no Latin letters"]}

    scores = {"en": 0.0, "de": 0.0, "om": 0.0}
    hits: dict[str, list[str]] = {"en": [], "de": [], "om": []}
    for token in tokens:
        langs = _WORD_LANGS.get(token)
        if not langs:
            continue
        weight = 1.0 / len(langs)
        for name in langs:
            scores[name] += weight
            hits[name].append(token)

    cues = _orthographic_cues(text)
    for name in scores:
        scores[name] += 0.25 * cues[name]

    length = math.sqrt(len(tokens))
    normalised = {name: value / length for name, value in scores.items()}
    best = max(normalised, key=normalised.get)
    best_score = normalised[best]
    evidence = [f"{best} profile {best_score:.2f} over {len(tokens)} tokens"]
    if hits[best]:
        evidence.append("function words: " + " ".join(hits[best][:8]))
    if cues[best]:
        evidence.append(f"spelling cues {cues[best]:.2f}")

    if best_score < 0.55:
        return {
            "lang": "unknown",
            "confidence": round(min(best_score, 0.5), 3),
            "evidence": ["no language profile reached 0.55", *evidence],
        }
    # Confidence grows with score; a single function word is weak evidence.
    confidence = min(0.95, 0.35 + 0.35 * best_score)
    return {"lang": best, "confidence": round(confidence, 3), "evidence": evidence}


# ---------------------------------------------------------------------------
# Public taggers
# ---------------------------------------------------------------------------

def target_lang(text: str) -> dict:
    """Heuristic language of the translation side of a pair.

    Returns ``{lang, confidence, evidence}`` with lang in en/am/om/de/ar/other/
    unknown.  ``other`` means the text is recognisably not one of the named
    targets (e.g. balanced mixed script, or Harari itself); ``unknown`` means
    the heuristics found no usable evidence.
    """
    text = text or ""
    counts = _script_counts(text)
    ethiopic = counts["ethiopic"]
    latin = counts["latin"]
    arabic = counts["arabic"]
    total = ethiopic + latin + arabic
    if total == 0:
        return {"lang": "unknown", "confidence": 0.0, "evidence": ["no recognised letters"]}

    if arabic and arabic >= max(ethiopic, latin):
        return {
            "lang": "ar",
            "confidence": 0.9 if arabic == total else 0.7,
            "evidence": [f"Arabic script {arabic}/{total} letters"],
        }

    if ethiopic and latin:
        if ethiopic >= 3 * latin:
            share = harari_lexicon_share(text)
            if share >= _HARARI_SHARE_THRESHOLD:
                return {
                    "lang": "other",
                    "confidence": 0.6,
                    "evidence": [
                        f"Ethiopic dominates mixed text {ethiopic}:{latin}",
                        f"Harari marker share {share:.2f}",
                    ],
                }
            return {
                "lang": "am",
                "confidence": 0.65,
                "evidence": [f"Ethiopic dominates mixed text {ethiopic}:{latin}"],
            }
        if latin >= 3 * ethiopic:
            result = _latin_lang(text)
            result["evidence"] = [
                f"Latin dominates mixed text {latin}:{ethiopic}",
                *result["evidence"],
            ]
            result["confidence"] = round(result["confidence"] * 0.85, 3)
            return result
        return {
            "lang": "other",
            "confidence": 0.5,
            "evidence": [f"balanced Ethiopic+Latin mix {ethiopic}:{latin}"],
        }

    if ethiopic:
        share = harari_lexicon_share(text)
        if share >= _HARARI_SHARE_THRESHOLD:
            return {
                "lang": "other",
                "confidence": 0.6,
                "evidence": [
                    "Ethiopic script",
                    f"Harari marker share {share:.2f} >= {_HARARI_SHARE_THRESHOLD}",
                ],
            }
        return {
            "lang": "am",
            "confidence": 0.8 if share == 0 else 0.7,
            "evidence": ["Ethiopic script", f"Harari marker share {share:.2f}"],
        }

    if latin:
        return _latin_lang(text)

    return {
        "lang": "ar" if arabic else "unknown",
        "confidence": 0.5,
        "evidence": [f"only {counts} letters"],
    }


def tag_row(row: dict) -> dict:
    """Return a copy of a pair with the three tag fields added."""
    target = target_lang(row.get("parallel", ""))
    tagged = dict(row)
    tagged["target_lang"] = target["lang"]
    tagged["target_lang_confidence"] = target["confidence"]
    tagged["harari_script_style"] = harari_script_style(row.get("harari", ""))
    return tagged


def tag_rows(rows: list[dict]) -> list[dict]:
    return [tag_row(row) for row in rows]


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------

def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _counts(rows: list[dict], field: str) -> dict:
    return dict(sorted(Counter(row.get(field, "") for row in rows).items()))


def _cross_tab(rows: list[dict], left: str, right: str) -> dict:
    table: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        table[row.get(left, "")][row.get(right, "")] += 1
    return {
        key: dict(sorted(value.items()))
        for key, value in sorted(table.items())
    }


def _tag_summary(rows: list[dict]) -> dict:
    """Per-split tag breakdowns: one language row, one style row, one cross-tab."""
    return {
        "by_target_lang": _counts(rows, "target_lang"),
        "by_script_style": _counts(rows, "harari_script_style"),
        "cross_tab": _cross_tab(rows, "target_lang", "harari_script_style"),
        "by_target_lang_confidence": dict(
            sorted(
                Counter(
                    f"{row.get('target_lang', '')}:{_confidence_bucket(row.get('target_lang_confidence', 0))}"
                    for row in rows
                ).items()
            )
        ),
    }


def _confidence_bucket(value) -> str:
    value = float(value or 0)
    if value >= 0.8:
        return "high"
    if value >= 0.55:
        return "medium"
    if value > 0:
        return "low"
    return "none"


# ---------------------------------------------------------------------------
# Split rebuild (delegates every core rule to scripts/mt/prepare_sent_data.py)
# ---------------------------------------------------------------------------

def _load_splitter():
    scripts = ROOT / "scripts" / "mt"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import prepare_sent_data  # noqa: PLC0415  (path set above)

    return prepare_sent_data


def _pipeline_rows(psd, rows: list[dict], min_tokens: int, max_tokens: int) -> list[dict]:
    """Replay the splitter's filters with its own functions (no new rules)."""
    confident, _ = psd.filter_confidence(rows)
    in_range, _ = psd.filter_length(confident, min_tokens, max_tokens)
    deduped = psd.dedupe_rows(in_range)
    return psd.drop_containment(deduped)


def rebuild_splits(
    tagged_path: Path = DEFAULT_TAGGED,
    out_dir: Path = DEFAULT_SPLITS,
    min_tokens: int = 2,
    max_tokens: int = 40,
    seed: int = 1729,
) -> dict:
    """Run the existing splitter on the tagged pairs and add tag breakdowns.

    Membership is deliberately unchanged: the tags are extra fields, and the
    splitter still filters and groups exactly as before.  The only tag-driven
    numbers in the manifest are counterfactuals under ``tag_filter``; no row is
    actually dropped because of a tag.
    """
    psd = _load_splitter()
    rows = load_jsonl(Path(tagged_path))

    # Same call, same rules, same seed: this rewrites the split files and the
    # ordinary manifest fields.
    manifest = psd.build(Path(tagged_path), Path(out_dir), min_tokens, max_tokens, seed)

    kept = _pipeline_rows(psd, rows, min_tokens, max_tokens)
    splits, _ = psd.assign_splits(kept, seed)

    for name in ("train", "dev", "eval"):
        manifest["splits"][name]["tags"] = _tag_summary(splits[name])
    manifest["totals"]["tags"] = _tag_summary(kept)

    # Counterfactuals only: what a tag-driven filter *would* remove.  Nothing
    # here changes the split membership above.
    mismatched = [
        row for row in kept
        if row.get("target_lang") in SUPPORTED and row.get("target_lang") != row.get("lang")
    ]
    unclassified = [
        row for row in kept if row.get("target_lang") not in SUPPORTED
    ]
    manifest["tag_filter"] = {
        "applied": False,
        "rows_changed_split": 0,
        "why": (
            "Tagging is additive.  The original lang label still drives the "
            "direction file and the group split, so membership is byte-identical "
            "to the untagged build; mismatches are reported for review instead."
        ),
        "counterfactual_drop_target_lang_mismatch": {
            "rows": len(mismatched),
            "by_target_lang": dict(sorted(Counter(row["target_lang"] for row in mismatched).items())),
            "examples": [
                {
                    "source_file": row.get("source_file", ""),
                    "locator": row.get("locator", ""),
                    "lang": row.get("lang", ""),
                    "target_lang": row.get("target_lang", ""),
                    "confidence": row.get("target_lang_confidence", 0),
                    "parallel": row.get("parallel", "")[:160],
                }
                for row in mismatched[:15]
            ],
        },
        "counterfactual_drop_unclassified_target": {
            "rows": len(unclassified),
            "by_target_lang": dict(sorted(Counter(row["target_lang"] for row in unclassified).items())),
        },
    }

    (Path(out_dir) / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _example(row: dict) -> dict:
    return {
        "source_file": row.get("source_file", ""),
        "locator": row.get("locator", ""),
        "lang": row.get("lang", ""),
        "target_lang": row.get("target_lang", ""),
        "target_lang_confidence": row.get("target_lang_confidence", 0),
        "harari_script_style": row.get("harari_script_style", ""),
        "parallel": row.get("parallel", "")[:200],
        "harari": row.get("harari", "")[:120],
    }


def build_report(rows: list[dict], limit: int = 25) -> dict:
    """Distributions, cross-tab and review flags over the tagged pairs."""
    disagreements = [
        row for row in rows
        if row.get("lang") in SUPPORTED
        and row.get("target_lang") in SUPPORTED
        and row.get("target_lang") != row.get("lang")
    ]
    strong = [
        row for row in disagreements
        if float(row.get("target_lang_confidence") or 0) >= 0.6
    ]
    pair_counts = Counter(
        f"{row.get('lang')}->{row.get('target_lang')}" for row in disagreements
    )
    examples = defaultdict(list)
    for row in strong:
        key = f"{row.get('lang')}->{row.get('target_lang')}"
        if len(examples[key]) < 3:
            examples[key].append(_example(row))

    return {
        "generated_by": "harari_ctx.langtag",
        "source": str(DEFAULT_TAGGED.relative_to(ROOT)),
        "rows": len(rows),
        "by_target_lang": _counts(rows, "target_lang"),
        "by_target_lang_confidence": dict(
            sorted(Counter(_confidence_bucket(row.get("target_lang_confidence", 0)) for row in rows).items())
        ),
        "by_harari_script_style": _counts(rows, "harari_script_style"),
        "cross_tab_target_lang_x_script_style": _cross_tab(rows, "target_lang", "harari_script_style"),
        "by_source_lang_label": _counts(rows, "lang"),
        "source_label_vs_target_lang": _cross_tab(rows, "lang", "target_lang"),
        "german_oromo": {
            "de": sum(1 for row in rows if row.get("target_lang") == "de"),
            "om": sum(1 for row in rows if row.get("target_lang") == "om"),
            "note": "counts over all pairs; the split keeps only am/en/om directions",
        },
        "label_disagreements": {
            "rows": len(disagreements),
            "confidence_at_least_0_6": len(strong),
            "confidence_at_least_0_75": sum(
                1 for row in disagreements
                if float(row.get("target_lang_confidence") or 0) >= 0.75
            ),
            "by_pair": dict(sorted(pair_counts.items())),
        },
        "suspected_mislabels": {
            "note": (
                "A disagreement is a review flag, not proof: the original lang "
                "label may describe a bilingual source.  Examples are shown for "
                "confidence >= 0.6; 0.6-0.75 is a review flag, not proof."
            ),
            "examples": dict(sorted(examples.items())),
        },
        "limits": [
            "Tags are heuristics with confidence values, never certainties.",
            "Oromo and English share Latin script; short glosses often stay unknown.",
            "The Harari-lexicon share is a marker proxy, not a full lexicon lookup.",
            "Mixed Ethiopic+Latin text is tagged other unless one script dominates 3:1.",
        ],
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def run_all(
    pairs_path: Path = DEFAULT_PAIRS,
    tagged_path: Path = DEFAULT_TAGGED,
    out_dir: Path = DEFAULT_SPLITS,
    report_path: Path = DEFAULT_REPORT,
    min_tokens: int = 2,
    max_tokens: int = 40,
    seed: int = 1729,
) -> dict:
    rows = load_jsonl(Path(pairs_path))
    tagged = tag_rows(rows)
    write_jsonl(Path(tagged_path), tagged)
    manifest = rebuild_splits(Path(tagged_path), Path(out_dir), min_tokens, max_tokens, seed)
    report = build_report(tagged)
    Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(report_path).write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"manifest": manifest, "report": report}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tag sentence pairs by target language and script style.")
    parser.add_argument("--pairs", type=Path, default=DEFAULT_PAIRS)
    parser.add_argument("--tagged", type=Path, default=DEFAULT_TAGGED)
    parser.add_argument("--out", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--min-tokens", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=40)
    parser.add_argument("--seed", type=int, default=1729)
    args = parser.parse_args(argv)

    result = run_all(
        args.pairs, args.tagged, args.out, args.report,
        args.min_tokens, args.max_tokens, args.seed,
    )
    manifest = result["manifest"]
    langs = result["report"]["by_target_lang"]
    print(
        f"tagged {result['report']['rows']} pairs; "
        f"languages {', '.join(f'{k} {v}' for k, v in langs.items())}; "
        f"splits {manifest['totals']['rows']} rows, "
        f"leak check {'passed' if manifest['leak_check']['passed'] else 'FAILED'}",
        file=sys.stderr,
    )
    return 0 if manifest["leak_check"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
