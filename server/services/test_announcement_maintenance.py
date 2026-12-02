import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import app
from server.data.publication_store import PublicationStore
from server.services.announcement_maintenance import AnnouncementMaintenance, authorized
from server.services.background_work import heavy_work
from server.tools.health_alert_check import collect_alerts


SECRET = 'test-only-operator-token-distinct-from-read-secret'


class AnnouncementMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = 10000
        self.store = PublicationStore(sqlite_path=str(Path(self.temp.name) / 'ops.db'), clock=lambda: self.now)
        self.peer = PublicationStore(sqlite_path=self.store.sqlite_path, clock=lambda: self.now)
        self.snapshot = None
        self.fail = False
        self.complete = True
        self.derived_ready = True
        self.calls = 0
        self.monitor = SimpleNamespace(repository=SimpleNamespace(active_snapshot=lambda: self.snapshot, dispatch=self.dispatch),
                                       _snapshot_published_callback=lambda: True, _refresh_owned=self.refresh)
        self.jobs = AnnouncementMaintenance(self.monitor, self.store)
        # Deterministic local tests run jobs explicitly rather than spawn workers.
        self.jobs.wake = lambda: None

    def tearDown(self):
        self.temp.cleanup()

    def refresh(self):
        self.calls += 1
        if self.fail:
            return {'started': True, 'error': 'must not reach API: sensitive upstream text'}
        identity = 'snapshot-' + str(self.calls)
        self.snapshot = {'snapshotId': identity, 'updatedAt': '2026-12-02 10:00', 'items': [{}], 'dataQuality': {
            'sourceHealth': {'issuerCoverage': {'complete': self.complete}}, 'issuerBodyVerification': {'bodyUnavailable': 0}}}
        with self.store.connection() as db:
            self.store.execute(db, 'INSERT INTO publication_outbox (publication_id,delivered) VALUES (%s,0)', (identity,))
            db.commit()
        return {'started': True}

    def dispatch(self, callback):
        if self.derived_ready:
            with self.store.connection() as db:
                self.store.execute(db, 'UPDATE publication_outbox SET delivered=1')
                db.commit()
            return True
        return False

    def test_duplicate_requests_join_one_durable_cross_instance_job(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda i: (self.store if i else self.peer).announcement_maintenance('test-request-' + str(i)), [0, 1]))
        self.assertEqual(results[0]['job_id'], results[1]['job_id'])
        self.jobs.run_once()
        job = self.jobs.status(results[0]['job_id'])
        self.assertEqual(job['status'], 'succeeded')
        self.assertEqual(self.calls, 1)
        self.assertNotIn('request_id', job)
        self.assertEqual(self.jobs.request('test-request-0')['job_id'], job['job_id'], 'cooldown avoids repeat full collection')

    def test_restart_recovers_queued_running_and_rebuilding(self):
        for state in ['queued', 'running']:
            self.now += 61
            job = self.jobs.request('resume-' + state)
            raw = self.store.announcement_maintenance()
            raw['status'] = state
            self.store.update_announcement_maintenance(raw)
            peer = AnnouncementMaintenance(self.monitor, self.peer)
            peer.run_once()
            self.assertEqual(peer.status(job['job_id'])['status'], 'succeeded')
        self.now += 61
        self.derived_ready = False
        job = self.jobs.request('resume-rebuild')
        self.jobs.run_once()
        self.assertEqual(self.jobs.status()['status'], 'rebuilding')
        calls = self.calls
        self.derived_ready = True
        AnnouncementMaintenance(self.monitor, self.peer).run_once()
        self.assertEqual(self.jobs.status()['status'], 'succeeded')
        self.assertEqual(calls, self.calls, 'rebuilding retry must not recrawl PDFs')

    def test_busy_worker_keeps_queue_without_blocking_reads(self):
        job = self.jobs.request('busy-request')
        with heavy_work(self.monitor.repository):
            t = threading.Thread(target=self.jobs.run_once)
            t.start(); t.join(2)
            self.assertFalse(t.is_alive())
            self.assertEqual(self.jobs.status(job['job_id'])['status'], 'queued')
            self.assertEqual(self.calls, 0)
        self.jobs.run_once()
        self.assertEqual(self.jobs.status()['status'], 'succeeded')

    def test_incomplete_snapshot_is_partial_not_success(self):
        self.complete = False
        job = self.jobs.request('partial-request')
        self.jobs.run_once()
        self.assertEqual(self.jobs.status(job['job_id'])['status'], 'partial')

    def test_ingest_failure_keeps_old_snapshot_and_sanitizes_error(self):
        self.fail = True
        self.snapshot = {'snapshotId': 'previous-good'}
        self.jobs.request('failed-request')
        self.jobs.run_once()
        status = self.jobs.status()
        self.assertEqual(status['status'], 'failed')
        self.assertEqual(status['error_code'], 'ANNOUNCEMENT_INGEST_FAILED')
        self.assertNotIn('sensitive', json.dumps(status))
        self.assertEqual(self.snapshot['snapshotId'], 'previous-good')

    def test_idempotency_after_completion_and_latest_only(self):
        first = self.jobs.request('same-request')
        self.jobs.run_once()
        self.now += 61
        self.assertEqual(self.jobs.request('same-request')['job_id'], first['job_id'])
        second = self.jobs.request('newer-request')
        self.assertNotEqual(first['job_id'], second['job_id'])
        with self.assertRaises(LookupError):
            self.jobs.status(first['job_id'])

    def test_token_required_exact_and_request_input_bounded(self):
        for value in ['', 'short']:
            with patch.dict(os.environ, {'OPS_MAINTENANCE_TOKEN': value}):
                self.assertFalse(authorized('Bearer ' + value))
        with patch.dict(os.environ, {'OPS_MAINTENANCE_TOKEN': SECRET}):
            self.assertTrue(authorized('Bearer ' + SECRET))
            for value in [SECRET, 'Bearer wrong', '', 'Bearer ' + SECRET + 'x']:
                self.assertFalse(authorized(value))
        for value in ['short', 'x' * 97, 'bad/request-id', None, 42]:
            with self.assertRaises(ValueError): self.jobs.request(value)
        with patch.dict(os.environ, {'OPS_MAINTENANCE_TOKEN': SECRET + '\n'}):
            self.assertTrue(authorized('Bearer ' + SECRET), 'clipboard trailing newline is normalized')

    def test_retained_unread_fact_cannot_be_masked_by_successful_current_body_reads(self):
        refresh = self.monitor._refresh_owned
        def with_retained_pending():
            result = refresh()
            self.snapshot['unresolvedFacts'] = [{'sourceId': 'old-unread', 'symbol': '600825'}]
            return result
        self.monitor._refresh_owned = with_retained_pending
        self.jobs.request('retained-pending')
        self.jobs.run_once()
        self.assertEqual(self.jobs.status()['status'], 'partial')
        self.assertEqual(self.jobs.status()['unread_body_count'], 1)

    def test_coverage_alert_is_not_masked_by_successful_monitor_read(self):
        alerts = collect_alerts({'monitor': {'available': True, 'lastStatus': 'success', 'dataQuality': {
            'sourceHealth': {'issuerCoverage': {'complete': False}}}}})
        self.assertEqual(alerts[0]['key'], 'announcement_coverage')
        self.assertEqual(collect_alerts({'monitor': {'dataQuality': {'sourceHealth': {'issuerCoverage': {'complete': True}}}}}), [])

    def test_http_requires_operator_token_and_returns_async_handle(self):
        http = ThreadingHTTPServer(('127.0.0.1', 0), app.ApiHandler)
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        def call(path, method='GET', body=None, token=None):
            request = Request(f'http://127.0.0.1:{http.server_port}' + path,
                              data=json.dumps(body).encode() if body is not None else None,
                              headers={'Content-Type': 'application/json', **({'Authorization': token} if token else {})}, method=method)
            try: response = urlopen(request, timeout=3)
            except HTTPError as exc: response = exc
            return response.status, response.headers, json.loads(response.read())
        path = '/api/ops/announcements/backfill'
        try:
            with patch.object(app, 'MAINTENANCE', self.jobs), patch.dict(os.environ, {'OPS_MAINTENANCE_TOKEN': ''}):
                self.assertEqual(call(path, 'POST', {'request_id': 'http-request'})[0], 503)
            with patch.object(app, 'MAINTENANCE', self.jobs), patch.dict(os.environ, {'OPS_MAINTENANCE_TOKEN': SECRET}):
                self.assertEqual(call(path, 'POST', {'request_id': 'http-request'})[0], 401)
                self.assertEqual(call(path + '?token=not-accepted', 'POST', {'request_id': 'http-request'}, 'Bearer ' + SECRET)[0], 400)
                self.assertEqual(call(path, 'POST', {'request_id': 'http-request', 'url': 'https://example.test'}, 'Bearer ' + SECRET)[0], 400)
                status, headers, response = call(path, 'POST', {'request_id': 'http-request'}, 'Bearer ' + SECRET)
                self.assertEqual(status, 202)
                self.assertEqual(headers['Cache-Control'], 'no-store')
                self.assertIsNone(headers.get('Access-Control-Allow-Origin'))
                self.assertEqual(self.calls, 0, 'HTTP handler only enqueues, never collects')
                job_id = response['data']['job_id']
                route = '/api/ops/announcements/jobs/' + job_id
                self.assertEqual(call(route)[0], 401)
                self.assertEqual(call(route, token='Bearer ' + SECRET)[2]['data']['status'], 'queued')
                self.jobs.run_once()
                self.assertEqual(call(route, token='Bearer ' + SECRET)[2]['data']['status'], 'succeeded')
                self.assertEqual(call('/api/ops/announcements/jobs/' + '0' * 32, token='Bearer ' + SECRET)[0], 404)
        finally:
            http.shutdown(); http.server_close(); worker.join()


if __name__ == '__main__': unittest.main()
