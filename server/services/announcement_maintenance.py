"""Operator-only async announcement ingestion, reusing existing heavy-work/outbox.

One shared job is durable in publication_state. HTTP handlers do not ingest.
The existing monitor scheduler retries queued/interrupted jobs after restart.
"""
import hmac
import os
import re
from threading import Lock, Thread

from server.data.publication_store import PublicationBusy, PublicationUnavailable
from .background_work import BackgroundBusy, heavy_work


ACTIVE = {"queued", "running", "rebuilding"}
TOKEN_ENV = "OPS_MAINTENANCE_TOKEN"


def maintenance_enabled():
    return len(os.environ.get(TOKEN_ENV, "").strip().encode()) >= 32


def authorized(header):
    secret = os.environ.get(TOKEN_ENV, "").strip()
    supplied = str(header or "")
    return maintenance_enabled() and len(supplied) <= 1024 and hmac.compare_digest(
        supplied.encode(), ("Bearer " + secret).encode())


class AnnouncementMaintenance:
    def __init__(self, monitor, store):
        self.monitor, self.store = monitor, store
        self._thread = None
        self._lock = Lock()

    @staticmethod
    def public(job):
        return {key: value for key, value in (job or {}).items() if key != "request_id"}

    def status(self, job_id=None):
        job = self.store.announcement_maintenance()
        if job_id and (not job or job["job_id"] != job_id):
            raise LookupError("job unavailable; only the latest task is retained")
        return self.public(job)

    def request(self, request_id):
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
            raise ValueError("request_id 必须为8～96位字母、数字、下划线或连字符")
        job = self.store.announcement_maintenance(request_id)
        if job["status"] in ACTIVE:
            self.wake()
        return self.public(job)

    def wake(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = Thread(target=self.run_once, name="announcement-maintenance", daemon=True)
            self._thread.start()

    def _save(self, job, **updates):
        job.update(updates, updated_at=self.store.clock())
        self.store.update_announcement_maintenance(job)

    def _complete_rebuild(self, job):
        identity = job["snapshot_id"]
        if not self.store.monitor_publication_delivered(identity):
            self.monitor.repository.dispatch(self.monitor._snapshot_published_callback)
        if self.store.monitor_publication_delivered(identity):
            self._save(job, status="succeeded" if job["coverage_complete"] and job["unread_body_count"] == 0 else "partial",
                       phase="finished", finished_at=self.store.clock())

    def run_once(self):
        try:
            job = self.store.announcement_maintenance()
            if not job or job["status"] not in ACTIVE:
                return
            # Cross-instance exclusion lasts for the whole workflow. An old
            # persisted 'running' task may resume only after this lock is free.
            with heavy_work(self.monitor.repository):
                job = self.store.announcement_maintenance()
                if not job or job["status"] not in ACTIVE:
                    return
                if job["status"] == "rebuilding":
                    self._complete_rebuild(job)
                    return
                self._save(job, status="running", phase="collecting_announcements",
                           started_at=job.get("started_at", self.store.clock()), attempts=job["attempts"] + 1)
                result = self.monitor._refresh_owned()
                if result.get("deferred") or result.get("superseded") or not result.get("started"):
                    self._save(job, status="queued", phase="waiting_for_background_slot")
                    return
                if result.get("error"):
                    self._save(job, status="failed", phase="finished", error_code="ANNOUNCEMENT_INGEST_FAILED",
                               finished_at=self.store.clock())
                    return
                snapshot = self.monitor.repository.active_snapshot() or {}
                quality = snapshot.get("dataQuality") or {}
                coverage = (quality.get("sourceHealth") or {}).get("issuerCoverage") or {}
                body_quality = quality.get("issuerBodyVerification") or {}
                self._save(job, status="rebuilding", phase="updating_derived_datasets",
                           snapshot_id=snapshot["snapshotId"], snapshot_updated_at=snapshot.get("updatedAt", ""),
                           coverage_complete=coverage.get("complete") is True,
                           unread_body_count=max(int(body_quality.get("bodyUnavailable") or 0),
                                                 len(snapshot.get("unresolvedFacts") or body_quality.get("unreadFacts") or [])),
                           monitor_count=len(snapshot.get("items") or []))
                self._complete_rebuild(job)
        except (BackgroundBusy, PublicationBusy):
            # Reads stay responsive; next scheduler tick retries the same job.
            return
        except Exception:
            # No credentials/upstream exception strings in API or stdout.
            # A crash-like running job remains durable and retryable.
            print("announcement maintenance deferred: internal workflow error", flush=True)
