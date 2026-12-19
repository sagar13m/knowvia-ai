"""Pure metric, corpus and aggregation checks. No DB or model downloads."""
import math
import unittest

from evaluation.metrics import answer_checks, contains_phrase, mean, percentile, retrieval_metrics
from evaluation.run import load_dataset, summarize_mode


class RetrievalMetricTests(unittest.TestCase):
    def test_perfect_ranking(self):
        m = retrieval_metrics(["a", "b"], {"a", "b"}, 2)
        self.assertEqual({k: m[k] for k in ("recall", "precision", "mrr", "ndcg", "hit")}, {
            "recall": 1.0, "precision": 1.0, "mrr": 1.0, "ndcg": 1.0, "hit": 1.0,
        })

    def test_partial_recall(self):
        m = retrieval_metrics(["wrong", "a"], {"a", "b"}, 2)
        self.assertEqual(m["recall"], .5)
        self.assertEqual(m["precision"], .5)
        self.assertEqual(m["mrr"], .5)
        self.assertAlmostEqual(m["ndcg"], (1 / math.log2(3)) / (1 + 1 / math.log2(3)))

    def test_no_hits(self):
        m = retrieval_metrics(["wrong"], {"a"}, 3)
        self.assertEqual(m["recall"], 0)
        self.assertEqual(m["precision"], 0)
        self.assertIsNone(m["first_relevant_rank"])

    def test_empty_gold_not_scored(self):
        self.assertIsNone(retrieval_metrics(["wrong"], set(), 4))

    def test_duplicates_and_missing_ranks_dont_inflate(self):
        m = retrieval_metrics(["a", "a", "foreign"], {"a", "b"}, 4)
        self.assertEqual(m["precision"], .25)
        self.assertEqual(m["recall"], .5)

    def test_top_k_bound(self):
        self.assertEqual(retrieval_metrics(["wrong", "a"], {"a"}, 1)["hit"], 0)
        with self.assertRaises(ValueError):
            retrieval_metrics(["a"], {"a"}, 0)

    def test_latency_quantiles_and_mean(self):
        self.assertEqual(percentile([0, 10, 20], .5), 10)
        self.assertEqual(percentile([0, 10, 20], .95), 19)
        self.assertIsNone(percentile([], .95))
        self.assertIsNone(mean([]))


class AnswerMetricTests(unittest.TestCase):
    def test_valid_and_gold_citations(self):
        checked = answer_checks("14 days [Source 2]. [Source 9] [Source 2]", ["wrong", "gold"], {"gold"}, [["14 days"]])
        self.assertEqual(checked["cited_numbers"], [2, 9])
        self.assertEqual(checked["citation_validity"], .5)
        self.assertEqual(checked["citation_relevance_precision"], .5)
        self.assertEqual(checked["phrase_coverage"], 1)

    def test_missing_citations_not_perfect(self):
        checked = answer_checks("14 days", ["gold"], {"gold"}, [["14 days"]])
        self.assertIsNone(checked["citation_validity"])
        self.assertIsNone(checked["citation_relevance_precision"])
        self.assertFalse(checked["has_relevant_citation"])

    def test_unknown_and_abstention(self):
        checked = answer_checks("The documents do not contain an answer.", ["a"], set(), [])
        self.assertTrue(checked["abstention_signal"])
        self.assertIsNone(checked["phrase_coverage"])
        self.assertIsNone(checked["citation_relevance_precision"])

    def test_phrase_word_boundaries_and_alternatives(self):
        self.assertFalse(contains_phrase("114 days", "14 days"))
        self.assertFalse(contains_phrase("18 degrees", "-18"))
        self.assertTrue(contains_phrase("Minus 18 degrees", "-18"))
        checked = answer_checks("SEc-301, within one hour.", ["a"], {"a"}, [["SEC-301"], ["1 hour", "one hour"]])
        self.assertEqual(checked["phrase_coverage"], 1)

    def test_out_of_range_markers(self):
        checked = answer_checks("[Source 0] [Source 9999999999999]", ["a"], {"a"}, [["no"]])
        self.assertEqual(checked["citation_validity"], 0)
        self.assertEqual(checked["phrase_coverage"], 0)


class DatasetTests(unittest.TestCase):
    def test_fixture_integrity(self):
        data, digest = load_dataset()
        self.assertEqual(len(data["passages"]), 26)
        self.assertEqual(len(data["cases"]), 16)
        self.assertEqual(sum(bool(case["relevant_ids"]) for case in data["cases"]), 14)
        self.assertEqual(len(digest), 64)
        self.assertTrue(any(len(case["relevant_ids"]) > 1 for case in data["cases"]))

    def test_report_aggregation_excludes_unknown_and_observes_fallback(self):
        cases = [
            {"id": "a", "question": "a?", "expected_answer": "x", "relevant_ids": ["x"]},
            {"id": "b", "question": "b?", "expected_answer": "unknown", "relevant_ids": []},
        ]
        rank = [{"passage_id": "x", "document": "f", "page": 1, "match_type": "both"}]
        runs = {
            "a": [{"ranking": rank, "method": "hybrid_rrf", "latency_ms": 10},
                  {"ranking": [], "method": "semantic", "latency_ms": 30}],
            "b": [{"ranking": rank, "method": "hybrid_rrf", "latency_ms": 20},
                  {"ranking": rank, "method": "hybrid_rrf", "latency_ms": 20}],
        }
        report = summarize_mode("hybrid_rrf_cross_encoder", cases, runs, 1)
        self.assertEqual(report["metrics"]["recall"], 1)
        self.assertEqual(report["scored_cases"], 1)
        self.assertEqual(report["reranker_applied_runs"], 0)
        self.assertEqual(report["latency"]["samples"], 4)
        self.assertEqual(report["latency"]["p50_ms"], 20)
        self.assertFalse(report["cases"][0]["ranking_stable"])


if __name__ == "__main__":
    unittest.main()
