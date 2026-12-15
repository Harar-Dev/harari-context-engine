"""CLI: python -m harari_ctx audit --pages DIR --out DIR"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .context import context_stats, load_pages
from .dataset import load_dataset, view_stats
from .parallel import build_parallel_corpus, write_outputs
from .tasks import dataset_reconcile, global_audit


def _audit(args: argparse.Namespace) -> int:
    pages = load_pages(args.pages)
    result = global_audit(pages, model=args.model, max_tokens=args.max_tokens)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "global_audit.json").write_text(json.dumps(result["report"], indent=2, ensure_ascii=False))
    meta = {k: result[k] for k in ("task", "pages", "context_chars", "usage", "seconds", "model")}
    (out / "run_metadata.json").write_text(json.dumps(meta, indent=2))

    stats = context_stats(pages, "")
    print(f"pages={stats['pages']} context_chars={result['context_chars']:,}")
    print(f"prompt_tokens={result['usage'].get('prompt_tokens', '?'):,} seconds={result['seconds']}")
    print(f"wrote {out/'global_audit.json'}")
    return 0


def _reconcile(args: argparse.Namespace) -> int:
    entries = load_dataset(args.dataset)
    result = dataset_reconcile(entries, model=args.model, max_tokens=args.max_tokens)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "dataset_reconcile.json").write_text(json.dumps(result["report"], indent=2, ensure_ascii=False))
    meta = {k: result[k] for k in ("task", "entries", "context_chars", "usage", "seconds", "model")}
    (out / "reconcile_metadata.json").write_text(json.dumps(meta, indent=2))

    stats = view_stats(entries, "")
    print(f"entries={stats['entries']} with_geez={stats['with_geez']} with_arabic={stats['with_arabic']}")
    print(f"context_chars={result['context_chars']:,}")
    print(f"prompt_tokens={result['usage'].get('prompt_tokens', '?'):,} seconds={result['seconds']}")
    print(f"wrote {out/'dataset_reconcile.json'}")
    return 0


def _parallel(args: argparse.Namespace) -> int:
    records, report = build_parallel_corpus(args.external, args.dataset)
    write_outputs(records, report, args.out)
    print(f"total_pairs={report['total_pairs']} per_language={report['per_language']}")
    print(f"wrote {Path(args.out) / 'parallel_corpus.jsonl'} and parallel_report.json")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="harari_ctx")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("audit", help="whole-book consistency audit (one request)")
    a.add_argument("--pages", required=True, help="directory of page extraction JSONs")
    a.add_argument("--out", default="results", help="output directory")
    a.add_argument("--model", default=None)
    a.add_argument("--max-tokens", type=int, default=8000)
    a.set_defaults(fn=_audit)

    r = sub.add_parser("reconcile", help="cross-source reconciliation over the whole dataset (one request)")
    r.add_argument("--dataset", required=True, help="dataset.slim.json from the dictionary engine")
    r.add_argument("--out", default="results", help="output directory")
    r.add_argument("--model", default=None)
    r.add_argument("--max-tokens", type=int, default=24000)
    r.set_defaults(fn=_reconcile)

    pl = sub.add_parser("parallel", help="deterministic parallel-text alignment over the Harari sources")
    pl.add_argument("--external", default="/home/hash/projects/harari/external_sources",
                    help="external_sources root (text/, ia/, corpus/)")
    pl.add_argument("--dataset", default="/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json",
                    help="merged dataset.slim.json")
    pl.add_argument("--out", default="results", help="output directory")
    pl.set_defaults(fn=_parallel)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
