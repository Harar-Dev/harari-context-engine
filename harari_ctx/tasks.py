"""Global tasks that require the whole book in one context."""
from __future__ import annotations

import json
from pathlib import Path

from .client import complete
from .context import build_context

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


def _prompt(name: str) -> str:
    return (PROMPTS / name).read_text().strip()


def _extract_json(text: str) -> dict:
    """Models like to wrap JSON in prose or fences; take the outermost object."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"no JSON object in model output: {text[:400]}")
    return json.loads(text[start : end + 1])


def global_audit(pages: list[dict], *, model: str | None = None, max_tokens: int = 8000) -> dict:
    """Whole-book consistency audit in a single request."""
    ctx = build_context(pages)
    prompt = _prompt("global_audit.md") + "\n\n--- FULL DICTIONARY ---\n" + ctx
    kwargs = {"max_tokens": max_tokens}
    if model:
        kwargs["model"] = model
    resp = complete(prompt, **kwargs)
    return {
        "task": "global_audit",
        "pages": len(pages),
        "context_chars": len(ctx),
        "usage": resp["usage"],
        "seconds": resp["seconds"],
        "model": resp["model"],
        "raw": resp["content"],
        "report": _extract_json(resp["content"]),
    }


def dataset_reconcile(entries: list[dict], *, model: str | None = None, max_tokens: int = 24000) -> dict:
    """Cross-source reconciliation + morphology inventory over the whole dataset."""
    from .dataset import build_view

    view = build_view(entries)
    prompt = _prompt("dataset_reconcile.md") + "\n\n--- FULL DATASET ---\n" + view
    kwargs = {"max_tokens": max_tokens}
    if model:
        kwargs["model"] = model
    resp = complete(prompt, **kwargs)
    return {
        "task": "dataset_reconcile",
        "entries": len(entries),
        "context_chars": len(view),
        "usage": resp["usage"],
        "seconds": resp["seconds"],
        "model": resp["model"],
        "raw": resp["content"],
        "report": _extract_json(resp["content"]),
    }
