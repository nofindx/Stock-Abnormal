"""Editorial decisions are outside runtime; checked snapshots remain reproducible."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from content.quotes.curate import build, validate

BASE = Path(__file__).parent


class CurationTests(unittest.TestCase):
    def setUp(self):
        self.base = json.loads((BASE / 'library-v1.0.0.json').read_text())
        self.review = json.loads((BASE / 'review-v1.1.0.json').read_text())

    def test_every_old_row_has_a_decision_and_generated_content_matches(self):
        full, seed = build(self.review, self.base)
        self.assertEqual(validate(full), (BASE / 'library-v1.1.0.json').read_text().strip())
        self.assertEqual(full['contentVersion'], '1.1.0')
        self.assertEqual(full['quoteCount'], 1263)
        self.assertLess(full['quoteCount'], self.base['quoteCount'])
        self.assertEqual(seed['quoteCount'], 20)
        self.assertTrue(all(q in full['quotes'] for q in seed['quotes']))
        self.assertEqual(len({q['text'] for q in full['quotes']}), full['quoteCount'])
        for forbidden in ('他将股票交易视为', '他能在恐慌中', '他从不追逐消息', '股票欺诈并非'):
            self.assertNotIn(forbidden, validate(full))

    def test_missing_or_duplicated_review_cannot_publish(self):
        self.review['rows'].pop()
        with self.assertRaises(ValueError):
            build(self.review, self.base)
        self.review['rows'].append(deepcopy(self.review['rows'][0]))
        with self.assertRaises(ValueError):
            build(self.review, self.base)

    def test_111_user_normalization_and_single_removal_match_active_library(self):
        baseline = json.loads((BASE / 'library-v1.1.0.json').read_text())
        review = json.loads((BASE / 'review-v1.1.1.json').read_text())
        full, seed = build(review, baseline)
        self.assertEqual(validate(full), (BASE / '../../server/content/quotes/library.json').read_text().strip())
        self.assertEqual(full['quoteCount'], 1262)
        self.assertEqual(full['personCount'], 55)
        self.assertNotIn('槃', validate(full))
        self.assertNotIn('賺', validate(full))
        self.assertNotIn('0a00044be3032e36', {q['id'] for q in full['quotes']})
        self.assertEqual(sum(r['decision'] == 'exclude' for r in review['rows']), 1)
        self.assertEqual(sum(bool(r.get('replacement')) for r in review['rows']), 1)
        self.assertTrue(all(q in full['quotes'] for q in seed['quotes']))

    def test_new_quotes_require_sources_and_seed_cannot_resurrect_removed_content(self):
        self.review['additions'][0]['source'] = 'not-reviewed'
        with self.assertRaises(ValueError):
            build(self.review, self.base)
        self.review['additions'] = []
        self.review['seedIndices'][0] = 748
        with self.assertRaises(ValueError):
            build(self.review, self.base)

    def test_baseline_mutation_is_detected(self):
        self.base['quotes'][0]['text'] = '被改过的原始句子。'
        with self.assertRaises(ValueError):
            build(self.review, self.base)

    def test_correction_replaces_text_with_a_new_identity(self):
        row = next(r for r in self.review['rows'] if r['decision'] == 'include' and r['index'] not in self.review['seedIndices'])
        row['replacement'] = dict(self.review['additions'][0], text='独立核验后的修正语句。')
        full, _ = build(self.review, self.base)
        self.assertNotIn(row['id'], {q['id'] for q in full['quotes']})
        self.assertIn('独立核验后的修正语句。', {q['text'] for q in full['quotes']})


if __name__ == '__main__':
    unittest.main()
