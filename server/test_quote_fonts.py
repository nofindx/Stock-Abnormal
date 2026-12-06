import hashlib
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import urlopen

from server.quote_fonts import font_manifest, font_asset, _catalogue


class QuoteFontTests(unittest.TestCase):
    def test_assets_and_ofl_are_complete_and_catalogue_is_not_mutable(self):
        manifest = font_manifest()
        for role, info in manifest['fonts'].items():
            data = font_asset(info['sha256'])
            self.assertEqual(data[:4], b'wOFF')
            self.assertEqual(len(data), info['byteLength'])
            self.assertEqual(hashlib.sha256(data).hexdigest(), info['sha256'])
            self.assertIn('SIL OPEN FONT LICENSE Version 1.1', manifest['licenses'][role])
        manifest['fonts'].clear()
        self.assertEqual(set(font_manifest()['fonts']), {'body', 'banner'})
        with self.assertRaises(KeyError):
            font_asset('../manifest.json')

    def test_corrupt_asset_rejected_before_it_can_be_cached(self):
        info = font_manifest()['fonts']['body']
        font_asset.cache_clear()
        try:
            with patch('pathlib.Path.read_bytes', return_value=b'bad'):
                with self.assertRaises(ValueError):
                    font_asset(info['sha256'])
        finally:
            font_asset.cache_clear()


class QuoteFontHTTPTests(unittest.TestCase):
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

    def test_real_download_has_correct_mime_digest_cache_and_no_business_access(self):
        with patch('server.app.SERVICE', new=Mock()) as service:
            with urlopen(self.base + '/api/quotes/fonts') as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                manifest = json.load(response)['data']
            for info in manifest['fonts'].values():
                with urlopen(self.base + info['path']) as response:
                    data = response.read()
                    self.assertEqual(response.headers['Content-Type'], 'font/woff')
                    self.assertIn('immutable', response.headers['Cache-Control'])
                    self.assertEqual(response.headers['Access-Control-Allow-Origin'], '*')
                    self.assertEqual(hashlib.sha256(data).hexdigest(), info['sha256'])
            self.assertEqual(service.mock_calls, [])

    def test_arbitrary_paths_queries_and_private_errors_are_rejected(self):
        for path, status in [('/api/quotes/fonts?bad=1', 400),
                             ('/api/quotes/fonts/../manifest.json', 404),
                             ('/api/quotes/fonts/' + '0' * 64 + '.woff', 404),
                             (font_manifest()['fonts']['body']['path'] + '?bad=1', 400)]:
            with self.assertRaises(HTTPError) as error:
                urlopen(self.base + path)
            self.assertEqual(error.exception.code, status)
        with patch('server.app.font_manifest', side_effect=OSError('private file path')):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.base + '/api/quotes/fonts')
            self.assertEqual(error.exception.code, 503)
            self.assertNotIn('private file path', error.exception.read().decode())
