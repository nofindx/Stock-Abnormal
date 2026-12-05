"""Append reviewed quotes to the backend library, independently of the app package.

Example: python3 content/quotes/update.py --add /path/additions.json --version 1.1.0
The default is a dry run. Add --write after reviewing the report, then deploy backend.
Input is a JSON array of {"author": "人物", "text": "语句"}.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

ROOT = Path(__file__).resolve().parents[2]
VERSION = re.compile(r'\d{1,6}\.\d{1,6}\.\d{1,6}')
ID = re.compile(r'[a-f0-9]{16}')


def validate(data):
    if data.get('schemaVersion') != 1 or not VERSION.fullmatch(str(data.get('contentVersion', ''))):
        raise ValueError('Invalid schema/content version')
    people, quotes = data['people'], data['quotes']
    ids = {p['id'] for p in people}
    if not (len(ids) == len(people) == data['personCount'] and 1 <= len(people) <= 1000
            and len(quotes) == data['quoteCount'] and 1 <= len(quotes) <= 10000
            and len({q['id'] for q in quotes}) == len(quotes)
            and all(ID.fullmatch(p['id']) and p['name'].strip() and len(p['name']) <= 40 for p in people)
            and all(ID.fullmatch(q['id']) and q['personId'] in ids and q['text'].strip()
                    and len(q['text']) <= 88 and q['text'].endswith('。') for q in quotes)
            and {q['personId'] for q in quotes} == ids):
        raise ValueError('Invalid quote library')
    content = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    if len(content.encode()) > 512 * 1024:
        raise ValueError('Library exceeds the current 512 KiB client limit')
    return content


def build_update(base, additions, version):
    validate(base)
    if not VERSION.fullmatch(version) or tuple(map(int, version.split('.'))) <= tuple(map(int, base['contentVersion'].split('.'))):
        raise ValueError('Content version must increase; never change a published version')
    if not isinstance(additions, list) or not additions:
        raise ValueError('Expected a nonempty array of reviewed author/text entries')
    data = copy.deepcopy(base)
    people = {p['name']: p['id'] for p in data['people']}
    signatures = {(q['personId'], q['text']) for q in data['quotes']}
    added, duplicates = 0, 0
    for row in additions:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip() for k in ('author', 'text')):
            raise ValueError('Every entry requires a nonempty author and text')
        author = row['author'].strip()
        text = re.sub(r'[。.!！?？;；:：,，、…]+$', '', row['text'].strip()) + '。'
        if not author or len(author) > 40 or len(text) > 88 or text == '。':
            raise ValueError('Author must be <=40 characters, sentence <=88 characters')
        if author not in people:
            people[author] = hashlib.sha256(author.encode()).hexdigest()[:16]
            data['people'].append({'id': people[author], 'name': author})
        signature = (people[author], text)
        if signature in signatures:
            duplicates += 1
            continue
        signatures.add(signature)
        key = hashlib.sha256((author + '\0' + text).encode()).hexdigest()[:16]
        data['quotes'].append({'id': key, 'personId': people[author], 'text': text})
        added += 1
    if not added:
        raise ValueError('No new quotes; all entries already exist')
    data.update(contentVersion=version, quoteCount=len(data['quotes']), personCount=len(data['people']))
    content = validate(data)
    report = {'previousVersion': base['contentVersion'], 'contentVersion': version,
              'added': added, 'duplicatesSkipped': duplicates, 'quoteCount': data['quoteCount'],
              'personCount': data['personCount'], 'byteLength': len(content.encode()),
              'sha256': hashlib.sha256(content.encode()).hexdigest(), 'miniProgramSeedChanged': False}
    return content, report


def publish(content, runtime, snapshot):
    # Snapshot creation refuses overwrites. The runtime pointer changes atomically last.
    with snapshot.open('x', encoding='utf-8') as stream:
        stream.write(content + '\n')
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=runtime.parent, delete=False) as stream:
            name = stream.name
            stream.write(content + '\n')
        os.replace(name, runtime)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--add', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--write', action='store_true', help='Write the reviewed snapshot and backend file')
    args = parser.parse_args()
    runtime = ROOT / 'server/content/quotes/library.json'
    content, report = build_update(json.loads(runtime.read_text()), json.loads(args.add.read_text()), args.version)
    report['written'] = args.write
    if args.write:
        publish(content, runtime, Path(__file__).with_name('library-v' + args.version + '.json'))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
