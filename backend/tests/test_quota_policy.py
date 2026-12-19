"""Pure quota/window configuration checks."""
import os
import unittest
from unittest.mock import patch

from quota_policy import DAY, MINUTE, bool_env, int_env, quota_rules, request_buckets, subject_for, usage_row, window_start, reset_at


class QuotaPolicyTests(unittest.TestCase):
    def test_window_boundaries(self):
        self.assertEqual(window_start(119, MINUTE), 60)
        self.assertEqual(window_start(120, MINUTE), 120)
        self.assertEqual(window_start(DAY - 1, DAY), 0)
        self.assertEqual(window_start(DAY, DAY), DAY)
        self.assertEqual(reset_at(0, DAY), "1970-01-02T00:00:00+00:00")

    def test_subject_is_stable_and_distinct(self):
        self.assertEqual(subject_for("owner1"), subject_for("owner1"))
        self.assertNotEqual(subject_for("owner1"), subject_for("owner2"))
        self.assertNotIn("owner1", subject_for("owner1"))
        self.assertLessEqual(len(subject_for("owner1")), 80)

    def test_shared_operations_include_global_capacity(self):
        self.assertEqual(request_buckets("general"), ("requests_minute",))
        self.assertIn("requests_minute", request_buckets("ask"))
        self.assertIn("asks_day", request_buckets("ask"))
        self.assertIn("global_asks_minute", request_buckets("ask"))
        self.assertIn("uploads_day", request_buckets("upload"))
        self.assertIn("global_uploads_minute", request_buckets("upload"))
        with self.assertRaises(ValueError):
            request_buckets("unknown")

    def test_remaining_never_negative_after_limit_change(self):
        with patch.dict(os.environ, {"KNOWVIA_ASKS_PER_DAY": "3"}):
            row = usage_row(quota_rules()["asks_day"], 1, 4)
            self.assertEqual(row["remaining"], 0)
            self.assertEqual(row["used"], 4)
            self.assertEqual(row["limit"], 3)

    def test_zero_paid_budget_explicitly_supported(self):
        with patch.dict(os.environ, {"KNOWVIA_GLOBAL_LLM_CALLS_PER_DAY": "0"}):
            self.assertEqual(quota_rules()["global_llm_day"].limit, 0)
            self.assertTrue(quota_rules()["global_llm_day"].global_rule)

    def test_bad_config_fails_closed(self):
        with patch.dict(os.environ, {"LIMIT": "abc", "FLAG": "maybe"}):
            with self.assertRaises(RuntimeError):
                int_env("LIMIT", 10)
            with self.assertRaises(RuntimeError):
                bool_env("FLAG", True)
        with patch.dict(os.environ, {"LIMIT": "0"}):
            with self.assertRaises(RuntimeError):
                int_env("LIMIT", 10)
        with patch.dict(os.environ, {"FLAG": "false"}):
            self.assertFalse(bool_env("FLAG", True))


if __name__ == "__main__":
    unittest.main()
