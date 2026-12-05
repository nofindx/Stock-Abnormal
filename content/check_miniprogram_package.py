"""Report package source growth against Git; official preview/upload is a separate metric."""
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def audit(baseline, max_growth_kib):
    config = json.loads((ROOT / 'miniprogram/project.config.json').read_text())
    suffixes = [rule['value'] for rule in config['packOptions']['ignore'] if rule['type'] == 'suffix']
    def included(path):
        relative = path.removeprefix('miniprogram/')
        return (not any(part.startswith('.') for part in Path(relative).parts)
                and relative not in ('project.config.json', 'project.private.config.json')
                and not any(relative.endswith(suffix) for suffix in suffixes))
    listing = subprocess.check_output(['git', 'ls-tree', '-r', '-l', baseline, '--', 'miniprogram'], cwd=ROOT, text=True)
    previous = {}
    for line in listing.splitlines():
        info, path = line.split('\t', 1)
        if included(path):
            previous[path] = int(info.split()[-1])
    current = {str(p.relative_to(ROOT)): p.stat().st_size for p in (ROOT / 'miniprogram').rglob('*')
               if p.is_file() and included(str(p.relative_to(ROOT)))}
    changes = [{'path': p, 'beforeBytes': previous.get(p, 0), 'afterBytes': current.get(p, 0),
                'deltaBytes': current.get(p, 0) - previous.get(p, 0)}
               for p in sorted(previous.keys() | current.keys()) if previous.get(p) != current.get(p)]
    growth = sum(current.values()) - sum(previous.values())
    errors = []
    if growth > max_growth_kib * 1024:
        errors.append('Source growth exceeds this review budget')
    if current.get('miniprogram/data/quotes-seed.js', 0) > 10000:
        errors.append('Offline seed exceeds 10 KB')
    if any(p.endswith(('.ttf', '.otf', '.woff', '.woff2', '.map')) and p not in previous for p in current):
        errors.append('New font/source-map asset requires explicit package review')
    if 'miniprogram/data/quotes.js' in current:
        errors.append('Full quote library must remain outside the client package')
    return {'passed': not errors, 'baseline': baseline, 'metric': 'uncompressed local package-source bytes; not official upload bytes',
            'baselineBytes': sum(previous.values()), 'candidateBytes': sum(current.values()),
            'deltaBytes': growth, 'maxGrowthKiB': max_growth_kib, 'fileCount': len(current),
            'assetBytes': sum(n for p, n in current.items() if p.startswith('miniprogram/assets/')),
            'changes': changes, 'errors': errors}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', default='HEAD')
    parser.add_argument('--max-growth-kib', type=float, default=16)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    report = audit(args.baseline, args.max_growth_kib)
    text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
    print(text, end='')
    raise SystemExit(0 if report['passed'] else 1)
