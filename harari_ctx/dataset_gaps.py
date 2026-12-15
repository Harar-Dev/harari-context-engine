"""Reconcile the dataset gaps that the backup diff exposed.

Why this module exists: comparing the pre-missing backups with the current
page extractions showed that the backups cannot restore anything, but it also
left 177 entries that do not line up with ``dataset.slim.json`` one-to-one:
12 whose normalized headword never appears and 165 whose headword appears with
different sense text.  A raw key mismatch is not proof that the merger lost
data - the dataset spells one word many ways and often folds several page
entries into one record - so each record is re-examined against the whole
book before it is called lost.

The method is deliberately conservative:

* a record is matched to a dataset entry by every available key (the
  ``normalize`` form, the canonical transliteration, the stored
  ``headword_normalized`` field, parenthesized variants) and, for a page
  record, by entries that came from the same page;
* if the page entry carries a Ge'ez or Arabic form, the dataset is also
  searched by that script form;
* the final choice is the entry whose sense text covers the page sense best,
  so a homonym with a similar spelling cannot win over the real entry.

The output is a review artifact, never an edit: ``results/dataset_gaps.json``
records the verdict, the matched entry, the evidence and a proposed correction
for every record.  The harari dataset is read-only from here.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .backup_diff import (
    DEFAULT_BACKUPS,
    DEFAULT_DATASET,
    DEFAULT_PAGES,
    DatasetIndex,
    compare_page,
    load_dataset_entries,
    load_page_entries,
    page_number,
)
from .normalize import normalize
from .translit import to_canonical

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "results" / "dataset_gaps.json"

#: A sense pair below this token overlap is treated as a real disagreement
#: rather than a paraphrase.  Kept low because Harari glosses are terse and
#: one changed word ("dry" / "stiff") already moves the overlap a lot.
REWORD_THRESHOLD = 0.5

#: How much of the page sense a candidate must cover before an "absent"
#: headword is declared merged rather than uncertain.  Half means the entry
#: explains at least half of the page text, which no unrelated homonym does.
ABSENT_MERGE_COVERAGE = 0.5

#: ``reword`` also covers notation-only differences (punctuation, diacritics,
#: a split sense), because the task's taxonomy has no separate "same content,
#: different string" bucket.
_PAREN_RE = re.compile(r"^\(([^)]*)\)(.*)$")


# ---------------------------------------------------------------------------
# Headword keys
# ---------------------------------------------------------------------------


def paren_variants(headword: str) -> set[str]:
    """Every spelling a parenthesized headword stands for.

    The book writes optional prefixes as ``(ad)däräqa``, meaning both
    ``addäräqa`` and ``däräqa``.  Without expanding that convention the
    dataset entry can never be found by its plain form.
    """
    out = {headword}
    out.add(re.sub(r"[()]", "", headword))
    out.add(re.sub(r"\([^)]*\)", "", headword))
    match = _PAREN_RE.match(headword or "")
    if match:
        prefix, rest = match.groups()
        out.add(prefix + rest)
        out.add(rest)
    return {v.strip() for v in out if v.strip()}


def match_keys(headword: str) -> set[str]:
    """Search keys for one headword: normalizer form plus canonical translit.

    Two spellings can agree under one key and not the other (``kāngi`` /
    ``kāŋi`` agree after normalization, ``ḫ`` / ``x`` only after
    transliteration), so both are kept.
    """
    keys: set[str] = set()
    for variant in paren_variants(headword or ""):
        keys.add(normalize(variant))
        keys.add(to_canonical(variant))
    return {key for key in keys if key}


def script_key(text: str | None) -> str:
    """Comparable form of a Ge'ez or Arabic headword.

    Length marks and Arabic vowel marks are notation, not identity, so they
    are removed; whitespace is dropped because the sources break syllables
    differently.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFC", str(text))
    kept = []
    for char in text:
        code = ord(char)
        if 0x135D <= code <= 0x135F:  # Ethiopic combining length marks
            continue
        if 0x064B <= code <= 0x065F:  # Arabic harakat
            continue
        if char.isspace():
            continue
        kept.append(char)
    return "".join(kept)


# ---------------------------------------------------------------------------
# Sense comparison
# ---------------------------------------------------------------------------


def tokenize(text: str) -> Counter:
    """Word multiset of a gloss, ignoring case, punctuation and diacritics.

    Multiset rather than set because a page that lists a sense twice is a
    duplicate, not a second meaning, and that difference should stay visible.
    """
    text = unicodedata.normalize("NFD", str(text or "")).lower()
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return Counter(token for token in text.split() if token)


def sense_tokens(senses) -> Counter:
    """Word multiset of a sense list (dicts with ``definition`` or strings)."""
    tokens: Counter = Counter()
    for sense in senses or []:
        if isinstance(sense, dict):
            sense = sense.get("definition") or ""
        tokens += tokenize(sense)
    return tokens


def _jaccard(a: Counter, b: Counter) -> float:
    inter = sum((a & b).values())
    union = sum((a | b).values())
    return inter / union if union else 0.0


def _coverage(page: Counter, dataset: Counter) -> float:
    total = sum(page.values())
    return sum((page & dataset).values()) / total if total else 0.0


def compare_senses(page_senses, dataset_senses) -> dict:
    """Classify one page sense list against one dataset sense list.

    ``superset`` means the dataset keeps everything the page says and adds
    more; ``subset`` means the page says something the dataset entry lacks;
    ``reword`` is a paraphrase or a notation-only difference; ``contradiction``
    is the low-overlap case a human has to read.
    """
    page = sense_tokens(page_senses)
    dataset = sense_tokens(dataset_senses)
    if page == dataset:
        verdict, detail = "reword", "notation_only"
    elif not (page - dataset):
        verdict, detail = "superset", "dataset_adds"
    elif not (dataset - page):
        verdict, detail = "subset", "dataset_lacks"
    elif _jaccard(page, dataset) >= REWORD_THRESHOLD:
        verdict, detail = "reword", "paraphrase"
    else:
        verdict, detail = "contradiction", "low_overlap"
    return {
        "verdict": verdict,
        "detail": detail,
        "jaccard": round(_jaccard(page, dataset), 3),
        "coverage_of_page": round(_coverage(page, dataset), 3),
        "page_tokens": sum(page.values()),
        "dataset_tokens": sum(dataset.values()),
        "only_on_page": sorted((page - dataset).elements()),
        "only_in_dataset": sorted((dataset - page).elements()),
    }


# ---------------------------------------------------------------------------
# Candidate search
# ---------------------------------------------------------------------------


class CandidateIndex:
    """Lookup tables that turn one page spelling into plausible dataset entries.

    Three independent routes are needed because each one alone misses real
    matches: the key index finds spelling variants, the same-page route finds
    entries whose headword was rewritten, and the script route finds entries
    when the Latin reading is an OCR fragment.
    """

    def __init__(self, entries: list[dict]) -> None:
        self.entries = entries
        self.by_key: dict[str, set[int]] = defaultdict(set)
        self.by_geez: dict[str, set[int]] = defaultdict(set)
        self.by_arabic: dict[str, set[int]] = defaultdict(set)
        self.by_page: dict[int, set[int]] = defaultdict(set)
        self._normalized: list[str] = []
        for i, entry in enumerate(entries):
            headword = entry.get("headword") or ""
            for key in match_keys(headword):
                self.by_key[key].add(i)
            stored = entry.get("headword_normalized")
            if stored:
                self.by_key[stored].add(i)
                for key in match_keys(stored):
                    self.by_key[key].add(i)
            if entry.get("headword_geez"):
                self.by_geez[script_key(entry["headword_geez"])].add(i)
            if entry.get("headword_arabic"):
                self.by_arabic[script_key(entry["headword_arabic"])].add(i)
            page = (entry.get("source") or {}).get("page")
            if page is not None:
                self.by_page[page].add(i)
            self._normalized.append(
                stored or normalize(headword))

    def search(self, headword: str, page: int | None = None,
               geez: str | None = None, arabic: str | None = None) -> set[int]:
        """Dataset indices worth scoring for one page record."""
        found: set[int] = set()
        stems = match_keys(headword)
        for key in stems:
            found |= self.by_key.get(key, set())
        # Substring search catches headwords the merger rewrote around the
        # stem (kāngi -> kāŋi, (ta)gəba -> (a)gäba).
        for i, normalized in enumerate(self._normalized):
            if any(len(stem) >= 3 and (stem in normalized or normalized in stem)
                   for stem in stems):
                found.add(i)
        if page is not None:
            found |= self.by_page.get(page, set())
        if geez and script_key(geez) in self.by_geez:
            found |= self.by_geez[script_key(geez)]
        if arabic and script_key(arabic) in self.by_arabic:
            found |= self.by_arabic[script_key(arabic)]
        return found

    def rank(self, headword: str, page_senses, page: int | None = None,
             geez: str | None = None, arabic: str | None = None) -> list[dict]:
        """Score every candidate by how well its senses explain the page.

        Coverage of the page text comes first: a homonym can share a spelling
        and a page but not the meaning, and only the meaning decides the
        verdict.  Headword similarity and same-page origin are tie-breakers.
        """
        page_tokens = sense_tokens(page_senses)
        ranked = []
        for i in self.search(headword, page, geez, arabic):
            entry = self.entries[i]
            dataset_tokens = sense_tokens(entry.get("senses") or [])
            # Containment in one sense, not Jaccard: a long etymology line
            # should still count as "this sense explains the page", while
            # two unrelated short senses that each cover half must not add
            # up to a match.
            per_sense = [
                _coverage(page_tokens, sense_tokens([sense]))
                for sense in entry.get("senses") or []
            ] or [0.0]
            coverage = _coverage(page_tokens, dataset_tokens)
            jaccard = _jaccard(page_tokens, dataset_tokens)
            best_sense = max(per_sense)
            same_page = bool(
                page is not None
                and (entry.get("source") or {}).get("page") == page)
            similarity = difflib.SequenceMatcher(
                None, normalize(headword),
                normalize(entry.get("headword") or "")).ratio()
            score = (3 * coverage + 2 * best_sense + jaccard
                     + 0.5 * bool(same_page) + 0.5 * similarity)
            ranked.append({
                "id": entry.get("id"),
                "headword": entry.get("headword"),
                "headword_normalized": entry.get("headword_normalized"),
                "headword_geez": entry.get("headword_geez"),
                "headword_arabic": entry.get("headword_arabic"),
                "source_page": (entry.get("source") or {}).get("page"),
                "senses": [
                    (sense.get("definition") if isinstance(sense, dict)
                     else str(sense))
                    for sense in entry.get("senses") or []
                ],
                "score": round(score, 3),
                "coverage_of_page": round(coverage, 3),
                "best_sense_coverage": round(best_sense, 3),
                "jaccard": round(jaccard, 3),
                "same_page": same_page,
                "headword_similarity": round(similarity, 3),
            })
        ranked.sort(
            key=lambda item: (
                -item["score"], -item["coverage_of_page"],
                -item["best_sense_coverage"], -item["jaccard"],
                item["id"] or ""))
        return ranked


# ---------------------------------------------------------------------------
# Per-record verdicts
# ---------------------------------------------------------------------------


def _entry_senses(ranked_entry: dict) -> list[str]:
    return [sense for sense in ranked_entry.get("senses") or [] if sense]


def _why_key_missed(record: dict, entry: dict) -> str:
    """Explain the exact-key miss without blaming the merger."""
    page_key = record.get("headword_normalized") or ""
    dataset_key = normalize(entry.get("headword") or "")
    stored = entry.get("headword_normalized")
    bits = []
    if page_key != dataset_key:
        bits.append(
            f"normalized keys differ: page {page_key!r} vs dataset {dataset_key!r}")
    if stored and stored != dataset_key:
        bits.append(f"dataset stores headword_normalized={stored!r}")
    if "(" in (record.get("headword") or ""):
        bits.append("page headword is a parenthesized variant")
    if entry.get("same_page"):
        bits.append("the matching entry is on the same page")
    return "; ".join(bits) or "sense text differs"


def _absence_reason(record: dict, entries: list[dict],
                    page_records: list[dict]) -> str:
    """Best explanation for a headword that really has no dataset entry.

    Only used when no candidate covers the sense; the categories mirror the
    ways an entry can legitimately disappear: it was an index line, a
    duplicate of another page entry, or an OCR fragment.
    """
    headword = record.get("headword") or ""
    page = record.get("page")
    for entry in entries:
        label = ((entry.get("source") or {}).get("label") or "").lower()
        if "index" in label:
            return "index_only"
    key = (record.get("headword_normalized"),
           record.get("senses_normalized"))
    twins = [
        other for other in page_records
        if other is not record and other.get("page") == page
        and (other.get("headword_normalized"),
             other.get("senses_normalized")) == key
    ]
    if twins:
        return "duplicate"
    if len(normalize(headword)) <= 2 or headword.count("'") % 2:
        return "ocr_fragment"
    return "no_entry_found"


def classify_absent(record: dict, entries: list[dict],
                    ranked: list[dict],
                    page_records: list[dict]) -> dict:
    """Decide whether an "absent" headword was renamed, lost, or is unknown.

    A high sense coverage means the word exists under another spelling; a
    zero-coverage candidate is just a substring neighbour and proves nothing.
    """
    best = ranked[0] if ranked else None
    if best is None:
        verdict = "truly_absent"
        reason = _absence_reason(record, entries, page_records)
    elif best["coverage_of_page"] >= ABSENT_MERGE_COVERAGE:
        verdict = "merged_under_variant"
        reason = "headword rewritten but sense matches"
    elif best["coverage_of_page"] > 0:
        verdict = "uncertain"
        reason = "partial sense overlap with a candidate"
    else:
        verdict = "truly_absent"
        reason = _absence_reason(record, entries, page_records)

    matched = None
    correction = None
    if verdict == "merged_under_variant" and best:
        matched = best
        # The entry exists; what is missing is the page spelling as an
        # access path.  An alias is the smallest correction that would let
        # the merger find it next time, and it invents no new entry.
        correction = {
            "action": "add_alias",
            "entry": best["id"],
            "alias": record.get("headword"),
            "reason": "the page spelling does not reach the existing entry",
            "quoted_from_page": record.get("quote", {}).get("senses"),
            "confidence": (
                "high" if best["jaccard"] >= 0.99 else "medium"),
        }
    return {
        "verdict": verdict,
        "reason": reason,
        "matched_entry": matched,
        "alternates": ranked[1:4],
        "proposed_correction": correction,
        "evidence": {
            "why_exact_key_missed": (
                _why_key_missed(record, best) if best else None),
            "best_coverage_of_page": (
                best["coverage_of_page"] if best else 0.0),
            "page_geez": record.get("page_geez"),
            "page_arabic": record.get("page_arabic"),
            "script_searched": bool(
                record.get("page_geez") or record.get("page_arabic")),
        },
    }


def _find_sense_elsewhere(record: dict, ranked: list[dict]) -> dict | None:
    """Look for the part of the page sense the best entry lacks.

    If a sibling entry already carries it, the honest correction is a pointer,
    not a new sense; if nothing carries it, the page text can be proposed.
    """
    page_tokens = sense_tokens(record.get("quote", {}).get("senses"))
    best = ranked[0] if ranked else None
    if not best:
        return None
    missing = page_tokens - sense_tokens(_entry_senses(best))
    if not missing:
        return None
    if set(missing) <= set(sense_tokens(_entry_senses(best))):
        # The page repeated a sense the entry already has once; nothing was
        # lost, so proposing a second copy would be wrong.
        return None
    for candidate in ranked[1:]:
        if not (missing - sense_tokens(_entry_senses(candidate))):
            return {
                "action": "cross_reference",
                "entry": best["id"],
                "target": candidate["id"],
                "reason": "the page sense is already under a sibling entry",
                "quoted_from_page": record.get("quote", {}).get("senses"),
                "confidence": "high",
            }
    return {
        "action": "add_sense",
        "entry": best["id"],
        "text": " ".join(sorted(missing.elements())),
        "reason": "the page sense is not present anywhere in the dataset",
        "quoted_from_page": record.get("quote", {}).get("senses"),
        "confidence": "medium",
    }


def classify_sense_mismatch(record: dict, ranked: list[dict]) -> dict:
    """Compare a page sense with the entry that best explains it."""
    if not ranked:
        return {
            "verdict": "contradiction",
            "detail": "no_candidate",
            "matched_entry": None,
            "alternates": [],
            "evidence": compare_senses(
                record.get("quote", {}).get("senses"), []),
            "proposed_correction": None,
        }
    best = ranked[0]
    dataset_senses = _entry_senses(best)
    evidence = compare_senses(
        record.get("quote", {}).get("senses"), dataset_senses)
    verdict = evidence["verdict"]

    correction = None
    if verdict == "contradiction":
        correction = {
            "action": "replace_sense",
            "entry": best["id"],
            "text": " | ".join(
                str(sense) for sense in
                record.get("quote", {}).get("senses") or []),
            "reason": "dataset sense does not overlap the page extraction",
            "quoted_from_page": record.get("quote", {}).get("senses"),
            "confidence": "low",
        }
    elif verdict == "subset":
        correction = _find_sense_elsewhere(record, ranked)
    elif verdict == "reword" and evidence["detail"] == "paraphrase":
        correction = {
            "action": "align_wording",
            "entry": best["id"],
            "text": " | ".join(
                str(sense) for sense in
                record.get("quote", {}).get("senses") or []),
            "reason": "same meaning, different wording",
            "quoted_from_page": record.get("quote", {}).get("senses"),
            "confidence": "low",
        }

    return {
        "verdict": verdict,
        "detail": evidence["detail"],
        "matched_entry": best,
        "alternates": ranked[1:4],
        "evidence": evidence,
        "proposed_correction": correction,
    }


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------


def _script_forms(pages_dir: Path) -> dict[tuple, tuple]:
    """Map (page, entry key) to the Ge'ez/Arabic forms the page carries.

    ``backup_diff`` keeps only Latin fields in its records, so the script
    forms have to be recovered from the page files by their entry key.
    """
    forms: dict[tuple, tuple] = {}
    for path in sorted(pages_dir.glob("page_*.json"), key=page_number):
        page = page_number(path)
        for entry in load_page_entries(path):
            key = (
                normalize(str(entry.get("headword") or "")),
                normalize(" | ".join(
                    str(sense.get("definition") or "")
                    for sense in entry.get("senses") or [])),
            )
            forms[(page, key)] = (
                entry.get("headword_geez"), entry.get("headword_arabic"))
    return forms


def build_report(backups: Path = DEFAULT_BACKUPS,
                 pages: Path = DEFAULT_PAGES,
                 dataset: Path = DEFAULT_DATASET) -> dict:
    """Recompute the 177 gap records and reconcile each one.

    The records are recomputed from the same inputs as ``backup_diff`` instead
    of read from its artifact, because that artifact keeps only three examples
    per page and the gap records are not among them.
    """
    entries = load_dataset_entries(dataset)
    index = CandidateIndex(entries)
    dataset_index = DatasetIndex(entries)
    scripts = _script_forms(pages)

    records: list[dict] = []
    for backup_path in sorted(backups.glob("page_*.json"), key=page_number):
        page = page_number(backup_path)
        current_path = pages / backup_path.name
        current = load_page_entries(current_path) if current_path.exists() else []
        for record in compare_page(
                page, load_page_entries(backup_path), current, dataset_index):
            if record["presence"] != "in_both":
                continue
            if record["dataset_status"] not in (
                    "headword_in_dataset", "headword_absent"):
                continue
            record = dict(record)
            record["page_geez"], record["page_arabic"] = scripts.get(
                (page, (record["headword_normalized"],
                        record["senses_normalized"])), (None, None))
            records.append(record)

    absent_records = [
        r for r in records if r["dataset_status"] == "headword_absent"]
    sense_records = [
        r for r in records if r["dataset_status"] == "headword_in_dataset"]

    absent_out = []
    for record in absent_records:
        ranked = index.rank(
            record["headword"], record["quote"]["senses"], record["page"],
            record.get("page_geez"), record.get("page_arabic"))
        absent_out.append({
            "kind": "absent_headword",
            "page": record["page"],
            "headword": record["headword"],
            "headword_normalized": record["headword_normalized"],
            "page_senses": record["quote"]["senses"],
            "page_geez": record.get("page_geez"),
            "page_arabic": record.get("page_arabic"),
            **classify_absent(record, entries, ranked, records),
        })

    sense_out = []
    for record in sense_records:
        ranked = index.rank(
            record["headword"], record["quote"]["senses"], record["page"],
            record.get("page_geez"), record.get("page_arabic"))
        sense_out.append({
            "kind": "sense_mismatch",
            "page": record["page"],
            "headword": record["headword"],
            "headword_normalized": record["headword_normalized"],
            "page_senses": record["quote"]["senses"],
            "page_geez": record.get("page_geez"),
            "page_arabic": record.get("page_arabic"),
            **classify_sense_mismatch(record, ranked),
        })

    def counts(items: list[dict]) -> dict:
        return dict(sorted(Counter(i["verdict"] for i in items).items()))

    corrections = [
        item["proposed_correction"] for item in absent_out + sense_out
        if item.get("proposed_correction")]
    return {
        "source": {
            "backups": str(backups),
            "pages": str(pages),
            "dataset": str(dataset),
            "diff_records": "recomputed with harari_ctx.backup_diff.compare_page",
        },
        "method": (
            "for each backup/current entry that the dataset does not match "
            "exactly, search the dataset by normalized form, canonical "
            "transliteration, stored headword_normalized, parenthesized "
            "variant, Ge'ez/Arabic form and same page; score candidates by "
            "coverage of the page sense; then classify the best entry"
        ),
        "summary": {
            "records": len(records),
            "absent_headword": {
                "records": len(absent_out),
                "verdicts": counts(absent_out),
            },
            "sense_mismatch": {
                "records": len(sense_out),
                "verdicts": counts(sense_out),
            },
            "proposed_corrections": {
                "total": len(corrections),
                "by_action": dict(sorted(Counter(
                    c["action"] for c in corrections).items())),
                "by_confidence": dict(sorted(Counter(
                    c["confidence"] for c in corrections).items())),
            },
        },
        "absent_headwords": absent_out,
        "sense_mismatches": sense_out,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reconcile the dataset gaps exposed by the backup diff.")
    parser.add_argument("--backups", type=Path, default=DEFAULT_BACKUPS)
    parser.add_argument("--pages", type=Path, default=DEFAULT_PAGES)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    report = build_report(args.backups, args.pages, args.dataset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")

    summary = report["summary"]
    print(f"records         : {summary['records']}")
    for name in ("absent_headword", "sense_mismatch"):
        section = summary[name]
        print(f"{name:16s}: {section['records']} {section['verdicts']}")
    print(f"corrections     : {summary['proposed_corrections']['total']} "
          f"{summary['proposed_corrections']['by_confidence']}")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
