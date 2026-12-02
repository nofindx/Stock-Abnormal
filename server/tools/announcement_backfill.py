#!/usr/bin/env python3
"""Operator backfill client; never prints bearer tokens or accepts SQL/source URLs."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlparse
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', default='https://flask-9a5y-319926-10-1496305218.sh.run.tcloudbase.com')
    parser.add_argument('--token-file', help='Local ignored secret file; alternative to OPS_MAINTENANCE_TOKEN environment')
    parser.add_argument('--request-id', default=None, help='Reuse this ID after timeout; active tasks merge across IDs')
    parser.add_argument('--job-id', help='Only read the latest job, without enqueueing')
    parser.add_argument('--wait', action='store_true', help='Poll the same task until finished')
    parser.add_argument('--timeout', type=int, default=1200, help='Polling deadline in seconds')
    args = parser.parse_args()
    parsed = urlparse(args.base_url)
    if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')):
        parser.error('Use HTTPS, or an explicit loopback test server')
    if not 1 <= args.timeout <= 3600:
        parser.error('--timeout must be 1..3600 seconds')
    try:
        token = Path(args.token_file).read_text().strip() if args.token_file else os.getenv('OPS_MAINTENANCE_TOKEN', '')
    except OSError:
        parser.error('Cannot read the operator token file')
    if len(token.encode()) < 32:
        parser.error('Set OPS_MAINTENANCE_TOKEN or --token-file to the configured operator token, at least32 bytes')
    base = args.base_url.rstrip('/')
    deadline = time.monotonic() + args.timeout

    def call(path, payload=None):
        raw = json.dumps(payload).encode() if payload else None
        request = Request(base + path, data=raw, method='POST' if payload else 'GET',
                          headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        try:
            with urlopen(request, timeout=15) as response:
                body = json.load(response)
        except HTTPError as exc:
            # No response dump: upstream HTML could echo credentials.
            raise RuntimeError(f'Operator endpoint HTTP {exc.code}; no credentials logged') from None
        except (OSError, ValueError):
            raise RuntimeError('Operator request failed; retry with the same request-id/job-id') from None
        if body.get('code') != 0 or not isinstance(body.get('data'), dict):
            raise RuntimeError('Operator endpoint returned an invalid job response')
        return body['data']

    try:
        if args.job_id:
            job = call('/api/ops/announcements/jobs/' + args.job_id)
        else:
            request_id = args.request_id or uuid.uuid4().hex
            print(json.dumps({'request_id': request_id}, ensure_ascii=False), flush=True)
            job = call('/api/ops/announcements/backfill', {'request_id': request_id})
        last = None
        while True:
            value = json.dumps(job, ensure_ascii=False, sort_keys=True)
            if value != last:
                print(value, flush=True)
                last = value
            if job['status'] not in {'queued', 'running', 'rebuilding'}:
                return 0 if job['status'] == 'succeeded' else 1
            if not args.wait:
                return 0  # Accepted is explicitly queued, not a claim of completion.
            if time.monotonic() >= deadline:
                print('Polling deadline reached; task remains durable. Continue with --job-id shown above.', file=sys.stderr)
                return 2
            time.sleep(5)
            job = call('/api/ops/announcements/jobs/' + job['job_id'])
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__': raise SystemExit(main())
