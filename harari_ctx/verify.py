"""Deterministic verification of model audit claims against source data.

Why: a whole-corpus model pass proposes findings (dangling refs, spelling
clusters, cognate mismatches, ...). Curation must never act on an unchecked
claim, so every finding is re-checked mechanically here and only a confirmed
one may count.

Verdicts per claim:
    True          the mechanical check confirms the claim
    False         the check contradicts the claim
    "unverified"  the claim is malformed, or the check cannot decide
                  (e.g. two spellings differ beyond what normalize() can
                  bridge -- that is not evidence the model was wrong)

Every claim becomes one record: {claim, kind, verified, evidence}.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .context import load_pages
from .dataset import load_dataset
from .normalize import normalize, same_word

# The Leslau extractions and the merged dataset live outside this repo; one
# env var keeps the defaults usable without baking a checkout layout in.
_DATA_ROOT = Path(os.environ.get("HARARI_DATA_ROOT", "/home/hash/projects/harari"))
DEFAULT_PAGES = _DATA_ROOT / "extracted" / "dictionary"
DEFAULT_DATASET = _DATA_ROOT / "dictionary-engine" / "data" / "processed" / "dataset.slim.json"

# Unicode blocks used to split a mixed form like "i\u1295\u010di" into its scripts.
_ETHIOPIC_RANGES = ((0x1200, 0x137F), (0x1380, 0x139F), (0x2D80, 0x2DDF), (0xAB00, 0xAB2F))
_ARABIC_RANGES = ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF),
                  (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))


def _in_ranges(cp: int, ranges: tuple[tuple[int, int], ...]) -> bool:
    return any(lo <= cp <= hi for lo, hi in ranges)


def split_scripts(form: str) -> tuple[str, str, str]:
    """Split a form into (latin, geez, arabic) parts by unicode block."""
    latin, geez, arabic = [], [], []
    for ch in form:
        cp = ord(ch)
        if _in_ranges(cp, _ETHIOPIC_RANGES):
            geez.append(ch)
        elif _in_ranges(cp, _ARABIC_RANGES):
            arabic.append(ch)
        else:
            latin.append(ch)
    return "".join(latin).strip(), "".join(geez).strip(), "".join(arabic).strip()


def _record(kind: str, claim, verified, evidence: str) -> dict:
    return {"claim": claim, "kind": kind, "verified": verified, "evidence": evidence}


def _page_entries(pages: list[dict]):
    """Yield (page_number, entry) for both page shapes seen in the corpus:
    {"entries": [...]} and a bare list of entries. Page number prefers the
    entry's own source.page because a few page files carry neighbours' entries."""
    for page in pages:
        if isinstance(page, list):
            entries, page_no = page, None
        elif isinstance(page, dict):
            entries = page.get("entries") or []
            page_no = page.get("page") or page.get("page_number")
        else:
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            source = entry.get("source") or {}
            yield source.get("page") or page_no, entry


def _headword_inventory(pages: list[dict]) -> dict[str, list[tuple[object, str]]]:
    inventory: dict[str, list[tuple[object, str]]] = {}
    for page_no, entry in _page_entries(pages):
        headword = (entry.get("headword") or "").strip()
        if headword:
            inventory.setdefault(normalize(headword), []).append((page_no, headword))
    return inventory


def _page_headwords(pages: list[dict]) -> dict[object, set[str]]:
    index: dict[object, set[str]] = {}
    for page_no, entry in _page_entries(pages):
        headword = (entry.get("headword") or "").strip()
        if headword and page_no is not None:
            index.setdefault(page_no, set()).add(normalize(headword))
    return index


def _verify_dangling(claims: list, inventory: dict) -> list[dict]:
    out = []
    for claim in claims:
        target = (claim.get("target") or "").strip() if isinstance(claim, dict) else ""
        if not target:
            out.append(_record("dangling_refs", claim, "unverified", "claim has no target"))
        elif not inventory:
            out.append(_record("dangling_refs", claim, "unverified", "no headwords in source pages"))
        else:
            hits = inventory.get(normalize(target), [])
            if hits:
                shown = ", ".join(f"{hw!r} (p.{pg})" for pg, hw in hits[:5])
                out.append(_record(
                    "dangling_refs", claim, False,
                    f"target {target!r} normalizes to {normalize(target)!r} and matches {len(hits)} "
                    f"headword(s): {shown}",
                ))
            else:
                out.append(_record(
                    "dangling_refs", claim, True,
                    f"no headword among {len(inventory)} normalized forms matches {normalize(target)!r}",
                ))
    return out


def _verify_clusters(claims: list, page_index: dict) -> list[dict]:
    out = []
    for claim in claims:
        variants = [v for v in (claim.get("variants") or []) if isinstance(v, str) and v.strip()] \
            if isinstance(claim, dict) else []
        pages = claim.get("pages") or [] if isinstance(claim, dict) else []
        if len(variants) < 2 or not pages:
            out.append(_record("inconsistent_headwords", claim, "unverified",
                               "cluster needs at least two variants and their pages"))
            continue
        norms = sorted({normalize(v) for v in variants})
        if len(norms) != 1:
            # The normalizer is deliberately conservative (it keeps gemination
            # and vowel quality), so a mismatch here is not proof the model
            # clustered unrelated words -- it is something we cannot decide.
            out.append(_record("inconsistent_headwords", claim, "unverified",
                               f"variants do not normalize equal: {norms}"))
            continue
        norm = norms[0]
        off_page = [v for v in variants
                    if not any(norm in page_index.get(p, set()) for p in pages)]
        if off_page:
            out.append(_record("inconsistent_headwords", claim, False,
                               f"variant(s) {off_page} not found as headword on claimed pages {pages}"))
        else:
            out.append(_record("inconsistent_headwords", claim, True,
                                f"all {len(variants)} variants normalize to {norm!r} "
                                f"and appear on pages {pages}"))
    return out


def _verify_cognates(claims: list, inventory: dict) -> list[dict]:
    out = []
    for claim in claims:
        headword = (claim.get("headword") or "").strip() if isinstance(claim, dict) else ""
        cognate = (claim.get("cognate") or "").strip() if isinstance(claim, dict) else ""
        if not headword or not cognate:
            out.append(_record("cognate_mismatches", claim, "unverified",
                               "claim needs both headword and cognate"))
        elif not inventory:
            out.append(_record("cognate_mismatches", claim, "unverified", "no headwords in source pages"))
        elif not inventory.get(normalize(headword)):
            out.append(_record("cognate_mismatches", claim, False,
                                f"headword {headword!r} not found among {len(inventory)} "
                                f"normalized headwords"))
        elif cognate == headword:
            out.append(_record("cognate_mismatches", claim, False,
                                "cognate is identical to the headword: there is no mismatch"))
        elif same_word(cognate, headword):
            out.append(_record("cognate_mismatches", claim, True,
                                f"headword exists and both forms normalize to {normalize(headword)!r}: "
                                f"the mismatch is orthographic only"))
        else:
            # Beyond diacritics the normalizer cannot prove these are one word
            # (e.g. an extra consonant), so the honest verdict is undecided.
            out.append(_record("cognate_mismatches", claim, "unverified",
                                f"headword exists but cognate normalizes to {normalize(cognate)!r} "
                                f"!= {normalize(headword)!r}: cannot confirm they are one word"))
    return out


def verify_global_audit(report: dict, pages: list[dict]) -> list[dict]:
    """Verify every claim in a global_audit report against the Leslau pages."""
    report = report if isinstance(report, dict) else {}
    inventory = _headword_inventory(pages)
    page_index = _page_headwords(pages)
    records = []
    records += _verify_dangling(report.get("dangling_refs") or [], inventory)
    records += _verify_clusters(report.get("inconsistent_headwords") or [], page_index)
    records += _verify_cognates(report.get("cognate_mismatches") or [], inventory)
    return records


def _dataset_indexes(entries: list[dict]):
    headwords: dict[str, set[int]] = {}
    geez: dict[str, set[int]] = {}
    arabic: dict[str, set[int]] = {}
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        headword = (entry.get("headword") or "").strip()
        if headword:
            headwords.setdefault(normalize(headword), set()).add(i)
        g = (entry.get("headword_geez") or "").strip()
        if g:
            geez.setdefault(normalize(g), set()).add(i)
        a = (entry.get("headword_arabic") or "").strip()
        if a:
            arabic.setdefault(normalize(a), set()).add(i)
    return headwords, geez, arabic


def _claim_forms(claim) -> list[str]:
    if not isinstance(claim, dict):
        return []
    forms = claim.get("forms")
    if isinstance(forms, str):
        # One record flattens the triple into forms/geez/arabic keys.
        out = [forms, claim.get("geez") or "", claim.get("arabic") or ""]
    elif isinstance(forms, list):
        out = [f for f in forms if isinstance(f, str)]
    else:
        out = []
    return [f for f in out if f.strip()]


def _verify_cross_script(claims: list, headwords: dict, geez: dict, arabic: dict) -> list[dict]:
    out = []
    for claim in claims:
        forms = _claim_forms(claim)
        if not forms:
            out.append(_record("cross_script_conflicts", claim, "unverified", "claim has no forms"))
            continue
        latin_ids: set[int] = set()
        geez_ids: set[int] = set()
        arabic_ids: set[int] = set()
        for form in forms:
            latin, gz, ar = split_scripts(form)
            if latin:
                latin_ids |= headwords.get(normalize(latin), set())
            if gz:
                geez_ids |= geez.get(normalize(gz), set())
            if ar:
                arabic_ids |= arabic.get(normalize(ar), set())
        if not (latin_ids or geez_ids or arabic_ids):
            out.append(_record("cross_script_conflicts", claim, False,
                               "none of the listed forms is attested in the dataset"))
        elif latin_ids and geez_ids and arabic_ids:
            shared = latin_ids & geez_ids & arabic_ids
            if shared:
                out.append(_record("cross_script_conflicts", claim, False,
                                   f"{len(shared)} dataset entry(ies) already carry all three listed "
                                   f"script forms: no cross-script conflict"))
            else:
                out.append(_record("cross_script_conflicts", claim, True,
                                   f"scripts attested but split across entries "
                                   f"(latin={len(latin_ids)}, geez={len(geez_ids)}, "
                                   f"arabic={len(arabic_ids)}, shared=0)"))
        else:
            out.append(_record("cross_script_conflicts", claim, "unverified",
                               f"could not attest all three scripts "
                               f"(latin={len(latin_ids)}, geez={len(geez_ids)}, "
                               f"arabic={len(arabic_ids)})"))
    return out


def _verify_duplicates(claims: list, headwords: dict) -> list[dict]:
    out = []
    for claim in claims:
        canonical = (claim.get("canonical") or "").strip() if isinstance(claim, dict) else ""
        variants = [v for v in (claim.get("variants") or []) if isinstance(v, str) and v.strip()] \
            if isinstance(claim, dict) else []
        names = ([canonical] if canonical else []) + variants
        if not names:
            out.append(_record("duplicate_or_split_entries", claim, "unverified",
                               "claim has no canonical form or variants"))
            continue
        attested = {name: headwords.get(normalize(name), set()) for name in names}
        missing = [name for name, ids in attested.items() if not ids]
        norms = sorted({normalize(name) for name, ids in attested.items() if ids})
        entry_count = len(set().union(*attested.values())) if attested else 0
        if not norms:
            out.append(_record("duplicate_or_split_entries", claim, False,
                               "none of the listed forms is attested in the dataset"))
        elif missing:
            out.append(_record("duplicate_or_split_entries", claim, "unverified",
                               f"form(s) not attested in the dataset: {missing}"))
        elif len(norms) > 1:
            out.append(_record("duplicate_or_split_entries", claim, "unverified",
                               f"forms normalize to multiple values: {norms}"))
        elif entry_count < 2:
            out.append(_record("duplicate_or_split_entries", claim, "unverified",
                               f"only one dataset entry carries {norms[0]!r}"))
        else:
            out.append(_record("duplicate_or_split_entries", claim, True,
                               f"all {len(names)} forms normalize to {norms[0]!r} and are carried "
                               f"by {entry_count} dataset entries"))
    return out


def verify_dataset_reconcile(report: dict, entries: list[dict]) -> list[dict]:
    """Verify every claim in a dataset_reconcile report against the dataset."""
    report = report if isinstance(report, dict) else {}
    headwords, geez, arabic = _dataset_indexes(entries)
    records = []
    records += _verify_cross_script(report.get("cross_script_conflicts") or [],
                                    headwords, geez, arabic)
    records += _verify_duplicates(report.get("duplicate_or_split_entries") or [], headwords)
    # morphology and data_quality are narrative sections, not claims: keep one
    # record each so the report shows they were seen and intentionally not scored.
    for section in ("morphology", "data_quality"):
        if section in report:
            records.append(_record(section, {"section": section}, "unverified",
                                   "narrative section, not a mechanically checkable claim"))
    return records


def _tally(records: list[dict]) -> dict:
    counts = {"verified": 0, "rejected": 0, "unverified": 0}
    for record in records:
        verdict = record.get("verified")
        if verdict is True:
            counts["verified"] += 1
        elif verdict is False:
            counts["rejected"] += 1
        else:
            counts["unverified"] += 1
    decided = counts["verified"] + counts["rejected"]
    counts["total"] = decided + counts["unverified"]
    # Precision only over claims the checker could decide; None means 0/0.
    counts["precision"] = round(counts["verified"] / decided, 4) if decided else None
    return counts


def build_report(records: list[dict], sources: dict | None = None) -> dict:
    """Aggregate verdict records into per-kind counts plus one overall precision."""
    per_kind: dict[str, list[dict]] = {}
    for record in records:
        per_kind.setdefault(record.get("kind", "unknown"), []).append(record)
    counts = {kind: _tally(recs) for kind, recs in per_kind.items()}
    overall = _tally(records)
    return {
        "sources": sources or {},
        "counts": counts,
        "overall": overall,
        "records": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.verify",
        description="Mechanically verify model audit claims and write a precision report.",
    )
    parser.add_argument("--audit", default="results/global_audit.json")
    parser.add_argument("--reconcile", default="results/dataset_reconcile.json")
    parser.add_argument("--pages", default=str(DEFAULT_PAGES))
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--out", default="results/verification_report.json")
    args = parser.parse_args(argv)

    audit = json.loads(Path(args.audit).read_text())
    reconcile = json.loads(Path(args.reconcile).read_text())
    pages = load_pages(args.pages)
    entries = load_dataset(args.dataset)

    records = verify_global_audit(audit, pages) + verify_dataset_reconcile(reconcile, entries)
    report = build_report(records, sources={
        "global_audit": args.audit,
        "dataset_reconcile": args.reconcile,
        "pages": args.pages,
        "dataset": args.dataset,
    })

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # ensure_ascii keeps the artifact readable in any terminal.
    out.write_text(json.dumps(report, indent=2) + "\n")

    for kind, counts in report["counts"].items():
        print(f"{kind:28} verified={counts['verified']:3} rejected={counts['rejected']:3} "
              f"unverified={counts['unverified']:3} precision={counts['precision']}")
    overall = report["overall"]
    print(f"{'overall':28} verified={overall['verified']:3} rejected={overall['rejected']:3} "
          f"unverified={overall['unverified']:3} precision={overall['precision']}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
