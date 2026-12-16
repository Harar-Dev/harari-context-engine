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
import hashlib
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
DEFAULT_TAGGED_V2 = ROOT / "results" / "sentence_pairs_tagged_v2.jsonl"
DEFAULT_SPLITS = ROOT / "data" / "mt_sent"
DEFAULT_REPORT = ROOT / "results" / "sent_tags_report.json"
DEFAULT_REPORT_V2 = ROOT / "results" / "sent_tags_report_v2.json"

# Read-only external lexicons.  The path is an input, not something this repo
# owns; callers can override it and the loader degrades to whatever is present.
DEFAULT_LEXICON_DIR = Path("/home/hash/projects/harari/external_sources/corpus")
DEFAULT_LEXICON_V1 = ROOT / "results" / "lexicon_v1.json"

# Lexicon-overlap decision rule.  A share is the fraction of tokens matched by
# a language's lexicon (shared tokens are split fractionally).  A language wins
# only with both a real share and a clear lead, so one ambiguous gloss cannot
# decide a tag.  The values are calibrated in docs/sent_tags.md.
LEXICON_MIN_SHARE = 0.5
LEXICON_MARGIN = 0.2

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
# Lexicon-overlap classifier (second pass)
# ---------------------------------------------------------------------------
# Why: the script/function-word rules above are strong on running text but a
# one-word gloss ("furmaata", "አዞ") often has no function word and no spelling
# cue, so 27% of pairs stayed unknown.  The project already has lexicons; a
# token that is attested for exactly one language is much better evidence than
# guessing from the source label.
#
# A token attested in several lexicons gets fractional weight (1/n), the same
# idea the Latin profiles use.  A language wins only when its share reaches
# ``LEXICON_MIN_SHARE`` and leads the runner-up by ``LEXICON_MARGIN``;
# otherwise the honest answer is still ``unknown`` - never a majority vote.

#: Lexicon language name -> target_lang tag.  ``other`` is Harari itself, the
#: same convention pass 1 uses for a text that is not one of the named targets.
LEXICON_TAGS = {"harari": "other", "amharic": "am", "oromo": "om", "english": "en"}

#: ``{language: {"latin": frozenset, "ethiopic": frozenset}}``.
Lexicons = dict[str, dict[str, frozenset[str]]]


_ETHIOPIC_RUN = re.compile(r"[\u1200-\u139F\u2D80-\u2DDF\uAB00-\uAB2F]+")


def _ethiopic_tokens(text: str) -> list[str]:
    """Ethiopic letter runs only, so punctuation never joins a word."""
    return _ETHIOPIC_RUN.findall(text or "")


def _lexicon_tokens(text: str) -> list[str]:
    """Latin + Ethiopic word tokens, with apostrophe glyphs unified."""
    latin = [token.replace("’", "'") for token in _latin_tokens(text)]
    return latin + _ethiopic_tokens(text)


def _token_membership(lexicons: Lexicons) -> dict[str, frozenset[str]]:
    """One lookup from a token to every language whose lexicon attests it."""
    table: dict[str, set[str]] = defaultdict(set)
    for language, scripts in lexicons.items():
        for forms in scripts.values():
            for token in forms:
                table[token].add(language)
    return {token: frozenset(languages) for token, languages in table.items()}


_MEMBERSHIP_CACHE: dict[int, tuple[Lexicons, dict[str, frozenset[str]]]] = {}


def _membership_for(lexicons: Lexicons) -> dict[str, frozenset[str]]:
    """Cached membership table; calibration calls this tens of thousands of times."""
    cached = _MEMBERSHIP_CACHE.get(id(lexicons))
    if cached is not None and cached[0] is lexicons:
        return cached[1]
    membership = _token_membership(lexicons)
    _MEMBERSHIP_CACHE[id(lexicons)] = (lexicons, membership)
    return membership


def lexicon_shares(text: str, lexicons: Lexicons) -> dict[str, float]:
    """Per-language share of ``text`` tokens attested in that lexicon.

    The denominator is every word token, including tokens no lexicon knows:
    a short gloss with one hit and three misses is weaker evidence than a
    one-word gloss that hits, and the share says so.
    """
    tokens = _lexicon_tokens(text)
    if not tokens:
        return {}
    membership = _membership_for(lexicons)
    scores: Counter = Counter()
    for token in tokens:
        languages = membership.get(token)
        if not languages:
            continue
        weight = 1.0 / len(languages)
        for language in languages:
            scores[language] += weight
    return {language: score / len(tokens) for language, score in scores.items()}


def lexicon_target_lang(
    text: str,
    lexicons: Lexicons,
    min_share: float = LEXICON_MIN_SHARE,
    margin: float = LEXICON_MARGIN,
) -> dict:
    """Lexicon-only language tag with an explicit abstention.

    Returns ``{lang, confidence, evidence, shares}``.  ``lang`` is a
    target_lang code (am/en/om/other) or ``unknown`` when the best language
    misses the minimum share or the margin over the runner-up.
    """
    shares = lexicon_shares(text, lexicons)
    ranked = sorted(shares.items(), key=lambda item: (-item[1], item[0]))
    best, best_share = ranked[0] if ranked else ("", 0.0)
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    evidence = [
        "lexicon shares "
        + ", ".join(f"{language} {value:.2f}" for language, value in ranked[:4])
        if ranked
        else "no lexicon tokens",
        f"best {best or 'none'} {best_share:.2f}, runner-up {runner_up:.2f}",
        f"need share >= {min_share:.2f} and margin >= {margin:.2f}",
    ]
    if best and best_share >= min_share and best_share - runner_up >= margin:
        return {
            "lang": LEXICON_TAGS[best],
            "confidence": round(min(0.95, best_share), 3),
            "evidence": evidence,
            "shares": {key: round(value, 3) for key, value in ranked},
        }
    return {
        "lang": "unknown",
        "confidence": 0.0,
        "evidence": ["no lexicon language cleared the margin", *evidence],
        "shares": {key: round(value, 3) for key, value in ranked},
    }


def _load_word_list(path: Path) -> list[str]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_lexicons(
    lexicon_dir: Path = DEFAULT_LEXICON_DIR,
    lexicon_v1: Path = DEFAULT_LEXICON_V1,
) -> tuple[Lexicons, dict]:
    """Build the four lexicons from the project's read-only files.

    Harari Latin evidence comes from ``results/lexicon_v1.json`` only.
    ``harari_latin_lexicon.json`` was inspected but is mostly English
    headwords (about, abstract, accent, ...); using it wholesale made English
    phrases look Harari (English calibration fell from 0.96 to 0.64
    agreement-when-fired), so it is deliberately not loaded.
    """
    directory = Path(lexicon_dir)
    languages: dict[str, dict[str, set[str]]] = {
        language: {"latin": set(), "ethiopic": set()}
        for language in LEXICON_TAGS
    }
    provenance: list[dict] = []

    def add(language: str, script: str, forms) -> int:
        before = len(languages[language][script])
        languages[language][script].update(forms)
        return len(languages[language][script]) - before

    fidel_path = directory / "harari_fidel_lexicon.json"
    if fidel_path.exists():
        forms = []
        for word in _load_word_list(fidel_path):
            forms.extend(_ethiopic_tokens(word))
        added = add("harari", "ethiopic", forms)
        provenance.append({"file": str(fidel_path), "language": "harari",
                           "script": "ethiopic", "added": added})

    amharic_path = directory / "amharic_fidel_lexicon.json"
    if amharic_path.exists():
        forms = []
        for word in _load_word_list(amharic_path):
            forms.extend(_ethiopic_tokens(word))
        added = add("amharic", "ethiopic", forms)
        provenance.append({"file": str(amharic_path), "language": "amharic",
                           "script": "ethiopic", "added": added})

    oromo_path = directory / "harari_oromo_amharic.jsonl"
    if oromo_path.exists():
        forms = set(_OM_WORDS)
        with oromo_path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                for sentence in json.loads(line).get("oromo") or []:
                    forms.update(token.replace("’", "'") for token in _latin_tokens(sentence))
        added = add("oromo", "latin", forms)
        provenance.append({"file": str(oromo_path), "language": "oromo",
                           "script": "latin", "added": added})
    else:
        add("oromo", "latin", _OM_WORDS)
        provenance.append({"file": "harari_ctx.langtag:_OM_WORDS",
                           "language": "oromo", "script": "latin",
                           "added": len(_OM_WORDS)})

    add("english", "latin", _EN_WORDS)
    provenance.append({"file": "harari_ctx.langtag:_EN_WORDS",
                       "language": "english", "script": "latin",
                       "added": len(_EN_WORDS)})

    v1_path = Path(lexicon_v1)
    if v1_path.exists():
        unified = json.loads(v1_path.read_text(encoding="utf-8"))
        latin: set[str] = set()
        ethiopic: set[str] = set()
        for entry in unified.get("lexemes", {}).values():
            scripts = entry.get("scripts", {})
            for form in scripts.get("latin", []):
                latin.update(token.replace("’", "'")
                             for token in _latin_tokens(form.get("form", "")))
            for form in scripts.get("geez", []):
                ethiopic.update(_ethiopic_tokens(form.get("form", "")))
        provenance.append({"file": str(v1_path), "language": "harari",
                           "script": "latin", "added": add("harari", "latin", latin)})
        provenance.append({"file": str(v1_path), "language": "harari",
                           "script": "ethiopic", "added": add("harari", "ethiopic", ethiopic)})

    excluded = directory / "harari_latin_lexicon.json"
    if excluded.exists():
        provenance.append({
            "file": str(excluded),
            "language": "harari",
            "script": "latin",
            "added": 0,
            "excluded_because": (
                "contains English headwords; Harari Latin forms come from "
                "results/lexicon_v1.json instead"
            ),
        })

    frozen: Lexicons = {
        language: {script: frozenset(forms) for script, forms in scripts.items()}
        for language, scripts in languages.items()
    }
    return frozen, {
        "sources": provenance,
        "sizes": {
            language: {script: len(forms) for script, forms in scripts.items()}
            for language, scripts in frozen.items()
        },
    }


def calibrate_lexicons(
    rows: list[dict],
    lexicons: Lexicons,
    min_share: float = LEXICON_MIN_SHARE,
    margin: float = LEXICON_MARGIN,
) -> dict:
    """Agreement of the lexicon rule with pass-1 labels, per language.

    Pass 1's labels are heuristics, not gold, so this measures agreement with
    the existing tags - not accuracy.  ``agreement`` is over every row of that
    label (abstentions count against it); ``agreement_when_fired`` is over the
    rows where the lexicon rule committed.  Both are reported because one
    number alone would hide the coverage/precision trade-off.
    """
    by_language: dict[str, dict] = {}
    fired_total = agreed_total = rows_total = 0
    for tag in ("am", "en", "om", "other"):
        group = [row for row in rows if row.get("target_lang") == tag]
        predictions: Counter = Counter()
        fired = agreed = 0
        for row in group:
            result = lexicon_target_lang(row.get("parallel", ""), lexicons, min_share, margin)
            predictions[result["lang"]] += 1
            if result["lang"] != "unknown":
                fired += 1
                if result["lang"] == tag:
                    agreed += 1
        rows_total += len(group)
        fired_total += fired
        agreed_total += agreed
        by_language[tag] = {
            "rows": len(group),
            "fired": fired,
            "agreed": agreed,
            "agreement": round(agreed / len(group), 3) if group else None,
            "agreement_when_fired": round(agreed / fired, 3) if fired else None,
            "predictions": dict(sorted(predictions.items())),
        }
    return {
        "by_language": by_language,
        "overall": {
            "rows": rows_total,
            "fired": fired_total,
            "agreed": agreed_total,
            "agreement": round(agreed_total / rows_total, 3) if rows_total else None,
            "agreement_when_fired": (
                round(agreed_total / fired_total, 3) if fired_total else None
            ),
        },
    }


# ---------------------------------------------------------------------------
# Public taggers
# ---------------------------------------------------------------------------

def _target_lang_heuristic(text: str) -> dict:
    """Pass-1 script/function-word rules, unchanged.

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


def target_lang(text: str, lexicons: Lexicons | None = None) -> dict:
    """Pass-1 tag, optionally falling back to the lexicon-overlap rule.

    The documented script/function-word rules run first and are never
    overridden.  ``lexicons=None`` reproduces pass 1 exactly; when lexicons are
    supplied, only an ``unknown`` result is retried, and the two evidence lists
    are kept so the report can show why a row moved.
    """
    result = _target_lang_heuristic(text)
    if result["lang"] != "unknown" or lexicons is None:
        return result
    fallback = lexicon_target_lang(text, lexicons)
    if fallback["lang"] == "unknown":
        return result
    fallback["evidence"] = [*result["evidence"], *fallback["evidence"]]
    return fallback


def tag_row(row: dict, lexicons: Lexicons | None = None) -> dict:
    """Return a copy of a pair with the three tag fields added."""
    target = target_lang(row.get("parallel", ""), lexicons)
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


def _split_hashes(out_dir: Path) -> dict[str, str]:
    """SHA-256 of every emitted split file, to prove membership did not move."""
    hashes: dict[str, str] = {}
    for path in sorted(Path(out_dir).glob("*")):
        if path.suffix in {".src", ".tgt", ".direction"}:
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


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
# Second pass: lexicon re-tagging and its report
# ---------------------------------------------------------------------------

def _v2_example(row: dict, lexicons: Lexicons) -> dict:
    shares = lexicon_shares(row.get("parallel", ""), lexicons)
    ranked = sorted(shares.items(), key=lambda item: (-item[1], item[0]))
    return {
        "source_file": row.get("source_file", ""),
        "locator": row.get("locator", ""),
        "lang": row.get("lang", ""),
        "target_lang_pass1": row.get("target_lang_pass1", ""),
        "target_lang": row.get("target_lang", ""),
        "target_lang_confidence": row.get("target_lang_confidence", 0),
        "parallel": row.get("parallel", "")[:200],
        "harari": row.get("harari", "")[:120],
        "lexicon_shares": {language: round(value, 3) for language, value in ranked[:4]},
    }


def retag_unknown(
    rows: list[dict],
    lexicons: Lexicons,
    min_share: float = LEXICON_MIN_SHARE,
    margin: float = LEXICON_MARGIN,
) -> list[dict]:
    """Second-pass tag: only ``unknown`` rows may move, old tag preserved.

    Every row gets ``target_lang_pass1`` so a later review can always compare
    the two passes.  A non-unknown pass-1 tag is copied through untouched.
    """
    out: list[dict] = []
    for row in rows:
        tagged = dict(row)
        pass1 = row.get("target_lang", "")
        tagged["target_lang_pass1"] = pass1
        if pass1 == "unknown":
            result = lexicon_target_lang(row.get("parallel", ""), lexicons, min_share, margin)
            if result["lang"] != "unknown":
                tagged["target_lang"] = result["lang"]
                tagged["target_lang_confidence"] = result["confidence"]
        out.append(tagged)
    return out


def build_v2_report(
    rows: list[dict],
    tagged_v2: list[dict],
    lexicons: Lexicons,
    provenance: dict,
    calibration: dict,
    min_share: float = LEXICON_MIN_SHARE,
    margin: float = LEXICON_MARGIN,
    limit: int = 5,
    split_rebuild: dict | None = None,
) -> dict:
    """Everything in results/sent_tags_report_v2.json."""
    unknown = [row for row in rows if row.get("target_lang") == "unknown"]
    resolved = [
        row for row in tagged_v2
        if row.get("target_lang_pass1") == "unknown" and row.get("target_lang") != "unknown"
    ]
    remaining = [row for row in tagged_v2 if row.get("target_lang") == "unknown"]

    examples: dict[str, list] = defaultdict(list)
    for row in resolved:
        tag = row.get("target_lang", "")
        if len(examples[tag]) < limit:
            examples[tag].append(_v2_example(row, lexicons))
    if remaining:
        examples["unknown"] = [_v2_example(row, lexicons) for row in remaining[:10]]

    reasons: Counter = Counter()
    for row in remaining:
        shares = lexicon_shares(row.get("parallel", ""), lexicons)
        reasons["no_lexicon_tokens" if not shares else "no_margin"] += 1

    return {
        "generated_by": "harari_ctx.langtag",
        "source": str(DEFAULT_TAGGED.relative_to(ROOT)),
        "output": str(DEFAULT_TAGGED_V2.relative_to(ROOT)),
        "rows": len(rows),
        "rule": {
            "min_share": min_share,
            "margin": margin,
            "decision": (
                "a language wins only when its token share is >= min_share and "
                "leads the runner-up by >= margin; otherwise the row stays unknown"
            ),
            "shared_tokens": "a token attested in n lexicons contributes 1/n to each",
            "why_no_majority_vote": (
                "the source lang label and the most common lexicon are not "
                "evidence about this text, so ties abstain instead of guessing"
            ),
        },
        "lexicons": provenance,
        "calibration": {
            "note": (
                "The lexicon rule alone, applied to rows pass 1 already "
                "labelled.  Pass-1 tags are heuristics, not gold, so these are "
                "agreement rates, not accuracy."
            ),
            **calibration,
        },
        "unknown_rows_pass1": len(unknown),
        "resolved": len(resolved),
        "resolved_by_target_lang": dict(sorted(Counter(
            row.get("target_lang", "") for row in resolved
        ).items())),
        "remaining_unknown": len(remaining),
        "remaining_unknown_by_reason": dict(sorted(reasons.items())),
        "remaining_unknown_by_source_label": dict(sorted(Counter(
            row.get("lang", "") for row in remaining
        ).items())),
        "pass1_distribution": _counts(rows, "target_lang"),
        "v2_distribution": _counts(tagged_v2, "target_lang"),
        "examples": dict(sorted(examples.items())),
        "split_rebuild": split_rebuild,
        "limits": [
            "Lexicon membership is evidence, not a translation judgement.",
            "One-word glosses can hit exactly one lexicon and still be a loanword.",
            "Oromo and Harari share many Latin word shapes, so ambiguous rows abstain.",
            "The pass-1 labels used for calibration are themselves heuristics; the low 'other' agreement mostly reflects pass 1's marker proxy, not proof that the rows are Harari.",
            "English has only a stopword list, so English content words may stay unknown.",
        ],
    }


def run_lexicon_pass(
    tagged_path: Path = DEFAULT_TAGGED,
    out_path: Path = DEFAULT_TAGGED_V2,
    report_path: Path = DEFAULT_REPORT_V2,
    out_dir: Path = DEFAULT_SPLITS,
    lexicon_dir: Path = DEFAULT_LEXICON_DIR,
    lexicon_v1: Path = DEFAULT_LEXICON_V1,
    min_share: float = LEXICON_MIN_SHARE,
    margin: float = LEXICON_MARGIN,
    min_tokens: int = 2,
    max_tokens: int = 40,
    seed: int = 1729,
    rebuild: bool = True,
) -> dict:
    """Re-tag unknown rows, optionally rebuild the manifest, write the report.

    The split rebuild is allowed only because tags are additive: the splitter's
    filters and grouping never read ``target_lang``.  Hashes of every split file
    are compared before and after and a change is a hard error, not a warning.
    """
    rows = load_jsonl(Path(tagged_path))
    lexicons, provenance = load_lexicons(lexicon_dir, lexicon_v1)
    calibration = calibrate_lexicons(rows, lexicons, min_share, margin)
    tagged_v2 = retag_unknown(rows, lexicons, min_share, margin)
    write_jsonl(Path(out_path), tagged_v2)

    manifest = None
    split_rebuild = {"ran": False}
    if rebuild:
        before = _split_hashes(out_dir)
        manifest = rebuild_splits(Path(out_path), out_dir, min_tokens, max_tokens, seed)
        after = _split_hashes(out_dir)
        if before != after:
            changed = sorted(
                name for name in set(before) | set(after)
                if before.get(name) != after.get(name)
            )
            raise RuntimeError(f"split membership changed for {changed}")
        split_rebuild = {
            "ran": True,
            "membership_unchanged": True,
            "files": {
                name: {"sha256_before": before[name], "sha256_after": after[name]}
                for name in sorted(before)
            },
            "manifest_tags_regenerated": True,
        }

    report = build_v2_report(
        rows, tagged_v2, lexicons, provenance, calibration,
        min_share, margin, split_rebuild=split_rebuild,
    )
    Path(report_path).parent.mkdir(parents=True, exist_ok=True)
    Path(report_path).write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"report": report, "manifest": manifest}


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
    parser.add_argument(
        "--lexicon-pass", action="store_true",
        help="re-tag only unknown rows with the lexicon rule and write the v2 report",
    )
    parser.add_argument("--tagged-v2", type=Path, default=DEFAULT_TAGGED_V2)
    parser.add_argument("--report-v2", type=Path, default=DEFAULT_REPORT_V2)
    parser.add_argument("--lexicon-dir", type=Path, default=DEFAULT_LEXICON_DIR)
    parser.add_argument("--lexicon-v1", type=Path, default=DEFAULT_LEXICON_V1)
    parser.add_argument("--min-share", type=float, default=LEXICON_MIN_SHARE)
    parser.add_argument("--margin", type=float, default=LEXICON_MARGIN)
    parser.add_argument("--no-rebuild", action="store_true")
    args = parser.parse_args(argv)

    if args.lexicon_pass:
        result = run_lexicon_pass(
            args.tagged, args.tagged_v2, args.report_v2, args.out,
            args.lexicon_dir, args.lexicon_v1, args.min_share, args.margin,
            args.min_tokens, args.max_tokens, args.seed, not args.no_rebuild,
        )
        report = result["report"]
        print(
            f"resolved {report['resolved']} of {report['unknown_rows_pass1']} unknown "
            f"({', '.join(f'{k} {v}' for k, v in report['resolved_by_target_lang'].items())}); "
            f"{report['remaining_unknown']} remain unknown",
            file=sys.stderr,
        )
        if result["manifest"] is not None:
            print(
                f"splits rebuilt, membership unchanged "
                f"({result['manifest']['totals']['rows']} rows)",
                file=sys.stderr,
            )
        return 0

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
