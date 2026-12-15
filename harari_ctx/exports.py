"""Project the pipeline artifacts into usable data products.

WHY: the pipeline's JSON artifacts are complete but shaped for the pipeline -
one 60 MB document, every variant and every provenance list inline. A consumer
(a dictionary UI, a training run, a curator) needs projections instead: one
line per lexeme, a documented JSON-LD graph, a reproducible split and a small
read-only query surface.

This module only projects. Every field it writes comes from
``data/derived/dataset_v2.json``, ``results/concordance.jsonl`` or
``results/lemma_links_v2.jsonl``; nothing is guessed and no provenance is
dropped silently (see ``docs/exports.md`` for what is kept where).

Run from the repository root::

    python3 -m harari_ctx.exports
    python3 exports/api/serve.py --port 8000
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

from .normalize import normalize

SCHEMA_VERSION = "exports.v1"
EVAL_PERCENT = 10
SCRIPT_ORDER = ("latin", "geez", "arabic")

# Deterministic split: eval when the first 8 hex digits of the sha256 of the
# lexeme id, modulo 100, fall below EVAL_PERCENT. Hashing the id (not the list
# position) means adding a lexeme never reshuffles the others.
SPLIT_RULE = (
    "eval if int(sha256(lexeme_id).hexdigest()[:8], 16) % 100 < "
    f"{EVAL_PERCENT}, else dev; only lexemes with at least one sense"
)


# ---------------------------------------------------------------------------
# Loading the inputs
# ---------------------------------------------------------------------------
def load_dataset(path: str | Path) -> dict:
    """Read the derived dataset (the primary source of every record)."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_concordance(path: str | Path) -> dict[str, dict]:
    """Read concordance rows, keyed by lexeme.

    The examples list is intentionally not carried into the export: it is
    bulk text, and ``results/concordance.jsonl`` stays the place to read it.
    """
    rows: dict[str, dict] = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            rows[row["lexeme"]] = {
                "count": row.get("count", 0),
                "lines": row.get("lines", 0),
                "sources": row.get("sources", {}),
                "match": row.get("match"),
            }
    return rows


def load_lemma_links(path: str | Path) -> list[dict]:
    """Read lemma links; both entry rows and affix rows are kept."""
    links: list[dict] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                links.append(json.loads(line))
    return links


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------
def _script_forms(scripts: dict) -> dict[str, list[dict]]:
    """Keep every form, marking attested vs derived and preserving provenance."""
    out: dict[str, list[dict]] = {}
    for script in SCRIPT_ORDER:
        rows: list[dict] = []
        for form in scripts.get(script) or []:
            if form.get("status") == "derived":
                rows.append(
                    {
                        "form": form.get("form"),
                        "status": "derived",
                        "confidence": form.get("confidence"),
                        "method": form.get("method"),
                        "from_geez": form.get("from_geez", []),
                        "min_share": form.get("min_share"),
                        "min_support": form.get("min_support"),
                    }
                )
            else:
                rows.append(
                    {
                        "form": form.get("form"),
                        "status": "attested",
                        "count": form.get("count"),
                        "attested": form.get("attested", []),
                        "sources": form.get("sources", []),
                        "entry_ids": form.get("entry_ids", []),
                        "elected": bool(form.get("elected")),
                    }
                )
        out[script] = rows
    return out


def _senses(senses: list[dict]) -> list[dict]:
    """Keep each unified sense with its sense-level and variant provenance."""
    out: list[dict] = []
    for sense in senses:
        row = {
            "sense_id": sense.get("sense_id"),
            "gloss": sense.get("canonical_gloss"),
            "normalized_gloss": sense.get("normalized_gloss"),
            "member_count": sense.get("member_count"),
            "sources": sense.get("sources", []),
            "entry_ids": sense.get("entry_ids", []),
            "variants": [
                {
                    "gloss": variant.get("gloss"),
                    "count": variant.get("count"),
                    "sources": variant.get("sources", []),
                    "entry_ids": variant.get("entry_ids", []),
                }
                for variant in sense.get("variants", [])
            ],
        }
        if "adjudication" in sense:
            row["adjudication"] = sense["adjudication"]
        out.append(row)
    return out


def build_record(
    lexeme: dict,
    concordance: dict | None = None,
    lemma_children: list[dict] | None = None,
) -> dict:
    """One compact, self-describing record for a lexeme.

    ``headword`` is the canonical transliteration; ``headword_elected`` is the
    raw spelling the write-back elected, kept so the two are never confused.
    """
    return {
        "id": lexeme["lexeme"],
        "headword": lexeme.get("headword_canonical") or lexeme.get("headword"),
        "headword_elected": lexeme.get("headword"),
        "headwords": lexeme.get("headwords", []),
        "entry_count": lexeme.get("entry_count"),
        "sources": lexeme.get("sources", []),
        "pos": lexeme.get("pos"),
        "pos_status": lexeme.get("pos_status"),
        "script_conflict": bool(lexeme.get("script_conflict")),
        "scripts": _script_forms(lexeme.get("scripts") or {}),
        "senses": _senses(lexeme.get("senses") or []),
        "concordance": concordance,
        "lemma_children": lemma_children or [],
    }


def group_lemma_children(links: list[dict]) -> dict[str, list[dict]]:
    """Group links by base lexeme id.

    An entry row has ``entry_id``/``headword``; an affix row has
    ``surface``/``token_count``. Both become a child of their ``base_id``.
    """
    children: dict[str, list[dict]] = defaultdict(list)
    for link in links:
        base = link.get("base_id")
        if not base:
            continue
        child = {
            "form": link.get("surface") or link.get("headword"),
            "relation": link.get("relation"),
            "confidence": link.get("confidence"),
            "evidence": link.get("evidence"),
        }
        if link.get("entry_id"):
            child["entry_id"] = link["entry_id"]
        if link.get("token_count") is not None:
            child["token_count"] = link["token_count"]
        children[base].append(child)
    for rows in children.values():
        rows.sort(key=lambda row: (str(row.get("form")), str(row.get("relation"))))
    return children


def build_records(
    dataset: dict,
    concordance: dict[str, dict] | None = None,
    links: list[dict] | None = None,
) -> list[dict]:
    """Project every lexeme, joining concordance counts and lemma children."""
    concordance = concordance or {}
    children = group_lemma_children(links or [])
    records = [
        build_record(
            lexeme,
            concordance=concordance.get(lexeme["lexeme"]),
            lemma_children=children.get(lexeme["lexeme"], []),
        )
        for lexeme in dataset.get("lexemes", [])
    ]
    records.sort(key=lambda record: record["id"])
    return records


# ---------------------------------------------------------------------------
# Split
# ---------------------------------------------------------------------------
def assign_split(lexeme_id: str, eval_percent: int = EVAL_PERCENT) -> str:
    """Return ``eval`` or ``dev`` from a hash of the id (stable, order-free)."""
    digest = hashlib.sha256(lexeme_id.encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) % 100
    return "eval" if bucket < eval_percent else "dev"


def split_records(
    records: list[dict], eval_percent: int = EVAL_PERCENT
) -> dict[str, list[dict]]:
    """Partition records that have at least one sense into dev/eval."""
    splits: dict[str, list[dict]] = {"dev": [], "eval": []}
    for record in records:
        if not record.get("senses"):
            continue
        splits[assign_split(record["id"], eval_percent)].append(record)
    for rows in splits.values():
        rows.sort(key=lambda record: record["id"])
    return splits


# ---------------------------------------------------------------------------
# JSON-LD
# ---------------------------------------------------------------------------
JSONLD_CONTEXT = {
    "@version": 1.1,
    "@vocab": "https://schema.org/",
    "har": "https://harar.dev/ns/",
    "Entry": "har:Entry",
    "Sense": "har:Sense",
    "SenseVariant": "har:SenseVariant",
    "ScriptForm": "har:ScriptForm",
    "LemmaChild": "har:LemmaChild",
    "Concordance": "har:Concordance",
    "Adjudication": "har:Adjudication",
    "id": "@id",
    "identifier": "https://schema.org/identifier",
    "name": "https://schema.org/name",
    "alternateName": "https://schema.org/alternateName",
    "inLanguage": "https://schema.org/inLanguage",
    "partOfSpeech": "har:partOfSpeech",
    "posStatus": "har:posStatus",
    "scriptConflict": "har:scriptConflict",
    "scriptForm": {"@id": "har:scriptForm", "@container": "@set"},
    "sense": {"@id": "har:sense", "@container": "@set"},
    "variant": {"@id": "har:variant", "@container": "@set"},
    "source": {"@id": "https://schema.org/citation", "@container": "@set"},
    "entryId": {"@id": "har:entryId", "@container": "@set"},
    "memberCount": "har:memberCount",
    "normalizedGloss": "har:normalizedGloss",
    "adjudication": "har:adjudication",
    "clusterId": "har:clusterId",
    "verdict": "har:verdict",
    "evidence": "har:evidence",
    "script": "har:script",
    "status": "har:status",
    "form": "har:form",
    "count": "har:count",
    "lines": "har:lines",
    "match": "har:match",
    "elected": "har:elected",
    "attested": {"@id": "har:attested", "@container": "@set"},
    "confidence": "har:confidence",
    "method": "har:method",
    "fromGeez": {"@id": "har:fromGeez", "@container": "@set"},
    "minShare": "har:minShare",
    "minSupport": "har:minSupport",
    "concordance": "har:concordance",
    "lemmaChild": {"@id": "har:lemmaChild", "@container": "@set"},
    "relation": "har:relation",
    "tokenCount": "har:tokenCount",
}


def _entry_iri(lexeme_id: str) -> str:
    return "har:lexeme/" + quote(lexeme_id, safe="")


def _jsonld_script_forms(record: dict) -> list[dict]:
    rows: list[dict] = []
    for script in SCRIPT_ORDER:
        for form in record["scripts"].get(script, []):
            row = {
                "@type": "ScriptForm",
                "script": script,
                "form": form.get("form"),
                "status": form.get("status"),
            }
            if form.get("status") == "derived":
                row.update(
                    {
                        "confidence": form.get("confidence"),
                        "method": form.get("method"),
                        "fromGeez": form.get("from_geez", []),
                        "minShare": form.get("min_share"),
                        "minSupport": form.get("min_support"),
                    }
                )
            else:
                row.update(
                    {
                        "count": form.get("count"),
                        "attested": form.get("attested", []),
                        "source": form.get("sources", []),
                        "entryId": form.get("entry_ids", []),
                        "elected": form.get("elected"),
                    }
                )
            rows.append(row)
    return rows


def _jsonld_senses(record: dict) -> list[dict]:
    base = _entry_iri(record["id"])
    rows: list[dict] = []
    for sense in record["senses"]:
        row = {
            "@id": f"{base}#{sense['sense_id']}",
            "@type": "Sense",
            "identifier": sense["sense_id"],
            "name": sense["gloss"],
            "normalizedGloss": sense.get("normalized_gloss"),
            "memberCount": sense.get("member_count"),
            "source": sense.get("sources", []),
            "entryId": sense.get("entry_ids", []),
            "variant": [
                {
                    "@type": "SenseVariant",
                    "name": variant.get("gloss"),
                    "count": variant.get("count"),
                    "source": variant.get("sources", []),
                    "entryId": variant.get("entry_ids", []),
                }
                for variant in sense.get("variants", [])
            ],
        }
        if "adjudication" in sense:
            adjudication = sense["adjudication"]
            row["adjudication"] = {
                "@type": "Adjudication",
                "clusterId": adjudication.get("cluster_id"),
                "verdict": adjudication.get("verdict"),
                "evidence": adjudication.get("evidence"),
            }
        rows.append(row)
    return rows


def build_jsonld(records: list[dict]) -> dict:
    """Build a JSON-LD graph with a documented context over Entry/Sense terms."""
    graph: list[dict] = []
    for record in records:
        node = {
            "@id": _entry_iri(record["id"]),
            "@type": "Entry",
            "identifier": record["id"],
            "name": record["headword"],
            "inLanguage": "har",
            "partOfSpeech": record.get("pos"),
            "posStatus": record.get("pos_status"),
            "scriptConflict": record.get("script_conflict"),
            "scriptForm": _jsonld_script_forms(record),
            "sense": _jsonld_senses(record),
        }
        if record.get("headword_elected") and record["headword_elected"] != record["headword"]:
            node["alternateName"] = record["headword_elected"]
        if record.get("concordance"):
            node["concordance"] = {
                "@type": "Concordance",
                "count": record["concordance"].get("count"),
                "lines": record["concordance"].get("lines"),
                "match": record["concordance"].get("match"),
                "source": sorted(record["concordance"].get("sources", {})),
            }
        if record.get("lemma_children"):
            node["lemmaChild"] = [
                {
                    "@type": "LemmaChild",
                    "form": child.get("form"),
                    "relation": child.get("relation"),
                    "confidence": child.get("confidence"),
                    "evidence": child.get("evidence"),
                }
                for child in record["lemma_children"]
            ]
        graph.append(node)
    return {"@context": JSONLD_CONTEXT, "@graph": graph}


# ---------------------------------------------------------------------------
# Query surface
# ---------------------------------------------------------------------------
def build_lookup_index(records: list[dict]) -> dict[str, list[str]]:
    """Map a normalized spelling to every lexeme id that attests it.

    All headword spellings and all script forms are indexed, so a Ge'ez or
    Arabic spelling finds its Latin-keyed lexeme even though normalization
    never transliterates between scripts.
    """
    index: dict[str, set[str]] = defaultdict(set)
    for record in records:
        forms = {record["id"], record.get("headword") or "", record.get("headword_elected") or ""}
        forms.update(record.get("headwords") or [])
        for script_forms in (record.get("scripts") or {}).values():
            for form in script_forms:
                forms.add(form.get("form") or "")
        for form in forms:
            key = normalize(form)
            if key:
                index[key].add(record["id"])
    return {key: sorted(ids) for key, ids in index.items()}


def lookup(records: list[dict], word: str) -> list[dict]:
    """Return the records whose indexed spelling normalizes to ``word``."""
    ids = build_lookup_index(records).get(normalize(word), [])
    by_id = {record["id"]: record for record in records}
    return [by_id[lexeme_id] for lexeme_id in ids]


def _chunk_filename(letter: str) -> str:
    """ASCII letters keep their name; everything else is a code point."""
    if letter.isascii() and letter.isalnum():
        return f"{letter.lower()}.json"
    return f"u{ord(letter):04x}.json"


def build_api(records: list[dict], out_dir: str | Path) -> dict:
    """Write per-first-letter chunks plus index.json; leave other files alone."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    chunks: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        letter = record["id"][:1] or "_"
        chunks[letter].append(record)

    index_chunks: list[dict] = []
    wanted: set[str] = set()
    for letter in sorted(chunks):
        filename = _chunk_filename(letter)
        wanted.add(filename)
        rows = chunks[letter]
        payload = {"letter": letter, "count": len(rows), "lexemes": rows}
        (out / filename).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        index_chunks.append({"letter": letter, "file": filename, "count": len(rows)})

    # Remove stale chunks from an older build, but never touch serve.py.
    for path in out.glob("*.json"):
        if path.name != "index.json" and path.name not in wanted:
            path.unlink()

    index = {
        "schema_version": SCHEMA_VERSION,
        "lexemes": len(records),
        "chunk_key": "first character of the lexeme id (the normalized headword)",
        "normalization": "harari_ctx.normalize.normalize: diacritics stripped, "
        "modifier letters removed, parentheses spaced, whitespace collapsed, casefolded",
        "endpoints": {
            "lookup": "/lookup?word=<spelling>",
            "lexeme": "/lexeme/<id>",
            "chunks": "/<letter>.json or /u<codepoint>.json",
        },
        "chunks": index_chunks,
    }
    (out / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "serve.py").write_text(SERVE_PY, encoding="utf-8")
    return index


# ---------------------------------------------------------------------------
# Dataset card
# ---------------------------------------------------------------------------
def _count_forms(records: list[dict]) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {
        script: {"attested": 0, "derived": 0} for script in SCRIPT_ORDER
    }
    for record in records:
        for script, forms in record["scripts"].items():
            for form in forms:
                counts.setdefault(script, {"attested": 0, "derived": 0})
                counts[script][form.get("status", "attested")] += 1
    return counts


def summarize(dataset: dict, records: list[dict], splits: dict[str, list[dict]]) -> dict:
    """Collect every number the card and the final message quote."""
    forms = _count_forms(records)
    concordance = [record["concordance"] for record in records if record.get("concordance")]
    source_labels: set[str] = set()
    for record in records:
        source_labels.update(record.get("sources") or [])
    return {
        "lexemes": len(records),
        "senses": sum(len(record["senses"]) for record in records),
        "lexemes_with_senses": sum(1 for record in records if record["senses"]),
        "entries": (dataset.get("stats") or {}).get("entries"),
        "script_forms": forms,
        "pos": (dataset.get("stats") or {}).get("pos", {}),
        "script_conflicts": sum(1 for record in records if record["script_conflict"]),
        "concordance_lexemes": len(concordance),
        "concordance_tokens": sum(row.get("count", 0) for row in concordance),
        "concordance_lines": sum(row.get("lines", 0) for row in concordance),
        "lemma_links": sum(len(record["lemma_children"]) for record in records),
        "lexemes_with_lemma_children": sum(
            1 for record in records if record["lemma_children"]
        ),
        "source_labels": len(source_labels),
        "split_dev": len(splits["dev"]),
        "split_eval": len(splits["eval"]),
    }


def render_dataset_card(summary: dict) -> str:
    """Render the provenance, counts, caveats and license note."""
    forms = summary["script_forms"]
    pos = summary["pos"]
    return f"""# Harari lexicon exports - dataset card

Generated by `python3 -m harari_ctx.exports`. Regenerate instead of editing.

These are projections of the committed pipeline artifacts, not a new edition.
Every record traces back to an entry id in the source dataset; the full
variant-level detail stays in `data/derived/dataset_v2.json`.

## Sources and provenance

| artifact | role in these exports |
|---|---|
| `data/derived/dataset_v2.json` | primary source: headword, POS, script forms, unified senses |
| `results/lexicon_v1.json` | upstream of dataset_v2: unified senses and script groups |
| `results/pos_normalization.json` | upstream of the POS labels; documents the closed taxonomy |
| `results/concordance.jsonl` | corpus occurrences per lexeme (`count`, `lines`, source tally) |
| `results/lemma_links_v2.jsonl` | lemma children (entry and affix relations) |
| `results/phonology.json` | upstream phoneme inventory; not projected here |
| `results/grammar_reference.json` | upstream grammar notes; not projected here |
| `harari_ctx/normalize.py`, `translit.py`, `pos.py` | normalization, canonical spelling and POS rules applied upstream |

`dataset_v2.json` records its own inputs in `derived_from`: the unified lexicon
(`results/lexicon_v1.json`), the read-only dictionary-engine dataset and the
Arabic derivation tables (`results/arabic_derivation.json`).

The source labels in the records are kept verbatim: {summary['source_labels']}
distinct labels across the lexemes. They span the upstream families - Leslau
1963, the Harari Ritma Academy trilingual dictionary, the Harari-Amharic
dictionary, Gey Sinan, Glosbe, corpus-attested text and vision/OCR extraction.
Some Leslau labels are prose strings; they are preserved rather than rewritten.

## Counts

| metric | value |
|---|---|
| lexemes | {summary['lexemes']} |
| source entries folded into them | {summary['entries']} |
| unified senses | {summary['senses']} |
| lexemes with at least one sense | {summary['lexemes_with_senses']} |
| POS single / resolved / flagged / none | {pos.get('single')} / {pos.get('resolved')} / {pos.get('flagged')} / {pos.get('none')} |
| lexemes with a script conflict | {summary['script_conflicts']} |
| lexemes with concordance | {summary['concordance_lexemes']} |
| concordance tokens / lines | {summary['concordance_tokens']} / {summary['concordance_lines']} |
| lemma links attached | {summary['lemma_links']} |
| lexemes with lemma children | {summary['lexemes_with_lemma_children']} |

## Attested vs derived

Every script form is tagged. Attested forms are spellings found in a source
entry and keep their raw spellings, sources and entry ids:

| script | attested forms |
|---|---|
| Latin | {forms.get('latin', {}).get('attested', 0)} |
| Ge'ez | {forms.get('geez', {}).get('attested', 0)} |
| Arabic | {forms.get('arabic', {}).get('attested', 0)} |

The {forms.get('arabic', {}).get('derived', 0)} derived Arabic forms are
machine proposals: they exist only where no Arabic was attested and only at
high confidence from the saved Ge'ez-to-Arabic tables. They carry
`status: "derived"`, `method`, `from_geez`, `min_share` and `min_support`, and
they are never mixed with attestations. The holdout quality of that table is
86.0% consonant-skeleton accuracy (68.6% exact), so a derived form is evidence
about the table, not ground truth.

Headwords, POS values, sense groupings and lemma relations are all
machine-derived by the pipeline; the glosses and script spellings inside them
are source-attested. A POS of `null` means no tag had a strict majority.

## The split

`exports/splits/dev.jsonl` ({summary['split_dev']}) and
`exports/splits/eval.jsonl` ({summary['split_eval']}) are manifests - one
`{{"id": ...}}` per line - over lexemes with at least one sense, joined to
`lexicon.jsonl` by id. The split is deterministic and independent of file
order:

    eval if int(sha256(lexeme_id).hexdigest()[:8], 16) % 100 < {EVAL_PERCENT}

It is a random-by-id split, not stratified: it does not balance POS, script or
source, and related lexemes (a lemma and its child) can land on different
sides. Use it for smoke evaluation, not as a linguistic benchmark.

## Known limitations

- Lexemes are keyed by normalized spelling. A Latin and a Ge'ez spelling of
  one word remain different lexemes; cross-script alignment is separate.
- Derived Arabic forms are proposals from an empirical table, not attestations.
- POS is a majority vote over entries, not a grammatical analysis; flagged
  conflicts need a curator.
- Headword election uses a documented source-priority policy, not measured
  reliability.
- Concordance counts are surface matches; `match` says whether a row is exact
  or normalized, and homographs share a normalized key.
- Lemma links are machine suggestions with medium or high confidence; the
  evidence string is kept so a human can check each one.
- The API is read-only and loads every chunk in memory; it is a lookup surface,
  not a production service.

## License

The code in this repository is MIT licensed (see `LICENSE`). The upstream
sources keep their own licenses: the derived data is only as reusable as the
dictionaries and corpora it came from, and Leslau's dictionary itself is not
redistributed here. Check each source before redistributing these exports.
"""


# ---------------------------------------------------------------------------
# Regenerating the server (kept as a constant so a rebuild never loses it)
# ---------------------------------------------------------------------------
SERVE_PY = '''#!/usr/bin/env python3
"""Read-only query server for the exports API.

WHY: the chunks are static files; this server is only a thin index over them,
so a dictionary UI can ask "what is this word?" without loading every record
in the browser. It serves exactly what is on disk - it never edits anything.

Run: python3 exports/api/serve.py --port 8000
  GET /lookup?word=<spelling>   normalized match over ids, headwords, script forms
  GET /lexeme/<id>             one record by lexeme id
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

API_DIR = Path(__file__).resolve().parent
REPO_ROOT = API_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT))

from harari_ctx.normalize import normalize  # noqa: E402


def load(api_dir):
    """Load every chunk once and index it by id and by normalized spelling."""
    index = json.loads((api_dir / "index.json").read_text(encoding="utf-8"))
    records = []
    for chunk in index["chunks"]:
        data = json.loads((api_dir / chunk["file"]).read_text(encoding="utf-8"))
        records.extend(data["lexemes"])
    by_id = {record["id"]: record for record in records}
    by_norm = {}
    for record in records:
        forms = {record["id"], record.get("headword") or "",
                 record.get("headword_elected") or ""}
        forms.update(record.get("headwords") or [])
        for script_forms in (record.get("scripts") or {}).values():
            for form in script_forms:
                forms.add(form.get("form") or "")
        for form in forms:
            key = normalize(form)
            if key:
                by_norm.setdefault(key, set()).add(record["id"])
    return index, records, by_id, by_norm


class Handler(BaseHTTPRequestHandler):
    server_version = "HarariExports/1.0"

    def _send(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/lookup":
            word = (parse_qs(parsed.query).get("word") or [""])[0]
            key = normalize(word)
            ids = sorted(self.server.by_norm.get(key, ()))
            self._send({"word": word, "normalized": key, "count": len(ids),
                        "results": [self.server.by_id[i] for i in ids]})
            return
        if parsed.path.startswith("/lexeme/"):
            lexeme_id = unquote(parsed.path[len("/lexeme/"):])
            record = self.server.by_id.get(lexeme_id)
            if record is None:
                self._send({"error": "not found", "id": lexeme_id}, 404)
            else:
                self._send(record)
            return
        self._send({"endpoints": ["/lookup?word=...", "/lexeme/<id>"],
                    "lexemes": self.server.index.get("lexemes")})


def main(argv=None):
    parser = argparse.ArgumentParser(description="serve the exports API read-only")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--api-dir", default=str(API_DIR))
    args = parser.parse_args(argv)
    api_dir = Path(args.api_dir)
    index, records, by_id, by_norm = load(api_dir)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.index = index
    httpd.records = records
    httpd.by_id = by_id
    httpd.by_norm = by_norm
    print(f"serving {len(records)} lexemes from {api_dir} on http://{args.host}:{args.port}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
'''


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------
def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
            fh.write("\n")


def write_exports(
    root: str | Path = ".",
    out: str | Path | None = None,
    eval_percent: int = EVAL_PERCENT,
) -> dict:
    """Read the artifacts under ``root`` and write everything under ``out``."""
    root = Path(root)
    out = Path(out) if out is not None else root / "exports"
    dataset = load_dataset(root / "data/derived/dataset_v2.json")
    concordance = load_concordance(root / "results/concordance.jsonl")
    links = load_lemma_links(root / "results/lemma_links_v2.jsonl")

    records = build_records(dataset, concordance, links)
    splits = split_records(records, eval_percent)

    out.mkdir(parents=True, exist_ok=True)
    _write_jsonl(out / "lexicon.jsonl", records)
    (out / "lexicon.jsonld").write_text(
        json.dumps(build_jsonld(records), ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (out / "splits").mkdir(parents=True, exist_ok=True)
    # The split files are manifests, not copies: one id per line, joined to
    # lexicon.jsonl by id. That keeps the split reproducible without a second
    # 30 MB copy of the same records.
    _write_jsonl(out / "splits/dev.jsonl", [{"id": r["id"]} for r in splits["dev"]])
    _write_jsonl(out / "splits/eval.jsonl", [{"id": r["id"]} for r in splits["eval"]])

    summary = summarize(dataset, records, splits)
    (out / "dataset_card.md").write_text(render_dataset_card(summary), encoding="utf-8")
    api_index = build_api(records, out / "api")
    summary["api_chunks"] = len(api_index["chunks"])
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m harari_ctx.exports",
        description="export the lexicon as JSONL/JSON-LD, splits, a dataset card and a static API",
    )
    parser.add_argument("--root", default=".", help="repository root holding data/ and results/")
    parser.add_argument("--out", default=None, help="output directory (default: <root>/exports)")
    parser.add_argument(
        "--eval-percent", type=int, default=EVAL_PERCENT, help="size of the eval split"
    )
    args = parser.parse_args(argv)
    summary = write_exports(args.root, args.out, args.eval_percent)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
