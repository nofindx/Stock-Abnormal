#!/usr/bin/env python3
"""Read-only project layout gate; no network, credential reads or mutations."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_ROOT = {
    '.git', '.gitignore', '.dockerignore', '.local', '.DS_Store',
    'AGENTS.md', 'README.md', 'LICENSE', 'Dockerfile', 'container.config.json',
    'miniprogram', 'server', 'content', 'tools', 'docs', 'releases', 'archive', '运营',
}
CURRENT_DOCS = [
    'README.md', '01-产品需求PRD.md', '02-架构与开发设计.md',
    '03-测试规范与用例.md', '04-生产操作手册.md', '05-正式上线清单.md',
    '06-语录设计与存储刷新方案.md', '07-项目目录与归档规范.md',
]


def sha(value):
    return hashlib.sha256(value).hexdigest()


def layout_errors():
    errors = []
    for p in ROOT.iterdir():
        if p.name not in ALLOWED_ROOT:
            errors.append('Unexpected root entry: ' + p.name)
    for p in (ROOT / 'docs').rglob('*'):
        if p.is_file() and p.suffix != '.md' and p.name != '.DS_Store':
            errors.append('Non-Markdown file in docs: ' + str(p.relative_to(ROOT)))
    revisions = set()
    for name in CURRENT_DOCS:
        p = ROOT / 'docs' / name
        if not p.is_file():
            errors.append('Missing current document: ' + name)
            continue
        match = re.search(r'文档修订 `([^`]+)`', p.read_text())
        if not match:
            errors.append('Missing document revision: ' + name)
        else:
            revisions.add(match.group(1))
        for heading in re.findall(r'^#{2,3} (.+)$', p.read_text(), re.M):
            if re.match(r'(?:\d+(?:\.\d+)?\. )?3\.0\.\d+.*(?:本轮|历史|修复|交付|改造|修订)', heading):
                errors.append('Version diary in current document: ' + name + ': ' + heading)
    if len(revisions) != 1:
        errors.append('Current documents have inconsistent revisions')
    for p in (ROOT / 'releases').iterdir():
        if p.name == '.DS_Store':
            continue
        if p.is_dir() and not re.fullmatch(r'\d+\.\d+\.\d+', p.name):
            errors.append('Non-release directory in releases: ' + p.name)
        elif p.is_file() and p.name not in {'README.md', '版本发布记录.md'}:
            errors.append('Loose file in releases: ' + p.name)
    for name in ['releases/history', 'releases/fixtures', 'miniprogram/pages/stock/detail', 'miniprogram/pages/agreement']:
        if (ROOT / name).exists():
            errors.append('Retired directory reintroduced: ' + name)
    manifest = json.loads((ROOT / 'archive/manifest.json').read_text())
    listed = {b['archive'] for b in manifest['bundles']}
    for p in (ROOT / 'archive').rglob('*.tar.xz'):
        if 'legacy' not in p.relative_to(ROOT / 'archive').parts and str(p.relative_to(ROOT)) not in listed:
            errors.append('Unindexed archive: ' + str(p.relative_to(ROOT)))
    for b in manifest['bundles']:
        prefix = 'archive/releases/' if re.fullmatch(r'\d+\.\d+\.\d+', b['id']) else (
            'archive/design/' if b['id'] == 'design-history' else 'archive/documents/')
        if not b['archive'].startswith(prefix) or not (ROOT / b['archive']).is_file():
            errors.append('Archive category or path invalid: ' + b['id'])
    return errors


def markdown_errors():
    errors = []
    paths = [ROOT / 'README.md', ROOT / 'AGENTS.md', ROOT / 'releases/README.md',
             ROOT / 'releases/版本发布记录.md', ROOT / 'archive/README.md']
    paths.extend((ROOT / 'docs').rglob('*.md'))
    paths.extend((ROOT / 'content').glob('README.md'))
    paths.extend((ROOT / 'tools').rglob('*.md'))
    for p in paths:
        value = p.read_text()
        # Code samples are not Markdown links. Frozen release documents retain original paths.
        value = re.sub(r'```[\s\S]*?```', '', value)
        for target in re.findall(r'\]\((<[^>]+>|[^\s)]+)(?:\s+"[^"]*")?\)', value):
            target = target.strip('<>')
            if re.match(r'[a-zA-Z][a-zA-Z0-9+.-]*:', target) or target.startswith('#'):
                continue
            relative = unquote(target.split('#', 1)[0])
            linked = p.parent / relative
            if relative and not linked.exists():
                errors.append('Broken local link: ' + str(p.relative_to(ROOT)) + ' -> ' + relative)
            elif '#' in target and linked.is_file() and linked.suffix == '.md':
                fragment = unquote(target.split('#', 1)[1])
                headings = re.findall(r'^#{1,6}\s+(.+?)\s*#*$', linked.read_text(), re.M)
                anchors, used = set(), {}
                for heading in headings:
                    slug = re.sub(r'[^\w\- ]', '', heading.lower()).replace(' ', '-')
                    number = used.get(slug, 0)
                    anchors.add(slug + ('-' + str(number) if number else ''))
                    used[slug] = number + 1
                if fragment and fragment not in anchors:
                    errors.append('Broken heading link: ' + str(p.relative_to(ROOT)) + ' -> ' + target)
    return errors


def private_boundary_errors():
    errors = []
    tracked = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, check=True,
                             capture_output=True).stdout.decode().split('\0')
    for name in tracked:
        if name.startswith(('.local/', '运营/', 'Operations/', 'archive/legacy/')):
            errors.append('Private path tracked by Git: ' + name)
    samples = ['.local/layout-check', '运营/凭据/layout-check', 'Operations/layout-check',
               'archive/legacy/layout-check']
    ignored = subprocess.run(['git', 'check-ignore', '-z', '--stdin'], cwd=ROOT,
                             input='\0'.join(samples)+'\0', text=True, capture_output=True)
    if set(ignored.stdout.split('\0')) - {''} != set(samples):
        errors.append('Git ignore boundary incomplete')
    docker = {line.strip().lstrip('/') for line in (ROOT / '.dockerignore').read_text().splitlines()}
    for name in ['.local', '运营', 'Operations', 'archive', 'releases', 'docs', 'tools', 'content', 'miniprogram']:
        if name not in docker:
            errors.append('Docker exclusion missing: ' + name)
    fixture = ROOT / 'tools/fixtures/suspension-quanzhu-official-20261202.json'
    script = (ROOT / 'miniprogram/pages/stock/feedback-native.check.js').read_text()
    if not fixture.is_file() or '/tools/fixtures/' not in script:
        errors.append('Native diagnostic fixture is not available from tools/fixtures')
    return errors


def verify_archives():
    errors, files, bundles = [], 0, 0
    manifest = json.loads((ROOT / 'archive/manifest.json').read_text())
    seen_ids, seen_paths = set(), set()
    for b in manifest['bundles']:
        if b['id'] in seen_ids or b['archive'] in seen_paths:
            errors.append('Duplicate archive identity: ' + b['id'])
        seen_ids.add(b['id']); seen_paths.add(b['archive'])
        path = ROOT / b['archive']
        if not path.is_file() or sha(path.read_bytes()) != b['sha256']:
            errors.append('Archive SHA mismatch: ' + b['id'])
            continue
        expected = {f['path']: f for f in b['files']}
        with tarfile.open(path, 'r:xz') as tar:
            members = tar.getmembers()
            names = [m.name for m in members]
            if len(expected) != b['fileCount'] or len(set(names)) != len(names) or set(names) != set(expected):
                errors.append('Archive inventory mismatch: ' + b['id'])
                continue
            for m in members:
                name = Path(m.name)
                if not m.isfile() or name.is_absolute() or '..' in name.parts:
                    errors.append('Unsafe archive entry: ' + b['id'])
                    continue
                content = tar.extractfile(m).read()
                row = expected[m.name]
                if len(content) != row['bytes'] or sha(content) != row['sha256']:
                    errors.append('Archived file SHA mismatch: ' + m.name)
                files += 1
        bundles += 1
    return errors, {'bundles': bundles, 'files': files}


def verify_runtime():
    # The package version chooses its corresponding frozen manifest. A future version must supply its own.
    release = json.loads((ROOT / 'server/release_info.json').read_text())
    version = release['miniProgramVersion']
    path = ROOT / 'releases' / version / 'verification/runtime-manifest.json'
    if not path.is_file():
        return ['No runtime manifest for ' + version], 0
    manifest = json.loads(path.read_text())
    errors = []
    for row in manifest['files']:
        p = ROOT / row['path']
        if not p.is_file() or p.stat().st_size != row['bytes'] or sha(p.read_bytes()) != row['sha256']:
            errors.append('Frozen runtime differs: ' + row['path'])
    return errors, len(manifest['files'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-archives', action='store_true')
    parser.add_argument('--verify-runtime', action='store_true')
    args = parser.parse_args()
    errors = layout_errors() + markdown_errors() + private_boundary_errors()
    result = {'layout': 'checked', 'currentMarkdownLinks': 'checked', 'privateBoundaries': 'checked'}
    if args.verify_archives:
        archive_errors, result['archives'] = verify_archives()
        errors += archive_errors
    if args.verify_runtime:
        runtime_errors, result['runtimeFiles'] = verify_runtime()
        errors += runtime_errors
    result.update(passed=not errors, errors=errors)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
