"""HTTP regressions for actual authorized reads, not token labels alone."""
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from unittest.mock import patch
from server import app
from server.data.publication_store import PublicationStore
from server.services.context_service import ContextService
from server.services.read_publications import ReadPublications
from server.services.read_refresh_jobs import ReadRefreshJobs
from server.services import test_production_regression as regression


class ReadApiTests(unittest.TestCase):
    def setUp(self):
        self.fixture = regression.ProductionRegressionTests()
        self.fixture.setUp()
        self.service = self.fixture.service
        self.service._future_trade_dates = lambda *_: ["20261102"]
        self.body = {"items": [{"ts_code": "002724.SZ", "ruleKey": "severe_10d", "triggered": True}],
                     "tradeDate": "20261030", "targetTradeDate": "20261030"}
        self.service.predictions = lambda *_: deepcopy(self.body)
        self.temp = tempfile.TemporaryDirectory()
        self.store = PublicationStore(sqlite_path=str(Path(self.temp.name) / "reads.db"))
        self.reads = ReadPublications(self.service, self.store)
        self.jobs = ReadRefreshJobs(self.reads, self.store)
        self.contexts = ContextService("test-only-signing-secret-32-bytes-minimum", store=self.store)
        self.patches = patch.multiple(app, SERVICE=self.service, READS=self.reads, READ_JOBS=self.jobs, CONTEXTS=self.contexts)
        self.patches.start()
        self.ready_patch = patch.object(app, "_realtime_ready", return_value=True)
        self.ready_patch.start()
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), app.ApiHandler)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join()
        self.jobs.close()
        self.ready_patch.stop()
        self.patches.stop()
        self.fixture.tearDown()
        self.temp.cleanup()

    def call(self, path, values, method="GET"):
        url = f"http://127.0.0.1:{self.http.server_port}{path}"
        data = None
        if method == "GET":
            url += "?" + urlencode(values)
        else:
            data = json.dumps(values).encode()
        try:
            response = urlopen(Request(url, data=data, method=method, headers={"Content-Type": "application/json"}), timeout=5)
        except HTTPError as exc:
            response = exc
        return response.status, json.loads(response.read())

    def context(self, page="prediction", code="", entry="entry-a", role="current"):
        status, response = self.call("/api/v2/context", {"page": page, "role": role, "security_id": code, "entry_id": entry})
        self.assertEqual(status, 200)
        return response["data"]

    def test_monitor_trims_response_only_and_preserves_two_facts_and_pdf(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        snapshot = {"items": [
            {"ts_code": "A", "sourceId": "ordinary", "pdfAvailable": True, "sourceUrl": "original"},
            {"ts_code": "A", "sourceId": "severe", "pdfAvailable": True, "sourceUrl": "original"}],
            "resetFacts": [{"evidence": "keep internally"}], "unresolvedFacts": [{"reason": "pending"}],
            "suspensionFacts": [{"symbol": "600000", "suspensionReason": "internal evidence"}],
            "dataQuality": {"status": "partial"}, "updatedAt": "2026-11-13 00:10:00"}
        original = deepcopy(snapshot)
        monitor = SimpleNamespace(read=lambda *_: snapshot, create_pdf_token=lambda item: item["sourceId"])
        with patch.object(app, "OFFICIAL_MONITOR", monitor), patch.object(
                self.service, "latest_stock_returns", Mock(return_value={"A": {"value": 2, "tradeDate": "20261112"}})) as get:
            status, response = self.call("/api/monitor", {"type": "all"})
            self.assertEqual(status, 200)
            body = response["data"]
            self.assertNotIn("resetFacts", body)
            self.assertNotIn("unresolvedFacts", body)
            self.assertNotIn("suspensionFacts", body)
            self.assertEqual(len(body["items"]), 2)
            self.assertEqual([item["marketChange"] for item in body["items"]], [2, 2])
            self.assertTrue(all("/api/monitor/announcement?token=" in item["sourceUrl"] for item in body["items"]))
            self.assertEqual(body["dataQuality"], snapshot["dataQuality"])
            self.assertEqual(get.call_count, 1)
        self.assertEqual(snapshot, original)
        with patch.object(app, "OFFICIAL_MONITOR", monitor), patch.object(
                self.service, "latest_stock_returns", side_effect=RuntimeError("database unavailable")):
            status, response = self.call("/api/monitor", {})
            self.assertEqual(status, 200)
            self.assertEqual(len(response["data"]["items"]), 2)
            self.assertNotIn("marketChange", response["data"]["items"][0])

    def test_old_token_reads_saved_dataset_after_latest_changes(self):
        context = self.context()
        self.assertEqual(len(context["dataset_id"]), 64)
        self.assertEqual(context["pool_count"], 1)
        self.body["items"] = []
        status, result = self.call("/api/v2/predictions", {"read_token": context["read_token"]["value"], "role": "current"})
        self.assertEqual(status, 200)
        self.assertEqual(result["data"]["items"][0]["ts_code"], "002724.SZ")
        second = self.context(entry="entry-b")
        self.assertNotEqual(second["dataset_id"], context["dataset_id"])

    def test_context_embeds_exact_authorized_s1_and_old_clients_remain_compatible(self):
        for page, code, role in (("prediction", "", "current"), ("prediction", "", "next"), ("stock", "600825.SH", "current")):
            with self.subTest(page=page, role=role):
                query = {"page": page, "role": role, "security_id": code,
                         "entry_id": "embedded-" + page + role, "include_s1": "1"}
                status, response = self.call("/api/v2/context", query)
                self.assertEqual(status, 200)
                context = response["data"]
                path = "/api/v2/predictions" if page == "prediction" else "/api/v2/stocks/detail"
                args = {"read_token": context["read_token"]["value"], "role": role, "security_id": code}
                _, fetched = self.call(path, args)
                self.assertEqual(context["s1"], fetched["data"])
                self.assertNotIn("basis", context["s1"])
                old = self.context(page, code, entry="legacy-" + page + role, role=role)
                self.assertNotIn("s1", old)
                self.assertEqual(self.call(path, dict(args, read_token=old["read_token"]["value"]))[0], 200)
        status, monitor = self.call("/api/v2/context", {"page": "monitor", "role": "current", "entry_id": "no-monitor-body", "include_s1": "1"})
        self.assertEqual(status, 200)
        self.assertNotIn("s1", monitor["data"], "combined stock/prediction reads must not introduce a new internal monitor body endpoint")

    def test_embedded_retry_pins_original_s1_and_new_entry_observes_latest_publication(self):
        query = {"page": "prediction", "role": "current", "entry_id": "embedded-retry", "include_s1": "1"}
        _, response = self.call("/api/v2/context", query)
        first = response["data"]
        self.body["items"] = [{"ts_code": "600825.SH", "ruleKey": "severe_30d"}]
        _, response = self.call("/api/v2/context", query)
        self.assertEqual(response["data"], first, "idempotent old token must never label a newly captured body")
        _, latest = self.call("/api/v2/context", dict(query, entry_id="embedded-new"))
        self.assertEqual(latest["data"]["s1"]["items"], self.body["items"])
        self.assertNotEqual(latest["data"]["dataset_id"], first["dataset_id"])
        self.assertEqual(self.call("/api/v2/predictions", {
            "read_token": latest["data"]["read_token"]["value"], "role": "next"})[0], 403)
        status, failure = self.call("/api/v2/context", dict(query, role="next"))
        self.assertEqual((status, failure["code"]), (409, 40901))

    def test_embedded_context_never_returns_latest_after_old_pinned_view_expires(self):
        query = {"page": "prediction", "entry_id": "expire-embedded", "include_s1": "1"}
        self.call("/api/v2/context", query)
        self.body["items"] = []
        # A missing original view must fail; an idempotent entry must not
        # silently return the newly captured dataset instead.
        with patch.object(self.reads, "get", side_effect=app.PublicationUnavailable("missing pinned read")):
            status, response = self.call("/api/v2/context", query)
        self.assertEqual((status, response["code"]), (409, 40902))

    def test_token_cannot_change_role_or_stock_scope(self):
        context = self.context()
        token = context["read_token"]["value"]
        self.assertEqual(self.call("/api/v2/predictions", {"read_token": token, "role": "next"})[0], 403)
        self.assertEqual(self.call("/api/v2/stocks/detail", {"read_token": token, "security_id": "002724.SZ"})[0], 403)

    def test_expired_saved_view_returns_409_instead_of_latest(self):
        context = self.context()
        self.store.clock = lambda: 99999999999
        status, response = self.call("/api/v2/predictions", {"read_token": context["read_token"]["value"], "role": "current"})
        self.assertEqual(status, 409)
        self.assertEqual(response["code"], 40902)

    def test_stock_s1_and_s2_use_same_scope_and_support_off_hours(self):
        context = self.context("stock", "600825.SH")
        token = context["read_token"]["value"]
        status, response = self.call("/api/v2/stocks/detail", {"read_token": token, "security_id": "600825.SH"})
        self.assertEqual(status, 200)
        self.assertTrue(response["data"]["dataQuality"]["isComplete"])
        status, response = self.call("/api/v2/realtime/refresh", {"read_token": token, "page": "stock", "security_id": "600825.SH"}, "POST")
        self.assertEqual(status, 200)
        self.assertEqual(response["data"]["refreshStatus"], "fallback")
        self.assertEqual(response["data"]["result_state"], "stale")
        self.assertEqual(response["data"]["dataset_id"], context["dataset_id"])

    def test_concurrent_stock_fact_quality_is_isolated_in_legacy_alias_s1_and_s2(self):
        self.service.set_monitor_provider(lambda: {
            "items": [], "resetFacts": [],
            "unresolvedFacts": [{"symbol": "600825", "status": "pending_verification"}],
            "dataQuality": {"sourceHealth": {"issuerBackup": "available"}},
        })
        codes = ("600825.SH", "002724.SZ")
        original = type(self.service)._rule_reset_facts_for_stock
        for iteration, (mode, first_code) in enumerate(
            (mode, first) for mode in ("legacy", "abnormal", "s1", "s2") for first in codes
        ):
            with self.subTest(mode=mode, first=first_code):
                # Separate S2 jobs even when this fast local test falls into
                # the same three-second shared request-merging interval.
                self.store.clock = lambda iteration=iteration: time.time() + iteration * 10
                contexts = ({code: self.context("stock", code, entry=f"quality-{iteration}-{code}")
                             for code in codes} if mode == "s2" else {})
                first_ready, second_ready = threading.Event(), threading.Event()

                def interleave(service, stock):
                    facts = original(service, stock)
                    if stock["ts_code"] == first_code:
                        first_ready.set()
                        if not second_ready.wait(3):
                            raise AssertionError("independent requests must make progress concurrently")
                    else:
                        second_ready.set()
                    return facts

                def read(code):
                    if mode in ("legacy", "abnormal"):
                        path = "/api/stocks/detail" if mode == "legacy" else f"/api/stocks/{code}/abnormal"
                        status, response = self.call(path, {"ts_code": code})
                        data = response.get("data") or {}
                    elif mode == "s1":
                        status, response = self.call("/api/v2/context", {
                            "page": "stock", "role": "current", "security_id": code,
                            "entry_id": f"quality-{iteration}-{code}", "include_s1": "1",
                        })
                        data = (response.get("data") or {}).get("s1") or {}
                    else:
                        token = contexts[code]["read_token"]["value"]
                        status, response = self.call("/api/v2/realtime/refresh", {
                            "page": "stock", "security_id": code, "read_token": token,
                        }, "POST")
                        data = response.get("data") or {}
                        for _ in range(20):
                            if data.get("refresh_state") != "queued":
                                break
                            time.sleep(.05)
                            status, response = self.call("/api/v2/jobs/" + data["job_id"], {"read_token": token})
                            data = response.get("data") or {}
                    self.assertEqual(status, 200, response)
                    return data

                with patch.object(type(self.service), "_rule_reset_facts_for_stock", interleave):
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        first = pool.submit(read, first_code)
                        self.assertTrue(first_ready.wait(3))
                        second_code = next(code for code in codes if code != first_code)
                        second = pool.submit(read, second_code)
                        results = {first_code: first.result(), second_code: second.result()}
                for code, data in results.items():
                    quality = data["dataQuality"]["ruleFacts"]
                    warning = next(w for w in data["warnings"] if w.get("title") == "10 日同向")
                    if code == "600825.SH":
                        self.assertEqual(quality["status"], "pending_verification")
                        self.assertEqual(quality["pendingCount"], 1)
                        self.assertEqual(warning["availability"], "unavailable")
                        self.assertIsNone(warning["exact_count"])
                    else:
                        self.assertEqual(quality["status"], "available")
                        self.assertEqual(quality["pendingCount"], 0)
                        self.assertEqual(warning["availability"], "available")
                        self.assertEqual(warning["exact_count"], 0)

    def test_stock_token_cannot_read_or_refresh_another_security(self):
        token = self.context("stock", "600825.SH")["read_token"]["value"]
        self.assertEqual(self.call("/api/v2/stocks/detail", {
            "read_token": token, "security_id": "002724.SZ"})[0], 403)
        self.assertEqual(self.call("/api/v2/realtime/refresh", {
            "read_token": token, "page": "stock", "security_id": "002724.SZ"}, "POST")[0], 403)

    def test_same_entry_pins_first_context_and_rejects_changed_scope(self):
        first = self.context()
        self.body["items"] = []
        self.assertEqual(self.context(), first)
        status, result = self.call("/api/v2/context", {
            "page": "prediction", "role": "next", "entry_id": "entry-a"})
        self.assertEqual((status, result["code"]), (409, 40901))

    def test_modified_token_and_expired_token_never_return_current_body(self):
        token = self.context()["read_token"]["value"]
        invalid = token[:-3] + ("aaa" if token[-3:] != "aaa" else "bbb")
        status, result = self.call("/api/v2/predictions", {"read_token": invalid, "role": "current"})
        self.assertEqual((status, result["code"], result["data"]), (409, 40902, None))
        self.contexts.clock = lambda: 99999999999
        status, result = self.call("/api/v2/predictions", {"read_token": token, "role": "current"})
        self.assertEqual((status, result["code"], result["data"]), (409, 40902, None))

    def test_s2_pins_s1_pool_basis_and_keeps_old_s1_read_immutable(self):
        context = self.context()
        token = context["read_token"]["value"]
        self.body["items"] = []  # A newer publication must not replace S1.
        self.service._detail_realtime_allowed = lambda: True

        def refresh(service, *_args):
            pinned = service._calc_repository.get_prediction("today")["items"]
            self.assertEqual([x["ts_code"] for x in pinned], ["002724.SZ"])
            return [dict(pinned[0], changeSource="realtime", change="+1.00%", quoteAvailable=True, calculationQuoteAvailable=True)]

        with patch.object(app, "_realtime_ready", return_value=True), patch.object(
                type(self.service), "_refresh_existing_prediction_scope", refresh):
            status, result = self.call("/api/v2/realtime/refresh", {"read_token": token}, "POST")
        self.assertEqual(status, 200)
        s2 = result["data"]
        self.assertEqual(s2["result_state"], "fresh")
        for key in ("dataset_id", "pool_hash", "rule_version", "time_context_id"):
            self.assertEqual(s2[key], context[key])
        self.assertNotEqual(s2["read_token"]["value"], token)
        _, first = self.call("/api/v2/predictions", {"read_token": token, "role": "current"})
        self.assertNotIn("change", first["data"]["items"][0])
        _, second = self.call("/api/v2/predictions", {"read_token": s2["read_token"]["value"], "role": "current"})
        self.assertEqual(second["data"]["items"], s2["items"])

    def test_latest_stock_price_refreshes_at_lunch_after_close_weekend_and_preopen(self):
        for iteration, moment in enumerate(("2026-10-30T12:05:00", "2026-10-30T16:00:00", "2026-11-01T12:00:00", "2026-11-02T08:30:00", "2026-11-02T09:10:00")):
            with self.subTest(moment=moment):
                # Shared jobs intentionally merge calls within three seconds.
                # These cases represent separate sessions, not repeated taps.
                self.store.clock = lambda iteration=iteration: time.time() + iteration * 10
                self.service.set_clock(lambda moment=moment: datetime.fromisoformat(moment))
                requested = []
                quotes = {code: {"current": price, "preClose": price, "pctChg": 0,
                                  "source": "腾讯行情", "updatedAt": "2026-10-30T11:30:00"}
                          for code, price in (("600825.SH", 12.34), ("000002.SH", 100))}
                self.service._fetch_realtime_many = lambda codes, _earliest_days=None: (requested.extend(codes) or quotes)
                context = self.context("stock", "600825.SH", entry=moment)
                token = context["read_token"]["value"]
                status, result = self.call("/api/v2/realtime/refresh", {
                    "page": "stock", "security_id": "600825.SH", "read_token": token}, "POST")
                self.assertEqual(status, 200)
                self.assertIn("600825.SH", requested)
                self.assertEqual(result["data"]["currentPrice"], "12.34")
                self.assertEqual(result["data"]["dataQuality"]["quoteUpdatedAt"], "2026-10-30T11:30:00")
                self.assertEqual(result["data"]["refreshStatus"], "applied")
                self.assertEqual(result["data"]["result_state"], "fresh")
                self.assertEqual(result["data"]["calculationInput"]["stock"][-1]["date"], "20261030")

    def test_calendar_failure_does_not_disable_latest_quote_retrieval(self):
        with patch.object(self.service, "_prediction_state", side_effect=RuntimeError("calendar unavailable")):
            self.assertTrue(self.service._detail_realtime_allowed())

    def test_next_prediction_refreshes_prices_without_recomputing_future_thresholds(self):
        self.body["targetTradeDate"] = "20261102"
        self.body["items"][0].update(triggerValue="+8.12%", deviationLabel="10日 +90.00%", change="+0.00%", triggered=False)
        self.service._fetch_realtime_many = lambda codes, _earliest_days=None: {
            code: {"current": 12.34, "preClose": 12, "pctChg": 2.83,
                   "source": "腾讯行情", "updatedAt": "2026-10-30T15:00:00"} for code in codes}
        context = self.context(role="next")
        token = context["read_token"]["value"]
        status, result = self.call("/api/v2/realtime/refresh", {"scope": "next_day", "read_token": token}, "POST")
        self.assertEqual(status, 200)
        data = result["data"]
        self.assertEqual(data["result_state"], "fresh")
        self.assertEqual(data["quoteUpdatedAt"], "2026-10-30T15:00:00")
        self.assertEqual(data["targetTradeDate"], "20261102")
        self.assertEqual(data["items"][0]["currentPrice"], "12.34")
        for field in ("triggerValue", "deviationLabel", "triggered"):
            self.assertEqual(data["items"][0][field], self.body["items"][0][field])

    def test_current_prediction_fetches_at_lunch_and_preserves_pool_on_partial_or_failed_quotes(self):
        self.service.set_clock(lambda: datetime(2026, 10, 30, 12, 5))
        requested = []
        quote = {"current": 12.34, "preClose": 12, "pctChg": 2.83,
                 "source": "腾讯行情", "updatedAt": "2026-10-30T11:30:00"}
        self.service._fetch_realtime_many = lambda codes, _earliest_days=None: (requested.extend(codes) or {code: quote for code in codes})
        context = self.context()
        token = context["read_token"]["value"]
        _, response = self.call("/api/v2/realtime/refresh", {"scope": "today", "read_token": token}, "POST")
        self.assertIn("002724.SZ", requested)
        self.assertEqual(response["data"]["result_state"], "fresh")
        self.assertEqual(response["data"]["quoteUpdatedAt"], quote["updatedAt"])
        self.assertEqual([x["ts_code"] for x in response["data"]["items"]], ["002724.SZ"])
        for iteration, quotes in enumerate(({"002724.SZ": quote}, {}), start=1):
            with self.subTest(quotes=bool(quotes)):
                self.store.clock = lambda iteration=iteration: time.time() + iteration * 10
                self.service._fetch_realtime_many = lambda codes, _earliest_days=None, quotes=quotes: quotes
                _, response = self.call("/api/v2/realtime/refresh", {"scope": "today", "read_token": token}, "POST")
                data = response["data"]
                self.assertEqual(data["result_state"], "stale")
                self.assertEqual(data["reasons"], ["INDEX_QUOTE_UNAVAILABLE" if quotes else "REALTIME_SOURCE_UNAVAILABLE"])
                self.assertEqual([x["ts_code"] for x in data["items"]], ["002724.SZ"])
                if not quotes:
                    self.assertEqual(data["items"], self.body["items"])

    def test_redis_or_source_policy_failure_blocks_off_hours_quotes_too(self):
        for role in ("current", "next"):
            context = self.context(entry=role, role=role)
            with patch.object(app, "_realtime_ready", return_value=False):
                status, response = self.call("/api/v2/realtime/refresh", {
                    "scope": "today" if role == "current" else "next_day", "read_token": context["read_token"]["value"]}, "POST")
            self.assertEqual(status, 503)
            self.assertEqual(response["data"]["reasons"], ["SOURCE_POLICY_OR_REDIS_NOT_READY"])

    def test_stock_price_updates_without_index_and_failed_quotes_preserve_s1(self):
        self.service._fetch_realtime_many = lambda codes, _earliest_days=None: {"600825.SH": {
            "current": 12.34, "preClose": 12, "pctChg": 2.83,
            "source": "腾讯行情", "updatedAt": "2026-10-30T15:00:00"}}
        context = self.context("stock", "600825.SH")
        token = context["read_token"]["value"]
        _, before = self.call("/api/v2/stocks/detail", {"read_token": token, "security_id": "600825.SH"})
        _, response = self.call("/api/v2/realtime/refresh", {
            "page": "stock", "security_id": "600825.SH", "read_token": token}, "POST")
        data = response["data"]
        self.assertEqual(data["currentPrice"], "12.34")
        self.assertEqual(data["result_state"], "stale")
        self.assertEqual(data["reasons"], ["INDEX_QUOTE_UNAVAILABLE"])
        self.assertEqual(data["calculationInput"], before["data"]["calculationInput"])
        last_view_token = data["read_token"]["value"]

        self.store.clock = lambda: time.time() + 10
        self.service._fetch_realtime_many = lambda codes, _earliest_days=None: {}
        _, response = self.call("/api/v2/realtime/refresh", {
            "page": "stock", "security_id": "600825.SH", "read_token": token}, "POST")
        self.assertEqual(response["data"]["currentPrice"], before["data"]["currentPrice"])
        self.assertEqual(response["data"]["reasons"], ["REALTIME_SOURCE_UNAVAILABLE"])
        self.assertEqual(response["data"]["refreshStatus"], "fallback")
        _, response = self.call("/api/v2/realtime/refresh", {
            "page": "stock", "security_id": "600825.SH", "read_token": last_view_token}, "POST")
        self.assertEqual(response["data"]["currentPrice"], "12.34")
        self.assertEqual(response["data"]["reasons"], ["REALTIME_SOURCE_UNAVAILABLE"])

    def test_invalid_undated_old_and_future_quotes_cannot_replace_prices(self):
        self.service.set_clock(lambda: datetime(2026, 11, 1, 12))
        for quote in ({"current": 0, "updatedAt": "2026-10-30T15:00:00"},
                      {"current": float("nan"), "updatedAt": "2026-10-30T15:00:00"},
                      {"current": 12.34},
                      {"current": 12.34, "updatedAt": "2026-10-29T15:00:00"},
                      {"current": 12.34, "updatedAt": "2026-11-01T12:01:00"}):
            with self.subTest(quote=quote):
                self.assertFalse(self.service._usable_latest_quote(quote, "20261030"))

    def test_queued_job_is_authorized_and_returns_failed_stale_s1_on_source_failure(self):
        first = self.context()
        # A different dataset, even with the same role, cannot poll this job.
        self.body["items"][0]["triggered"] = False
        second = self.context(entry="entry-b")
        release = threading.Event()

        def failing_refresh(_context):
            if not release.wait(3):
                raise RuntimeError("test release timed out")
            raise RuntimeError("source unavailable")

        request_job = self.jobs.request
        with patch.object(self.reads, "refresh", side_effect=failing_refresh), patch.object(
                self.jobs, "request", side_effect=lambda context, job_id=None, **_kwargs:
                    request_job(context, job_id, wait_seconds=0)):
            self.addCleanup(release.set)
            status, result = self.call("/api/v2/realtime/refresh", {"read_token": first["read_token"]["value"]}, "POST")
            self.assertEqual(status, 202)
            queued = result["data"]
            self.assertEqual((queued["refresh_state"], queued["result_state"]), ("queued", "stale"))
            path = "/api/v2/jobs/" + queued["job_id"]
            self.assertEqual(self.call(path, {"read_token": second["read_token"]["value"]})[0], 409)
            release.set()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                status, result = self.call(path, {"read_token": first["read_token"]["value"]})
                if status != 202:
                    break
                threading.Event().wait(0.01)
        self.assertEqual(status, 200)
        terminal = result["data"]
        self.assertEqual((terminal["refresh_state"], terminal["result_state"]), ("failed", "stale"))
        self.assertEqual(terminal["reasons"], ["REALTIME_REFRESH_FAILED"])
        self.assertTrue(terminal["items"][0]["triggered"])
        self.assertEqual(terminal["dataset_id"], first["dataset_id"])

    def test_realtime_pool_expansion_is_rejected_and_preserves_s1(self):
        first = self.context()
        self.service._detail_realtime_allowed = lambda: True
        with patch.object(app, "_realtime_ready", return_value=True), patch.object(
                type(self.service), "_refresh_existing_prediction_scope", return_value=[
                    {"ts_code": "600825.SH", "ruleKey": "severe_30d", "changeSource": "realtime"}]):
            status, result = self.call("/api/v2/realtime/refresh", {"read_token": first["read_token"]["value"]}, "POST")
        self.assertEqual(status, 200)
        self.assertEqual(result["data"]["refresh_state"], "failed")
        self.assertEqual([x["ts_code"] for x in result["data"]["items"]], ["002724.SZ"])

    def test_v204_four_statuses_and_regulatory_overlay_survive_authorized_http_read(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        code = "600825.SH"
        self.service.set_clock(lambda: datetime(2026, 11, 20, 12))
        self.fixture.calcs[code].update(
            list_status="L", delist_date="", latest_close=10, as_of_trade_date="20261119",
            stock_return_vector=[{"date": "20261119", "return": 1}])
        self.fixture.indexes["000002.SH"].update(
            as_of_trade_date="20261119", index_return_vector=[{"date": "20261119", "return": 0}])
        facts = [{"symbol": "600825", "riskTone": tone, "sourceId": tone,
                  "monitorStartDate": "20261116", "monitorEndDate": "20261127"}
                 for tone in ("ordinary", "severe-10d", "delisting-warning", "severe-30d")]
        self.service.set_monitor_provider(lambda: {"items": facts, "resetFacts": [],
            "unresolvedFacts": [], "dataQuality": {"status": "complete"}})
        for i, (list_status, delist_date, events, expected) in enumerate((
                ("L", "", [], "normal"),
                ("L", "", [{"ts_code": code, "trade_date": "20261120", "suspend_type": "S"}], "suspended"),
                ("D", "20261120", [], "terminated"), ("", "", [], "unknown"))):
            with self.subTest(expected=expected):
                self.fixture.calcs[code].update(list_status=list_status, delist_date=delist_date)
                self.service.client.suspend_d = Mock(return_value=SimpleNamespace(to_dict=lambda *_: events))
                context = self.context("stock", code, entry="v204-" + str(i))
                status, result = self.call("/api/v2/stocks/detail", {
                    "read_token": context["read_token"]["value"], "security_id": code})
                self.assertEqual(status, 200)
                data = result["data"]
                self.assertEqual(data["stockState"]["tradingState"], expected)
                self.assertEqual([x["riskTone"] for x in data["monitoringRecords"]],
                                 ["delisting-warning", "severe-30d", "severe-10d", "ordinary"])
                self.assertEqual(len(data["warnings"]), 4)

    def test_v204_s2_reevaluates_temporary_halt_without_reading_new_facts(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        code = "600825.SH"
        self.service.set_clock(lambda: datetime(2026, 11, 20, 12, 59))
        self.fixture.calcs[code].update(list_status="L", delist_date="", as_of_trade_date="20261119",
                                       stock_return_vector=[{"date": "20261119", "return": 1}])
        self.fixture.indexes["000002.SH"].update(as_of_trade_date="20261119",
                                                index_return_vector=[{"date": "20261119", "return": 0}])
        events = [{"ts_code": code, "trade_date": "20261120", "suspend_type": "S", "suspend_timing": "11:00-13:00"}]
        self.service.client.suspend_d = Mock(return_value=SimpleNamespace(to_dict=lambda *_: events))
        self.service.set_monitor_provider(lambda: {"items": [], "resetFacts": [], "unresolvedFacts": []})
        context = self.context("stock", code, entry="v204-intraday")
        self.service.set_clock(lambda: datetime(2026, 11, 20, 13))
        self.service.client.suspend_d = Mock(side_effect=AssertionError("S2 must use captured evidence"))
        self.service._fetch_realtime_many = lambda *_: {
            code: {"current": 10, "pctChg": 0, "source": "腾讯行情", "updatedAt": "2026-11-20T11:30:00"},
            "000002.SH": {"current": 100, "preClose": 100, "pctChg": 0, "source": "腾讯行情", "updatedAt": "2026-11-20T11:30:00"}}
        status, result = self.call("/api/v2/realtime/refresh", {
            "read_token": context["read_token"]["value"], "page": "stock", "security_id": code}, "POST")
        self.assertEqual(status, 200)
        self.assertEqual(result["data"]["stockState"]["tradingState"], "normal")
        self.service.client.suspend_d.assert_not_called()


    def test_v204_new_s1_sees_published_prediction_pool_while_old_valid_token_stays_pinned(self):
        first = self.context(entry="before-manual")
        old = first["read_token"]["value"]
        self.body["items"] = [{"ts_code": "600825.SH", "ruleKey": "severe_30d", "triggered": False}]
        second = self.context(entry="manual-new-s1")
        status, latest = self.call("/api/v2/predictions", {
            "read_token": second["read_token"]["value"], "role": "current"})
        self.assertEqual(status, 200)
        self.assertEqual(latest["data"]["items"][0]["ts_code"], "600825.SH")
        self.assertNotEqual(first["pool_hash"], second["pool_hash"])
        status, previous = self.call("/api/v2/predictions", {"read_token": old, "role": "current"})
        self.assertEqual(status, 200, 'old context has not expired in this scenario')
        self.assertEqual(previous["data"]["items"][0]["ts_code"], "002724.SZ")
        # Latest S1 authorizes only the current published pool; S2 may not
        # continue refreshing the old pool or scan outside the new list.
        scope_seen = []
        def refresh(service, *_):
            items = service._calc_repository.get_prediction("today")["items"]
            scope_seen.extend(x["ts_code"] for x in items)
            return [dict(x, quoteAvailable=True, calculationQuoteAvailable=True, change="+2%") for x in items]
        with patch.object(type(self.service), "_refresh_existing_prediction_scope", refresh):
            status, result = self.call("/api/v2/realtime/refresh", {"read_token": second["read_token"]["value"]}, "POST")
        self.assertEqual(status, 200)
        self.assertEqual(scope_seen, ["600825.SH"])
        self.assertEqual(result["data"]["items"][0]["change"], "+2%")

    def test_v204_new_s1_carries_latest_announcement_reset_basis_and_s2_preserves_its_identity(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from server.services.test_market_service import reset_evidence
        code = "600825.SH"
        self.service.set_clock(lambda: datetime(2026, 11, 20, 12))
        self.fixture.calcs[code].update(list_status="L", delist_date="", latest_close=10, as_of_trade_date="20261119",
            stock_return_vector=[{"date": "20261118", "return": 5}, {"date": "20261119", "return": 5}])
        self.fixture.indexes["000002.SH"].update(latest_close=100, as_of_trade_date="20261119",
            index_return_vector=[{"date": "20261118", "return": 0}, {"date": "20261119", "return": 0}])
        self.service.client.suspend_d = Mock(return_value=SimpleNamespace(to_dict=lambda *_: []))
        snapshot = {"items": [], "resetFacts": [], "unresolvedFacts": [], "dataQuality": {"status": "complete"}}
        self.service.set_monitor_provider(lambda: snapshot)
        first = self.context("stock", code, entry="old-stock-s1")
        _, old = self.call("/api/v2/stocks/detail", {"read_token": first["read_token"]["value"], "security_id": code})
        fact = {"sourceId": "new-count-severe", "symbol": "600825", "riskTone": "severe-10d",
            "monitorType": "同向严重异动", "announcementDate": "20261118", "monitorStartDate": "20261119",
            "monitorEndDate": "20261202", "ruleResetDate": "20261119", "ruleResetConfirmed": True,
            "resetEvidence": reset_evidence(), "recognitionBasis": [{"kind": "same_direction", "count": 4,
                "windowDays": 9, "text": "公告认定：连续9个交易日内出现4次同向异常波动"}],
            "ruleText": "公告认定：连续9个交易日内出现4次同向异常波动"}
        snapshot["items"] = [fact]
        snapshot["resetFacts"] = [fact]
        second = self.context("stock", code, entry="manual-stock-s1")
        status, current = self.call("/api/v2/stocks/detail", {"read_token": second["read_token"]["value"], "security_id": code})
        self.assertEqual(status, 200)
        self.assertNotEqual(current["data"]["calculationBasisId"], old["data"]["calculationBasisId"])
        self.assertEqual(current["data"]["monitoringRecords"][0]["recognitionBasis"][0]["count"], 4)
        self.assertEqual(current["data"]["calculationInput"]["severeResetDate"], "20261119")
        _, immutable = self.call("/api/v2/stocks/detail", {"read_token": first["read_token"]["value"], "security_id": code})
        self.assertEqual(immutable["data"]["monitoringRecords"], [])
        self.service._fetch_realtime_many = lambda *_: {code: {"current": 10, "pctChg": 0,
            "source": "腾讯行情", "updatedAt": "2026-11-20T11:30:00"}}
        status, updated = self.call("/api/v2/realtime/refresh", {"read_token": second["read_token"]["value"],
                                   "page": "stock", "security_id": code}, "POST")
        self.assertEqual(status, 200)
        self.assertEqual(updated["data"]["calculationBasisId"], current["data"]["calculationBasisId"])
        self.assertEqual(updated["data"]["monitoringRecords"], current["data"]["monitoringRecords"])

    def test_watchlist_batch_captures_eight_once_and_reuses_stock_calculations(self):
        from unittest.mock import Mock
        codes = sorted(self.fixture.stocks)[:8]
        provider = Mock(wraps=self.service._monitor_provider)
        self.service._monitor_provider = provider
        status, response = self.call('/api/v2/context', {'page': 'watchlist', 'role': 'current',
            'security_id': ','.join(codes), 'entry_id': 'eight-member-batch', 'include_s1': '1'})
        self.assertEqual(status, 200)
        batch = response['data']
        self.assertEqual(batch['pool_count'], 8)
        self.assertEqual([item['ts_code'] for item in batch['s1']['items']], codes)
        self.assertEqual(provider.call_count, 1, 'all eight must use one announcement publication')
        for item in batch['s1']['items']:
            self.assertNotIn('read_token', item, 'batch token cannot masquerade as a stock token')
            self.assertEqual(item['warnings'], self.service.detail(item['ts_code'], use_realtime=False)['warnings'])
        self.assertEqual(self.call('/api/v2/stocks/detail', {
            'security_id': codes[0], 'read_token': batch['read_token']['value']})[0], 403)
        self.assertEqual(self.call('/api/v2/realtime/refresh', {'page': 'watchlist',
            'security_id': ','.join(codes[:-1]), 'read_token': batch['read_token']['value']}, 'POST')[0], 403)
        self.assertEqual(self.call('/api/v2/realtime/refresh', {'page': 'stock',
            'security_id': codes[0], 'read_token': batch['read_token']['value']}, 'POST')[0], 403)
        fetch = Mock(return_value={})
        self.service._fetch_realtime_many = fetch
        status, refreshed = self.call('/api/v2/realtime/refresh', {'page': 'watchlist',
            'security_id': ','.join(codes), 'read_token': batch['read_token']['value']}, 'POST')
        for _ in range(30):
            if status != 202:
                break
            time.sleep(.03)
            status, refreshed = self.call('/api/v2/jobs/'+refreshed['data']['job_id'],
                {'read_token': batch['read_token']['value']})
        self.assertEqual(status, 200)
        self.assertEqual(fetch.call_count, 1, 'one batched stock+index quote request instead of8 upstream calls')
        self.assertEqual({item['ts_code'] for item in refreshed['data']['items']}, set(codes))
        for item in refreshed['data']['items']:
            self.assertEqual(item['warnings'], self.service.detail(item['ts_code'], use_realtime=False)['warnings'])
            self.assertTrue(all(str(fact.get('symbol') or fact.get('ts_code') or '').split('.')[0]
                == item['ts_code'].split('.')[0] for fact in item['monitoringFacts']))

    def test_watchlist_scope_is_bounded_and_missing_member_is_isolated(self):
        codes = sorted(self.fixture.stocks)
        for members, role in [([f'{600000+i}.SH' for i in range(9)], 'current'), ([codes[0], codes[0]], 'current'),
                              ([codes[1], codes[0]], 'current'), (['bad'], 'current'),
                              (codes[:2], 'next')]:
            status, result = self.call('/api/v2/context', {'page': 'watchlist', 'role': role,
                'security_id': ','.join(members), 'entry_id': 'bad-batch', 'include_s1': '1'})
            self.assertEqual(status, 400)
        members = sorted(['000000.SZ', '600825.SH'])
        status, response = self.call('/api/v2/context', {'page': 'watchlist', 'role': 'current',
            'security_id': ','.join(members), 'entry_id': 'missing-member', 'include_s1': '1'})
        self.assertEqual(status, 200)
        by_code = {item['ts_code']: item for item in response['data']['s1']['items']}
        self.assertTrue(by_code['000000.SZ']['readError'])
        self.assertEqual(len(by_code['600825.SH']['warnings']), 4)

    def test_ordinary_display_alias_keeps_official_title_and_raw_fact(self):
        from types import SimpleNamespace
        from server.services.monitor_service import OfficialMonitorService
        fact = {'symbol': '600825', 'ts_code': '600825.SH', 'riskTone': 'ordinary',
                'title': '股票交易风险提示公告', 'monitorType': '风险提示',
                'monitorStartDate': '2026-10-01', 'monitorEndDate': '2026-12-31'}
        original = deepcopy(fact)
        self.service.set_monitor_provider(lambda: {'items': [fact]})
        records = self.service._visible_monitors_for_stock(self.fixture.stocks['600825.SH'])
        self.assertEqual(records[0]['monitorType'], '一般异动')
        self.assertEqual(records[0]['title'], '股票交易风险提示公告')
        monitor = object.__new__(OfficialMonitorService)
        monitor.repository = SimpleNamespace(active_snapshot=lambda: {'items': [fact]})
        monitor._clock = lambda: datetime(2026, 12, 2)
        monitor.refreshing = False
        monitor.last_error = ''
        monitor._pdf_eligible = lambda item: False
        self.assertEqual(monitor.read('current', 'risk')['items'][0]['monitorType'], '一般异动')
        self.assertEqual(fact, original)

    def test_watchlist_response_drops_simulation_payload_but_preserves_metrics_and_facts(self):
        codes = sorted(self.fixture.stocks)[:8]
        full = json.loads(app._json_bytes([self.service.detail(code, use_realtime=False) for code in codes]))
        status, response = self.call('/api/v2/context', {'page': 'watchlist', 'role': 'current',
            'security_id': ','.join(codes), 'entry_id': 'compact-watchlist', 'include_s1': '1'})
        self.assertEqual(status, 200)
        context = response['data']
        compact = context['s1']['items']
        for old, item in zip(full, compact):
            self.assertEqual(item['warnings'], old['warnings'])
            self.assertEqual(item['stockState'], old['stockState'])
            self.assertEqual(item['monitoringRecords'], old['monitoringRecords'])
            self.assertEqual(item['nextDayForecast'], old['nextDayForecast'])
            self.assertTrue(item['calculationBasisId'])
            for excluded in ('simulationBase', 'calculationInput', 'simulationThresholds', 'futureTradeDates', 'alerts'):
                self.assertNotIn(excluded, item)
        old_size = len(json.dumps(full, ensure_ascii=False).encode())
        new_size = len(json.dumps(compact, ensure_ascii=False).encode())
        self.assertLess(new_size, old_size * .8, 'compact data must materially reduce payload')
        saved = self.reads.get(self.contexts.verify(context['read_token']['value']))
        self.assertEqual(set(saved['basis']['calculations']), set(codes))
        self.assertTrue(all('stock_return_vector' in row for row in saved['basis']['calculations'].values()),
                        'private S2 still pins exact full bases even though list JSON is compact')
