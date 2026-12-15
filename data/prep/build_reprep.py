#!/usr/bin/env python3
"""Build the re-extraction job list for the 18 suspicious dictionary pages.

Why this shape:
- The page PNGs used by the extraction pipeline are pagepics/page_NNN.png in the
  harari project (the scans manifest maps the dictionary PDF there); each page
  image is 1660x2370.
- make_crops.py and SUBQ_API.md both warn that a full dense page can time out,
  so the proven unit is the half-column crop (4 per page). Jobs therefore carry
  one crop image each; page 143 has no crops on disk, so it falls back to the
  full page image and the report says so.
- Nothing is written outside data/prep/ in this worktree.

Usage:
  python3 build_reprep.py build     # write reprep_jobs.json + page mapping
  python3 build_reprep.py report    # fold the trial outputs into reprep_report.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
HARARI = Path("/home/hash/projects/harari")
COMPLETENESS = ROOT / "results" / "page_completeness.json"
EXTRACTION_PROMPT = HARARI / "extracted" / "extraction_prompt.md"
DICT_DIR = HARARI / "extracted" / "dictionary"
PICS = HARARI / "pagepics"
CROPS = HARARI / "crops"
INDEX = HARARI / "headwords" / "headwords_index.txt"
JOBS = HERE / "reprep_jobs.json"
REPORT = HERE / "reprep_report.json"
REPAGE = HERE / "repage"

# Crop order follows make_crops.py so the trial reads the page top-to-bottom.
HALVES = [("left", "top"), ("left", "bottom"), ("right", "top"), ("right", "bottom")]


def flagged_pages() -> list[dict]:
    data = json.loads(COMPLETENESS.read_text())
    pages = data["summary"]["suspicious_pages"]
    by_page = {p["page"]: p for p in data["pages"]}
    return [by_page[p] for p in pages]


def index_counts() -> dict[int, int]:
    """Printed-index headword count per dictionary page (ground truth rows)."""
    counts: dict[int, int] = {}
    for line in INDEX.read_text().splitlines():
        if "|" not in line or line.startswith("#"):
            continue
        page = int(line.split("|", 1)[0].strip())
        counts[page] = counts.get(page, 0) + 1
    return counts


def base_prompt(page: int) -> str:
    text = EXTRACTION_PROMPT.read_text()
    # The one NNN placeholder is the entry schema's source.page field.
    return text.replace("NNN", str(page))


def crop_prompt(page: int, column: str, half: str) -> str:
    head = (
        f"This image is ONE HALF-COLUMN CROP of dictionary page {page}: "
        f"the {half} half of the {column} column. It is only part of the page; "
        f"extract every entry visible in THIS crop and set source.column to "
        f"\"{column}\".\n\n"
    )
    return head + base_prompt(page)


def full_prompt(page: int) -> str:
    head = (
        f"This image is the FULL PAGE image of dictionary page {page} "
        f"(both columns). Extract every entry visible on the page.\n\n"
    )
    return head + base_prompt(page)


def page_images(page: int) -> tuple[str, list[str]]:
    """Return (mode, image paths). Prefer half-column crops; fall back to the page."""
    crops = [
        CROPS / f"page_{page:03d}_{col}_{half}.png" for col, half in HALVES
    ]
    if all(p.exists() and p.stat().st_size > 0 for p in crops):
        return "crops", [str(p) for p in crops]
    full = PICS / f"page_{page:03d}.png"
    if full.exists():
        return "full_page_fallback", [str(full)]
    return "missing", []


def build() -> int:
    pages = flagged_pages()
    idx = index_counts()
    jobs: list[dict] = []
    mapping: list[dict] = []
    for p in pages:
        n = p["page"]
        mode, images = page_images(n)
        current = len(json.loads((DICT_DIR / f"page_{n:03d}.json").read_text()).get("entries", []))
        if mode == "crops":
            for image, (col, half) in zip(images, HALVES):
                jobs.append({
                    "image": image,
                    "out": str(REPAGE / f"page_{n:03d}_{col}_{half}.json"),
                    "prompt": crop_prompt(n, col, half),
                })
        else:
            for image in images:
                jobs.append({
                    "image": image,
                    "out": str(REPAGE / f"page_{n:03d}_full.json"),
                    "prompt": full_prompt(n),
                })
        mapping.append({
            "page": n,
            "image_mode": mode,
            "images": images,
            "current_entries": current,
            "index_expected": idx.get(n, p.get("index_expected")),
            "status": p["status"],
            "flags": p["flags"],
        })

    JOBS.write_text(json.dumps(jobs, ensure_ascii=False, indent=1) + "\n")

    prompt_chars = sum(len(j["prompt"]) for j in jobs)
    report = {
        "inputs": {
            "page_completeness": str(COMPLETENESS),
            "extraction_prompt": str(EXTRACTION_PROMPT),
            "dictionary_pages": str(DICT_DIR),
            "page_images": str(PICS),
            "crops": str(CROPS),
            "printed_index": str(INDEX),
            "manifest": str(HARARI / "external_sources" / "scans" / "manifest.json"),
        },
        "note": (
            "The brief pointed at scans/manifest.json + scans/<book>/page_NNN.png, "
            "but the manifest lives at external_sources/scans/manifest.json and its "
            "dictionary entry (hararibooks_etymological-dictionary-of-harari-hqq, "
            "246 pages) holds OCR .txt only. The rendered page PNGs actually used by "
            "the extraction pipeline are pagepics/page_NNN.png (246 files, matching "
            "the manifest page count). Page numbers map 1:1 to those images."
        ),
        "pages_mapped": len(mapping),
        "images_missing": [
            {"page": m["page"], "missing": "half-column crops", "fallback": "pagepics/page_%03d.png" % m["page"]}
            for m in mapping if m["image_mode"] == "full_page_fallback"
        ],
        "jobs_built": len(jobs),
        "pages": mapping,
        "estimated_full_run": {
            "requests": len(jobs),
            "workers_recommended": 3,
            "note": (
                "One request per job (retries add more only on failure). SubQ "
                "publishes no per-token price in the provided docs, so no dollar "
                "figure is invented; the prompt text alone is ~%d tokens at 4 "
                "chars/token, plus one image per request."
                % (prompt_chars // 4)
            ),
        },
        "trial": None,
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    print(f"pages mapped: {len(mapping)}  jobs: {len(jobs)}  -> {JOBS}")
    print(f"report skeleton -> {REPORT}")
    return 0


def parse_entries(text: str) -> list[dict]:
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


def report() -> int:
    data = json.loads(REPORT.read_text())
    trial_page = 65  # below_index: 16 extracted vs 19 in the printed index
    trial_jobs = [j for j in json.loads(JOBS.read_text())
                  if Path(j["out"]).name.startswith(f"page_{trial_page:03d}_")]
    entries: list[dict] = []
    files: list[str] = []
    failed: list[str] = []
    for job in trial_jobs:
        out = Path(job["out"])
        if not out.exists():
            failed.append(str(out))
            continue
        files.append(str(out))
        entries += parse_entries(out.read_text())

    def hw(e: dict) -> str:
        return (e.get("headword") or "").strip().casefold()

    def is_placeholder(e: dict) -> bool:
        # A crop can emit "[continuation]" for an entry split across a crop edge;
        # it carries a note, not a headword, so it must not inflate the count.
        return hw(e).startswith("[")

    real = [e for e in entries if hw(e) and not is_placeholder(e)]
    unique = {hw(e) for e in real}
    old_entries = json.loads((DICT_DIR / f"page_{trial_page:03d}.json").read_text()).get("entries", [])
    old_unique = {(e.get("headword") or "").strip().casefold() for e in old_entries if e.get("headword")}
    index_rows = [
        line.split("|", 1)[1].strip().casefold()
        for line in INDEX.read_text().splitlines()
        if line.startswith(f"{trial_page} |")
    ]
    page = next(m for m in data["pages"] if m["page"] == trial_page)
    old = page["current_entries"]
    index = page["index_expected"]
    data["trial"] = {
        "page": trial_page,
        "why": "below_index: the printed index lists 19 headwords but only 16 were extracted",
        "jobs": len(trial_jobs),
        "outputs": files,
        "failed_outputs": failed,
        "old_entries": old,
        "old_unique_headwords": len(old_unique),
        "new_entries_raw": len(entries),
        "new_entries_with_headword": len(real),
        "new_unique_headwords": len(unique),
        "index_rows": index,
        "index_unique_headwords": len(set(index_rows)),
        "improved_over_old": len(real) > old,
        "reached_index": len(real) >= index,
        "note": (
            "Repeated headwords are kept in the entry counts because the printed "
            "index lists them as separate homonyms (din twice, dōni twice). One "
            "crop also returned a '[continuation]' pseudo-entry, excluded above."
        ),
    }
    REPORT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps(data["trial"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    sys.exit(build() if cmd == "build" else report())
