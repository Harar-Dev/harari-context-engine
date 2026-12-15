"""Etymology and cross-reference graph for the Harari lexicon.

WHY: Leslau's dictionary records two different kinds of relation in the same
prose: "see also" pointers between Harari headwords, and etymological
statements about loan sources and cognates in other languages.  Flattening
them into one untyped link list would lose exactly the distinction that makes
the data useful.  This module keeps them apart, tags every edge with where it
came from, and never silently drops a reference: a target that cannot be
matched to a headword becomes an explicit dangling node carrying the raw
string.

The graph is built from the merged dataset, the page extractions and the
cross-language links produced by ``harari_ctx.cognates``.  All inputs are
read-only; only ``results/etymology_graph.json`` is written.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .normalize import normalize

DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_PAGES = Path("/home/hash/projects/harari/extracted/dictionary")
DEFAULT_COGNATE_LINKS = Path("results/cognate_links.jsonl")
DEFAULT_OUT = Path("results/etymology_graph.json")

# The four structural edge types plus translation_equivalent, which is not an
# etymological claim and is therefore kept visibly separate instead of being
# mislabelled as a cognate.
EDGE_TYPES = (
    "cross_reference",
    "derived_form",
    "cognate",
    "loanword",
    "translation_equivalent",
)

# Leslau mixes short and long labels.  Only labels that really name a language
# are mapped; a language family is not a language and falls back to its own
# normalized tag instead of being folded into one of its members.
LANG_ALIASES = {
    "ar": "ar",
    "arabic": "ar",
    "semitic/ar": "ar",
    "south arabic": "ar",
    "south arabian": "ar",
    "gez": "gez",
    "g": "gez",
    "geez": "gez",
    "ge'ez": "gez",
    "geʿez": "gez",
    "eth": "gez",
    "ethiopic": "gez",
    "ethiopian": "gez",
    "am": "am",
    "amh": "am",
    "amharic": "am",
    "ti": "ti",
    "tna": "ti",
    "tigrinya": "ti",
    "tigrigna": "ti",
    "om": "om",
    "ga": "om",
    "galla": "om",
    "oromo": "om",
    "so": "so",
    "som": "so",
    "somali": "so",
    "fr": "fr",
    "french": "fr",
    "it": "it",
    "italian": "it",
    "en": "en",
    "english": "en",
    "he": "he",
    "heb": "he",
    "hebrew": "he",
    "gr": "el",
    "grk": "el",
    "greek": "el",
    "tr": "tr",
    "turk": "tr",
    "turkish": "tr",
    "pe": "fa",
    "persian": "fa",
    "hi": "hi",
    "hindustani": "hi",
    "har": "har",
    "harari": "har",
    "hp": "har",
}


def language_code(label: object) -> str:
    """Canonical language tag for a citation label.

    Unknown labels are kept as their own normalized tag rather than being
    forced into a known language: an unidentified source is still a source.
    """
    if label is None:
        return "und"
    text = str(label).strip()
    if not text:
        return "und"
    key = text.casefold().strip().strip(".")
    if key in LANG_ALIASES:
        return LANG_ALIASES[key]
    # "Ar." and "Arabic" are the same language; strip punctuation and spacing
    # so the fallback does not split them into separate tags.
    fallback = normalize(text).strip(".")
    return fallback.replace(" ", "_") or "und"


def _clean(value: dict) -> dict:
    """Drop empty fields so the serialized graph stays readable and small."""
    return {
        k: v
        for k, v in value.items()
        if v is not None and v != "" and v != [] and v != {}
    }


class Graph:
    """A typed multigraph with merged parallel edges.

    Parallel edges of the same (source, target, type) are one edge with several
    provenance records: the graph is about relations, not about how many times
    an OCR page repeated one citation.
    """

    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple[str, str, str], dict] = {}
        self._edge_provenance: dict[tuple[str, str, str], set[str]] = {}
        self.inventory: set[str] = set()

    # -- nodes ---------------------------------------------------------
    def add_lexeme(self, headword: str) -> str | None:
        norm = normalize(headword)
        if not norm:
            return None
        node_id = "har:" + norm
        self.inventory.add(norm)
        node = self.nodes.get(node_id)
        if node is None:
            node = {
                "id": node_id,
                "kind": "lexeme",
                "label": headword.strip(),
                "normalized": norm,
                "entries": 0,
            }
            self.nodes[node_id] = node
        node["entries"] += 1
        return node_id

    def add_external(self, language: object, word: str) -> str:
        code = language_code(language)
        norm = normalize(word) or str(word).strip()
        node_id = f"ext:{code}:{norm}"
        if node_id not in self.nodes:
            self.nodes[node_id] = {
                "id": node_id,
                "kind": "external",
                "label": str(word).strip(),
                "normalized": norm,
                "language": str(language).strip() if language else None,
                "language_code": code,
            }
        return node_id

    def add_dangling(self, raw: str) -> str:
        node_id = "dangling:" + raw
        if node_id not in self.nodes:
            self.nodes[node_id] = {
                "id": node_id,
                "kind": "dangling",
                "label": raw,
                "normalized": normalize(raw),
                "raw": raw,
                "dangling": True,
            }
        return node_id

    def resolve(self, raw: object) -> str | None:
        """Resolve a reference string against the headword inventory.

        A miss is not an error to hide: it becomes a dangling node whose id
        contains the untouched raw string, so the OCR text can be inspected.
        """
        if raw is None:
            return None
        text = str(raw).strip()
        if not text:
            return None
        norm = normalize(text)
        if norm in self.inventory:
            return "har:" + norm
        return self.add_dangling(text)

    def resolve_loanword(self, word: str, language: object) -> str:
        """Loan sources are internal only when the source word is a headword."""
        norm = normalize(word)
        if norm in self.inventory:
            return "har:" + norm
        return self.add_external(language, word)

    # -- edges ---------------------------------------------------------
    def add_edge(
        self,
        source: str | None,
        target: str | None,
        edge_type: str,
        provenance: dict,
    ) -> None:
        if not source or not target:
            return
        key = (source, target, edge_type)
        edge = self.edges.get(key)
        if edge is None:
            edge = {
                "source": source,
                "target": target,
                "type": edge_type,
                "provenance": [],
            }
            self.edges[key] = edge
            self._edge_provenance[key] = set()
        cleaned = _clean(provenance)
        marker = json.dumps(cleaned, ensure_ascii=False, sort_keys=True)
        if marker not in self._edge_provenance[key]:
            self._edge_provenance[key].add(marker)
            edge["provenance"].append(cleaned)

    # -- export --------------------------------------------------------
    def to_dict(self, stats: dict | None = None) -> dict:
        nodes = sorted(self.nodes.values(), key=lambda n: n["id"])
        edges = sorted(
            self.edges.values(), key=lambda e: (e["type"], e["source"], e["target"])
        )
        return {
            "schema_version": 1,
            "nodes": nodes,
            "edges": edges,
            "stats": stats or {},
        }


# ---------------------------------------------------------------------------
# Input adapters
# ---------------------------------------------------------------------------

def _page_entries(payload: object) -> list[dict]:
    if isinstance(payload, dict):
        return list(payload.get("entries") or [])
    if isinstance(payload, list):
        return [e for e in payload if isinstance(e, dict)]
    return []


def _entry_provenance(source: str, entry: dict) -> dict:
    loc = entry.get("source") or {}
    return {
        "source": source,
        "entry_id": entry.get("id"),
        "page": loc.get("page"),
        "method": loc.get("method"),
    }


def _add_entry_edges(graph: Graph, entry: dict, source: str) -> None:
    headword = entry.get("headword") or ""
    norm = normalize(headword)
    if not norm or norm not in graph.inventory:
        return
    source_id = "har:" + norm
    base = _entry_provenance(source, entry)

    for ref in entry.get("cross_references") or []:
        if isinstance(ref, dict):
            raw = ref.get("target")
            ref_type = ref.get("type")
        else:
            raw = ref
            ref_type = "raw"
        target = graph.resolve(raw)
        graph.add_edge(
            source_id,
            target,
            "cross_reference",
            {**base, "reference_type": ref_type, "raw_target": raw},
        )

    for derived in entry.get("derived_forms") or []:
        if isinstance(derived, dict):
            form = derived.get("form")
            form_type = derived.get("type")
            nested = derived.get("cross_references") or []
        else:
            form = derived
            form_type = None
            nested = []
        target = graph.resolve(form)
        graph.add_edge(
            source_id,
            target,
            "derived_form",
            {**base, "form_type": form_type, "raw_target": form},
        )
        # Cross references attached to a derived form still belong to the
        # entry that owns the form; keeping them there avoids inventing a
        # headword node for a form that may not exist in the inventory.
        for ref in nested:
            raw = ref.get("target") if isinstance(ref, dict) else ref
            ref_type = ref.get("type") if isinstance(ref, dict) else "raw"
            graph.add_edge(
                source_id,
                graph.resolve(raw),
                "cross_reference",
                {
                    **base,
                    "reference_type": ref_type,
                    "raw_target": raw,
                    "via_derived_form": form,
                },
            )

    etymology = entry.get("etymology") or {}
    loan = etymology.get("loanword_source") or {}
    word = loan.get("word")
    if word:
        graph.add_edge(
            source_id,
            graph.resolve_loanword(str(word), loan.get("language")),
            "loanword",
            {
                **base,
                "origin": "etymology.loanword_source",
                "language": loan.get("language"),
                "word": word,
                "meaning": loan.get("meaning"),
            },
        )

    for group in etymology.get("cognates") or []:
        family = group.get("language_family") if isinstance(group, dict) else None
        forms = group.get("forms") if isinstance(group, dict) else None
        for form in forms or []:
            if not isinstance(form, dict):
                continue
            word = form.get("word")
            if not word:
                continue
            language = form.get("language") or family
            graph.add_edge(
                source_id,
                graph.add_external(language, str(word)),
                "cognate",
                {
                    **base,
                    "origin": "etymology.cognates",
                    "language_family": family,
                    "language": form.get("language"),
                    "word": word,
                    "meaning": form.get("meaning"),
                },
            )


def _add_cognate_link(graph: Graph, record: dict, line: int) -> None:
    relation = record.get("relation")
    if relation == "rejected":
        return
    harari = record.get("harari")
    parallel = record.get("parallel")
    if not harari or not parallel:
        return
    source_id = graph.resolve(harari)
    # The parallel form belongs to another language even when its spelling
    # happens to coincide with a Harari headword, so it stays external.
    target_id = graph.add_external(record.get("lang"), str(parallel))
    edge_type = relation if relation in EDGE_TYPES else "cognate"
    graph.add_edge(
        source_id,
        target_id,
        edge_type,
        {
            "source": "results/cognate_links.jsonl",
            "line": line,
            "relation": relation,
            "confidence": record.get("confidence"),
            "lang": record.get("lang"),
            "parallel": parallel,
            "root": record.get("root"),
        },
    )


def build_graph(
    dataset_entries: list[dict],
    page_entries: list[dict] | None = None,
    cognate_links: list[dict] | None = None,
) -> Graph:
    """Build the graph from already-loaded records.

    Keeping this pure makes the tests independent of the read-only inputs
    outside the repository.
    """
    graph = Graph()
    entries: list[tuple[dict, str]] = []
    entries.extend((entry, "dataset.slim.json") for entry in dataset_entries)
    entries.extend((entry, "extracted/dictionary") for entry in page_entries or [])

    # The inventory must be complete before any target is resolved, otherwise
    # a reference to a later headword would be recorded as dangling.
    for entry, _ in entries:
        graph.add_lexeme(entry.get("headword") or "")
    for entry, source in entries:
        _add_entry_edges(graph, entry, source)

    for line, record in enumerate(cognate_links or [], start=1):
        if isinstance(record, dict):
            _add_cognate_link(graph, record, line)
    return graph


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def _union_find(nodes: list[str], edges: list[dict]) -> dict[str, str]:
    parent = {n: n for n in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for edge in edges:
        a, b = edge["source"], edge["target"]
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    return {n: find(n) for n in nodes}


def _components(nodes: list[str], edges: list[dict]) -> list[list[str]]:
    roots = _union_find(nodes, edges)
    groups: dict[str, list[str]] = defaultdict(list)
    for node in nodes:
        groups[roots[node]].append(node)
    return sorted(groups.values(), key=lambda g: (-len(g), g[0]))


def _strongly_connected(nodes: list[str], adj: dict[str, list[str]]) -> list[list[str]]:
    """Iterative Tarjan: the real graph is too deep for recursive DFS."""
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []

    for start in nodes:
        if start in indices:
            continue
        work: list[tuple[str, int]] = [(start, 0)]
        while work:
            node, position = work[-1]
            if position == 0:
                indices[node] = index_counter
                lowlink[node] = index_counter
                index_counter += 1
                stack.append(node)
                on_stack.add(node)
            neighbours = adj.get(node, ())
            descended = False
            for i in range(position, len(neighbours)):
                other = neighbours[i]
                if other not in indices:
                    work[-1] = (node, i + 1)
                    work.append((other, 0))
                    descended = True
                    break
                if other in on_stack:
                    lowlink[node] = min(lowlink[node], indices[other])
            if descended:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                lowlink[parent] = min(lowlink[parent], lowlink[node])
            if lowlink[node] == indices[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                result.append(component)
    return result


def _find_cycles(
    adj: dict[str, list[str]],
    components: list[list[str]],
    limit: int = 50,
    max_steps: int = 200_000,
) -> tuple[list[list[str]], bool, int]:
    """Enumerate simple cycles, deterministically and with a hard cap.

    Each cycle is reported once, starting from its smallest node id.  The cap
    protects against a dense component turning the analysis into an
    exponential walk; ``truncated`` says when the list is incomplete.

    Self-loops (a word whose loan source or derived form is itself) are very
    common and not very informative, so multi-node cycles are listed first and
    self-loops fill the remaining slots.
    """
    cycles: list[list[str]] = []
    self_loops = [node for node in sorted(adj) if node in adj[node]]

    steps = 0
    truncated = False
    for component in components:
        if len(component) < 2:
            continue
        members = set(component)
        order = sorted(component)
        rank = {node: i for i, node in enumerate(order)}
        for start in order:
            stack: list[tuple[str, list[str], frozenset[str]]] = [
                (start, [start], frozenset({start}))
            ]
            while stack:
                node, path, seen = stack.pop()
                steps += 1
                if steps > max_steps:
                    truncated = True
                    break
                for other in adj.get(node, ()):
                    if other == start and len(path) > 1:
                        cycles.append(path)
                        if len(cycles) >= limit:
                            return cycles, True, len(self_loops)
                    elif (
                        other in members
                        and other not in seen
                        and rank[other] >= rank[start]
                    ):
                        stack.append((other, path + [other], seen | {other}))
            if truncated:
                break
        if truncated:
            break

    for node in self_loops:
        if len(cycles) >= limit:
            return cycles, True, len(self_loops)
        cycles.append([node])
    return cycles, truncated or len(self_loops) > limit, len(self_loops)


def analyze(graph: Graph, cycle_limit: int = 50) -> dict:
    """Summarize the graph: type counts, components, cycles, degree, dangling."""
    nodes = graph.nodes
    edges = list(graph.edges.values())

    node_kinds = Counter(node["kind"] for node in nodes.values())
    edge_types = Counter(edge["type"] for edge in edges)

    dangling_edges = sum(
        1 for edge in edges if nodes[edge["target"]]["kind"] == "dangling"
    )
    dangling_targets = Counter(
        nodes[edge["target"]]["raw"]
        for edge in edges
        if nodes[edge["target"]]["kind"] == "dangling"
    )

    degree: Counter[str] = Counter()
    for edge in edges:
        degree[edge["source"]] += 1
        degree[edge["target"]] += 1

    def describe(node_id: str, value: int) -> dict:
        node = nodes[node_id]
        return {
            "id": node_id,
            "label": node["label"],
            "kind": node["kind"],
            "degree": value,
        }

    top_degree = [
        describe(node_id, value)
        for node_id, value in sorted(degree.items(), key=lambda kv: (-kv[1], kv[0]))[
            :20
        ]
    ]

    components = _components(list(nodes), edges)
    size_histogram = Counter(len(component) for component in components)
    largest = [
        {
            "size": len(component),
            "sample": [nodes[n]["label"] for n in component[:5]],
        }
        for component in components[:10]
    ]

    # Only lexeme-to-lexeme edges can close a cycle: external and dangling
    # nodes are leaves by construction.
    adj: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if (
            nodes[edge["source"]]["kind"] == "lexeme"
            and nodes[edge["target"]]["kind"] == "lexeme"
        ):
            adj[edge["source"]].append(edge["target"])
    for node_id in adj:
        adj[node_id] = sorted(set(adj[node_id]))

    sccs = _strongly_connected(sorted(nodes), adj)
    cycles, truncated, self_loops = _find_cycles(adj, sccs, limit=cycle_limit)
    cycle_report = [
        {
            "length": len(cycle),
            "nodes": [nodes[node_id]["label"] for node_id in cycle],
        }
        for cycle in cycles
    ]

    external_by_language: Counter[str] = Counter()
    external_edges_by_language: Counter[str] = Counter()
    for node in nodes.values():
        if node["kind"] == "external":
            external_by_language[node["language_code"]] += 1
    for edge in edges:
        target = nodes[edge["target"]]
        if target["kind"] == "external":
            external_edges_by_language[target["language_code"]] += 1

    return {
        "nodes": {
            "total": len(nodes),
            "by_kind": dict(node_kinds.most_common()),
        },
        "edges": {
            "total": len(edges),
            "by_type": dict(edge_types.most_common()),
            "dangling": dangling_edges,
        },
        "components": {
            "count": len(components),
            "isolated": size_histogram.get(1, 0),
            "largest": largest,
            "size_histogram": {
                str(size): count
                for size, count in sorted(size_histogram.items())[:20]
            },
        },
        "cycles": {
            "listed": len(cycle_report),
            "truncated": truncated,
            "self_loops": self_loops,
            "examples": cycle_report,
        },
        "top_degree": top_degree,
        "external_languages": {
            "nodes": dict(external_by_language.most_common()),
            "edges": dict(external_edges_by_language.most_common()),
        },
        "dangling_targets": {
            "distinct": len(dangling_targets),
            "most_referenced": [
                {"raw": raw, "references": count}
                for raw, count in dangling_targets.most_common(20)
            ],
        },
    }


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def _load_dataset(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return list(payload.get("entries") or [])
    return list(payload)


def _load_pages(directory: Path) -> list[dict]:
    entries: list[dict] = []
    for path in sorted(directory.glob("*.json")):
        entries.extend(_page_entries(json.loads(path.read_text(encoding="utf-8"))))
    return entries


def _load_jsonl(path: Path) -> list[dict]:
    records = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--pages", type=Path, default=DEFAULT_PAGES)
    parser.add_argument("--cognate-links", type=Path, default=DEFAULT_COGNATE_LINKS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--cycle-limit", type=int, default=50)
    args = parser.parse_args(argv)

    graph = build_graph(
        _load_dataset(args.dataset),
        _load_pages(args.pages) if args.pages.is_dir() else [],
        _load_jsonl(args.cognate_links) if args.cognate_links.exists() else [],
    )
    stats = analyze(graph, cycle_limit=args.cycle_limit)
    payload = graph.to_dict(stats)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )

    print(f"wrote {args.out}")
    print(f"  nodes: {stats['nodes']['total']} {stats['nodes']['by_kind']}")
    print(f"  edges: {stats['edges']['total']} {stats['edges']['by_type']}")
    print(
        f"  components: {stats['components']['count']} "
        f"(largest {stats['components']['largest'][0]['size'] if stats['components']['largest'] else 0})"
    )
    print(
        f"  cycles: {stats['cycles']['listed']} listed"
        + (" (truncated)" if stats['cycles']['truncated'] else "")
    )
    print(f"  dangling edges: {stats['edges']['dangling']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
