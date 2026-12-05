"""Read-only versioned quote content. No market, MySQL, Redis or credentials."""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re

CATALOG_PATH = Path(__file__).with_name('content') / 'quotes' / 'library.json'


class QuoteVersionChanged(Exception):
    pass


@lru_cache(maxsize=1)
def published_catalog():
    content = CATALOG_PATH.read_text(encoding='utf-8').strip()
    encoded = content.encode('utf-8')
    data = json.loads(content)
    if len(encoded) > 512 * 1024 or data.get('schemaVersion') != 1 or not re.fullmatch(r'\d+\.\d+\.\d+', str(data.get('contentVersion', ''))):
        raise ValueError('Invalid quote catalogue')
    people, quotes = data['people'], data['quotes']
    person_ids = {p['id'] for p in people}
    ids = {q['id'] for q in quotes}
    if not (1 <= len(people) <= 1000 and len(person_ids) == len(people) == data['personCount']
            and 1 <= len(quotes) <= 10000 and len(ids) == len(quotes) == data['quoteCount']
            and all(re.fullmatch(r'[a-f0-9]{16}', p['id']) and 0 < len(p['name']) <= 40 for p in people)
            and all(re.fullmatch(r'[a-f0-9]{16}', q['id']) and q['personId'] in person_ids
                    and 0 < len(q['text']) <= 88 and q['text'].endswith('。') for q in quotes)):
        raise ValueError('Invalid quote catalogue')
    manifest = {key: data[key] for key in ('schemaVersion', 'contentVersion', 'quoteCount', 'personCount')}
    manifest.update(sha256=hashlib.sha256(encoded).hexdigest(), byteLength=len(encoded))
    return manifest, content


def quote_manifest():
    return dict(published_catalog()[0])


def quote_download(version):
    manifest, content = published_catalog()
    if version != manifest['contentVersion']:
        raise QuoteVersionChanged('Quote content changed')
    return dict(manifest, content=content)
