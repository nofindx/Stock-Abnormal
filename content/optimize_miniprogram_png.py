"""Losslessly optimize packaged PNG assets; run in a development environment.

Install the optional compressor with `python -m pip install zopfli` first.
No runtime dependency is added to the mini program or backend image.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
from PIL import Image
from zopfli import png

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ('share-stock.png', 'export-brand.png', 'export-clear.png', 'my.png',
          'my-active.png', 'quotes.png', 'quotes-active.png', 'home.png', 'home-active.png',
          'quote-landscape/banner.png', 'quote-landscape/paper.png',
          'market-home/search.png', 'market-home/guide.png')


def optimize():
    rows = []
    for name in ASSETS:
        path = ROOT / 'miniprogram/assets' / name
        before = path.read_bytes()
        result = png.optimize(before, lossy_transparent=False, lossy_8bit=False,
                              keepchunks=['sRGB', 'gAMA', 'cHRM', 'iCCP', 'sBIT', 'pHYs'])
        original = Image.open(io.BytesIO(before)).convert('RGBA')
        candidate = Image.open(io.BytesIO(result)).convert('RGBA')
        if original.size != candidate.size or original.tobytes() != candidate.tobytes():
            raise ValueError('PNG pixel verification failed: ' + name)
        if len(result) < len(before):
            path.write_bytes(result)
        rows.append({'path': str(path.relative_to(ROOT)), 'beforeBytes': len(before),
                     'afterBytes': path.stat().st_size,
                     'rgbaSha256': hashlib.sha256(original.tobytes()).hexdigest(),
                     'rgbaPixelsIdentical': True})
    return {'assets': rows, 'savedBytes': sum(row['beforeBytes'] - row['afterBytes'] for row in rows)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', help='Optional JSON audit path')
    args = parser.parse_args()
    report = optimize()
    text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        Path(args.output).write_text(text, encoding='utf-8')
    print(text, end='')
