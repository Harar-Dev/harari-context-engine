#!/usr/bin/env python3
"""Publish one natural browser for the harar-assets bucket.

Why not per-folder HTML pages: R2 serves objects, and generating an index per
prefix clutters the bucket with hundreds of synthetic pages. Instead this
writes ONE explorer page plus a manifest of every object; the page renders the
tree client-side (folders, search, image preview, downloads).

Usage:  python scripts/r2_manifest.py [--dry-run]
Re-run whenever the bucket contents change.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3

ENV = Path.home() / ".config" / "cloudflare" / "harar-dev.env"
BUCKET = "harar-assets"

EXPLORER = """<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>harar assets</title>
<style>
  :root { color-scheme: dark; --bg:#050505; --surface:#1A1A1A; --accent:#B87333; --text:#ECEFF4; --muted:#B0B8C4; --border:#2A2A2A; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font:15px/1.6 system-ui, sans-serif; }
  main { max-width: 900px; margin: 0 auto; padding: 48px 20px 80px; }
  h1 { font-size: 24px; margin: 0 0 4px; letter-spacing: -0.02em; }
  h1 .dot { color: var(--accent); }
  p.lede { color: var(--muted); margin: 0 0 24px; font-size: 14px; }
  .bar { display:flex; gap:12px; align-items:center; margin-bottom: 20px; }
  input { flex:1; background: var(--surface); border:1px solid var(--border); color:var(--text); border-radius: 12px; padding: 10px 14px; font: inherit; outline: none; }
  input:focus { border-color: rgba(184,115,51,.6); }
  .crumb { color: var(--muted); font-size: 14px; margin: 0 0 16px; word-break: break-all; }
  .crumb a { color: var(--accent); text-decoration: none; cursor: pointer; }
  a.row { display:flex; justify-content:space-between; gap:16px; align-items:center; background:var(--surface); border:1px solid var(--border); border-radius:14px; padding:12px 16px; margin:8px 0; color:var(--text); text-decoration:none; }
  a.row:hover { border-color: rgba(184,115,51,.5); }
  .name { font-weight:600; word-break: break-all; }
  .dir .name::before { content: "\\25B8 "; color: var(--accent); }
  .size { color:var(--accent); white-space:nowrap; font-variant-numeric: tabular-nums; font-size: 13px; }
  .empty { color: var(--muted); padding: 24px 0; }
  #preview { margin: 18px 0; }
  #preview img { max-width: 100%; border-radius: 12px; border:1px solid var(--border); background:#fff; }
  #preview .cap { color: var(--muted); font-size: 13px; margin-top:6px; }
  footer { margin-top:40px; color:var(--muted); font-size:13px; }
</style>
</head>
<body><main>
<h1>harar assets<span class="dot">.</span></h1>
<p class="lede">Raw Harari language material. Click a folder to enter, an image to preview, anything else to download.</p>
<div class="bar"><input id="q" placeholder="search files..." autocomplete="off"></div>
<p class="crumb" id="crumb"></p>
<div id="list"></div>
<div id="preview"></div>
<footer>Managed by AX for harar.dev. Access by email allow-list; agents use a service token.</footer>
</main>
<script>
let MANIFEST = [];
let cwd = [];
const IMG = /\\.(png|jpe?g|webp|gif|svg)$/i;
const fmt = n => n >= 1e6 ? (n/1e6).toFixed(1) + " MB" : n >= 1e3 ? (n/1e3).toFixed(0) + " KB" : n + " B";

function dirs() {
  const prefix = cwd.length ? cwd.join("/") + "/" : "";
  const set = new Map();
  for (const [key, size] of MANIFEST) {
    if (!key.startsWith(prefix)) continue;
    const rest = key.slice(prefix.length);
    const slash = rest.indexOf("/");
    if (slash >= 0) {
      const name = rest.slice(0, slash);
      set.set(name, (set.get(name) || 0) + 1);
    }
  }
  return [...set].map(([name, count]) => ({ name, count })).sort((a, b) => a.name.localeCompare(b.name));
}

function files() {
  const prefix = cwd.length ? cwd.join("/") + "/" : "";
  return MANIFEST.filter(([key]) => key.startsWith(prefix) && !key.slice(prefix.length).includes("/"))
    .map(([key, size]) => ({ name: key.slice(prefix.length), key, size }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

function render() {
  const crumb = document.getElementById("crumb");
  crumb.innerHTML = ["<a data-i='0'>assets</a>", ...cwd.map((c, i) => `<a data-i='${i + 1}'>${c}</a>`)].join(" / ");
  crumb.querySelectorAll("a").forEach(a => a.onclick = () => { cwd = cwd.slice(0, +a.dataset.i); render(); });

  const q = document.getElementById("q").value.trim().toLowerCase();
  const list = document.getElementById("list");
  const rows = [];
  if (!q) {
    for (const d of dirs()) rows.push(`<a class="row dir" data-dir="${d.name}"><span class="name">${d.name}</span><span class="size">${d.count} files</span></a>`);
  }
  for (const f of files()) {
    if (q && !f.key.toLowerCase().includes(q)) continue;
    rows.push(`<a class="row" href="/${encodeURI(f.key)}" data-key="${f.key}"><span class="name">${f.name}</span><span class="size">${fmt(f.size)}</span></a>`);
  }
  if (q) {
    for (const [key, size] of MANIFEST) {
      if (!key.toLowerCase().includes(q) || files().some(f => f.key === key)) continue;
      rows.push(`<a class="row" href="/${encodeURI(key)}" data-key="${key}"><span class="name">${key}</span><span class="size">${fmt(size)}</span></a>`);
    }
  }
  list.innerHTML = rows.length ? rows.join("") : "<div class='empty'>nothing here</div>";
  list.querySelectorAll("[data-dir]").forEach(a => a.onclick = () => { cwd = [...cwd, a.dataset.dir]; document.getElementById("q").value = ""; render(); });
  list.querySelectorAll("[data-key]").forEach(a => a.onclick = (ev) => {
    const key = a.dataset.key;
    if (!IMG.test(key)) return;
    ev.preventDefault();
    document.getElementById("preview").innerHTML = `<img src="/${encodeURI(key)}" loading="lazy"><div class="cap">${key}</div>`;
  });
}

document.getElementById("q").addEventListener("input", render);
fetch("manifest.json").then(r => r.json()).then(d => { MANIFEST = d.objects; render(); });
</script>
</body></html>
"""


def credentials() -> dict:
    vals = {}
    for line in ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    vals = credentials()
    s3 = boto3.client(
        "s3", endpoint_url=vals["S3-API-ENDPOINT"],
        aws_access_key_id=vals["ACCESS-KEY-ID"],
        aws_secret_access_key=vals["SECRET-ACCESS-KEY"], region_name="auto",
    )
    objects = []
    for p in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        for o in p.get("Contents", []):
            if o["Key"] in ("index.html", "manifest.json"):
                continue
            objects.append([o["Key"], o["Size"]])
    objects.sort()
    manifest = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bucket": BUCKET,
        "count": len(objects),
        "objects": objects,
    }
    print(f"manifest: {len(objects):,} objects, {sum(o[1] for o in objects)/1e6:.0f} MB")
    if args.dry_run:
        return 0
    s3.put_object(Bucket=BUCKET, Key="manifest.json", Body=json.dumps(manifest).encode(),
                  ContentType="application/json")
    s3.put_object(Bucket=BUCKET, Key="index.html", Body=EXPLORER.encode(),
                  ContentType="text/html; charset=utf-8")
    print("uploaded index.html + manifest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
