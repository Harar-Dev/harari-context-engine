#!/usr/bin/env python3
"""Upload local directories to the harar-assets R2 bucket (S3 API).

Why: the raw book material (scans, PDFs) is too big for git but should be
shareable behind Cloudflare Access at assets.harar.dev. Credentials come from
~/.config/cloudflare/harar-dev.env and are never printed.

Usage:
    python scripts/upload_r2.py SRC_DIR [PREFIX] [--limit N]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import boto3

ENV = Path.home() / ".config" / "cloudflare" / "harar-dev.env"
BUCKET = "harar-assets"


def credentials() -> dict:
    vals = {}
    for line in ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="directory to upload")
    ap.add_argument("prefix", nargs="?", default=None, help="key prefix (default: the dir name)")
    ap.add_argument("--limit", type=int, default=0, help="upload only the first N files (smoke test)")
    args = ap.parse_args(argv)

    vals = credentials()
    s3 = boto3.client(
        "s3",
        endpoint_url=vals["S3-API-ENDPOINT"],
        aws_access_key_id=vals["ACCESS-KEY-ID"],
        aws_secret_access_key=vals["SECRET-ACCESS-KEY"],
        region_name="auto",
    )

    src = Path(args.src)
    prefix = args.prefix or src.name
    files = sorted(p for p in src.rglob("*") if p.is_file())
    if args.limit:
        files = files[: args.limit]
    total_bytes = sum(p.stat().st_size for p in files)
    print(f"uploading {len(files)} files ({total_bytes/1e6:.1f} MB) to {BUCKET}/{prefix}/", flush=True)

    done = 0
    for i, p in enumerate(files, 1):
        key = f"{prefix}/{p.relative_to(src)}"
        s3.upload_file(str(p), BUCKET, key)
        done += p.stat().st_size
        if i % 100 == 0 or i == len(files):
            print(f"  {i}/{len(files)} files, {done/1e6:.1f} MB", flush=True)
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
