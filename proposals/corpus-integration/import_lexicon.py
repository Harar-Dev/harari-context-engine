#!/usr/bin/env python3
"""Shape exports/lexicon.jsonl into rows for the corpus lexicon tables.

Why this is DB-free by default: the lexicon is the reference layer for a live
community platform, so the shaping has to be reviewable and testable before it
is allowed anywhere near production.  With no arguments this prints counts and
samples only.  `--dsn` names where a later import would write, and even then a
connection is opened only with `--apply`.

Usage:
    python3 proposals/corpus-integration/import_lexicon.py            # dry run
    python3 proposals/corpus-integration/import_lexicon.py --dry-run
    python3 proposals/corpus-integration/import_lexicon.py --out /tmp/rows.jsonl
    python3 proposals/corpus-integration/import_lexicon.py \
        --dsn postgresql://... --apply        # opt-in live import (psycopg)

The live path expects the migration in this directory to have been applied.
It is intentionally thin: one transaction, upserts, and review tasks that are
inserted only when new (a decided task is never reopened).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Iterator

DEFAULT_INPUT = Path("exports/lexicon.jsonl")

# The export uses the v1 lower-case vocabulary; the database uses Prisma enums.
POS_STATUS = {
    "single": "SINGLE",
    "resolved": "RESOLVED",
    "flagged": "FLAGGED",
    "none": "NONE",
}
SCRIPT = {"latin": "LATIN", "geez": "GEEZ", "arabic": "ARABIC"}

# Priority for the shared review queue: a wrong script splits one word into
# several lexemes (higher damage), a POS disagreement is mostly a label issue,
# and a link needs a human only when the matcher is unsure.
PRIORITY = {"SCRIPT_CONFLICT": 20, "POS_CONFLICT": 10, "LOW_CONFIDENCE_LINK": 30}

# Links at or below this confidence become LOW_CONFIDENCE_LINK review tasks.
# The value is a proposal, not a measured threshold: exact id/headword matches
# are 1.0, normalized matches 0.9, prefix/fuzzy matches get less.
LOW_CONFIDENCE = 0.8


def sha256_file(path: Path) -> str:
    """Content hash of the export, so a batch id names exactly one input."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def batch_id_for(digest: str) -> str:
    """Deterministic batch id: re-importing the same file cannot duplicate."""
    return f"lexicon-{digest[:16]}"


def read_records(path: Path) -> Iterator[dict[str, Any]]:
    """Yield records in file order; the export is already sorted by id."""
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{path}:{lineno}: invalid JSON: {exc}") from exc


def shape_lexeme(record: dict[str, Any], batch_id: str) -> dict[str, Any]:
    """Map one export record to the `lexemes` row (id is the natural key)."""
    return {
        "id": record["id"],
        "headword": record["headword"],
        "headword_elected": record["headword_elected"],
        "headwords": list(record.get("headwords") or []),
        "entry_count": int(record.get("entry_count") or 0),
        "sources": list(record.get("sources") or []),
        "pos": record.get("pos"),
        "pos_status": POS_STATUS[record.get("pos_status", "none")],
        "script_conflict": bool(record.get("script_conflict", False)),
        "concordance": record.get("concordance"),
        "lemma_children": record.get("lemma_children") or [],
        "import_batch_id": batch_id,
    }


def shape_senses(record: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per unified sense; variants stay JSON (they are provenance)."""
    rows = []
    for sense in record.get("senses") or []:
        rows.append(
            {
                "lexeme_id": record["id"],
                "sense_id": sense["sense_id"],
                "gloss": sense["gloss"],
                "normalized_gloss": sense["normalized_gloss"],
                "member_count": int(sense.get("member_count") or 0),
                "sources": list(sense.get("sources") or []),
                "entry_ids": list(sense.get("entry_ids") or []),
                "variants": sense.get("variants") or [],
                "adjudication": sense.get("adjudication"),
            }
        )
    return rows


def shape_forms(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten scripts.<script>[]; attested and derived keep their own fields.

    Why one table for both: they are the same concept (a spelling of the
    lexeme) and `status` already distinguishes a proposal from an attestation,
    mirroring docs/exports.md ("the two shapes never mix").
    """
    rows = []
    for script_name, forms in (record.get("scripts") or {}).items():
        script = SCRIPT[script_name]
        for form in forms or []:
            derived = form.get("status") == "derived"
            rows.append(
                {
                    "lexeme_id": record["id"],
                    "script": script,
                    "form": form["form"],
                    "status": "DERIVED" if derived else "ATTESTED",
                    "attestation_count": 0 if derived else int(form.get("count") or 0),
                    "attested": list(form.get("attested") or []),
                    "sources": list(form.get("sources") or []),
                    "entry_ids": list(form.get("entry_ids") or []),
                    "elected": bool(form.get("elected", False)),
                    "confidence": form.get("confidence"),
                    "method": form.get("method"),
                    "from_geez": list(form.get("from_geez") or []),
                    "min_share": form.get("min_share"),
                    "min_support": form.get("min_support"),
                }
            )
    return rows


def fingerprint(kind: str, subject: str) -> str:
    """Stable task identity: re-import updates evidence, never duplicates.

    Deliberately excludes the batch id so a new export does not create a
    second copy of a still-open flag.
    """
    return hashlib.sha256(f"{kind}:{subject}".encode("utf-8")).hexdigest()


def review_tasks(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Flags worth a human: POS conflict and script conflict from the export.

    `pos_status: none` is not a conflict (nobody tagged the entry); only
    `flagged` means the sources disagreed.  Low-confidence links are created
    later by the linking endpoint, not by this import.
    """
    tasks: list[dict[str, Any]] = []
    scripts = record.get("scripts") or {}

    if record.get("pos_status") == "flagged":
        tasks.append(
            {
                "fingerprint": fingerprint("POS_CONFLICT", record["id"]),
                "lexeme_id": record["id"],
                "link_id": None,
                "kind": "POS_CONFLICT",
                "priority": PRIORITY["POS_CONFLICT"],
                "reason": "Sources disagree on part of speech; no tag had a strict majority.",
                "payload": {
                    "headword": record["headword"],
                    "pos": record.get("pos"),
                    "posStatus": record.get("pos_status"),
                    "senses": [s.get("gloss") for s in record.get("senses") or []],
                    "sources": record.get("sources") or [],
                },
            }
        )

    if record.get("script_conflict"):
        tasks.append(
            {
                "fingerprint": fingerprint("SCRIPT_CONFLICT", record["id"]),
                "lexeme_id": record["id"],
                "link_id": None,
                "kind": "SCRIPT_CONFLICT",
                "priority": PRIORITY["SCRIPT_CONFLICT"],
                "reason": "More than one canonical Ge'ez or Arabic spelling is attested.",
                "payload": {
                    "headword": record["headword"],
                    "forms": {
                        script: [
                            {
                                "form": f["form"],
                                "status": f.get("status"),
                                "count": f.get("count", 0),
                                "elected": bool(f.get("elected")),
                            }
                            for f in forms
                        ]
                        for script, forms in scripts.items()
                    },
                    "sources": record.get("sources") or [],
                },
            }
        )
    return tasks


def shape_record(record: dict[str, Any], batch_id: str) -> dict[str, Any]:
    """All rows for one lexeme, grouped so the loader can stay one transaction."""
    return {
        "lexeme": shape_lexeme(record, batch_id),
        "senses": shape_senses(record),
        "forms": shape_forms(record),
        "review_tasks": review_tasks(record),
    }


def summarize(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Counts the dry run prints; also the shape the loader logs after commit."""
    total = {
        "lexemes": 0,
        "senses": 0,
        "forms_attested": 0,
        "forms_derived": 0,
        "tasks_pos_conflict": 0,
        "tasks_script_conflict": 0,
    }
    for row in rows:
        total["lexemes"] += 1
        total["senses"] += len(row["senses"])
        total["forms_attested"] += sum(1 for f in row["forms"] if f["status"] == "ATTESTED")
        total["forms_derived"] += sum(1 for f in row["forms"] if f["status"] == "DERIVED")
        for task in row["review_tasks"]:
            if task["kind"] == "POS_CONFLICT":
                total["tasks_pos_conflict"] += 1
            elif task["kind"] == "SCRIPT_CONFLICT":
                total["tasks_script_conflict"] += 1
    return total


def sample(rows: list[dict[str, Any]], n: int = 2) -> list[dict[str, Any]]:
    """A few shaped records, printed by the dry run for eyeballing."""
    out = []
    for row in rows:
        if row["review_tasks"] or len(out) < n:
            out.append(row)
        if len(out) >= n and any(r["review_tasks"] for r in out):
            break
    return out[:n]


def write_rows(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    """Write shaped rows as JSONL for inspection or a later SQL loader."""
    count = 0
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


# ---------------------------------------------------------------------------
# Opt-in live path.  Kept small on purpose: it is a draft, not a service.
# ---------------------------------------------------------------------------

LEXEME_SQL = """
INSERT INTO lexemes (id, headword, headword_elected, headwords, entry_count,
  sources, pos, pos_status, script_conflict, concordance, lemma_children,
  import_batch_id, updated_at)
VALUES (%(id)s, %(headword)s, %(headword_elected)s, %(headwords)s, %(entry_count)s,
  %(sources)s, %(pos)s, %(pos_status)s, %(script_conflict)s, %(concordance)s,
  %(lemma_children)s, %(import_batch_id)s, now())
ON CONFLICT (id) DO UPDATE SET
  headword = EXCLUDED.headword,
  headword_elected = EXCLUDED.headword_elected,
  headwords = EXCLUDED.headwords,
  entry_count = EXCLUDED.entry_count,
  sources = EXCLUDED.sources,
  pos = EXCLUDED.pos,
  pos_status = EXCLUDED.pos_status,
  script_conflict = EXCLUDED.script_conflict,
  concordance = EXCLUDED.concordance,
  lemma_children = EXCLUDED.lemma_children,
  import_batch_id = EXCLUDED.import_batch_id,
  updated_at = now()
"""

SENSE_SQL = """
INSERT INTO lexeme_senses (id, lexeme_id, sense_id, gloss, normalized_gloss,
  member_count, sources, entry_ids, variants, adjudication)
VALUES (gen_random_uuid()::text, %(lexeme_id)s, %(sense_id)s, %(gloss)s,
  %(normalized_gloss)s, %(member_count)s, %(sources)s, %(entry_ids)s,
  %(variants)s, %(adjudication)s)
ON CONFLICT (lexeme_id, sense_id) DO UPDATE SET
  gloss = EXCLUDED.gloss,
  normalized_gloss = EXCLUDED.normalized_gloss,
  member_count = EXCLUDED.member_count,
  sources = EXCLUDED.sources,
  entry_ids = EXCLUDED.entry_ids,
  variants = EXCLUDED.variants,
  adjudication = EXCLUDED.adjudication
"""

FORM_SQL = """
INSERT INTO lexeme_forms (id, lexeme_id, script, form, status,
  attestation_count, attested, sources, entry_ids, elected, confidence,
  method, from_geez, min_share, min_support)
VALUES (gen_random_uuid()::text, %(lexeme_id)s, %(script)s, %(form)s, %(status)s,
  %(attestation_count)s, %(attested)s, %(sources)s, %(entry_ids)s, %(elected)s,
  %(confidence)s, %(method)s, %(from_geez)s, %(min_share)s, %(min_support)s)
ON CONFLICT (lexeme_id, script, form) DO UPDATE SET
  status = EXCLUDED.status,
  attestation_count = EXCLUDED.attestation_count,
  attested = EXCLUDED.attested,
  sources = EXCLUDED.sources,
  entry_ids = EXCLUDED.entry_ids,
  elected = EXCLUDED.elected,
  confidence = EXCLUDED.confidence,
  method = EXCLUDED.method,
  from_geez = EXCLUDED.from_geez,
  min_share = EXCLUDED.min_share,
  min_support = EXCLUDED.min_support
"""

TASK_SQL = """
INSERT INTO lexeme_review_tasks (id, fingerprint, lexeme_id, link_id, kind,
  status, priority, reason, payload, updated_at)
VALUES (gen_random_uuid()::text, %(fingerprint)s, %(lexeme_id)s, %(link_id)s,
  %(kind)s, 'OPEN', %(priority)s, %(reason)s, %(payload)s, now())
ON CONFLICT (fingerprint) DO NOTHING
"""


def dsn_import(rows: list[dict[str, Any]], dsn: str, batch: dict[str, Any]) -> None:
    """Write the shaped rows in one transaction (requires psycopg 3).

    Why opt-in and explicit: this is the only function that can touch a live
    database, and the caller has already passed --dsn and --apply.
    """
    try:
        import psycopg  # type: ignore
        from psycopg.types.json import Jsonb  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on the host
        raise SystemExit(
            "Live import needs psycopg 3: pip install 'psycopg[binary]'. "
            "The dry run and --out need nothing."
        ) from exc

    def jsonb(value: Any) -> Any:
        return Jsonb(value) if value is not None else None

    with psycopg.connect(dsn) as conn:  # pragma: no cover - needs a database
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO lexeme_import_batches
                  (id, source_path, source_sha256, record_count, created_by_user_id)
                VALUES (%(id)s, %(source_path)s, %(source_sha256)s, %(record_count)s,
                  %(created_by_user_id)s)
                ON CONFLICT (id) DO NOTHING
                """,
                batch,
            )
            for row in rows:
                lexeme = dict(row["lexeme"])
                lexeme["concordance"] = jsonb(lexeme["concordance"])
                lexeme["lemma_children"] = jsonb(lexeme["lemma_children"])
                cur.execute(LEXEME_SQL, lexeme)
                for sense in row["senses"]:
                    sense = dict(sense)
                    sense["variants"] = jsonb(sense["variants"])
                    sense["adjudication"] = jsonb(sense["adjudication"])
                    cur.execute(SENSE_SQL, sense)
                for form in row["forms"]:
                    cur.execute(FORM_SQL, form)
                for task in row["review_tasks"]:
                    task = dict(task)
                    task["payload"] = jsonb(task["payload"])
                    cur.execute(TASK_SQL, task)
            cur.execute(
                "UPDATE lexeme_import_batches SET finished_at = now() WHERE id = %s",
                (batch["id"],),
            )


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT,
                        help=f"export to read (default: {DEFAULT_INPUT})")
    parser.add_argument("--batch-id", default=None,
                        help="override the content-hash batch id")
    parser.add_argument("--dry-run", action="store_true",
                        help="print counts and samples; the default with no --dsn")
    parser.add_argument("--out", type=Path, default=None,
                        help="also write shaped rows as JSONL")
    parser.add_argument("--dsn", default=None,
                        help="Postgres DSN for a later import; connects only with --apply")
    parser.add_argument("--apply", action="store_true",
                        help="with --dsn, actually write (requires the migration)")
    parser.add_argument("--samples", type=int, default=2,
                        help="records to print in a dry run (default: 2)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    path: Path = args.input
    if not path.exists():
        raise SystemExit(f"input not found: {path}")

    digest = sha256_file(path)
    batch_id = args.batch_id or batch_id_for(digest)
    rows = [shape_record(rec, batch_id) for rec in read_records(path)]
    counts = summarize(rows)

    print(f"input      {path}")
    print(f"sha256     {digest}")
    print(f"batch      {batch_id}")
    for key, value in counts.items():
        print(f"{key:<20} {value}")

    if args.dry_run or not args.dsn or not args.apply:
        for i, row in enumerate(sample(rows, args.samples), 1):
            print(f"\n--- sample {i} ---")
            print(json.dumps(row, ensure_ascii=False, indent=2))
        if args.dsn and not args.apply:
            print(f"\n[dry run] --dsn given without --apply; nothing connected.")
        elif not args.dsn:
            print(f"\n[dry run] no --dsn; nothing connected.")
    else:
        batch = {
            "id": batch_id,
            "source_path": str(path),
            "source_sha256": digest,
            "record_count": counts["lexemes"],
            "created_by_user_id": None,
        }
        dsn_import(rows, args.dsn, batch)
        print(f"\n[import] committed batch {batch_id}")

    if args.out:
        written = write_rows(args.out, rows)
        print(f"[out] wrote {written} shaped records to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
