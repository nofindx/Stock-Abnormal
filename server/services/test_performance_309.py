"""Exact arithmetic compatibility of shared window results, including short history."""
from datetime import date, timedelta
import random
import unittest
from server.services.market_service import MarketService


class WindowReuseTests(unittest.TestCase):
    def test_legacy_choice_keeps_exact_values_and_shortest_tie(self):
        rng = random.Random(309)
        for size in (0, 1, 2, 3, 9, 10, 29, 30, 31):
            dates = [(date(2026, 1, 1) + timedelta(days=i)).strftime('%Y%m%d') for i in range(size)]
            for _ in range(8):
                stock = [{'date': d, 'return': rng.uniform(-20, 20)} for d in dates]
                index = [{'date': d, 'return': rng.uniform(-3, 3)} for d in dates]
                # Deliberately omit an index observation to exercise common dates.
                if len(index) > 3:
                    index.pop(1)
                common = [row['date'] for row in index]
                for window in (3, 10, 30):
                    values = []
                    for width in range(1, min(window, len(common)) + 1):
                        members = set(common[-width:])
                        s = MarketService._compound(row['return'] for row in stock if row['date'] in members)
                        b = MarketService._compound(row['return'] for row in index if row['date'] in members)
                        values.append((s - b, width))
                    positives = [row for row in values if row[0] > 0]
                    expected = max(positives, key=lambda x: (x[0], -x[1])) if positives else min(values, default=(None, None), key=lambda x: (x[0], x[1]))
                    self.assertEqual(MarketService._best_vector_deviation(stock, index, window), expected)
        for value in (0, 20, -20):
            self.assertEqual(MarketService._select_best_deviation([(value, 1), (value, 2)]), (value, 1))


if __name__ == '__main__':
    unittest.main()
