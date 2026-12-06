"""Build OFL font subsets offline; fontTools is never a server dependency.

python3 content/fonts/build.py --font-dir /path/to/official-fonts
Input files: wenkai.ttf, mashan.ttf. Original font files remain outside the repo.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    'body': ('wenkai.ttf', '霞鹜文楷 Regular', '2d73eea94ad808999d90c0000c239a84a33b09d4bc6ab6c5b8bbf1eda8a7fc8b'),
    'banner': ('mashan.ttf', '马善政楷书 Regular', '6d2546bb189c732a8ca29af9e22457b152387d158aa459e4ac2ce1e51788b7fb'),
}
BANNER = '交易唯有自渡，务必坚定信仰'


def build(font_dir):
    library = json.loads((ROOT / 'server/content/quotes/library.json').read_text())
    authors = ''.join(x['name'] for x in library['people']) + '—— '
    content = ''.join(x['text'] for x in library['quotes']) + BANNER + ''.join(map(chr, range(32, 127)))
    with TTFont(font_dir / 'mashan.ttf') as primary:
        fallback_codes = set(map(ord, content)) - set(primary.getBestCmap())
    with TTFont(font_dir / 'wenkai.ttf') as fallback:
        if fallback_codes - set(fallback.getBestCmap()):
            raise ValueError('Neither selected font covers all current characters')
    authors += ''.join(map(chr, sorted(fallback_codes)))
    out = ROOT / 'server/content/quote-fonts'
    out.mkdir(parents=True, exist_ok=True)
    manifest = {'schemaVersion': 1, 'contentVersion': library['contentVersion'], 'fonts': {}}
    manifest['licenses'] = {role: (out / filename).read_text()
                            for role, filename in [('body', 'wenkai-OFL.txt'), ('banner', 'mashan-OFL.txt')]}
    review = []
    for role, (filename, original_name, expected) in SOURCES.items():
        source = font_dir / filename
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        if source_hash != expected:
            raise ValueError('Unexpected official source font: ' + role)
        text = content if role == 'banner' else authors
        face = TTFont(source)
        missing = sorted(set(map(ord, text)) - set(face.getBestCmap()))
        if missing and (role != 'banner' or set(missing) != fallback_codes):
            raise ValueError('Current library has unsupported glyphs: ' + repr(missing))
        options = subset.Options()
        options.hinting = False
        options.recommended_glyphs = True
        options.layout_features = ['*']
        sub = subset.Subsetter(options=options)
        sub.populate(text=text)
        sub.subset(face)
        # OFL reserved names are not reused by these modified subsets.
        family = 'YuanziQuote' + role.title()
        for record in face['name'].names:
            if record.nameID in (1, 2, 3, 4, 6, 16, 17):
                value = {1: family, 2: 'Regular', 3: family + '-1', 4: family,
                         6: family + '-Regular', 16: family, 17: 'Regular'}[record.nameID]
                record.string = value.encode(record.getEncoding())
        face.flavor = 'woff'
        face.recalcTimestamp = False
        face['head'].modified = face['head'].created
        encoded = io.BytesIO()
        face.save(encoded)
        blob = encoded.getvalue()
        digest = hashlib.sha256(blob).hexdigest()
        (out / (digest + '.woff')).write_bytes(blob)
        manifest['fonts'][role] = {'sha256': digest, 'byteLength': len(blob),
            'path': '/api/quotes/fonts/' + digest + '.woff'}
        review.append({'role': role, 'sourceName': original_name, 'sourceSha256': source_hash,
                       'characters': len(set(text)), 'missingGlyphs': missing,
                       'fallbackCharacters': ''.join(map(chr, missing)),
                       'outputBytes': len(blob), 'outputSha256': digest})
    (out / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    (ROOT / 'content/fonts/build-report.json').write_text(json.dumps(review, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--font-dir', type=Path, required=True)
    build(parser.parse_args().font_dir)
