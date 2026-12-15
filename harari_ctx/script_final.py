"""Consolidate the two script-adjudication passes into one final decision.

Why this module exists: pass 1 and pass 2 are independent model opinions over
the same 1,188 conflict items and they agree on only 45.5% of them (Ge'ez
60.5%, Arabic 39.8%). Averaging or voting on two opinions cannot create
evidence, so this module scores every candidate against the deterministic
resources first (TECkit maps, the Arabic derivation tables, dataset
attestation counts and the Harari fidel lexicon) and keeps the two passes as a
small opinion term. A decision is only ``final`` when the best candidate wins
by a documented margin; everything else goes to a human review queue instead
of being forced.

The scoring is deliberately plain: integer-ish weights, one score table per
item, and no hidden tie-breaking. Every chosen form is one of the item's own
candidates, and ``review`` records carry no chosen form at all.
"""
from __future__ import annotations

import argparse
import collections
import json
from datetime import datetime, timezone
from pathlib import Path

from .script_crosscheck import load_choices, validate_choices
from .scripts import (
    ARAB_MAP_NAME,
    ETHI_MAP_NAME,
    build_mapping,
    fold_latin,
    load_fidel_lexicon,
    normalize_arabic,
    normalize_ethiopic,
    resolve_map_path,
)

SCRIPTS = ("geez", "arabic")

DEFAULT_ITEMS = "results/script_items.json"
DEFAULT_PASS1 = "results/script_adjudication_choices.jsonl"
DEFAULT_PASS2 = "results/script_adjudication_choices_pass2.jsonl"
DEFAULT_DERIVATION = "results/arabic_derivation_v2.json"
DEFAULT_ALIGNMENT = "results/script_alignment_v2.json"
DEFAULT_CROSSCHECK = "results/script_adjudication_crosscheck.json"
DEFAULT_MAPS_DIR = "data/script_maps"
DEFAULT_FIDEL = (
    "/home/hash/projects/harari/external_sources/corpus/harari_fidel_lexicon.json"
)
DEFAULT_OUT = "results/script_conflict_final.json"
DEFAULT_DOC = "docs/script_review.md"

# One point is roughly "one weak, independent hint". The weights are ordered by
# how direct each resource is, not tuned per item:
# - map: a rule-based conversion of the headword itself (the strongest);
# - derivation: an empirically learned consonant correspondence (holdout
#   consonant-skeleton accuracy is 86.0% Ge'ez->Arabic and 81.7% Latin->Arabic,
#   see results/arabic_derivation_v2.json);
# - fidel_exact/substring: the candidate is (inside) an attested Harari word;
# - count: 0.5 per dictionary entry attesting the candidate (the counts are
#   small: max 3 per candidate, so this can never dominate);
# - pass: 1 per model pass, i.e. at most 2 for agreement - below the margin on
#   purpose, because two opinions agreeing is still not deterministic evidence.
WEIGHTS = {
    "map": 6.0,
    "derivation": 4.0,
    "fidel_exact": 2.0,
    "fidel_substring": 1.0,
    "count": 0.5,
    "pass": 1.0,
}
# A final decision needs a clear winner. 3.0 means no combination of opinions
# alone (max 2.0) can decide, and one derivation match (4.0) beats two agreeing
# passes (2.0) but not a map match (6.0). Equal evidence on both sides stays in
# review.
REVIEW_MARGIN = 3.0
# A correspondence is deterministic evidence only at the same high-confidence
# share the derivation module itself uses (see harari_ctx/arabic.py).
MIN_DERIVATION_SHARE = 0.85

_MATRES = frozenset("اوي")  # Arabic long-vowel letters, written inconsistently
_GLOTTAL_ROWS = (0x12A0, 0x12D0)  # አ and ዐ vowel-carrier series
_NORMALIZERS = {"geez": normalize_ethiopic, "arabic": normalize_arabic}


# ---------------------------------------------------------------------------
# Small deterministic helpers
# ---------------------------------------------------------------------------


def strip_initial_glottal(form: str) -> str:
    """Drop one word-initial glottal carrier (አ/ዐ series).

    Why: sources write the same word with and without the carrier ("abala" as
    አበለ or በለ), so an exact map match must tolerate that one convention or it
    would reject 72 otherwise exact conversions.
    """
    if form and any(start <= ord(form[0]) <= start + 7 for start in _GLOTTAL_ROWS):
        return form[1:]
    return form


def arabic_skeleton(text: str) -> str:
    """Arabic letters without matres lectionis.

    Why: the same Harari word is written with and without ا/و/ي across
    sources (دالل vs داليل), so the consonant skeleton is the stable part.
    """
    return "".join(ch for ch in normalize_arabic(text) if ch not in _MATRES)


def top_correspondence(record: dict, min_share: float = MIN_DERIVATION_SHARE) -> str | None:
    """Top Arabic letter of one correspondence record, if it is confident.

    Why a share floor: the derivation tables also contain 0.1%-share vowel
    guesses; only a high-share row is deterministic evidence.
    """
    for candidate in (record or {}).get("correspondences") or []:
        share = candidate.get("share")
        if isinstance(share, (int, float)) and share >= min_share:
            return candidate.get("arabic") or None
    return None


def latin_expected_skeleton(headword: str, latin_letters: dict) -> str | None:
    """Consonant skeleton the Latin->Arabic table predicts for a headword.

    Why consonants only: Latin vowels become Arabic matres lectionis, which the
    skeleton comparison drops anyway; including them would only add noise.
    None means at least one consonant has no confident correspondence, and a
    partial skeleton could match a candidate by accident.
    """
    out: list[str] = []
    for ch in fold_latin(headword):
        if not ch.isalpha() or ch in "aeiouâêîôû":
            continue
        letter = top_correspondence(latin_letters.get(ch) or {})
        if not letter:
            return None
        out.append(letter)
    return arabic_skeleton("".join(out)) or None


def geez_expected_skeleton(geez_form: str, geez_consonants: dict) -> str | None:
    """Consonant skeleton the Ge'ez->Arabic table predicts for a Ge'ez form.

    Why None on the first unknown row: one missing consonant makes the whole
    prediction unusable rather than partially right.
    """
    out: list[str] = []
    for ch in geez_form or "":
        cp = ord(ch)
        if not 0x1200 <= cp <= 0x135A:
            continue
        base = chr(0x1200 + ((cp - 0x1200) // 8) * 8)
        letter = top_correspondence(geez_consonants.get(base) or {})
        if not letter:
            return None
        out.append(letter)
    return arabic_skeleton("".join(out)) or None


def fidel_kind(form: str, lexicon: set[str]) -> str | None:
    """``exact``/``substring`` membership of a Ge'ez candidate in the lexicon.

    Why substring too: a headword is often a stem inside an inflected lexicon
    word, which still proves the spelling is attested; an exact word is rarer
    (only 31 candidate occurrences) and therefore worth more.
    """
    if form in lexicon:
        return "exact"
    if any(form in word for word in lexicon):
        return "substring"
    return None


# ---------------------------------------------------------------------------
# Scoring and the margin rule
# ---------------------------------------------------------------------------


def score_candidates(
    item: dict,
    *,
    map_forms: set[str] | frozenset[str] = frozenset(),
    derivation_forms: set[str] | frozenset[str] = frozenset(),
    fidel_kinds: dict[str, str] | None = None,
    pass_forms: tuple[str | None, ...] = (),
) -> list[dict]:
    """Score every candidate of one item from independent evidence.

    Why forms as input keys: each piece of evidence already points at a
    candidate spelling, so the score table stays readable and a form that is
    not a candidate can never be scored (and therefore never chosen).
    """
    fidel_kinds = fidel_kinds or {}
    rows: list[dict] = []
    for form, count in zip(item["candidates"], item["counts"]):
        components: dict[str, float] = {}
        if form in map_forms:
            components["map"] = WEIGHTS["map"]
        if form in derivation_forms:
            components["derivation"] = WEIGHTS["derivation"]
        kind = fidel_kinds.get(form)
        if kind == "exact":
            components["fidel_exact"] = WEIGHTS["fidel_exact"]
        elif kind == "substring":
            components["fidel_substring"] = WEIGHTS["fidel_substring"]
        if count:
            components["count"] = round(WEIGHTS["count"] * count, 4)
        votes = sum(1 for chosen in pass_forms if chosen == form)
        if votes:
            components["pass"] = round(WEIGHTS["pass"] * votes, 4)
        rows.append(
            {
                "form": form,
                "count": count,
                "score": round(sum(components.values()), 4),
                "components": components,
            }
        )
    return rows


def decide(
    rows: list[dict],
    *,
    margin: float = REVIEW_MARGIN,
    pass1_form: str | None = None,
    pass2_form: str | None = None,
) -> dict:
    """Apply the margin rule: final only with a clear winner, else review.

    Why not always take the top row: two candidates can be equally supported
    (especially when both passes disagree and the counts are tied), and a
    forced choice would hide that uncertainty. ``review`` returns no form.
    """
    ranked = sorted(rows, key=lambda row: (-row["score"], row["form"]))
    top = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else {"form": None, "score": 0.0}
    gap = round(top["score"] - runner["score"], 4)
    if gap < margin or top["score"] <= 0:
        return {
            "chosen": None,
            "method": "review",
            "margin": gap,
            "runner_up": runner["form"],
        }
    components = top["components"]
    if components.get("map"):
        method = "map"
    elif (
        pass1_form is not None
        and pass1_form == pass2_form == top["form"]
        and not components.get("derivation")
    ):
        method = "agreed"
    else:
        method = "scored"
    return {
        "chosen": top["form"],
        "method": method,
        "margin": gap,
        "runner_up": runner["form"],
    }


# ---------------------------------------------------------------------------
# Evidence collection
# ---------------------------------------------------------------------------


def map_matches(item: dict, mapping) -> set[str]:
    """Candidates the TECkit map produces from one of the item's headwords.

    Why Ge'ez tolerates the initial carrier: the map writes it, many sources
    omit it. Arabic is compared exactly; its upstream map has no single-letter
    rules, so in practice it matches nothing (which the report records).
    """
    script = item["script"]
    normalizer = _NORMALIZERS[script]
    hits: set[str] = set()
    for headword in item["headwords"]:
        result = mapping.transliterate(headword, script)
        if not result.ok:
            continue
        mapped = normalizer(result.text)
        if not mapped:
            continue
        for candidate in item["candidates"]:
            form = normalizer(candidate)
            if form == mapped:
                hits.add(candidate)
            elif script == "geez" and strip_initial_glottal(form) == strip_initial_glottal(mapped):
                hits.add(candidate)
    return hits


def derivation_matches(
    item: dict,
    *,
    geez_form: str | None,
    latin_letters: dict,
    geez_consonants: dict,
) -> tuple[set[str], list[str]]:
    """Candidates matching a derivation-table consonant skeleton.

    Both sources are used when available: the Latin headword (works for every
    Arabic item) and the already-settled Ge'ez form of the same lexeme (only
    329 lexemes have both scripts). A candidate gets the derivation weight at
    most once even when both sources point at it.
    """
    expected: dict[str, set[str]] = {}
    for headword in item["headwords"]:
        skeleton = latin_expected_skeleton(headword, latin_letters)
        if skeleton:
            expected.setdefault(skeleton, set()).add("latin")
    if geez_form:
        skeleton = geez_expected_skeleton(geez_form, geez_consonants)
        if skeleton:
            expected.setdefault(skeleton, set()).add("geez")
    hits: set[str] = set()
    reasons: set[str] = set()
    for candidate in item["candidates"]:
        skeleton = arabic_skeleton(candidate)
        if skeleton in expected:
            hits.add(candidate)
            reasons |= expected[skeleton]
    return hits, sorted(reasons)


def _pass_forms(item_id: str, pass1: dict, pass2: dict) -> tuple[str | None, str | None, dict, dict]:
    first = pass1.get(item_id) or {}
    second = pass2.get(item_id) or {}
    return first.get("form"), second.get("form"), first, second


# ---------------------------------------------------------------------------
# Consolidation
# ---------------------------------------------------------------------------


def consolidate(
    items: list[dict],
    *,
    mapping,
    pass1: dict[str, dict],
    pass2: dict[str, dict],
    derivation: dict,
    fidel_lexicon: set[str],
) -> list[dict]:
    """Decide every (lexeme, script) item, Ge'ez before Arabic.

    Why that order: the Arabic derivation may use the Ge'ez form, but only when
    the Ge'ez decision is final. A Ge'ez review form is never fed forward, so an
    uncertain Ge'ez guess cannot silently settle Arabic too.
    """
    latin_letters = (derivation.get("tables") or {}).get("latin_letters") or {}
    geez_consonants = (derivation.get("tables") or {}).get("geez_consonants") or {}
    records: dict[str, dict] = {}
    geez_final: dict[str, str] = {}

    for phase in SCRIPTS:
        for item in items:
            if item["script"] != phase:
                continue
            first_form, second_form, first_record, second_record = _pass_forms(
                item["id"], pass1, pass2
            )
            map_forms = map_matches(item, mapping)
            fidel_kinds = {
                form: kind
                for form in item["candidates"]
                if phase == "geez"
                for kind in [fidel_kind(form, fidel_lexicon)]
                if kind
            }
            derivation_forms: set[str] = set()
            derivation_reasons: list[str] = []
            geez_form = None
            if phase == "arabic":
                geez_form = geez_final.get(item["lexeme"])
                derivation_forms, derivation_reasons = derivation_matches(
                    item,
                    geez_form=geez_form,
                    latin_letters=latin_letters,
                    geez_consonants=geez_consonants,
                )
            rows = score_candidates(
                item,
                map_forms=map_forms,
                derivation_forms=derivation_forms,
                fidel_kinds=fidel_kinds,
                pass_forms=(first_form, second_form),
            )
            decision = decide(
                rows, pass1_form=first_form, pass2_form=second_form
            )
            if decision["chosen"] is not None and decision["chosen"] not in item["candidates"]:
                raise AssertionError(f"{item['id']}: chose a non-candidate form")
            record = {
                "id": item["id"],
                "lexeme": item["lexeme"],
                "script": phase,
                "chosen": decision["chosen"],
                "method": decision["method"],
                "margin": decision["margin"],
                "runner_up": decision["runner_up"],
                "scores": sorted(rows, key=lambda row: (-row["score"], row["form"])),
                "derivation_reasons": derivation_reasons,
                "geez_fixed_used": geez_form,
                "pass1": {
                    "form": first_form,
                    "evidence": first_record.get("evidence") or "",
                },
                "pass2": {
                    "form": second_form,
                    "evidence": second_record.get("evidence") or "",
                },
            }
            records[item["id"]] = record
            if phase == "geez" and decision["chosen"]:
                geez_final[item["lexeme"]] = decision["chosen"]

    return [records[item["id"]] for item in items]


def _method_counts(records: list[dict], script: str | None = None) -> dict:
    selected = [r for r in records if script is None or r["script"] == script]
    counts = collections.Counter(r["method"] for r in selected)
    return {
        "map": counts.get("map", 0),
        "scored": counts.get("scored", 0),
        "agreed": counts.get("agreed", 0),
        "review": counts.get("review", 0),
    }


def evidence_stats(
    items: list[dict],
    *,
    mapping,
    pass1: dict[str, dict],
    pass2: dict[str, dict],
    fidel_lexicon: set[str],
    derivation: dict,
) -> dict:
    """Measure how reliable each evidence source is on this very dataset.

    Why measure instead of asserting: the weights and the margin are only
    honest if they can be checked against counts. Every number below is a
    count over the 1,188 items, so the doc can justify the ordering.
    """
    stats: dict = {
        "items": len(items),
        "pass_agreement": {},
        "map_unique": {},
        "fidel_candidates": collections.Counter(),
        "count_unique_top": {},
    }
    shared: dict[str, list[str]] = {script: [] for script in SCRIPTS}
    agree: dict[str, list[str]] = {script: [] for script in SCRIPTS}
    map_unique: dict[str, dict[str, int]] = {
        script: collections.Counter() for script in SCRIPTS
    }
    count_unique: dict[str, collections.Counter] = {
        script: collections.Counter() for script in SCRIPTS
    }
    for item in items:
        script = item["script"]
        first = (pass1.get(item["id"]) or {}).get("form")
        second = (pass2.get(item["id"]) or {}).get("form")
        if first is not None and second is not None:
            shared[script].append(item["id"])
            if first == second:
                agree[script].append(item["id"])
        hits = map_matches(item, mapping)
        if len(hits) == 1:
            pick = next(iter(hits))
            map_unique[script]["items"] += 1
            map_unique[script]["pass1_agrees"] += first == pick
            map_unique[script]["pass2_agrees"] += second == pick
            map_unique[script]["both_agree"] += first == second == pick
        if script == "geez":
            for form in item["candidates"]:
                stats["fidel_candidates"][fidel_kind(form, fidel_lexicon) or "none"] += 1
        counts = item["counts"]
        top = max(range(len(counts)), key=lambda index: counts[index])
        if counts.count(counts[top]) == 1:
            pick = item["candidates"][top]
            count_unique[script]["items"] += 1
            count_unique[script]["pass1_agrees"] += first == pick
            count_unique[script]["pass2_agrees"] += second == pick
            count_unique[script]["both_agree"] += first == second == pick
    totals = {"compared": 0, "agree": 0}
    for script in SCRIPTS:
        total = len(shared[script])
        hit = len(agree[script])
        totals["compared"] += total
        totals["agree"] += hit
        stats["pass_agreement"][script] = {
            "compared": total,
            "agree": hit,
            "agreement_rate": round(hit / total, 4) if total else None,
        }
    stats["pass_agreement"]["overall"] = {
        "compared": totals["compared"],
        "agree": totals["agree"],
        "agreement_rate": (
            round(totals["agree"] / totals["compared"], 4) if totals["compared"] else None
        ),
    }
    stats["map_unique"] = {
        script: dict(map_unique[script]) for script in SCRIPTS
    }
    stats["count_unique_top"] = {
        script: dict(count_unique[script]) for script in SCRIPTS
    }
    stats["fidel_candidates"] = dict(stats["fidel_candidates"])
    stats["derivation_holdout"] = {
        key: (derivation.get("holdout") or {}).get(key, {}).get("consonant_skeleton")
        for key in ("geez_to_arabic", "latin_to_arabic")
    }
    return stats


def build_report(
    items: list[dict],
    *,
    mapping,
    pass1: dict[str, dict],
    pass2: dict[str, dict],
    derivation: dict,
    fidel_lexicon: set[str],
    inputs: dict | None = None,
) -> dict:
    """Consolidate the items and package the decision, scores and provenance."""
    records = consolidate(
        items,
        mapping=mapping,
        pass1=pass1,
        pass2=pass2,
        derivation=derivation,
        fidel_lexicon=fidel_lexicon,
    )
    stats = evidence_stats(
        items,
        mapping=mapping,
        pass1=pass1,
        pass2=pass2,
        fidel_lexicon=fidel_lexicon,
        derivation=derivation,
    )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": inputs or {},
        "method": {
            "weights": WEIGHTS,
            "review_margin": REVIEW_MARGIN,
            "min_derivation_share": MIN_DERIVATION_SHARE,
            "final_rule": "final only when the top candidate's margin over the runner-up is at least the review margin",
            "geez_first": "Arabic derivation may use a Ge'ez form only after that Ge'ez item was decided final",
        },
        "evidence_stats": stats,
        "counts": _method_counts(records),
        "by_script": {script: _method_counts(records, script) for script in SCRIPTS},
        "records": records,
    }


# ---------------------------------------------------------------------------
# Markdown review queue
# ---------------------------------------------------------------------------


def _cell(text: str | None, limit: int = 220) -> str:
    """One markdown table cell: no pipes/newlines, clipped for readability."""
    value = (text or "").replace("|", "\\|").replace("\n", " ").strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def render_review_doc(report: dict) -> str:
    """Human-readable method note plus one table row per review case."""
    stats = report["evidence_stats"]
    counts = report["counts"]
    lines: list[str] = [
        "# Script review queue",
        "",
        "A `review` decision is a success, not a failure: it means the evidence",
        "does not support one spelling strongly enough, so a human decides",
        "instead of the pipeline forcing a guess. Nothing is dropped - every",
        "candidate, its count, its score and both model evidences are below.",
        "",
        "## Method",
        "",
        "Each candidate is scored from independent evidence:",
        "",
        f"- TECkit map agreement: **{WEIGHTS['map']}** (the headword actually converts to the candidate)",
        f"- Arabic consonant-skeleton agreement with the derivation tables: **{WEIGHTS['derivation']}**",
        f"- Harari fidel lexicon membership: **{WEIGHTS['fidel_exact']}** exact, **{WEIGHTS['fidel_substring']}** substring",
        f"- Dataset attestation count: **{WEIGHTS['count']}** per entry",
        f"- Each model pass vote: **{WEIGHTS['pass']}** (at most {2 * WEIGHTS['pass']} together)",
        "",
        f"A form is final only when it beats the runner-up by at least **{REVIEW_MARGIN}**.",
        "The weights are ordered by how direct the evidence is, and the margin is",
        "above what two agreeing opinions can produce alone.",
        "",
        "## Why these weights (measured on this dataset)",
        "",
        f"- The two passes agree on {stats['pass_agreement']['overall']['agree']}/"
        f"{stats['pass_agreement']['overall']['compared']} items "
        f"({stats['pass_agreement']['overall']['agreement_rate']:.1%}); "
        f"Ge'ez {stats['pass_agreement']['geez']['agreement_rate']:.1%}, "
        f"Arabic {stats['pass_agreement']['arabic']['agreement_rate']:.1%}. "
        "Opinion alone is therefore weak evidence.",
    ]
    for script in SCRIPTS:
        m = stats["map_unique"].get(script) or {}
        c = stats["count_unique_top"].get(script) or {}
        if m.get("items"):
            lines.append(
                f"- {script}: the map matches exactly one candidate for {m['items']} items; "
                f"pass 1 agrees with it {m['pass1_agrees']}/{m['items']}, "
                f"pass 2 {m['pass2_agrees']}/{m['items']}, both {m['both_agree']}/{m['items']}. "
                "This is why a map match outweighs both passes."
            )
        if c.get("items"):
            lines.append(
                f"- {script}: the highest attestation count is unique for {c['items']} items; "
                f"pass 1 agrees {c['pass1_agrees']}/{c['items']}, "
                f"pass 2 {c['pass2_agrees']}/{c['items']}. Counts help but are not a "
                "conversion, so they stay worth less than a map match."
            )
    holdout = stats.get("derivation_holdout") or {}
    lines.append(
        f"- The Arabic derivation's held-out consonant-skeleton accuracy is "
        f"{holdout.get('geez_to_arabic')} (Ge'ez->Arabic) and "
        f"{holdout.get('latin_to_arabic')} (Latin->Arabic), which places it "
        "below the map but above the passes."
    )
    fidel = stats.get("fidel_candidates") or {}
    lines.append(
        f"- The fidel lexicon contains {fidel.get('exact', 0)} Ge'ez candidates exactly "
        f"and {fidel.get('substring', 0)} only as substrings; "
        f"{fidel.get('none', 0)} are unattested. Sparse but direct."
    )
    lines += [
        "",
        "## Decisions",
        "",
        "| script | map | scored | agreed | review | total |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for script in SCRIPTS:
        row = report["by_script"][script]
        total = sum(row.values())
        lines.append(
            f"| {script} | {row['map']} | {row['scored']} | {row['agreed']} | "
            f"{row['review']} | {total} |"
        )
    lines += [
        f"| all | {counts['map']} | {counts['scored']} | {counts['agreed']} | "
        f"{counts['review']} | {sum(counts.values())} |",
        "",
        "## Review cases",
        "",
        "Scores are shown best first; `pass 1`/`pass 2` quote the model's own",
        "short evidence so a reviewer can see what each pass was thinking.",
        "",
        "| lexeme | script | candidates (count) | scores | pass 1 | pass 2 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for record in report["records"]:
        if record["method"] != "review":
            continue
        candidates = "; ".join(
            f"{row['form']} ({row['count']})" for row in record["scores"]
        )
        scores = "; ".join(
            f"{row['form']}: {row['score']:g}" for row in record["scores"]
        )
        lines.append(
            f"| {_cell(record['lexeme'], 60)} | {record['script']} | "
            f"{_cell(candidates, 120)} | {_cell(scores, 120)} | "
            f"{_cell(record['pass1']['form'], 30)} - {_cell(record['pass1']['evidence'])} | "
            f"{_cell(record['pass2']['form'], 30)} - {_cell(record['pass2']['evidence'])} |"
        )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _load_choices_by_id(path: str | Path, items: list[dict], label: str) -> dict[str, dict]:
    return validate_choices(items, load_choices(path), label)["by_id"]


def main(argv: list[str] | None = None) -> int:
    """Run the consolidation on the real artifacts and write both outputs."""
    parser = argparse.ArgumentParser(prog="harari_ctx.script_final")
    parser.add_argument("--items", default=DEFAULT_ITEMS)
    parser.add_argument("--pass1", default=DEFAULT_PASS1)
    parser.add_argument("--pass2", default=DEFAULT_PASS2)
    parser.add_argument("--derivation", default=DEFAULT_DERIVATION)
    parser.add_argument("--alignment", default=DEFAULT_ALIGNMENT)
    parser.add_argument("--crosscheck", default=DEFAULT_CROSSCHECK)
    parser.add_argument("--maps-dir", default=DEFAULT_MAPS_DIR)
    parser.add_argument("--fidel", default=DEFAULT_FIDEL)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--doc", default=DEFAULT_DOC)
    args = parser.parse_args(argv)

    items = json.loads(Path(args.items).read_text(encoding="utf-8"))
    pass1 = _load_choices_by_id(args.pass1, items, "pass1")
    pass2 = _load_choices_by_id(args.pass2, items, "pass2")
    derivation = json.loads(Path(args.derivation).read_text(encoding="utf-8"))
    fidel_lexicon = set(load_fidel_lexicon(args.fidel))
    maps_dir = Path(args.maps_dir)
    mapping, mapping_meta = build_mapping(
        resolve_map_path(maps_dir, ETHI_MAP_NAME),
        resolve_map_path(maps_dir, ARAB_MAP_NAME),
        sorted(fidel_lexicon),
    )
    inputs = {
        "items": args.items,
        "pass1": args.pass1,
        "pass2": args.pass2,
        "derivation": args.derivation,
        "alignment": args.alignment,
        "crosscheck": args.crosscheck,
        "maps_dir": args.maps_dir,
        "fidel": args.fidel,
        "mapping": mapping_meta,
    }
    report = build_report(
        items,
        mapping=mapping,
        pass1=pass1,
        pass2=pass2,
        derivation=derivation,
        fidel_lexicon=fidel_lexicon,
        inputs=inputs,
    )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    doc = Path(args.doc)
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(render_review_doc(report), encoding="utf-8")

    print(f"items={len(items)}")
    for script in SCRIPTS:
        row = report["by_script"][script]
        print(
            f"{script}: map={row['map']} scored={row['scored']} "
            f"agreed={row['agreed']} review={row['review']}"
        )
    print(f"wrote {out} and {doc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
