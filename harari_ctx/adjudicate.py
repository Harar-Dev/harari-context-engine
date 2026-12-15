"""Adjudicate the ambiguous sense clusters with Savant in one long-context request.

Why: exact normalized-gloss clustering already merges the obvious duplicates,
but some clusters have members from several sources that word the same gloss
differently. Whether those are one sense, different senses or undecidable can
only be judged against the whole corpus, so every flagged cluster rides in ONE
request next to the compact whole-corpus view instead of being guessed at.

The corpus goes FIRST and the task last: the corpus is the stable prefix, so a
retry after invalid JSON hits the prompt cache instead of paying for the whole
prompt again.

The artifact (results/sense_adjudication.json) keeps the raw model output,
per-verdict counts and every cluster the model missed, so no verdict can be
quoted without its provenance.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .client import complete
from .dataset import build_view, load_dataset
from .lexicon import DEFAULT_DATASET, build_report as build_cluster_report

VERDICTS = ("MERGE", "SPLIT", "KEEP")
DEFAULT_CLUSTERS = "results/sense_clusters.json"
DEFAULT_OUT = "results/sense_adjudication.json"
# Reasoning tokens count against max_tokens on SubQ, and 25 verdicts plus
# evidence need room on top of the reasoning, so ask for the documented
# long-context budget instead of the client's 8000 default.
MAX_TOKENS = 16000


def _assign_ids(clusters: list[dict]) -> list[dict]:
    """Give every flagged cluster a short stable id, sorted by (lexeme, gloss).

    Why not the storage order: top_clusters is sorted by size, which shifts
    whenever a cluster grows; (lexeme, gloss) is the cluster's identity, so
    ids stay comparable across reruns.
    """
    ordered = sorted(clusters, key=lambda c: (c.get("lexeme", ""), c.get("normalized_gloss", "")))
    return [dict(c, cluster_id=f"c{i:03d}") for i, c in enumerate(ordered, 1)]


def load_flagged_clusters(
    clusters_path: str | Path = DEFAULT_CLUSTERS,
    dataset_path: str | Path = DEFAULT_DATASET,
) -> list[dict]:
    """Load the clusters that need adjudication from the clustering artifact.

    sense_clusters.json only stores the top N clusters, so flagged clusters
    below the cap are absent from it even though stats.needs_adjudication
    counts them. When the artifact is short, recompute the full clustering
    from the dataset with the same deterministic code (harari_ctx.lexicon)
    rather than silently adjudicating a subset.
    """
    doc = json.loads(Path(clusters_path).read_text(encoding="utf-8"))
    stats = doc.get("stats") or {}
    stored = [c for c in doc.get("top_clusters") or [] if c.get("needs_adjudication")]
    expected = int(stats.get("needs_adjudication") or len(stored))
    if len(stored) < expected:
        entries = load_dataset(dataset_path)
        full = build_cluster_report(entries, top_n=int(stats.get("clusters") or 10**9))
        stored = [c for c in full["top_clusters"] if c.get("needs_adjudication")]
    if len(stored) != expected:
        raise ValueError(
            f"{clusters_path}: expected {expected} flagged clusters, found {len(stored)}"
        )
    return _assign_ids(stored)


def _cluster_brief(cluster: dict) -> dict:
    """The fields the model needs to decide one cluster, nothing else."""
    return {
        "cluster_id": cluster["cluster_id"],
        "lexeme": cluster.get("lexeme", ""),
        "headword": cluster.get("headword", ""),
        "normalized_gloss": cluster.get("normalized_gloss", ""),
        "sources": cluster.get("sources") or [],
        "raw_definitions": cluster.get("raw_definitions") or [],
    }


_TASK = """--- END OF CORPUS ---

TASK: sense-cluster adjudication.

Above is the complete Harari digital dictionary, one line per entry:
H: headword  G: Ge'ez script  A: Arabic script  P: part of speech  D: definitions  S: source.

Below are sense clusters that need a decision. Each cluster groups senses of ONE
lexeme whose glosses normalized to the same string, but whose sources worded the
definition differently. Decide for EACH cluster:
- MERGE: the member definitions describe the same sense; they should become one sense.
- SPLIT: they are different senses (polysemy) or homographs; they must stay apart.
- KEEP: the corpus evidence is insufficient to decide; leave the cluster unchanged.

Rules:
- Cite what you actually saw in the corpus: headwords and/or source labels.
- Every cluster id appears exactly once, with exactly one verdict.
- No commentary outside the JSON.

Return ONLY this JSON shape:
{"verdicts": [{"cluster_id": "c001", "verdict": "MERGE|SPLIT|KEEP", "evidence": "short citation of headwords/sources"}]}"""


def build_request(clusters: list[dict], view: str) -> str:
    """One prompt: whole-corpus view, task, then the flagged clusters as JSON."""
    briefs = json.dumps([_cluster_brief(c) for c in clusters], ensure_ascii=False, indent=1)
    return f"{view}\n\n{_TASK}\n\n--- CLUSTERS TO ADJUDICATE ---\n{briefs}\n"


def extract_json(text: str) -> dict:
    """Take the outermost JSON object out of the model reply.

    Why outermost: models wrap JSON in prose or fences, and evidence strings
    may contain braces, so slicing from the first '{' to the last '}' is the
    only cut that cannot truncate the object.
    """
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"no JSON object in model output: {text[:400]}")
    return json.loads(text[start : end + 1])


def validate_verdicts(payload: dict, expected_ids: list[str]) -> dict:
    """Keep only well-formed verdicts; report everything else by id.

    Why not fail fast: one mangled record must not throw away the other 24
    good verdicts, and the artifact has to show exactly which clusters were
    missed, duplicated, unknown or invalid.
    """
    expected = set(expected_ids)
    problems: list[str] = []
    accepted: dict[str, dict] = {}
    rejected: list = []

    items = payload.get("verdicts") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return {
            "verdicts": [],
            "missing": list(expected_ids),
            "rejected": [],
            "problems": ["payload has no 'verdicts' list"],
        }

    for item in items:
        if not isinstance(item, dict):
            rejected.append(item)
            problems.append(f"verdict is not an object: {item!r}"[:200])
            continue
        cid = item.get("cluster_id")
        verdict = item.get("verdict")
        # Case/space tolerance only: the verdict still has to be one of the
        # three allowed words after cleanup.
        if isinstance(verdict, str):
            verdict = verdict.strip().upper()
        evidence = item.get("evidence")
        if cid not in expected:
            rejected.append(item)
            problems.append(f"unknown cluster_id: {cid!r}")
        elif cid in accepted:
            rejected.append(item)
            problems.append(f"duplicate verdict for {cid}")
        elif verdict not in VERDICTS:
            rejected.append(item)
            problems.append(f"{cid}: verdict {verdict!r} not in {VERDICTS}")
        elif not isinstance(evidence, str) or not evidence.strip():
            rejected.append(item)
            problems.append(f"{cid}: missing evidence")
        else:
            accepted[cid] = {
                "cluster_id": cid,
                "verdict": verdict,
                "evidence": evidence.strip(),
            }

    missing = [cid for cid in expected_ids if cid not in accepted]
    if missing:
        problems.append(f"missing verdicts for {len(missing)} cluster(s): {', '.join(missing[:10])}")
    return {
        "verdicts": [accepted[cid] for cid in expected_ids if cid in accepted],
        "missing": missing,
        "rejected": rejected,
        "problems": problems,
    }


def _repair_suffix(previous: str, problems: list[str]) -> str:
    """Append the rejection reasons and the clipped previous reply to the prompt.

    The prefix (corpus + task) stays byte-identical, so only this suffix is new
    to the cache.
    """
    return (
        "\n\n---\nYour previous reply was rejected for: "
        + "; ".join(problems[:10])
        + "\nPrevious reply (clipped):\n"
        + previous[:4000]
        + '\nReturn ONLY the JSON object {"verdicts": [...]} with exactly one record per cluster id.'
    )


def adjudicate(
    clusters: list[dict],
    entries: list[dict],
    *,
    complete_fn=complete,
    model: str | None = None,
    max_tokens: int = MAX_TOKENS,
) -> dict:
    """Ask for one verdict per cluster, retrying once on invalid output.

    Returns the best attempt (most accepted verdicts), not the last one: a
    retry that comes back worse must not erase the first reply's good verdicts.
    """
    view = build_view(entries)
    prompt = build_request(clusters, view)
    ids = [c["cluster_id"] for c in clusters]

    attempts: list[dict] = []
    best: dict | None = None
    problems: list[str] = []
    payload: dict | None = None

    for attempt in range(2):
        ask = prompt if attempt == 0 else prompt + _repair_suffix(attempts[-1]["raw"], problems)
        kwargs: dict = {"max_tokens": max_tokens}
        if model:
            kwargs["model"] = model
        resp = complete_fn(ask, **kwargs)
        attempts.append(
            {
                "attempt": attempt + 1,
                "model": resp.get("model"),
                "seconds": resp.get("seconds"),
                "usage": resp.get("usage") or {},
                "raw": resp.get("content") or "",
            }
        )
        payload = None
        try:
            payload = extract_json(attempts[-1]["raw"])
        except ValueError as exc:
            problems = [f"invalid JSON: {exc}"]
            continue
        result = validate_verdicts(payload, ids)
        problems = result["problems"]
        if best is None or len(result["verdicts"]) > len(best["verdicts"]):
            best = result
        if not problems:
            break

    if best is None:
        best = {
            "verdicts": [],
            "missing": ids,
            "rejected": [],
            "problems": problems or ["no reply"],
        }
    if not best["verdicts"]:
        raise ValueError("no valid verdicts in model output: " + "; ".join(best["problems"]))

    return {
        "verdicts": best["verdicts"],
        "missed": best["missing"],
        "rejected": best["rejected"],
        "problems": best["problems"],
        "attempts": attempts,
        "prompt_chars": len(prompt),
    }


def _usage_totals(attempts: list[dict]) -> dict:
    """Sum the per-attempt usage so token cost is quotable from the artifact."""
    totals: dict[str, int] = {}
    for attempt in attempts:
        usage = attempt.get("usage") or {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if isinstance(usage.get(key), int):
                totals[key] = totals.get(key, 0) + usage[key]
        details = usage.get("completion_tokens_details") or {}
        if isinstance(details.get("reasoning_tokens"), int):
            totals["reasoning_tokens"] = totals.get("reasoning_tokens", 0) + details["reasoning_tokens"]
        prompt_details = usage.get("prompt_tokens_details") or {}
        if isinstance(prompt_details.get("cached_tokens"), int):
            totals["cached_tokens"] = totals.get("cached_tokens", 0) + prompt_details["cached_tokens"]
    return totals


def build_report(
    clusters: list[dict],
    outcome: dict,
    *,
    clusters_path: str | Path,
    dataset_path: str | Path,
    corpus_entries: int,
) -> dict:
    """Assemble the artifact: verdicts with provenance, counts, misses, usage."""
    by_id = {c["cluster_id"]: c for c in clusters}
    counts = {verdict: 0 for verdict in VERDICTS}
    verdicts = []
    for verdict in outcome["verdicts"]:
        counts[verdict["verdict"]] += 1
        cluster = by_id[verdict["cluster_id"]]
        verdicts.append(
            dict(
                verdict,
                lexeme=cluster.get("lexeme", ""),
                normalized_gloss=cluster.get("normalized_gloss", ""),
            )
        )
    missed = [
        {
            "cluster_id": cid,
            "lexeme": by_id[cid].get("lexeme", ""),
            "normalized_gloss": by_id[cid].get("normalized_gloss", ""),
        }
        for cid in outcome["missed"]
    ]
    return {
        "generated_by": "harari_ctx.adjudicate",
        "clusters_source": str(clusters_path),
        "dataset": str(dataset_path),
        "corpus_entries": corpus_entries,
        "prompt_chars": outcome["prompt_chars"],
        "clusters_requested": len(clusters),
        "counts": counts,
        "verdicts": verdicts,
        "missed_clusters": missed,
        "rejected_verdicts": outcome["rejected"],
        "problems": outcome["problems"],
        "usage_totals": _usage_totals(outcome["attempts"]),
        "attempts": [
            {
                "attempt": a["attempt"],
                "model": a["model"],
                "seconds": a["seconds"],
                "usage": a["usage"],
                "raw": a["raw"],
            }
            for a in outcome["attempts"]
        ],
    }


def run(
    clusters_path: str | Path = DEFAULT_CLUSTERS,
    dataset_path: str | Path = DEFAULT_DATASET,
    out_path: str | Path = DEFAULT_OUT,
    *,
    complete_fn=complete,
    model: str | None = None,
    max_tokens: int = MAX_TOKENS,
) -> dict:
    """End to end: load flagged clusters, adjudicate, save the artifact."""
    clusters = load_flagged_clusters(clusters_path, dataset_path)
    entries = load_dataset(dataset_path)
    outcome = adjudicate(
        clusters, entries, complete_fn=complete_fn, model=model, max_tokens=max_tokens
    )
    report = build_report(
        clusters,
        outcome,
        clusters_path=clusters_path,
        dataset_path=dataset_path,
        corpus_entries=len(entries),
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="harari_ctx.adjudicate",
        description="Adjudicate ambiguous sense clusters with Savant in one long-context request.",
    )
    parser.add_argument("--clusters", default=DEFAULT_CLUSTERS)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--model", default=None)
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    args = parser.parse_args(argv)

    report = run(
        args.clusters,
        args.dataset,
        args.out,
        model=args.model,
        max_tokens=args.max_tokens,
    )
    print(
        f"clusters={report['clusters_requested']} counts={report['counts']} "
        f"missed={len(report['missed_clusters'])}"
    )
    print(f"usage={report['usage_totals']}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
