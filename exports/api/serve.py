#!/usr/bin/env python3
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
