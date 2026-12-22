"""Hand-computed graph feature invariants for the frozen Phase 6 builder."""
from __future__ import annotations

import unittest

from datasets.graph.phase6_build import build_adjacency, graph_metrics, pair_key, topological_features


class GraphFeatureTests(unittest.TestCase):
    def test_pair_keys_are_order_invariant_and_reject_self_pairs(self):
        self.assertEqual(pair_key("drug-b", "drug-a"), ("drug-a", "drug-b"))
        with self.assertRaises(ValueError):
            pair_key("drug-a", "drug-a")

    def test_common_neighbor_degrees_jaccard_and_path(self):
        edges = {("A", "C"), ("A", "D"), ("B", "C"), ("B", "E")}
        adjacency = build_adjacency(["A", "B", "C", "D", "E"], edges)
        result = topological_features("A", "B", adjacency, remove_target_edge=False)
        self.assertEqual(result["degree_min"], 2)
        self.assertEqual(result["degree_max"], 2)
        self.assertEqual(result["jaccard"], "0.3333333333")
        self.assertEqual(result["shortest_path"], 2)
        self.assertEqual(result["feature_availability"], "BOTH_ENDPOINTS_SEEN")

    def test_positive_target_edge_is_removed_before_features(self):
        adjacency = build_adjacency(["A", "B", "C"], {("A", "B"), ("A", "C"), ("B", "C")})
        result = topological_features("A", "B", adjacency, remove_target_edge=True)
        self.assertEqual(result["degree_min"], 1)
        self.assertEqual(result["degree_max"], 1)
        self.assertEqual(result["jaccard"], "1.0000000000")
        self.assertEqual(result["shortest_path"], 2)
        self.assertEqual(result["target_edge_in_feature_graph"], "false")

    def test_disconnected_seen_nodes_have_zero_overlap_and_path_minus_one(self):
        adjacency = build_adjacency(["A", "B", "X", "Y"], {("A", "X"), ("B", "Y")})
        result = topological_features("A", "B", adjacency, remove_target_edge=False)
        self.assertEqual(result["jaccard"], "0.0000000000")
        self.assertEqual(result["shortest_path"], -1)

    def test_unseen_endpoint_is_explicit_and_missing_features_are_blank(self):
        adjacency = build_adjacency(["A", "B", "X"], {("A", "X")})
        result = topological_features("A", "B", adjacency, remove_target_edge=False)
        self.assertEqual(result["degree_min"], "")
        self.assertEqual(result["jaccard"], "")
        self.assertEqual(result["shortest_path"], -1)
        self.assertEqual(result["feature_availability"], "PARTIAL")

    def test_graph_summary_counts_isolates_components_and_density(self):
        result = graph_metrics(["A", "B", "C", "D"], {("A", "B"), ("B", "C")}, "TEST", 1, "toy")
        self.assertEqual(result["connected_components_including_isolates"], 2)
        self.assertEqual(result["largest_component_size"], 3)
        self.assertEqual(result["isolated_nodes"], 1)
        self.assertEqual(result["density_over_candidate_universe"], "0.3333333333")


if __name__ == "__main__":
    unittest.main()
