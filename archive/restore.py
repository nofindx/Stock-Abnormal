#!/usr/bin/env python3
"""Restore a verified historical bundle into a separate destination directory."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[1]
INDEX = Path(__file__).with_name('manifest.json')


def restore(bundle, destination):
    archive = ROOT / bundle['archive']
    if hashlib.sha256(archive.read_bytes()).hexdigest() != bundle['sha256']:
        raise ValueError('Archive hash mismatch')
    destination = destination.resolve()
    if destination == ROOT or ROOT in destination.parents:
        raise ValueError('Restore into a separate folder outside the current project')
    expected = {row['path']: row for row in bundle['files']}
    with tarfile.open(archive, 'r:xz') as tar:
        members = tar.getmembers()
        if len(expected) != len(bundle['files']) or len(members) != len(expected) or len({m.name for m in members}) != len(members) or any(not m.isfile() or m.name not in expected for m in members):
            raise ValueError('Archive inventory mismatch')
        # Preflight every path and verify all bytes before writing anything.
        for member in members:
            target = (destination / member.name).resolve()
            if destination not in target.parents or target.exists():
                raise ValueError('Unsafe or already existing destination')
            value = tar.extractfile(member).read()
            row = expected[member.name]
            if len(value) != row['bytes'] or hashlib.sha256(value).hexdigest() != row['sha256']:
                raise ValueError('Archived file hash mismatch')
        for member in members:
            target = destination / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as output, tar.extractfile(member) as source:
                shutil.copyfileobj(source, output)
    return len(members)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', help='Version such as 3.0.9, or design-history')
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    try:
        manifest = json.loads(INDEX.read_text())
        bundle = next(item for item in manifest['bundles'] if item['id'] == args.bundle)
        count = restore(bundle, args.destination)
    except (OSError, ValueError, StopIteration, tarfile.TarError):
        print('Restore incomplete: invalid archive, path or destination; existing files are never overwritten.')
        return 1
    print(f'Restored {count} verified files to {args.destination}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
