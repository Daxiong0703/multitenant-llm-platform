from __future__ import annotations

import unittest

from app.metrics import exact_match, normalize_text, token_f1


class MetricTests(unittest.TestCase):
    def test_normalization_and_exact_match(self) -> None:
        self.assertEqual(normalize_text("  Hello, WORLD! "), "hello world")
        self.assertEqual(exact_match("Hello, world!", "hello world"), 1.0)
        self.assertEqual(exact_match("hello", "hello there"), 0.0)

    def test_token_f1_counts_duplicate_tokens(self) -> None:
        self.assertAlmostEqual(token_f1("a a b", "a b b"), 2 / 3)
        self.assertEqual(token_f1("", ""), 1.0)
        self.assertEqual(token_f1("answer", "different"), 0.0)


if __name__ == "__main__":
    unittest.main()
