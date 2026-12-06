"""Rebuild reviewed content. Raw OCR imports must never publish directly."""
import argparse
import hashlib
import json
from pathlib import Path
from content.quotes.update import ROOT, validate, publish


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def build(review, base):
    if review['baselineSha256'] != digest(validate(base)):
        raise ValueError('Review does not match the immutable baseline')
    if tuple(map(int, review['contentVersion'].split('.'))) <= tuple(map(int, base['contentVersion'].split('.'))):
        raise ValueError('Content version must increase')
    rows = review['rows']
    if (len(rows) != len(base['quotes']) or {r['id'] for r in rows} != {q['id'] for q in base['quotes']}
            or any(r['decision'] not in ('include', 'exclude') or not r['reason'].strip() for r in rows)):
        raise ValueError('Every baseline row requires exactly one editorial decision')
    selected = {r['id'] for r in rows if r['decision'] == 'include'}
    changed = {r['id']: r for r in rows if r.get('replacement')}
    if any(r['decision'] != 'include' for r in changed.values()):
        raise ValueError('A deleted entry cannot also have a replacement')
    quotes = [dict(q) for q in base['quotes'] if q['id'] in selected and q['id'] not in changed]
    people = {p['name']: dict(p) for p in base['people']}
    sources = {s['id']: s for s in review['sources']}
    additions = list(review['additions']) + [dict(r['replacement'], decision='include', reason=r['reason']) for r in changed.values()]
    for row in additions:
        source = sources.get(row.get('source'))
        if (row.get('decision') != 'include' or not row.get('reason') or not source
                or not source.get('bodySha256') or not source.get('url', '').startswith('https://')):
            raise ValueError('New quotations require a reviewed source and decision')
        author, text = row['author'], row['text']
        people.setdefault(author, {'id': digest(author)[:16], 'name': author})
        quotes.append({'id': digest(author + '\0' + text)[:16], 'personId': people[author]['id'], 'text': text})
    # Exact duplicates across people require attribution review, never first-wins.
    texts = [q['text'] for q in quotes]
    if len(set(texts)) != len(texts):
        raise ValueError('Duplicate text requires attribution review')
    used = {q['personId'] for q in quotes}
    full = {'schemaVersion': 1, 'contentVersion': review['contentVersion'],
            'quoteCount': len(quotes), 'personCount': len(used),
            'people': [p for p in people.values() if p['id'] in used], 'quotes': quotes}
    validate(full)
    seed_quotes = [base['quotes'][i - 1] for i in review['seedIndices']]
    if len(seed_quotes) != 20 or len({q['id'] for q in seed_quotes}) != 20 or any(q['id'] not in {q['id'] for q in quotes} for q in seed_quotes):
        raise ValueError('Offline seed must contain 20 distinct reviewed entries')
    seed_people = {q['personId'] for q in seed_quotes}
    seed = {**full, 'quoteCount': 20, 'personCount': len(seed_people),
            'people': [p for p in full['people'] if p['id'] in seed_people], 'quotes': seed_quotes, 'complete': False}
    validate(seed)
    return full, seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review', type=Path, default=Path(__file__).with_name('review-v1.1.0.json'))
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--refresh-seed', action='store_true', help='Only for an app release; ordinary content updates do not modify the app package')
    args = parser.parse_args()
    review = json.loads(args.review.read_text())
    base = json.loads(Path(__file__).with_name('library-v' + review['baselineVersion'] + '.json').read_text())
    full, seed = build(review, base)
    content = validate(full)
    snapshot = Path(__file__).with_name('library-v' + full['contentVersion'] + '.json')
    if args.write:
        current = json.loads((ROOT / 'server/content/quotes/library.json').read_text())
        if tuple(map(int, current['contentVersion'].split('.'))) > tuple(map(int, full['contentVersion'].split('.'))):
            raise ValueError('Cannot roll back the active catalogue')
        if snapshot.exists() and snapshot.read_text().strip() != content:
            raise ValueError('Published content version cannot be overwritten')
        if not snapshot.exists():
            publish(content, ROOT / 'server/content/quotes/library.json', snapshot)
        elif (ROOT / 'server/content/quotes/library.json').read_text().strip() != content:
            raise ValueError('Existing snapshot cannot silently replace a different active catalogue')
        Path(__file__).with_name('seed-v' + full['contentVersion'] + '.json').write_text(validate(seed) + '\n')
        if args.refresh_seed:
            (ROOT / 'miniprogram/data/quotes-seed.js').write_text(
                '// Reviewed 20-quote offline seed. Full library is downloaded separately.\nmodule.exports = '
                + json.dumps(seed, ensure_ascii=False, separators=(',', ':')) + '\n')
    print(json.dumps({'written': args.write, 'version': full['contentVersion'], 'count': full['quoteCount'],
                      'people': full['personCount'], 'byteLength': len(content.encode()), 'sha256': digest(content)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
