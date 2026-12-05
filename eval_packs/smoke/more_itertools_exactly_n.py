"""Public smoke regression for more-itertools 10.8.0."""

import unittest

from more_itertools import exactly_n


class PublicExactlyNRegression(unittest.TestCase):
    def test_negative_count_returns_false_without_consuming_input(self):
        items = iter([True, True])
        self.assertIs(exactly_n(items, -2), False)
        self.assertEqual(list(items), [True, True])

    def test_positive_and_zero_counts_preserve_existing_results(self):
        self.assertIs(exactly_n([True, True, False], 2), True)
        self.assertIs(exactly_n([True, True, False], 1), False)
        self.assertIs(exactly_n([False], 0), True)
