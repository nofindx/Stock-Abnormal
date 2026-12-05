"""Content publishing checks use temporary files; the real catalogue is never changed."""
import json
from pathlib import Path
import tempfile
import unittest
from content.quotes.update import build_update, publish


class QuoteUpdateTests(unittest.TestCase):
    def setUp(self):
        self.base = json.loads(Path(__file__).with_name('library-v1.0.0.json').read_text())
        self.additions = [{'author': '本地验证人物', 'text': '本地内容升级验证'}]

    def test_append_preserves_old_ids_and_seed(self):
        content, report = build_update(self.base, self.additions * 2, '1.1.0')
        new = json.loads(content)
        self.assertEqual(new['quotes'][:-1], self.base['quotes'])
        self.assertEqual(new['quotes'][-1]['text'], '本地内容升级验证。')
        self.assertEqual(new['quoteCount'], self.base['quoteCount'] + 1)
        self.assertEqual(report['duplicatesSkipped'], 1)
        self.assertFalse(report['miniProgramSeedChanged'])
        self.assertEqual(self.base['contentVersion'], '1.0.0')

    def test_invalid_update_cannot_publish(self):
        for version in ('1.0.0', '0.9.0', 'v1.1', '1.1.0x'):
            with self.assertRaises(ValueError):
                build_update(self.base, self.additions, version)
        for rows in ([], [{'text': '无作者'}], [{'author': '作者', 'text': '。'}], [{'author': '作者', 'text': '字' * 89}]):
            with self.assertRaises(ValueError):
                build_update(self.base, rows, '1.1.0')
        first = self.base['quotes'][0]
        author = next(p['name'] for p in self.base['people'] if p['id'] == first['personId'])
        with self.assertRaisesRegex(ValueError, 'No new quotes'):
            build_update(self.base, [{'author': author, 'text': first['text']}], '1.1.0')

    def test_atomic_pointer_and_immutable_snapshot(self):
        content, _ = build_update(self.base, self.additions, '1.1.0')
        with tempfile.TemporaryDirectory() as temp:
            runtime, snapshot = Path(temp) / 'library.json', Path(temp) / 'library-v1.1.0.json'
            runtime.write_text('old')
            publish(content, runtime, snapshot)
            self.assertEqual(runtime.read_text().strip(), content)
            self.assertEqual(snapshot.read_text(), runtime.read_text())
            with self.assertRaises(FileExistsError):
                publish('different', runtime, snapshot)
            self.assertEqual(runtime.read_text().strip(), content)


if __name__ == '__main__':
    unittest.main()
