"""Fixed, public font assets. Never accepts an external URL or arbitrary file path."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).with_name('content') / 'quote-fonts'


@lru_cache(maxsize=1)
def _catalogue():
    value = json.loads((ROOT / 'manifest.json').read_text())
    if (value.get('schemaVersion') != 1 or value.get('fontSet') != 'mashan-banner-wenkai-body-v1'
            or set(value.get('fonts', {})) != {'banner', 'body'}):
        raise ValueError('Invalid font manifest')
    for font in value['fonts'].values():
        key = font['sha256']
        if (not re.fullmatch(r'[a-f0-9]{64}', key) or not 1 <= font['byteLength'] <= 600 * 1024
                or font['path'] != '/api/quotes/fonts/' + key + '.woff'):
            raise ValueError('Invalid font asset')
    return value


def font_manifest():
    # A new JSON copy keeps callers from mutating the cached catalogue.
    return json.loads(json.dumps(_catalogue()))


@lru_cache(maxsize=2)
def font_asset(key):
    entry = next((x for x in _catalogue()['fonts'].values() if x['sha256'] == key), None)
    if not entry:
        raise KeyError('Unknown font asset')
    data = (ROOT / (key + '.woff')).read_bytes()
    if len(data) != entry['byteLength'] or hashlib.sha256(data).hexdigest() != key or data[:4] != b'wOFF':
        raise ValueError('Invalid font content')
    return data
