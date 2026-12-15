"""Assemble many page extractions into ONE context string."""
from __future__ import annotations

import json
import re
from pathlib import Path


def page_number(path: Path) -> int:
    m = re.search(r"(\d+)", path.stem)
    return int(m.group(1)) if m else 0


def load_pages(pages_dir: str | Path) -> list[dict]:
    """Load every page extraction in a directory, ordered by page number."""
    files = sorted(Path(pages_dir).glob("*.json"), key=page_number)
    if not files:
        raise FileNotFoundError(f"no page JSONs in {pages_dir}")
    return [json.loads(f.read_text()) for f in files]


def build_context(pages: list[dict]) -> str:
    """One string containing the whole book. This is the point."""
    return "\n\n".join(
        json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in pages
    )


def context_stats(pages: list[dict], ctx: str) -> dict:
    return {
        "pages": len(pages),
        "chars": len(ctx),
        "estimated_tokens": len(ctx) // 4,
    }
