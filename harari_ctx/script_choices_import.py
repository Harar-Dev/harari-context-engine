"""Import the opencode worker's script choices into the adjudication artifact.

Why: the SubQ request stalls on the long conflict generation (1188 items), so an
opencode worker with the whole corpus in context decides the remaining slots
instead. This module runs the same validator the API path uses over the
worker's JSONL choices and assembles the same artifact with ``build_report``,
recording the decision method as ``opencode-worker`` so no reader can mistake
these choices for a SubQ model reply.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .script_adjudicate import (
    DEFAULT_DATASET,
    DEFAULT_DERIVATION,
    DEFAULT_GRAMMAR,
    DEFAULT_LEXICON,
    DEFAULT_MAPS_DIR,
    DEFAULT_OUT,
    ArabicDerivation,
    build_items,
    build_report,
    load_conflicts,
    pre_resolve,
    validate_choices,
)
from .scripts import ARAB_MAP_NAME, ETHI_MAP_NAME, build_mapping, resolve_map_path

DEFAULT_CHOICES = "results/script_adjudication_choices.jsonl"
WORKER_METHOD = "opencode-worker"


def load_choices(path: str | Path = DEFAULT_CHOICES) -> list[dict]:
    """Read the worker's JSONL choices, one [id, form, evidence] record per line.

    Why JSONL: the worker appends in batches so a crash never loses earlier
    decisions; blank lines are tolerated and a malformed line names its line
    number instead of silently dropping a choice.
    """
    records: list[dict] = []
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
    return records


def build_outcome(
    items: list[dict],
    records: list[dict],
    prompt_text: str = "",
    choices_file: str = "",
) -> dict:
    """Validate the worker's records and shape them like an ``adjudicate`` result.

    Why the same validator: a form outside an item's candidates must be rejected
    exactly as it would be for a model reply, and the attempt records the worker
    method instead of pretending a SubQ request happened.
    """
    result = validate_choices({"choices": records}, items)
    return {
        "choices": result["choices"],
        "missed": result["missing"],
        "rejected": result["rejected"],
        "problems": result["problems"],
        "attempts": [
            {
                "attempt": 1,
                "model": WORKER_METHOD,
                "method": WORKER_METHOD,
                "seconds": None,
                "usage": {},
                "raw": "",
                "choices_file": choices_file,
                "records_read": len(records),
            }
        ],
        "prompt_chars": len(prompt_text),
        "prompt_sha256": hashlib.sha256(prompt_text.encode("utf-8")).hexdigest(),
    }


def assemble_report(
    conflicts: list[dict],
    items: list[dict],
    records: list[dict],
    provenance: dict,
    *,
    prompt_text: str = "",
    choices_file: str = "",
) -> dict:
    """Pure assembly step shared by ``assemble`` and the tests.

    Why separate: the merge of map and worker decisions is the part worth
    testing, and it needs no 41MB lexicon or external dataset.
    """
    outcome = build_outcome(items, records, prompt_text, choices_file)
    return build_report(conflicts, items, outcome, provenance)


def assemble(
    choices_path: str | Path = DEFAULT_CHOICES,
    out_path: str | Path = DEFAULT_OUT,
    lexicon_path: str | Path = DEFAULT_LEXICON,
    dataset_path: str | Path = DEFAULT_DATASET,
    derivation_path: str | Path = DEFAULT_DERIVATION,
    grammar_path: str | Path = DEFAULT_GRAMMAR,
    maps_dir: str | Path = DEFAULT_MAPS_DIR,
) -> dict:
    """Load the real resources, validate the worker file and write the artifact.

    Why re-run pre_resolve: the map-decided slots and their provenance must come
    from the same code path as the API run; the worker file only fills the slots
    that path leaves unresolved.
    """
    conflicts = load_conflicts(lexicon_path)
    mapping, _ = build_mapping(
        resolve_map_path(maps_dir, ETHI_MAP_NAME),
        resolve_map_path(maps_dir, ARAB_MAP_NAME),
    )
    resolved = pre_resolve(conflicts, mapping, ArabicDerivation.from_file(derivation_path))
    items = build_items(resolved)
    records = load_choices(choices_path)
    # The worker's input was the item dump (no corpus is re-sent through an API),
    # so its hash identifies exactly what was adjudicated.
    prompt_text = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
    provenance = {
        "lexicon": str(lexicon_path),
        "dataset": str(dataset_path),
        "arabic_derivation": str(derivation_path),
        "grammar_reference": str(grammar_path),
        "script_maps": str(maps_dir),
        "choices": str(choices_path),
        "adjudication_method": WORKER_METHOD,
    }
    report = assemble_report(
        resolved,
        items,
        records,
        provenance,
        prompt_text=prompt_text,
        choices_file=str(choices_path),
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    """Run on the real artifacts and print the counts the report needs."""
    parser = argparse.ArgumentParser(
        prog="harari_ctx.script_choices_import",
        description="Import opencode worker choices into the script adjudication artifact.",
    )
    parser.add_argument("--choices", default=DEFAULT_CHOICES)
    parser.add_argument("--lexicon", default=DEFAULT_LEXICON)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--derivation", default=DEFAULT_DERIVATION)
    parser.add_argument("--grammar", default=DEFAULT_GRAMMAR)
    parser.add_argument("--maps-dir", default=DEFAULT_MAPS_DIR)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    report = assemble(
        args.choices,
        args.out,
        args.lexicon,
        args.dataset,
        args.derivation,
        args.grammar,
        args.maps_dir,
    )
    stats = report["stats"]
    print(
        f"lexemes={stats['lexemes']} conflict_slots={stats['conflict_slots']} "
        f"pre_resolved={stats['pre_resolved_conflicts']} "
        f"items={stats['savant_items']} answered={stats['savant_answered']} "
        f"unresolved={stats['unresolved_conflicts']}"
    )
    print(f"methods={stats['methods']}")
    print(f"lexeme_methods={stats['lexeme_methods']}")
    print(f"wrote {args.out}")
    return 0 if not report["savant"]["problems"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
