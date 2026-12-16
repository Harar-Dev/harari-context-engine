"""Lexical retrieval baseline for word-level glossing (stdlib only).

WHY: before spending more GPU time on the neural word-glosser, measure the
dumb-but-honest alternative. Given a Harari form, look it up in the 19k-lexeme
lexicon and return ranked gloss candidates. If lookup beats the MT model on
the same eval rows, the model is the wrong tool for this task.

The baseline cannot generalize: an unseen form returns nothing, and coverage
is reported next to every score so a miss is never silently counted as a hit.
Candidates only ever come from the lexicon; no gloss is invented here.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from collections import defaultdict
from pathlib import Path

from .lexicon import normalize_gloss
from .normalize import normalize
from .scripts import normalize_arabic, normalize_ethiopic
from .translit import to_canonical

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEXICON = _ROOT / "results" / "lexicon_v1.json"
DEFAULT_GLOSSES = _ROOT / "results" / "clean_glosses.json"
DEFAULT_DATA = _ROOT / "data" / "mt"
DEFAULT_OUT = _ROOT / "results" / "retrieval_eval.json"
DEFAULT_RUNS = [
    {
        "name": "mt_run1_narrow",
        "chrF": 5.2423,
        "per_direction": {"har-am": 5.0182, "har-en": 7.1308},
    },
    {
        "name": "mt_run2_wide",
        "chrF": 7.5698,
        "per_direction": {"har-am": 7.586, "har-en": 7.5479},
    },
]

# Edit-distance rung budget, by length of the normalized key.
# WHY bounded: Harari has many short, similar-looking forms (minimal pairs for
# gemination and vowel length). Allowing more than one edit on a 3-letter word
# would match half the lexicon, so the budget grows only with length.
EDIT_BUDGET = ((0, 3, 0), (4, 7, 1), (8, 10**9, 2))


def _edit_budget(length: int) -> int:
    for low, high, budget in EDIT_BUDGET:
        if low <= length <= high:
            return budget
    return 0


def _levenshtein(a: str, b: str, limit: int) -> int:
    """Levenshtein distance, capped at ``limit`` + 1 (banded early exit).

    WHY the cap: the edit-distance rung only cares whether a key is within
    budget, so a full matrix for every one of the ~18k keys is wasted work.
    """
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    if a == b:
        return 0
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            value = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            current.append(value)
            if value < best:
                best = value
        if best > limit:
            return limit + 1
        previous = current
    return previous[-1]


def _form_variants(form: str) -> list[str]:
    """The form plus its parenthetical variants.

    WHY: dictionary headwords spell alternatives as ``ሱት (ሱኡት)``. Treating
    the parentheses as literal text hides both spellings from the index, so
    each parenthetical is tried on its own and the bare form without them.
    """
    out = [form]
    depth = 0
    inner: list[str] = []
    bare: list[str] = []
    for ch in form:
        if ch == "(":
            depth += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            if inner:
                out.append("".join(inner).strip())
                inner = []
            continue
        if depth:
            inner.append(ch)
        else:
            bare.append(ch)
    if inner:
        out.append("".join(inner).strip())
    out.append("".join(bare).strip())
    seen: set[str] = set()
    result = []
    for value in out:
        value = " ".join(value.split())
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _gloss_tokens(text: str) -> set[str]:
    """Normalized token set used by the hit rule.

    WHY this normalization: both the reference and the candidate are
    dictionary prose, so case, diacritics, punctuation and English articles
    are noise. Everything else is kept, and other scripts pass through.
    """
    return set(normalize_gloss(text).split())


def hit(candidate_tokens: set[str], reference_tokens: set[str]) -> bool:
    """Hit rule: the two normalized token sets share at least one token.

    WHY overlap instead of equality: a candidate gloss is one sense wording
    while the reference may be a longer definition, so requiring the whole
    reference would count real matches as misses. The strict containment
    variant is reported separately to show what the lenient rule costs.
    """
    return bool(candidate_tokens & reference_tokens)


class LexiconIndex:
    """Lookup structure over the unified lexicon.

    Every lexeme is indexed under its normalized Latin forms, canonical
    transliterations, Ge'ez forms and Arabic forms, together with the full
    multi-reference gloss set from its senses and sense variants.
    """

    def __init__(self, lexemes: dict[str, dict]):
        self.lexemes = lexemes
        self.latin: dict[str, list[str]] = defaultdict(list)
        self.latin_canonical: dict[str, list[str]] = defaultdict(list)
        self.geez: dict[str, list[str]] = defaultdict(list)
        self.arabic: dict[str, list[str]] = defaultdict(list)
        self.glosses: dict[str, list[str]] = {}
        self.gloss_tokens: dict[str, set[str]] = {}
        for key, record in lexemes.items():
            scripts = record.get("scripts") or {}
            for form in scripts.get("latin") or []:
                value = form.get("form") or ""
                if normalize(value):
                    self.latin[normalize(value)].append(key)
                if to_canonical(value):
                    self.latin_canonical[to_canonical(value)].append(key)
            for form in scripts.get("geez") or []:
                value = normalize_ethiopic(form.get("form") or "")
                if value:
                    self.geez[value].append(key)
            for form in scripts.get("arabic") or []:
                value = normalize_arabic(form.get("form") or "")
                if value:
                    self.arabic[value].append(key)
            canonical: list[str] = []
            tokens: set[str] = set()
            for sense in record.get("senses") or []:
                gloss = (sense.get("canonical_gloss") or "").strip()
                if gloss:
                    canonical.append(gloss)
                    tokens |= _gloss_tokens(gloss)
                for variant in sense.get("variants") or []:
                    other = (variant.get("gloss") or "").strip()
                    if other:
                        tokens |= _gloss_tokens(other)
            self.glosses[key] = sorted(dict.fromkeys(canonical))
            self.gloss_tokens[key] = tokens
        for index in (self.latin, self.latin_canonical, self.geez, self.arabic):
            for key in index:
                index[key] = sorted(set(index[key]))

    def _rank(self, keys: list[str]) -> list[str]:
        """Deterministic order inside one rung.

        WHY sense count first: a lexeme with more attested senses is the more
        likely reading, and the tie-break never looks at the reference, so
        the ranking cannot leak the answer.
        """
        return sorted(
            dict.fromkeys(keys),
            key=lambda key: (-len(self.lexemes[key].get("senses") or []), key),
        )

    def _candidates(self, keys: list[str], rung: str) -> list[dict]:
        out = []
        for key in keys:
            out.append(
                {
                    "lexeme": key,
                    "rung": rung,
                    "glosses": self.glosses.get(key, []),
                    "gloss_tokens": sorted(self.gloss_tokens.get(key, set())),
                }
            )
        return out

    def _nearest(self, form: str, index: dict[str, list[str]]) -> list[str]:
        """Keys within the bounded edit distance, best distance first."""
        budget = _edit_budget(len(form))
        if budget == 0 or not form:
            return []
        first = form[0]
        scored: list[tuple[int, str]] = []
        for key in index:
            if not key or key[0] != first:
                continue
            distance = _levenshtein(form, key, budget)
            if distance <= budget:
                scored.append((distance, key))
        scored.sort()
        keys: list[str] = []
        for _, key in scored:
            keys.extend(index[key])
        return keys

    def lookup(self, form: str, k: int = 5) -> list[dict]:
        """Ranked gloss candidates for one Harari form.

        Ladder (first rung with a hit wins):
          1. exact normalized match  - normalize() on Latin headwords
          2. canonical transliteration - to_canonical() on Latin headwords
          3. script-form match       - normalized Ge'ez or Arabic form,
                                       including parenthetical variants
          4. bounded edit distance   - same-script nearest key, budget from
                                       EDIT_BUDGET (0/1/2 edits by length)
        """
        form = (form or "").strip()
        if not form:
            return []
        variants = _form_variants(form)
        latin = [normalize(v) for v in variants if normalize(v)]
        canonical = [to_canonical(v) for v in variants if to_canonical(v)]
        geez = [normalize_ethiopic(v) for v in variants if normalize_ethiopic(v)]
        arabic = [normalize_arabic(v) for v in variants if normalize_arabic(v)]

        rungs = [
            ("exact", latin, self.latin),
            ("transliteration", canonical, self.latin_canonical),
            ("script", geez, self.geez),
            ("script", arabic, self.arabic),
        ]
        for rung, forms, index in rungs:
            keys: list[str] = []
            for value in forms:
                keys.extend(index.get(value, []))
            if keys:
                return self._candidates(self._rank(keys)[:k], rung)

        # Rung 4: only the input's own script, so a Latin form never matches
        # an Ethiopic key by accident.
        if latin:
            keys = self._nearest(latin[0], self.latin)
            if keys:
                return self._candidates(self._rank(keys)[:k], "edit-distance")
        if geez:
            keys = self._nearest(geez[0], self.geez)
            if keys:
                return self._candidates(self._rank(keys)[:k], "edit-distance")
        if arabic:
            keys = self._nearest(arabic[0], self.arabic)
            if keys:
                return self._candidates(self._rank(keys)[:k], "edit-distance")
        return []

    def gloss_text(self, key: str) -> str:
        """All canonical glosses of one lexeme as a single string.

        WHY join them: chrF needs one hypothesis string, and the lexeme's
        meaning is the union of its senses, not an arbitrary first sense.
        """
        return " ".join(self.glosses.get(key, []))


def load_lexemes(path: str | Path = DEFAULT_LEXICON) -> dict[str, dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("lexemes") or {}


def build_reference_index(entries: dict) -> dict[str, list[str]]:
    """Map a normalized definition to its atomic references.

    WHY the union: one definition can belong to several entries with
    different sense splits; keeping every gloss loses no valid wording.
    """
    index: dict[str, set[str]] = defaultdict(set)
    for entry in entries.values():
        for sense in entry.get("senses") or []:
            definition = (sense.get("definition") or "").strip()
            if not definition:
                continue
            references = sense.get("references") or []
            if references:
                index[normalize(definition)].update(references)
    return {key: sorted(values) for key, values in index.items()}


def reference_set(reference: str, index: dict[str, list[str]]) -> list[str]:
    """The eval reference plus every atomic reference for that definition."""
    result = [reference]
    for candidate in index.get(normalize(reference), []):
        if candidate not in result:
            result.append(candidate)
    return result


def _load_chrf():
    """Load the MT chrF implementation instead of copying it.

    WHY: scripts/mt/chrf.py is the single implementation behind the saved
    NLLB scores; a second copy would drift and make the comparison unfair.
    Loaded by path because scripts/ is not an importable package.
    """
    path = _ROOT / "scripts" / "mt" / "chrf.py"
    spec = importlib.util.spec_from_file_location("mt_chrf", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load chrF implementation from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_lines(path: Path) -> list[str]:
    return Path(path).read_text(encoding="utf-8").splitlines()


def evaluate(
    index: LexiconIndex,
    rows: list[tuple[str, str, str]],
    gloss_index: dict[str, list[str]],
    *,
    k: int = 5,
) -> dict:
    """Coverage and hit rates per direction, plus retrieval chrF.

    Hit rule: a candidate hits when its gloss-token set intersects the
    reference set's token set (``normalize_gloss`` on both sides, whitespace
    tokens, non-empty intersection). The reference set is the eval target
    plus the atomic references from clean_glosses. A row with no candidate is
    a miss, never a hit. ``strict`` additionally requires every reference
    token to appear in the candidate, as a sensitivity check on the lenient
    overlap rule.
    """
    chrf = _load_chrf()
    buckets: dict[str, dict] = {
        "ALL": {"rows": 0, "covered": 0, "top1": 0, "top5": 0, "strict_top1": 0, "strict_top5": 0,
                "raw_top1": 0, "raw_top5": 0, "hypotheses": [], "references": []},
    }
    for direction in sorted({d for _, _, d in rows}):
        buckets[direction] = {"rows": 0, "covered": 0, "top1": 0, "top5": 0, "strict_top1": 0,
                              "strict_top5": 0, "raw_top1": 0, "raw_top5": 0,
                              "hypotheses": [], "references": []}
    examples: list[dict] = []
    for source, target, direction in rows:
        candidates = index.lookup(source, k=k)
        refs = reference_set(target, gloss_index)
        ref_tokens = set()
        for ref in refs:
            ref_tokens |= _gloss_tokens(ref)
        raw_tokens = _gloss_tokens(target)
        for name in ("ALL", direction):
            bucket = buckets[name]
            bucket["rows"] += 1
            bucket["references"].append(target)
            if not candidates:
                bucket["hypotheses"].append("")
                continue
            bucket["covered"] += 1
            top = candidates[0]
            top_tokens = set(top["gloss_tokens"])
            top5_tokens = set()
            for candidate in candidates[:5]:
                top5_tokens |= set(candidate["gloss_tokens"])
            if hit(top_tokens, ref_tokens):
                bucket["top1"] += 1
            if hit(top5_tokens, ref_tokens):
                bucket["top5"] += 1
            if ref_tokens and ref_tokens <= top_tokens:
                bucket["strict_top1"] += 1
            if ref_tokens and ref_tokens <= top5_tokens:
                bucket["strict_top5"] += 1
            if hit(top_tokens, raw_tokens):
                bucket["raw_top1"] += 1
            if hit(top5_tokens, raw_tokens):
                bucket["raw_top5"] += 1
            bucket["hypotheses"].append(index.gloss_text(top["lexeme"]))
        if len(examples) < 12:
            examples.append(
                {
                    "source": source,
                    "reference": target,
                    "direction": direction,
                    "candidates": [
                        {"lexeme": c["lexeme"], "rung": c["rung"], "glosses": c["glosses"]}
                        for c in candidates[:3]
                    ],
                }
            )

    report: dict[str, dict] = {}
    for name, bucket in buckets.items():
        n = bucket["rows"]
        if not n:
            continue
        report[name] = {
            "rows": n,
            "coverage": round(bucket["covered"] / n, 4),
            "top1": round(bucket["top1"] / n, 4),
            "top5": round(bucket["top5"] / n, 4),
            "strict_top1": round(bucket["strict_top1"] / n, 4),
            "strict_top5": round(bucket["strict_top5"] / n, 4),
            "raw_reference_top1": round(bucket["raw_top1"] / n, 4),
            "raw_reference_top5": round(bucket["raw_top5"] / n, 4),
            "retrieval_chrF": round(
                chrf.corpus_chrf(bucket["hypotheses"], bucket["references"]), 4
            ),
        }
    return {"scores": report, "examples": examples}


def build_report(
    *,
    lexicon_path: str | Path = DEFAULT_LEXICON,
    glosses_path: str | Path = DEFAULT_GLOSSES,
    data_dir: str | Path = DEFAULT_DATA,
    k: int = 5,
) -> dict:
    """Run the baseline end to end and return the JSON-ready report."""
    lexemes = load_lexemes(lexicon_path)
    index = LexiconIndex(lexemes)
    glosses = json.loads(Path(glosses_path).read_text(encoding="utf-8"))
    gloss_index = build_reference_index(glosses.get("entries") or {})
    data = Path(data_dir)
    sources = _read_lines(data / "eval.src")
    targets = _read_lines(data / "eval.tgt")
    directions = _read_lines(data / "eval.direction")
    if not (len(sources) == len(targets) == len(directions)):
        raise ValueError("eval.src, eval.tgt and eval.direction line counts differ")
    rows = list(zip(sources, targets, directions))
    result = evaluate(index, rows, gloss_index, k=k)

    # Honesty check: how many eval forms are exact script matches before the
    # parenthetical-variant expansion? Coverage is a lookup property here.
    exact = sum(1 for source, _, _ in rows if normalize_ethiopic(source) in index.geez)

    scores = result["scores"]
    nllb = []
    for run in DEFAULT_RUNS:
        row = {
            "run": run["name"],
            "metric": "chrF",
            "overall": run["chrF"],
            "per_direction": run["per_direction"],
        }
        nllb.append(row)

    return {
        "schema_version": "retrieval_eval.v1",
        "generated_by": "harari_ctx/retrieval.py",
        "task": "word-level glossing: Harari form -> ranked gloss candidates",
        "inputs": {
            "lexicon": str(lexicon_path),
            "clean_glosses": str(glosses_path),
            "eval": str(data / "eval.src"),
        },
        "lexicon": {
            "lexemes": len(lexemes),
            "latin_keys": len(index.latin),
            "canonical_keys": len(index.latin_canonical),
            "geez_keys": len(index.geez),
            "arabic_keys": len(index.arabic),
        },
        "ladder": [
            "1. exact normalized match (normalize() on Latin headwords)",
            "2. canonical transliteration match (to_canonical())",
            "3. script-form match (normalize_ethiopic / normalize_arabic; parenthetical variants expanded)",
            "4. bounded edit distance: 0 edits for keys <4 chars, 1 for 4-7, 2 for 8+ (same script only)",
        ],
        "hit_rule": (
            "candidate gloss-token set intersects the reference-set token set; "
            "normalize_gloss on both sides, whitespace tokens, non-empty intersection. "
            "Reference set = eval.tgt + atomic references from clean_glosses. "
            "No candidate means a miss."
        ),
        "k": k,
        "scores": scores,
        "generalization": {
            "eval_rows": len(rows),
            "exact_script_match_rows": exact,
            "exact_script_match_coverage": round(exact / len(rows), 4) if rows else 0.0,
            "note": (
                "Coverage here is lookup coverage, not generalization. The eval rows "
                "are drawn from the same dictionary that built the lexicon, so their "
                "forms (and glosses) are in the index; the MT split itself shares no "
                "surface forms with train.src, but that does not keep the lexicon from "
                "containing them. A form that is not in the lexicon returns no "
                "candidate at all, so unseen-form coverage is 0 by construction. "
                "Treat these scores as an upper bound for covered words, not as "
                "evidence about OOV words."
            ),
        },
        "nllb_comparison": {
            "note": (
                "chrF and hit rate are different metrics: chrF is character n-gram "
                "F-score against one reference string, hit rate is set overlap of a "
                "reference set. retrieval_chrF uses the same chrF implementation and "
                "single reference so those numbers are directly comparable; hit rate "
                "is the metric this baseline is actually about."
            ),
            "runs": nllb,
        },
        "examples": result["examples"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lexicon", default=str(DEFAULT_LEXICON))
    parser.add_argument("--glosses", default=str(DEFAULT_GLOSSES))
    parser.add_argument("--data", default=str(DEFAULT_DATA))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--no-write", action="store_true", help="print only, do not write JSON")
    args = parser.parse_args(argv)

    report = build_report(
        lexicon_path=args.lexicon,
        glosses_path=args.glosses,
        data_dir=args.data,
        k=args.k,
    )
    for name, scores in report["scores"].items():
        print(
            f"{name:7} n={scores['rows']:4} coverage={scores['coverage']:.3f} "
            f"top1={scores['top1']:.3f} top5={scores['top5']:.3f} "
            f"chrF={scores['retrieval_chrF']:.2f}"
        )
    if not args.no_write:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
