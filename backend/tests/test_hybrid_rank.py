"""Unit tests for ranking, bounded lexical queries and saved-answer schema."""
import unittest

from hybrid_rank import keyword_query, reciprocal_rank_fusion, reorder_by_model_scores
from schemas import AskResponse


class HybridRankTests(unittest.TestCase):
    def test_raw_query_operators_are_not_passed_through(self):
        self.assertEqual(keyword_query("What is KVX-914? ' | ! & :* ( )", ""), "kvx | 914")

    def test_original_and_rewritten_terms_are_retained(self):
        query = keyword_query("What is the limit for SKU9?", "Payment refund limit for SKU9")
        self.assertEqual(query, "limit | payment | sku9 | refund")

    def test_query_is_bounded_and_unique(self):
        terms = keyword_query(" ".join(f"code{i}" for i in range(50)), "code1 code1").split(" | ")
        self.assertEqual(len(terms), 24)
        self.assertEqual(len(set(terms)), 24)

    def test_stopword_only_query(self):
        self.assertEqual(keyword_query("What are these?", "the and"), "")

    def test_match_in_both_outranks_single_channel(self):
        results = reciprocal_rank_fusion([1, 2, 3], [4, 2])
        self.assertEqual(results[0].chunk_id, 2)
        self.assertEqual(results[0].match_type, "both")
        self.assertAlmostEqual(results[0].fusion_score, 2 / 62)

    def test_duplicate_ids_do_not_boost_score(self):
        results = reciprocal_rank_fusion([3, 3, 4], [1])
        self.assertEqual([r.chunk_id for r in results], [3, 1, 4])
        self.assertAlmostEqual(results[0].fusion_score, 1 / 61)
        self.assertEqual(results[-1].semantic_rank, 2)

    def test_single_channel_and_empty(self):
        self.assertEqual([r.chunk_id for r in reciprocal_rank_fusion([4, 2], [])], [4, 2])
        self.assertEqual(reciprocal_rank_fusion([], [7])[0].match_type, "keyword")
        self.assertEqual(reciprocal_rank_fusion([], []), [])

    def test_model_sort_stable_and_highest_first(self):
        fused = reciprocal_rank_fusion([2, 3, 4], [])
        reranked = reorder_by_model_scores(fused, [0.5, 0.5, 1.2])
        self.assertEqual([r.chunk_id for r, score in reranked], [4, 2, 3])

    def test_invalid_model_output_rejected(self):
        fused = reciprocal_rank_fusion([2, 3], [])
        for scores in ([0.5], [0.5, float("nan")], [0.5, float("inf")]):
            with self.assertRaises(ValueError):
                reorder_by_model_scores(fused, scores)

    def test_legacy_saved_turn_has_defaults(self):
        response = AskResponse.model_validate({
            "answer": "previous answer", "used_llm": False,
            "sources": [{"document": "old.txt", "chunk_index": 0, "excerpt": "old", "similarity": 0.42}],
        })
        self.assertEqual(response.retrieval_method, "semantic")
        self.assertIsNone(response.sources[0].match_type)


if __name__ == "__main__":
    unittest.main()
