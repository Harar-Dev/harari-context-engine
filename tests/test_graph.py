"""Tests for the etymology and cross-reference graph (stdlib unittest).

Every fixture is inline: the graph builder is pure, so these tests never touch
the read-only dictionary inputs outside the repository.
"""
from __future__ import annotations

import unittest

from harari_ctx.graph import Graph, analyze, build_graph, language_code


def _entry(headword, *, eid=None, cross=(), derived=(), etymology=None, page=1):
    return {
        "id": eid or "har:" + headword,
        "headword": headword,
        "cross_references": list(cross),
        "derived_forms": list(derived),
        "etymology": etymology or {},
        "source": {"page": page},
    }


class EdgeTypingTest(unittest.TestCase):
    def test_each_source_becomes_its_own_edge_type(self) -> None:
        entries = [
            _entry(
                "beta",
                cross=[{"type": "see", "target": "alpha"}],
                derived=[{"type": "noun", "form": "beta-le"}],
                etymology={
                    "loanword_source": {
                        "language": "Ar.",
                        "word": "bāṭ",
                        "meaning": "house",
                    },
                    "cognates": [
                        {
                            "language_family": "Ethiopic",
                            "forms": [{"language": "G.", "word": "bet"}],
                        }
                    ],
                },
            ),
            _entry("alpha"),
        ]
        graph = build_graph(entries)
        types = {edge["type"] for edge in graph.edges.values()}
        self.assertEqual(
            types,
            {"cross_reference", "derived_form", "loanword", "cognate"},
        )
        # The provenance records which field the edge came from.
        loan = next(e for e in graph.edges.values() if e["type"] == "loanword")
        self.assertEqual(loan["provenance"][0]["origin"], "etymology.loanword_source")

    def test_cognate_links_keep_their_relation(self) -> None:
        links = [
            {"harari": "beta", "parallel": "bayt", "lang": "ar", "relation": "loanword"},
            {"harari": "beta", "parallel": "bet", "lang": "am", "relation": "cognate"},
            {
                "harari": "beta",
                "parallel": "house",
                "lang": "en",
                "relation": "translation_equivalent",
            },
            {"harari": "beta", "parallel": "x", "lang": "en", "relation": "rejected"},
        ]
        graph = build_graph([_entry("beta")], cognate_links=links)
        types = [edge["type"] for edge in graph.edges.values()]
        self.assertIn("loanword", types)
        self.assertIn("cognate", types)
        self.assertIn("translation_equivalent", types)
        # Rejected links are decisions, not edges.
        self.assertEqual(len(graph.edges), 3)


class ResolutionTest(unittest.TestCase):
    def test_reference_resolves_to_normalized_headword(self) -> None:
        entries = [
            _entry("alpha", cross=[{"type": "see", "target": "álpha"}]),
            _entry("alpha"),
        ]
        graph = build_graph(entries)
        edge = next(iter(graph.edges.values()))
        self.assertEqual(edge["target"], "har:alpha")
        self.assertEqual(graph.nodes[edge["target"]]["kind"], "lexeme")

    def test_forward_reference_still_resolves(self) -> None:
        # The inventory is built in a first pass, so order of entries is not
        # allowed to turn a real reference into a dangling one.
        entries = [
            _entry("beta", cross=[{"type": "see", "target": "alpha"}]),
            _entry("alpha"),
        ]
        graph = build_graph(entries)
        edge = next(iter(graph.edges.values()))
        self.assertEqual(edge["target"], "har:alpha")

    def test_unresolved_reference_is_a_dangling_node(self) -> None:
        entries = [_entry("beta", cross=[{"type": "see", "target": "Cerulli 249"}])]
        graph = build_graph(entries)
        edge = next(iter(graph.edges.values()))
        node = graph.nodes[edge["target"]]
        self.assertEqual(node["kind"], "dangling")
        self.assertTrue(node["dangling"])
        self.assertEqual(node["raw"], "Cerulli 249")

    def test_loanword_is_internal_only_when_source_is_a_headword(self) -> None:
        entries = [
            _entry(
                "beta",
                etymology={
                    "loanword_source": {"language": "Ar.", "word": "alpha"}
                },
            ),
            _entry("alpha"),
            _entry(
                "gamma",
                etymology={
                    "loanword_source": {"language": "Ar.", "word": "not-a-headword"}
                },
            ),
        ]
        graph = build_graph(entries)
        targets = {
            edge["source"]: edge["target"]
            for edge in graph.edges.values()
            if edge["type"] == "loanword"
        }
        self.assertEqual(targets["har:beta"], "har:alpha")
        self.assertTrue(targets["har:gamma"].startswith("ext:ar:"))


class AnalysisTest(unittest.TestCase):
    def test_two_node_cycle_and_self_loop(self) -> None:
        entries = [
            _entry("a", cross=[{"type": "see", "target": "b"}]),
            _entry("b", cross=[{"type": "see", "target": "a"}]),
            _entry("c", cross=[{"type": "see", "target": "c"}]),
        ]
        stats = analyze(build_graph(entries))
        lengths = sorted(example["length"] for example in stats["cycles"]["examples"])
        self.assertIn(2, lengths)
        self.assertIn(1, lengths)
        self.assertEqual(stats["cycles"]["self_loops"], 1)

    def test_components_include_isolated_nodes(self) -> None:
        entries = [
            _entry("a", cross=[{"type": "see", "target": "b"}]),
            _entry("b"),
            _entry("c"),
        ]
        stats = analyze(build_graph(entries))
        self.assertEqual(stats["components"]["count"], 2)
        self.assertEqual(stats["components"]["isolated"], 1)
        self.assertEqual(stats["components"]["largest"][0]["size"], 2)

    def test_dangling_edge_is_counted(self) -> None:
        entries = [_entry("a", cross=[{"type": "see", "target": "missing"}])]
        stats = analyze(build_graph(entries))
        self.assertEqual(stats["edges"]["dangling"], 1)
        self.assertEqual(stats["dangling_targets"]["distinct"], 1)


class LanguageTagTest(unittest.TestCase):
    def test_known_labels_are_canonicalized(self) -> None:
        self.assertEqual(language_code("Ar."), "ar")
        self.assertEqual(language_code("Arabic"), "ar")
        self.assertEqual(language_code("G."), "gez")
        self.assertEqual(language_code("Ga."), "om")

    def test_unknown_label_is_kept(self) -> None:
        self.assertEqual(language_code("Kham."), "kham")


class GraphPrimitiveTest(unittest.TestCase):
    def test_parallel_edges_merge_provenance(self) -> None:
        graph = Graph()
        graph.add_lexeme("a")
        graph.add_lexeme("b")
        graph.add_edge("har:a", "har:b", "cognate", {"source": "one"})
        graph.add_edge("har:a", "har:b", "cognate", {"source": "two"})
        graph.add_edge("har:a", "har:b", "cognate", {"source": "one"})
        self.assertEqual(len(graph.edges), 1)
        edge = next(iter(graph.edges.values()))
        self.assertEqual(len(edge["provenance"]), 2)


if __name__ == "__main__":
    unittest.main()
