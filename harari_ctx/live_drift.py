"""Measure the drift between the live dictionary site and the local dataset.

Why this module exists: dictionary.harar.dev is deployed by a GitHub Actions
workflow while ``dataset.slim.json`` is rebuilt by hand, so the two can
disagree silently (the handoff mentions 31,628 and 31,756 entries at different
times).  The live payload is the artifact users actually see, so this module
fetches it, discovers where the site loads it from (the HTML declares the JSON
endpoint; the JS bundle fetches it), and diffs it against the local dataset by
id: entries only live, only local, and the same id with a different headword or
definition.  It is read-only: it never deploys or edits the harari project, it
only writes a report artifact.

The site is a single-page app, so the per-entry pages carry only a
server-rendered title and the payload itself is the whole dictionary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = "https://dictionary.harar.dev"
DEFAULT_LOCAL = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_OUTPUT = ROOT / "results" / "live_dictionary_drift.json"

DEFAULT_CAP = 5
USER_AGENT = "harari-ctx-live-drift/1.0 (+https://harar.dev)"

# The JSON endpoint as declared in the page (JSON-LD contentUrl) or quoted by
# the JS bundle.  Absolute and root-relative forms both occur.
DATA_URL_RE = re.compile(r"""["']((?:https?://[^"'\s]+|/[^"'\s]+)\.json)["']""")
SCRIPT_SRC_RE = re.compile(r"""<script[^>]+src=["']([^"']+\.js)["']""")


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

def now_iso() -> str:
    """UTC timestamp with a fixed format, so reports are comparable."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fetch(url: str, timeout: float = 120.0) -> dict:
    """GET ``url`` and keep the body with the response facts.

    Why a dict and not the body alone: the report must record what was fetched
    and when (status, content type, length, digest), and an honest failure needs
    the status code rather than a traceback.
    """
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    info = {
        "url": url,
        "fetched_at": now_iso(),
        "status": None,
        "content_type": None,
        "content_length": 0,
        "last_modified": None,
        "etag": None,
        "sha256": None,
        "error": None,
        "body": b"",
    }
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            info.update({
                "status": resp.status,
                "content_type": resp.headers.get("Content-Type"),
                "content_length": len(body),
                "last_modified": resp.headers.get("Last-Modified"),
                "etag": resp.headers.get("ETag"),
                "sha256": hashlib.sha256(body).hexdigest(),
                "body": body,
            })
    except urllib.error.HTTPError as exc:
        info.update({"status": exc.code, "error": f"HTTP {exc.code} {exc.reason}"})
    except (urllib.error.URLError, OSError) as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


def fetch_details(info: dict) -> dict:
    """The response facts without the (large) body, for the report."""
    return {k: v for k, v in info.items() if k != "body"}


def find_data_urls(html: str) -> list[str]:
    """JSON endpoints named in a page, in document order, deduplicated."""
    seen: list[str] = []
    for m in DATA_URL_RE.finditer(html or ""):
        url = m.group(1)
        if url not in seen:
            seen.append(url)
    return seen


def absolute(base: str, url: str) -> str:
    """Resolve a root-relative endpoint against the site base."""
    if url.startswith(("http://", "https://")):
        return url
    return base.rstrip("/") + "/" + url.lstrip("/")


def discover_data_url(base: str, html: str, timeout: float = 120.0) -> tuple[str | None, list[dict]]:
    """Find the payload URL, inspecting the JS bundle if the HTML is silent.

    Why inspect the bundle: the HTML only happens to name the endpoint in its
    JSON-LD; the app's real source of truth is the fetch call in the JS, so both
    are checked and the HTML declaration wins when present.
    """
    fetches: list[dict] = []
    urls = find_data_urls(html)
    if urls:
        return absolute(base, urls[0]), fetches
    for src in SCRIPT_SRC_RE.findall(html or ""):
        js = fetch(absolute(base, src), timeout=timeout)
        fetches.append(fetch_details(js))
        if js["body"]:
            urls = find_data_urls(js["body"].decode("utf-8", "replace"))
            if urls:
                return absolute(base, urls[0]), fetches
    return None, fetches


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def parse_entries(payload) -> list[dict]:
    """Entries from the dataset shape (object with ``entries``) or a list."""
    if isinstance(payload, dict):
        entries = payload.get("entries") or []
    else:
        entries = payload or []
    return [e for e in entries if isinstance(e, dict)]


def load_json_bytes(body: bytes):
    """Parse a JSON document from bytes, decoding UTF-8 explicitly."""
    return json.loads(body.decode("utf-8"))


def load_local(path: Path = DEFAULT_LOCAL) -> tuple[list[dict], dict]:
    """Local entries plus the file facts the report should cite."""
    body = Path(path).read_bytes()
    return parse_entries(load_json_bytes(body)), {
        "path": str(path),
        "content_length": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "last_modified": datetime.fromtimestamp(
            Path(path).stat().st_mtime, timezone.utc
        ).isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

def first_definition(entry: dict) -> str:
    """The first sense definition: what a user reads for the entry."""
    senses = entry.get("senses") or []
    if not senses:
        return ""
    return (senses[0].get("definition") or "").strip()


def index_by_id(entries: list[dict]) -> tuple[dict[str, dict], int]:
    """id -> entry, plus how many entries had no id.

    Why id: headwords repeat and respell, so the id is the only stable identity
    across two builds; entries without one cannot be compared and are counted.
    """
    by_id: dict[str, dict] = {}
    no_id = 0
    for e in entries:
        eid = e.get("id")
        if not eid:
            no_id += 1
            continue
        by_id[str(eid)] = e
    return by_id, no_id


def _entry_view(entry: dict) -> dict:
    """The fields the drift cares about, in a stable shape."""
    return {
        "headword": entry.get("headword") or "",
        "headword_normalized": entry.get("headword_normalized") or "",
        "definition": first_definition(entry),
    }


def compare_entries(live: list[dict], local: list[dict], cap: int = DEFAULT_CAP) -> dict:
    """Diff two entry lists by id, classifying every disagreement.

    Why classify instead of one "differs" bucket: a redeploy decision depends on
    whether the live site is missing entries, has extra ones, or serves the
    same entry with stale text.  Examples are capped because the report must
    stay readable while the counts stay exact.
    """
    lv, lv_no_id = index_by_id(live)
    lc, lc_no_id = index_by_id(local)

    totals: dict[str, int] = defaultdict(int)
    examples: dict[str, list[dict]] = defaultdict(list)

    def add(cls: str, row: dict) -> None:
        totals[cls] += 1
        if len(examples[cls]) < cap:
            examples[cls].append(row)

    for eid in sorted(set(lv) | set(lc)):
        if eid not in lc:
            add("only_live", {"id": eid, **_entry_view(lv[eid])})
            continue
        if eid not in lv:
            add("only_local", {"id": eid, **_entry_view(lc[eid])})
            continue
        a, b = _entry_view(lv[eid]), _entry_view(lc[eid])
        fields = [f for f in ("headword", "definition") if a[f] != b[f]]
        if not fields:
            totals["identical"] += 1
            continue
        totals["same_id_any_difference"] += 1
        row = {"id": eid, "fields": fields, "live": a, "local": b}
        if "headword" in fields:
            add("headword_changed", row)
        if "definition" in fields:
            add("definition_changed", row)

    return {
        "counts": {
            "live_entries": len(live),
            "local_entries": len(local),
            "live_ids": len(lv),
            "local_ids": len(lc),
            "shared_ids": len(set(lv) & set(lc)),
            "live_entries_without_id": lv_no_id,
            "local_entries_without_id": lc_no_id,
            "identical": totals["identical"],
            "same_id_any_difference": totals["same_id_any_difference"],
            "only_live": totals["only_live"],
            "only_local": totals["only_local"],
            "headword_changed": totals["headword_changed"],
            "definition_changed": totals["definition_changed"],
        },
        "classes": {k: examples[k] for k in
                    ("only_live", "only_local", "headword_changed", "definition_changed")},
        "examples_capped_at": cap,
    }


def build_report(
    live_payload: dict,
    local_entries: list[dict],
    local_source: dict,
    fetches: list[dict],
    data_url: str,
    cap: int = DEFAULT_CAP,
) -> dict:
    """The complete artifact: fetch facts, counts and capped class examples."""
    live_entries = parse_entries(live_payload)
    comparison = compare_entries(live_entries, local_entries, cap=cap)
    return {
        "generated_at": now_iso(),
        "source": {
            "live": {
                "data_url": data_url,
                "fetches": fetches,
                "entries": len(live_entries),
                "schema_version": (live_payload.get("schema_version")
                                   if isinstance(live_payload, dict) else None),
            },
            "local": {**local_source, "entries": len(local_entries)},
        },
        "method": (
            "fetch the data endpoint named by the live page; index both sides by "
            "id; compare headword and first sense definition; classify entries "
            "only live, only local, and same id with changed fields"
        ),
        **comparison,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url", default=DEFAULT_BASE)
    ap.add_argument("--payload-url", default=None,
                    help="skip discovery and fetch this endpoint")
    ap.add_argument("--local", type=Path, default=DEFAULT_LOCAL)
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    ap.add_argument("--cap", type=int, default=DEFAULT_CAP)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args(argv)

    fetches: list[dict] = []
    page = fetch(args.base_url.rstrip("/") + "/", timeout=args.timeout)
    fetches.append(fetch_details(page))
    if not page["body"]:
        print(f"cannot fetch {args.base_url}: {page['error'] or page['status']}")
        return 1
    html = page["body"].decode("utf-8", "replace")

    if args.payload_url:
        data_url = args.payload_url
    else:
        data_url, js_fetches = discover_data_url(
            args.base_url, html, timeout=args.timeout)
        fetches.extend(js_fetches)
    if not data_url:
        print("no JSON data endpoint found in the page or its JS bundle")
        return 1

    payload = fetch(data_url, timeout=args.timeout)
    fetches.append(fetch_details(payload))
    if not payload["body"]:
        print(f"cannot fetch {data_url}: {payload['error'] or payload['status']}")
        print(json.dumps(fetches, indent=1))
        return 1

    try:
        live_payload = load_json_bytes(payload["body"])
    except json.JSONDecodeError as exc:
        print(f"{data_url} is not JSON: {exc}")
        return 1

    local_entries, local_source = load_local(args.local)
    report = build_report(live_payload, local_entries, local_source,
                          fetches, data_url, cap=args.cap)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    c = report["counts"]
    print(f"live  : {c['live_entries']:>6} entries  {data_url}")
    print(f"local : {c['local_entries']:>6} entries  {local_source['path']}")
    print(f"identical (by id): {c['identical']}")
    print(f"only live        : {c['only_live']}")
    print(f"only local       : {c['only_local']}")
    print(f"headword changed : {c['headword_changed']}")
    print(f"definition changed: {c['definition_changed']}")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
