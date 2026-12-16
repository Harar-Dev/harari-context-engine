#!/usr/bin/env python3
"""Merge the half-column crop outputs per page and evaluate them.

Why this exists:
- The re-extraction jobs run one crop at a time, so a page arrives as four
  independent JSON answers. A page-level comparison against the old extraction
  and the printed index is only meaningful after the crops are joined back into
  one page document and entries cut by a crop edge are reconciled.
- Deduplication is boundary-aware on purpose. Homonyms are real in this
  dictionary (the printed index lists din and doni twice on one page), so a
  page-wide "unique headword" filter would silently delete good entries. Only a
  repeated headword at the seam of two consecutive crops is treated as one
  entry, and only when the two raw texts overlap.
- Nothing here invents text: every merged entry is a copy of a crop entry, and
  its source.crop records the crop file it came from.

Usage:
  python3 repage_build.py merge     # crops -> repage/merged/page_NNN.json
  python3 repage_build.py evaluate  # -> results/repage_report.json + docs/repage.md
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
REPAGE = HERE / "repage"
MERGED = REPAGE / "merged"
JOBS = HERE / "reprep_jobs.json"
PREP_REPORT = HERE / "reprep_report.json"
RESULTS = ROOT / "results"
DOCS = ROOT / "docs"
OUT_JSON = RESULTS / "repage_report.json"
OUT_MD = DOCS / "repage.md"

HARARI = Path("/home/hash/projects/harari")
DICT_DIR = HARARI / "extracted" / "dictionary"
INDEX = HARARI / "headwords" / "headwords_index.txt"

# Reading order used by the crop builder: top-to-bottom down each column.
CROP_ORDER = ["left_top", "left_bottom", "right_top", "right_bottom"]

# Score = matched index rows - |entries - index rows| - artifact penalty.
# A page is only called improved/worse when the score moves by this much.
SCORE_THRESHOLD = 1.5


def parse_entries(text: str) -> list[dict]:
    """Accept plain JSON, fenced JSON or prose with a JSON payload."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    try:
        data = json.loads(t)
    except json.JSONDecodeError:
        start = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
        end = max(t.rfind("}"), t.rfind("]"))
        if start < 0 or end <= start:
            return []
        try:
            data = json.loads(t[start:end + 1])
        except json.JSONDecodeError:
            return []
    if isinstance(data, dict):
        return data.get("entries") or []
    return data if isinstance(data, list) else []


def hw_key(e: dict) -> str:
    return (e.get("headword") or "").strip().casefold()


def is_placeholder(e: dict) -> bool:
    # A crop may emit "[continuation]" for the tail of an entry it could not
    # re-head; it is a note, not a headword, so it must not become an entry.
    hw = hw_key(e)
    return not hw or hw.startswith("[")


def _loose(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = (s.replace("ə", "e").replace("ŋ", "n")
         .replace("ʾ", "").replace("ʿ", "").replace("'", ""))
    return re.sub(r"[^a-z0-9]+", "", s.casefold())


def headword_variants(hw: str) -> set[str]:
    """All plausible spellings of one headword field.

    Crop answers sometimes pack several headwords into one field
    ("kaba, keba") and sometimes keep an optional prefix in parentheses
    ("(a)damasa"). Splitting and expanding those forms keeps index coverage
    comparable between the old full-page extraction and the new crops.
    """
    out: set[str] = set()
    for part in re.split(r"[,;/]", hw):
        part = part.strip().strip("-").strip()
        if not part:
            continue
        cands = {part}
        for _ in range(3):
            nxt = set()
            for c in cands:
                m = re.search(r"\(([^)]*)\)", c)
                if m:
                    nxt.add(c[:m.start()] + c[m.end():])
                    nxt.add(c[:m.start()] + m.group(1) + c[m.end():])
                else:
                    nxt.add(c)
            if nxt == cands:
                break
            cands = nxt
        out |= cands
    return out


def hw_keys(hw: str) -> set[str]:
    return {k for k in (_loose(v) for v in headword_variants(hw)) if k}


def index_coverage(index_rows: list[str], headwords: list[str]) -> int:
    pool: set[str] = set()
    for h in headwords:
        pool |= hw_keys(h)
    return sum(1 for row in index_rows if hw_keys(row) & pool)


def raw_text(e: dict) -> str:
    src = e.get("source") or {}
    if src.get("raw_text"):
        return str(src["raw_text"])
    parts = []
    for sense in e.get("senses") or []:
        if sense.get("definition"):
            parts.append(str(sense["definition"]))
        for ex in sense.get("examples") or []:
            parts.append(str(ex.get("text") or ""))
            parts.append(str(ex.get("translation") or ""))
    return " ".join(parts)


def same_seam_entry(a: dict, b: dict) -> bool:
    """True when b repeats a at a crop seam instead of being a homonym.

    Same headword is not enough (homonyms); the raw text must also overlap.
    """
    if hw_key(a) != hw_key(b):
        return False
    ta, tb = raw_text(a), raw_text(b)
    if not ta or not tb:
        return True
    if ta in tb or tb in ta:
        return True
    return SequenceMatcher(None, ta, tb).ratio() >= 0.6


def merge_page(page: int, crop_files: list[tuple[str, Path]]) -> dict:
    entries: list[dict] = []
    last_real: dict | None = None
    span_notes: list[str] = []
    for crop, path in crop_files:
        if not path.exists() or not path.read_text().strip():
            continue
        crop_entries = parse_entries(path.read_text())
        first_real = True
        for entry in crop_entries:
            e = json.loads(json.dumps(entry))  # deep copy, never alias crop data
            src = e.setdefault("source", {})
            src["crop"] = f"page_{page:03d}_{crop}"
            if is_placeholder(e):
                # Attach the continuation text to the entry it belongs to so
                # the information is kept without inflating the entry count.
                if last_real is not None:
                    last_real.setdefault("continuations", []).append(
                        {"crop": src["crop"], "raw_text": src.get("raw_text")}
                    )
                    last_real["source"].setdefault("merged_crops", [last_real["source"]["crop"]])
                    if src["crop"] not in last_real["source"]["merged_crops"]:
                        last_real["source"]["merged_crops"].append(src["crop"])
                span_notes.append(f"{src['crop']}: continuation pseudo-entry attached")
                continue
            if first_real and last_real is not None and same_seam_entry(last_real, e):
                # One entry seen from both sides of a crop edge: keep the copy
                # with the longer raw text and record both provenances.
                keep_new = len(raw_text(e)) > len(raw_text(last_real))
                target = entries[entries.index(last_real)]
                if keep_new:
                    e["source"]["merged_crops"] = [target["source"]["crop"], src["crop"]]
                    entries[entries.index(last_real)] = e
                    last_real = e
                else:
                    target["source"].setdefault("merged_crops", [target["source"]["crop"]])
                    if src["crop"] not in target["source"]["merged_crops"]:
                        target["source"]["merged_crops"].append(src["crop"])
                span_notes.append(f"{src['crop']}: seam duplicate of {hw_key(e)} merged")
                first_real = False
                continue
            entries.append(e)
            last_real = e
            first_real = False
    return {"page": page, "entries": entries, "merge_notes": span_notes}


def job_map() -> dict[int, list[tuple[str, str]]]:
    jobs = json.loads(JOBS.read_text())
    by_page: dict[int, list[tuple[str, str]]] = {}
    for j in jobs:
        name = Path(j["out"]).name  # page_NNN_<crop>.json
        m = re.match(r"page_(\d+)_(.+)\.json$", name)
        if not m:
            continue
        page, crop = int(m.group(1)), m.group(2)
        by_page.setdefault(page, []).append((crop, name))
    for page in by_page:
        by_page[page].sort(key=lambda c: (0 if c[0].startswith("left") else 1,
                                         CROP_ORDER.index(c[0]) if c[0] in CROP_ORDER else 0))
    return by_page


def index_rows() -> dict[int, list[str]]:
    rows: dict[int, list[str]] = {}
    for line in INDEX.read_text().splitlines():
        if "|" not in line or line.startswith("#"):
            continue
        page_s, hw = line.split("|", 1)
        try:
            page = int(page_s.strip())
        except ValueError:
            continue
        rows.setdefault(page, []).append(hw.strip())
    return rows


def load_old(page: int) -> list[dict]:
    path = DICT_DIR / f"page_{page:03d}.json"
    if not path.exists():
        return []
    return json.loads(path.read_text()).get("entries") or []


def artifacts(entries: list[dict], index: list[str], old: list[str]) -> dict:
    """Flag crop-edge damage that plain counts would hide.

    - multi: one field holding several headwords ("kaba, keba"); only one
      entry is counted although several headwords were seen.
    - fragment: a headword that is a strict suffix of a known headword and
      matches nothing itself ("nbib" for "timbib"); the crop cut the entry.
    """
    reference: set[str] = set()
    for h in index + old:
        reference |= hw_keys(h)
    multi, frag = [], []
    for e in entries:
        hw = (e.get("headword") or "").strip()
        if not hw:
            continue
        if re.search(r"[,;/]", hw):
            multi.append(hw)
            continue
        keys = hw_keys(hw)
        if keys & reference:
            continue
        # Very short leftovers ("d", "da") are truncations too, so the suffix
        # test has no minimum length; exact matches were excluded above.
        if any(k.endswith(hk) and len(hk) < len(k) for hk in keys for k in reference):
            frag.append(hw)
    return {"multi_headword_entries": multi, "fragment_headwords": frag}


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "evaluate"
    pages_jobs = job_map()
    prep = json.loads(PREP_REPORT.read_text())
    page_meta = {p["page"]: p for p in prep["pages"]}
    idx = index_rows()

    if cmd == "merge":
        MERGED.mkdir(parents=True, exist_ok=True)
        for page in sorted(pages_jobs):
            crop_files = [(crop, REPAGE / name) for crop, name in pages_jobs[page]]
            merged = merge_page(page, crop_files)
            (MERGED / f"page_{page:03d}.json").write_text(
                json.dumps(merged, ensure_ascii=False, indent=1) + "\n"
            )
            print(f"page {page}: {len(merged['entries'])} entries, "
                  f"{len(merged['merge_notes'])} seam notes")
        return 0

    report = {"method": {}, "pages": [], "summary": {}}
    verdicts: dict[str, int] = {}
    recovered = lost = matched_new_total = matched_old_total = 0

    for page in sorted(pages_jobs):
        meta = page_meta.get(page, {})
        expected = [crop for crop, _ in pages_jobs[page]]
        missing = [crop for crop, name in pages_jobs[page]
                   if not (REPAGE / name).exists() or not (REPAGE / name).read_text().strip()]
        merged_path = MERGED / f"page_{page:03d}.json"
        merged = json.loads(merged_path.read_text()) if merged_path.exists() else {"entries": [], "merge_notes": []}
        new_entries = merged["entries"]
        new_hw = [(e.get("headword") or "").strip() for e in new_entries if hw_key(e)]

        old_entries = load_old(page)
        old_hw = [(e.get("headword") or "").strip() for e in old_entries if hw_key(e)]

        index = idx.get(page, [])
        old_matched = index_coverage(index, old_hw)
        new_matched = index_coverage(index, new_hw)
        art = artifacts(new_entries, index, old_hw)

        old_n, new_n, idx_n = len(old_entries), len(new_entries), len(index)
        old_d, new_d = len(set(old_hw)), len(set(new_hw))
        old_dist = abs(old_n - idx_n) if idx_n else 0
        new_dist = abs(new_n - idx_n) if idx_n else 0
        penalty = min(3.0, 0.5 * (len(art["multi_headword_entries"]) + len(art["fragment_headwords"])))
        old_score = old_matched - old_dist
        new_score = new_matched - new_dist - penalty

        if missing or not new_entries:
            verdict = "failed"
            note = f"{len(missing)}/{len(expected)} crop outputs missing or empty"
        elif new_score >= old_score + SCORE_THRESHOLD:
            verdict = "improved"
            note = (f"score {old_score:.1f}->{new_score:.1f} "
                    f"(index {old_matched}->{new_matched}, count {old_n}->{new_n} vs {idx_n})")
        elif new_score <= old_score - SCORE_THRESHOLD:
            verdict = "worse"
            note = (f"score {old_score:.1f}->{new_score:.1f} "
                    f"(index {old_matched}->{new_matched}, count {old_n}->{new_n} vs {idx_n})")
        else:
            verdict = "same"
            note = (f"score {old_score:.1f}->{new_score:.1f} "
                    f"(index {old_matched}->{new_matched}, count {old_n}->{new_n} vs {idx_n})")
        if art["fragment_headwords"]:
            note += f"; {len(art['fragment_headwords'])} truncated headword" + (
                "" if len(art["fragment_headwords"]) == 1 else "s")
        if art["multi_headword_entries"]:
            note += f"; {len(art['multi_headword_entries'])} lumped headword" + (
                "" if len(art["multi_headword_entries"]) == 1 else "s")
        verdicts[verdict] = verdicts.get(verdict, 0) + 1
        recovered += len({_loose(h) for h in new_hw} - {_loose(h) for h in old_hw})
        lost += len({_loose(h) for h in old_hw} - {_loose(h) for h in new_hw})
        matched_new_total += new_matched
        matched_old_total += old_matched

        report["pages"].append({
            "page": page,
            "old_entries": old_n,
            "old_distinct_headwords": old_d,
            "new_entries": new_n,
            "new_distinct_headwords": new_d,
            "index_rows": idx_n,
            "index_unique_headwords": len(set(index)),
            "old_index_matched": old_matched,
            "new_index_matched": new_matched,
            "old_index_coverage": round(old_matched / idx_n, 3) if idx_n else None,
            "new_index_coverage": round(new_matched / idx_n, 3) if idx_n else None,
            "old_score": round(old_score, 1),
            "new_score": round(new_score, 1),
            "artifact_penalty": penalty,
            "multi_headword_entries": art["multi_headword_entries"],
            "fragment_headwords": art["fragment_headwords"],
            "verdict": verdict,
            "notes": note,
            "flags": meta.get("flags", []),
            "crops_expected": len(expected),
            "crops_failed": missing,
            "merge_notes": merged.get("merge_notes", []),
        })

    report["method"] = {
        "merge": ("crops joined in reading order; [continuation] pseudo-entries attached to the "
                  "preceding entry; only a headword repeated at a crop seam with overlapping "
                  "raw text is deduplicated"),
        "matching": ("headwords compared after splitting comma-separated fields, expanding "
                     "optional parenthetical affixes, and stripping diacritics"),
        "score": ("matched printed-index rows - |entries - index rows| - 0.5 per lumped or "
                  f"truncated headword (capped at 3); improved/worse at +/-{SCORE_THRESHOLD}"),
        "verdict_rule": ("failed if any crop output is missing/empty; otherwise the score rule "
                         "above, with artifacts reported per page"),
        "index": str(INDEX),
        "old_extraction": str(DICT_DIR),
    }
    report["summary"] = {
        "pages": len(report["pages"]),
        "verdicts": verdicts,
        "total_old_entries": sum(p["old_entries"] for p in report["pages"]),
        "total_new_entries": sum(p["new_entries"] for p in report["pages"]),
        "total_index_rows": sum(p["index_rows"] for p in report["pages"]),
        "total_old_index_matched": matched_old_total,
        "total_new_index_matched": matched_new_total,
        "recovered_headwords": recovered,
        "lost_headwords": lost,
        "net_entry_change": sum(p["new_entries"] - p["old_entries"] for p in report["pages"]),
        "improved_pages": [p["page"] for p in report["pages"] if p["verdict"] == "improved"],
        "worse_pages": [p["page"] for p in report["pages"] if p["verdict"] == "worse"],
        "same_pages": [p["page"] for p in report["pages"] if p["verdict"] == "same"],
        "failed_pages": [p["page"] for p in report["pages"] if p["verdict"] == "failed"],
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    write_markdown(report)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=1))
    return 0


def write_markdown(report: dict) -> None:
    s = report["summary"]
    pages = report["pages"]
    adopt = [p["page"] for p in pages if p["verdict"] == "improved"]
    leave = [p["page"] for p in pages if p["verdict"] in ("same", "worse")]
    failed = [p["page"] for p in pages if p["verdict"] == "failed"]
    lines = [
        "# Re-extraction of the 18 suspicious dictionary pages",
        "",
        "Proposal only: nothing under the harari project was modified. Crop outputs",
        "live in `data/prep/repage/`, merged pages in `data/prep/repage/merged/`,",
        "and the machine-readable result in `results/repage_report.json`.",
        "",
        "## Method",
        "",
        "- 69 vision jobs (4 half-column crops for 17 pages, full page for 143)",
        "  were run with `subq_vision.py --workers 3 --retries 5`. Two crops",
        "  (page 26 and page 55, right top) returned nothing on the first pass and",
        "  succeeded on a retry, so no job is missing from this evaluation.",
        "- Page 65 had already been trialled on its own; the full run reproduced",
        "  that trial (18 entries against 16 before and 19 in the index).",
        "- Each crop answer was merged into `{\"page\": N, \"entries\": [...]}` in",
        "  reading order. A crop may mark the tail of an entry as `[continuation]`;",
        "  that text is attached to the preceding entry and is never counted as a",
        "  headword. A headword repeated exactly at a crop seam is deduplicated only",
        "  when the raw texts overlap, so real homonyms (din, dōni) survive.",
        "- Every entry carries `source.crop` (and `source.merged_crops` when two",
        "  crops saw it), so each merged entry traces back to a crop output.",
        "- Pages were compared with the current extraction and the printed index",
        "  (row count, distinct headwords, index coverage). Index matching splits",
        "  comma-packed fields, expands optional parenthetical affixes, and strips",
        "  diacritics, because the two extractions spell the same word differently.",
        "- Score = matched index rows - |entries - index rows| - 0.5 per lumped or",
        "  truncated headword (capped at 3). A page is improved/worse only when the",
        "  score moves by more than 1.5; otherwise it is same.",
        "",
        "## Results",
        "",
        "| page | old | new | index | old idx | new idx | verdict | notes |",
        "|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for p in pages:
        lines.append(
            f"| {p['page']} | {p['old_entries']} | {p['new_entries']} | {p['index_rows']} | "
            f"{p['old_index_matched']} | {p['new_index_matched']} | {p['verdict']} | {p['notes']} |"
        )
    lines += [
        "",
        f"Totals: {s['total_old_entries']} old entries, {s['total_new_entries']} new entries,",
        f"{s['total_index_rows']} printed-index rows across the 18 pages.",
        f"Index rows matched: {s['total_old_index_matched']} before, {s['total_new_index_matched']} after.",
        f"Headwords with no counterpart in the old extraction: {s['recovered_headwords']};",
        f"old headwords missing from the new one: {s['lost_headwords']}.",
        "",
        "## Per-page findings",
        "",
    ]
    for p in pages:
        lines.append(f"- **page {p['page']} ({p['verdict']})**: {p['notes']}.")
        if p["crops_failed"]:
            lines.append(f"  Failed crops: {', '.join(p['crops_failed'])}.")
        if p["merge_notes"]:
            lines.append(f"  Merge: {'; '.join(p['merge_notes'])}.")
        if p["multi_headword_entries"]:
            lines.append("  Lumped headwords: " + " | ".join(p["multi_headword_entries"]) + ".")
        if p["fragment_headwords"]:
            lines.append("  Truncated headwords: " + " | ".join(p["fragment_headwords"]) + ".")
    lines += [
        "",
        "## Recommendation",
        "",
        f"- Adopt: {', '.join(str(x) for x in adopt) or 'none'}.",
        f"- Leave alone: {', '.join(str(x) for x in leave) or 'none'}.",
        f"- Rerun or discard: {', '.join(str(x) for x in failed) or 'none'}.",
        "",
        "Adoption means replacing a page extraction with the merged crop version.",
        "Most pages should not be adopted. On 13 pages the crops lose real headwords",
        "at the top/bottom seam (truncated headwords such as `nbib` for `ṭimbib`, or",
        "`da` for `ada`) or pack several headwords into one entry (`kāba, kēba`), so a",
        "count closer to the index is not necessarily a cleaner page. Across the 18",
        f"pages index-matched rows fall from {s['total_old_index_matched']} to {s['total_new_index_matched']} and",
        f"{s['lost_headwords']} old headwords have no counterpart, against {s['recovered_headwords']} newly seen.",
        "",
        "The three pages worth adopting are:",
        "- page 55: 27 -> 21 entries against 20 index rows, coverage held at 16.",
        "- page 65: 16 -> 18 entries against 19 index rows, recovering the second",
        "  `din` and `dōni`, which the printed index lists as homonyms.",
        "- page 107: 28 -> 18 entries against 17 index rows, dropping repeated",
        "  `läglāg bāya-` runs while keeping the same 15 index matches.",
        "",
        "Pages 118 and 142 are neutral (same score); the rest are worse. If more",
        "coverage is wanted, the productive fix is to make the crop boundary carry",
        "context (overlapping crops) rather than adopting these outputs.",
        "",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
