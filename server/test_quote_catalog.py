import copy
import hashlib
import json
from pathlib import Path
from http.server import ThreadingHTTPServer
import threading
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError
from unittest.mock import patch, Mock
from server.quote_catalog import quote_manifest, quote_download, published_catalog, QuoteVersionChanged


class QuoteCatalogTests(unittest.TestCase):
    def tearDown(self):
        published_catalog.cache_clear()

    def test_manifest_full_content_digest_and_excludes_editorial_sources(self):
        manifest = quote_manifest()
        self.assertGreaterEqual(manifest['quoteCount'], 20)
        self.assertGreaterEqual(manifest['personCount'], 1)
        expected_count = manifest['quoteCount']
        body = quote_download(manifest['contentVersion'])
        self.assertEqual(hashlib.sha256(body['content'].encode()).hexdigest(), manifest['sha256'])
        self.assertEqual(len(body['content'].encode()), manifest['byteLength'])
        data = json.loads(body['content'])
        self.assertEqual(len(data['quotes']), manifest['quoteCount'])
        self.assertNotIn('sourceUrl', body['content'])
        self.assertNotIn('/Users/', body['content'])
        self.assertTrue(all(q['text'].endswith('。') for q in data['quotes']))
        manifest['quoteCount'] = -1
        self.assertEqual(quote_manifest()['quoteCount'], expected_count)
        with self.assertRaises(QuoteVersionChanged):
            quote_download('999.0.0')

    def test_seed_ids_match_full_library_and_packet_is_small(self):
        root = Path(__file__).resolve().parents[1]
        full = json.loads(quote_download(quote_manifest()['contentVersion'])['content'])
        seed = json.loads((root / ('content/quotes/seed-v' + full['contentVersion'] + '.json')).read_text())
        self.assertEqual(len(seed['quotes']), 20)
        actual = {q['id']: q for q in full['quotes']}
        self.assertTrue(all(actual[q['id']] == q for q in seed['quotes']))
        self.assertLess((root / 'miniprogram/data/quotes-seed.js').stat().st_size, 10000)
        self.assertFalse((root / 'miniprogram/data/quotes.js').exists())


class QuoteCatalogHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from server.app import ApiHandler
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), ApiHandler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.http.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown(); cls.http.server_close(); cls.thread.join()

    def test_real_http_download_read_only_no_token_or_business_access(self):
        with patch('server.app.SERVICE', new=Mock()) as service:
            with urlopen(self.base + '/api/quotes/manifest') as r:
                self.assertEqual(r.headers['Cache-Control'], 'no-store')
                meta = json.load(r)['data']
            with urlopen(self.base + '/api/quotes/library?version=' + meta['contentVersion']) as r:
                self.assertEqual(r.headers['Cache-Control'], 'no-store')
                body = json.load(r)['data']
            self.assertEqual(meta['sha256'], hashlib.sha256(body['content'].encode()).hexdigest())
            self.assertEqual(service.mock_calls, [])

    def test_invalid_parameters_version_race_and_file_error_are_sanitized(self):
        for path, status in [('/api/quotes/manifest?url=bad', 400), ('/api/quotes/library', 400),
                             ('/api/quotes/library?version=1.0.0&version=1.0.1', 400),
                             ('/api/quotes/library?version=0.0.0', 409)]:
            with self.assertRaises(HTTPError) as e:
                urlopen(self.base + path)
            self.assertEqual(e.exception.code, status)
        with patch('server.app.quote_manifest', side_effect=OSError('private file path')):
            with self.assertRaises(HTTPError) as e:
                urlopen(self.base + '/api/quotes/manifest')
            self.assertEqual(e.exception.code, 503)
            self.assertNotIn('private file path', e.exception.read().decode())

    def test_retired_font_endpoints_return_404_without_assets(self):
        for path in ('/api/quotes/fonts', '/api/quotes/fonts/' + '0' * 64 + '.woff'):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.base + path)
            self.assertEqual(error.exception.code, 404)
            self.assertNotIn('font/woff', str(error.exception.headers))
        self.assertFalse((Path(__file__).parent / 'content/quote-fonts').exists())
