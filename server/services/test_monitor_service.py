import os
import hashlib
import tempfile
import unittest
from io import BytesIO
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from server.services.monitor_service import MONITOR_RULE_VERSION, OfficialMonitorService, SHANGHAI_TZ
from server.services.announcement_service import AnnouncementService
from server.services.fact_ledger import FactLedger
from server.data.publication_store import PublicationBusy


class MonitorWindowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_db_path = os.environ.get("MONITOR_DB_PATH")
        os.environ["MONITOR_DB_PATH"] = os.path.join(self.temp_dir.name, "monitor.db")
        self.window_patch = patch.object(OfficialMonitorService, "_announcement_window_start", return_value="2026-09-01")
        self.window_patch.start()
        self.addCleanup(self.window_patch.stop)
        self.service = OfficialMonitorService(client=object(), announcements=object())

    def tearDown(self):
        self.service.close()
        if self.previous_db_path is None:
            os.environ.pop("MONITOR_DB_PATH", None)
        else:
            os.environ["MONITOR_DB_PATH"] = self.previous_db_path
        self.temp_dir.cleanup()

    def test_fact_ledger_is_idempotent_and_rebuildable_after_snapshot_rotation(self):
        ledger = FactLedger(os.path.join(self.temp_dir.name, "facts.db"))
        fact = {
            "sourceId": "cninfo-ordinary-1", "symbol": "600825",
            "announcementDate": "2026-10-23", "riskTone": "ordinary-abnormality",
            "eventDate": "2026-10-22", "eventDirection": "up",
            "ruleResetDate": "2026-10-24", "sourceUrl": "https://static.cninfo.com.cn/a.pdf",
        }
        self.assertEqual(ledger.upsert([fact, fact]), 2)
        rebuilt = ledger.rebuild(symbol="600825", since="2026-10-01")
        self.assertEqual(len(rebuilt), 1)
        self.assertEqual(rebuilt[0]["eventDirection"], "up")
        ledger.upsert_pending([{
            "symbol": "600825", "announcementDate": "2026-10-24",
            "title": "股票交易异常波动公告", "sourceUrl": "https://static.cninfo.com.cn/pending.pdf",
            "status": "pending_verification", "reason": "official_body_unreadable",
        }])
        self.assertEqual(len(ledger.pending("600825")), 1)
        self.assertEqual(ledger.health()["factCount"], 1)
        self.assertEqual(ledger.health()["pendingCount"], 1)
        ledger.upsert([{
            "sourceId": ledger.pending("600825")[0]["sourceId"],
            "symbol": "600825", "announcementDate": "2026-10-24",
            "riskTone": "ordinary-abnormality", "eventDate": "2026-10-23",
            "eventDirection": "up", "ruleResetDate": "2026-10-26",
            "sourceUrl": "https://static.cninfo.com.cn/pending.pdf",
        }])
        self.assertEqual(ledger.health()["pendingCount"], 0)

    def test_concurrent_snapshot_publication_preserves_success_and_schedules_retry(self):
        announcements = Mock()
        for name in ("query_broker_risk_alerts", "query_zts_risk_alerts", "query_market"):
            getattr(announcements, name).return_value = {"available": True, "partial": False, "items": []}
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 11, 2, 12, tzinfo=SHANGHAI_TZ)
        snapshot = {"snapshotId": "prior", "snapshotDate": "20261102", "updatedAt": "2026-11-02 11:00",
                    "startedAt": "2026-11-02 10:59",
                    "items": [], "dataQuality": {"announcementStatus": "source-specific"}}
        self.service.repository.publish(snapshot, [], "prior")
        with patch.object(self.service.repository, "publish", side_effect=PublicationBusy("shared publication is busy")):
            result = self.service.refresh()
        self.assertTrue(result["deferred"])
        self.assertNotIn("error", result)
        self.assertEqual(self.service.repository.active_snapshot()["snapshotId"], "prior")
        self.assertEqual(self.service.repository.states()["last_status"], "success")
        self.assertEqual(self.service.repository.states()["coverage_retry_after"], "202611021201")
        self.assertEqual(self.service.read("current", "all")["error"], "")
        self.assertFalse(self.service.refreshing)

    def test_cninfo_query_market_includes_bse_column(self):
        service = AnnouncementService()
        columns = []

        def request(payload):
            columns.append(payload["column"])
            return {"announcements": [], "hasMore": False}

        service._request = request
        result = service.query_market("2026-09-30", "2026-10-07")
        self.assertTrue(result["available"])
        self.assertIn("bse", columns)

    @staticmethod
    def event(start, end, risk="ordinary"):
        return {
            "sourceId": f"{start}-{risk}", "monitorKey": f"{start}-{risk}",
            "symbol": "000993", "name": "闽东电力", "title": "来源记录",
            "announcementDate": start, "monitorStart": start[5:], "monitorStartDate": start,
            "monitorEnd": end[5:], "monitorEndDate": end, "daysTotal": 22,
            "monitorType": "风险提示" if risk == "ordinary" else "10日严重异动",
            "riskTone": risk, "sourceType": "broker-risk-alert" if risk == "ordinary" else "issuer-disclosure",
            "source": "测试来源", "sourceUrl": f"https://example.test/{start}", "contentHash": start,
        }

    def test_reference_window_uses_next_day_for_broker_alert_and_announcement_day_for_severe_notice(self):
        dates = [
            (date(2026, 9, 1) + timedelta(days=index)).strftime("%Y-%m-%d")
            for index in range(60)
            if (date(2026, 9, 1) + timedelta(days=index)).weekday() < 5
            and not date(2026, 9, 1) + timedelta(days=index) in {
                date(2026, 9, 25),
                *{date(2026, 10, day) for day in range(1, 8)},
            }
        ]
        self.service._trade_dates = lambda source_date, days: dates
        self.assertEqual(self.service._monitor_period("2026-09-22", "broker-risk-alert"), ("2026-09-23", "2026-10-14"))
        self.assertEqual(self.service._monitor_period("2026-09-23", "issuer-disclosure", "severe-10d"), ("2026-09-23", "2026-10-14"))
        self.assertEqual(self.service._monitor_period("2026-09-23", "broker-risk-alert"), ("2026-09-24", "2026-10-15"))

    def test_bse_severe_notice_starts_on_next_trade_day(self):
        dates = [
            "2026-09-28", "2026-09-29", "2026-09-30",
            "2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13",
            "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20",
        ]
        self.service._trade_dates = lambda source_date, days: dates
        self.assertEqual(
            self.service._monitor_period("2026-09-29", "issuer-disclosure", "severe-10d", "920229"),
            ("2026-09-30", "2026-10-20"),
        )

    def test_severe_period_uses_last_event_trade_date_from_announcement_body(self):
        dates = [
            "2026-09-30", "2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13",
            "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20",
            "2026-10-21", "2026-10-22",
        ]
        self.service._trade_dates = lambda source_date, days: dates
        body = "公司股票于2026年9月16日至2026年9月30日连续10个交易日内收盘价累计涨幅偏离值达到100%"
        event_end = self.service._event_end_date("2026-10-08", body)
        self.assertEqual(event_end, "2026-09-30")
        self.assertEqual(
            self.service._monitor_period_dates(event_end, "issuer-disclosure", "severe-10d", "688137", event_end_date=event_end)[-1],
            "2026-10-21",
        )

    def test_severe_period_after_since_continuous_days_fact_starts_next_session(self):
        dates = [
            "2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29",
            "2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06",
        ]
        self.service._trade_dates = lambda source_date, days: dates
        body = "公司股票自2026年10月13日以来连续9个交易日涨幅偏离值累计达到118.77%"
        event_end = self.service._event_end_date("2026-10-23", body)
        self.assertEqual(event_end, "2026-10-23")
        self.assertEqual(
            self.service._monitor_period_dates(event_end, "issuer-disclosure", "severe-10d", "301313", event_end_date=event_end),
            dates[1:],
        )

    def test_confirmed_severe_notice_is_also_persisted_as_reset_fact(self):
        """展示层折叠不能丢掉严重公告的四项规则重置事实."""
        title = "关于公司股票交易严重异常波动及股票交易异常波动的公告"
        body = (
            "股票交易连续三个交易日（2026年10月21日、2026年10月22日、2026年10月23日）"
            "涨幅偏离值累计达到32.66%，属于股票交易异常波动；公司股票自2026年10月13日以来"
            "连续9个交易日涨幅偏离值累计达到118.77%，属于股票交易严重异常波动情形。"
        )
        self.assertEqual(
            self.service._classify_monitor_text(title, body, "301313"),
            ("10日严重异动", "severe-10d"),
        )
        evidence = self.service._reset_evidence(
            title, body, "301313", "severe-10d", "issuer-disclosure",
            "https://static.cninfo.com.cn/finalpage/2026-10-23/1225621200.PDF",
        )
        self.assertIsNotNone(evidence)
        event = {
            "sourceId": "fantuo-severe-20261023",
            "symbol": "301313", "riskTone": "severe-10d",
            "eventDate": "2026-10-23", "eventDirection": "up",
            "ruleResetConfirmed": True, "resetEvidence": evidence,
            "ruleResetDate": "20261026",
        }
        from server.resets.decisions import build_reset_context
        context = build_reset_context([event])
        self.assertEqual(context.severe_reset_dates, ["20261026"])

    def test_monitor_noise_excludes_st_delisting_but_keeps_normal_bse_nine(self):
        self.assertFalse(self.service._is_noise_stock("920229", "世纪数码"))
        self.assertTrue(self.service._is_noise_stock("510300", "沪深300ETF"))
        self.assertTrue(self.service._is_noise_stock("123456", "测试基金"))
        self.assertTrue(self.service._is_noise_stock("920575", "*ST康乐"))
        self.assertTrue(self.service._is_noise_stock("301139", "元道退"))

    def test_thirty_day_detection_window_does_not_create_thirty_day_monitor_period(self):
        dates = [
            (date(2026, 8, 21) + timedelta(days=index)).strftime("%Y-%m-%d")
            for index in range(45)
            if (date(2026, 8, 21) + timedelta(days=index)).weekday() < 5
        ]
        self.service._trade_dates = lambda source_date, days: dates
        # 哈药股份类 30 日偏离触发公告，监管期仍是触发日起 10 个交易日。
        start, end = self.service._monitor_period("2026-08-21", "issuer-disclosure", "severe-30d")
        self.assertEqual(start, "2026-08-21")
        self.assertEqual(end, "2026-09-03")
        self.assertEqual(len(self.service._monitor_period_dates("2026-08-21", "issuer-disclosure", "severe-30d")), 10)

    def test_end_date_is_current_zero_days_and_next_day_is_removed(self):
        self.assertFalse(self.service._is_expired("2026-09-28", "2026-09-28"))
        self.assertEqual(self.service._remaining_natural_days("2026-10-14", "2026-09-27"), 17)
        self.assertTrue(self.service._is_expired("2026-09-28", "2026-09-29"))

    def test_same_day_ordinary_sources_do_not_delay_an_already_effective_period(self):
        # Live case: 18.cn11/25 uses11/26; ZTS11/25 confirms the same
        # stock/category already effective11/25. It must end12/08, not12/09.
        broker = self.event("2026-11-26", "2026-12-09")
        broker.update(symbol="002148", name="北纬科技", sourceId="beiw-broker",
                      announcementDate="2026-11-25", sourcePriority=1)
        zts = {**broker, "sourceId": "beiw-zts", "sourceType": "zts-risk-alert",
               "monitorStartDate": "2026-11-25", "monitorEndDate": "2026-12-08",
               "sourceUrl": "https://www.zts.com.cn/news/business/announce?articleId=68526"}
        for rows in ([broker, zts], [zts, broker]):
            result = self.service._collapse_by_stock(rows, "2026-12-03")
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]["sourceType"], "zts-risk-alert")
            self.assertEqual(result[0]["monitorStartDate"], "2026-11-25")
            self.assertEqual(result[0]["monitorEndDate"], "2026-12-08")
            self.assertEqual(self.service._remaining_natural_days(result[0]["monitorEndDate"], "2026-12-03"), 5)
        # Refreshing a previously collapsed broker row cannot restore the
        # erroneous late interval. A separate serious fact is not merged.
        severe = {**self.event("2026-11-25", "2026-12-08", "severe-10d"),
                  "symbol": "002148", "announcementDate": "2026-11-25"}
        result = self.service._collapse_by_stock([broker, zts, severe], "2026-12-03")
        self.assertEqual({x["riskTone"] for x in result}, {"ordinary", "severe-10d"})

    def test_ordinary_newer_notice_still_supersedes_prior_overlapping_period(self):
        older = {**self.event("2026-11-25", "2026-12-08"), "sourceType": "zts-risk-alert"}
        newer = {**self.event("2026-11-27", "2026-12-10"), "announcementDate": "2026-11-26"}
        result = self.service._collapse_by_stock([older, newer], "2026-12-03")
        self.assertEqual(result[0]["monitorEndDate"], "2026-12-10")

    def test_same_day_period_selection_accepts_mixed_persisted_date_formats(self):
        broker = self.event("2026-11-26", "2026-12-09")
        broker.update(symbol="002148", announcementDate="20261125", sourceId="broker")
        zts = {**broker, "sourceId": "zts", "sourceType": "zts-risk-alert",
               "announcementDate": "2026-11-25", "monitorStartDate": "2026-11-25",
               "monitorEndDate": "2026-12-08"}
        # The legacy row can use either accepted date representation. Do not
        # mutate it: it may still be part of an authorized immutable read.
        from copy import deepcopy
        for compact in (broker, zts):
            rows = deepcopy([broker, zts])
            row = rows[0 if compact is broker else 1]
            for key in ("announcementDate", "monitorStartDate", "monitorEndDate"):
                row[key] = row[key].replace("-", "")
            for ordered in (rows, rows[::-1]):
                before = deepcopy(ordered)
                result = self.service._collapse_by_stock(ordered, "2026-12-03")
                self.assertEqual(len(result), 1)
                self.assertEqual(result[0]["sourceId"], "zts")
                self.assertEqual(result[0]["monitorEndDate"].replace("-", ""), "20261208")
                self.assertEqual(ordered, before)

    def test_newer_period_supersedes_legacy_compact_date_without_duplicate(self):
        older = self.event("20261125", "20261208")
        newer = self.event("2026-11-27", "2026-12-10")
        newer["announcementDate"] = "2026-11-26"
        result = self.service._collapse_by_stock([older, newer], "2026-12-03")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["sourceId"], newer["sourceId"])

    def test_expiry_and_natural_countdown_accept_both_date_formats(self):
        for end in ("2026-12-08", "20261208"):
            for today in ("2026-12-03", "20261203"):
                self.assertEqual(self.service._remaining_natural_days(end, today), 5)
                self.assertFalse(self.service._is_expired(end, today))
            self.assertFalse(self.service._is_expired(end, "20261208"))
            self.assertTrue(self.service._is_expired(end, "2026-12-09"))

    def test_pdf_attachment_cannot_replace_selected_regulatory_source_identity(self):
        zts = self.event("2026-11-25", "2026-12-08")
        zts.update(sourceId="zts-regulation", sourceType="zts-risk-alert",
                   source="中泰证券", sourceUrl="https://www.zts.com.cn/news/business/announce?articleId=68526")
        issuer = {**zts, "sourceId": "issuer-evidence", "sourceType": "issuer-disclosure",
                  "source": "巨潮资讯", "title": "股票交易异常波动公告",
                  "sourceUrl": "https://static.cninfo.com.cn/notice.PDF"}
        result = self.service._collapse_by_stock([zts, issuer], "2026-12-03")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["sourceId"], zts["sourceId"])
        self.assertEqual(result[0]["sourceType"], zts["sourceType"])
        self.assertEqual(result[0]["sourceUrl"], zts["sourceUrl"])
        self.assertEqual(self.service._trusted_pdf_url(result[0]), issuer["sourceUrl"])

    def test_fantuo_expiry_is_applied_when_reading_same_snapshot_across_midnight(self):
        event = self.event("2026-10-23", "2026-11-06", "severe-10d")
        event.update(symbol="301313", name="凡拓数创", monitorStartDate="2026-10-26")
        self.service.repository.active_snapshot = lambda: {
            "snapshotDate": "20261106", "updatedAt": "2026-11-06 18:00", "items": [event]}
        self.service.repository.states = lambda: {"last_status": "success"}
        self.service._clock = lambda: datetime(2026, 11, 6, 23, 59, 59, tzinfo=SHANGHAI_TZ)
        current = self.service.read("current", "all")["items"]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["days"], 0)
        self.service._clock = lambda: datetime(2026, 11, 7, 0, 0, tzinfo=SHANGHAI_TZ)
        self.assertEqual(self.service.read("current", "all")["items"], [])

    def test_health_count_matches_current_active_items(self):
        today = datetime.now(SHANGHAI_TZ).strftime("%Y-%m-%d")
        yesterday = (datetime.now(SHANGHAI_TZ) - timedelta(days=1)).strftime("%Y-%m-%d")
        self.service.repository.active_snapshot = lambda: {
            "snapshotDate": today,
            "updatedAt": datetime.now(SHANGHAI_TZ).isoformat(timespec="minutes"),
            "items": [{"monitorEndDate": yesterday}, {"monitorEndDate": today}],
        }
        self.service.repository.states = lambda: {}
        health = self.service.health_stats(today_is_trade_day=True)
        self.assertEqual(health["itemCount"], 1)

    def test_same_type_overlapping_period_uses_latest_record_but_different_types_remain_separate(self):
        risk_first = self.event("2026-09-23", "2026-10-14", "ordinary")
        risk_renewal = self.event("2026-10-10", "2026-10-31", "ordinary")
        severe = self.event("2026-09-23", "2026-10-14", "severe-10d")

        result = self.service._collapse_by_stock([risk_first, risk_renewal, severe], "2026-10-10")

        self.assertEqual(len(result), 2)
        risk = next(item for item in result if item["riskTone"] == "ordinary")
        severe_result = next(item for item in result if item["riskTone"] == "severe-10d")
        self.assertEqual(risk["monitorStartDate"], "2026-10-10")
        self.assertEqual(risk["monitorEndDate"], "2026-10-31")
        self.assertEqual(severe_result["monitorEndDate"], "2026-10-14")

    def test_xinhua_severe_notice_and_ordinary_risk_prompt_coexist(self):
        severe = self.event("2026-10-10", "2026-10-23", "severe-10d")
        severe.update({"symbol": "600825", "name": "新华传媒", "monitorType": "10日严重异动"})
        risk = self.event("2026-10-16", "2026-10-29", "ordinary")
        risk.update({"symbol": "600825", "name": "新华传媒", "monitorType": "风险提示"})

        result = self.service._collapse_by_stock([severe, risk], "2026-10-17")

        self.assertEqual({item["riskTone"] for item in result}, {"severe-10d", "ordinary"})
        self.assertEqual({item["monitorType"] for item in result}, {"10日严重异动", "风险提示"})

    def test_same_day_ordinary_prompt_is_attached_to_severe_fact(self):
        """同日风险转述不重复生成监管卡片，但保留来源审计信息。"""
        severe = self.event("2026-10-08", "2026-10-21", "severe-10d")
        severe.update({
            "symbol": "688137", "name": "近岸蛋白", "monitorType": "10日严重异动",
            "sourceUrl": "https://wap.18.cn/article/detail/818/3603",
        })
        risk = self.event("2026-10-08", "2026-10-21", "ordinary")
        risk.update({
            "symbol": "688137", "name": "近岸蛋白", "monitorType": "风险提示",
            "sourceType": "zts-risk-alert",
            "sourceUrl": "https://www.zts.com.cn/news/business/announce?articleId=68029",
            "sourceRelation": "severe-supporting",
        })

        result = self.service._collapse_by_stock([severe, risk], "2026-10-18")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["riskTone"], "severe-10d")
        self.assertIn("https://www.zts.com.cn/news/business/announce?articleId=68029", result[0]["supportingSourceUrls"])
        self.assertEqual(result[0]["supportingFacts"][0]["riskTone"], "ordinary")

    def test_same_day_independent_risk_prompt_is_not_merged(self):
        severe = self.event("2026-10-08", "2026-10-21", "severe-10d")
        severe.update({"symbol": "688137", "name": "近岸蛋白", "monitorType": "10日严重异动"})
        risk = self.event("2026-10-08", "2026-10-21", "ordinary")
        risk.update({
            "symbol": "688137", "name": "近岸蛋白", "monitorType": "风险提示",
            "sourceRelation": "ordinary-independent",
        })

        result = self.service._collapse_by_stock([severe, risk], "2026-10-18")

        self.assertEqual({item["riskTone"] for item in result}, {"severe-10d", "ordinary"})

    def test_risk_prompt_relation_uses_body_not_same_date(self):
        self.assertEqual(
            self.service._risk_prompt_relation(
                "关于“近岸蛋白”（688137）的交易风险提示",
                "近期竞价交易出现上海证券交易所交易规则规定的严重异常波动情形。",
                "ordinary",
            ),
            "severe-supporting",
        )
        self.assertEqual(
            self.service._risk_prompt_relation(
                "关于新华传媒（600825）的交易风险提示",
                "交易所将对上述证券上的异常交易行为进行进一步从严认定。",
                "ordinary",
            ),
            "ordinary-independent",
        )
        self.assertEqual(
            self.service._risk_prompt_relation("进入退市整理期的风险警示", "", "delisting-warning"),
            "delisting-independent",
        )

    def test_reset_requires_official_body_evidence_and_authorized_source(self):
        body = "公司股票连续10个交易日内涨幅偏离值累计达到100%，构成严重异常波动。"
        evidence = self.service._reset_evidence(
            "股票交易严重异常波动公告", body, "600825", "severe-10d", "issuer-disclosure",
            "https://static.cninfo.com.cn/x.PDF",
        )
        self.assertEqual(evidence["code"], "official_severe_abnormality_body")
        self.assertIsNone(self.service._reset_evidence(
            "股票交易严重异常波动公告", body, "600825", "severe-10d", "broker-risk-alert"
        ))
        self.assertIsNone(self.service._reset_evidence(
            "股票交易严重异常波动公告", body, "600825", "severe-10d", "issuer-disclosure",
            "https://example.com/not-an-official-disclosure.pdf",
        ))
        self.assertIsNone(self.service._reset_evidence(
            "股票交易严重异常波动公告", "连续10个交易日涨幅偏离值累计达到100%", "600825", "severe-10d", "issuer-disclosure"
        ))

    def test_pdf_cache_supports_ordinary_abnormality_and_delisting_not_generic_risk_prompt(self):
        self.service.pdf_dir = Path(self.temp_dir.name) / "pdfs"
        today = "2026-10-29"
        self.service._clock = lambda: datetime(2026, 10, 29, 12, tzinfo=SHANGHAI_TZ)
        ordinary = {
            "monitorKey": "ordinary-key", "riskTone": "ordinary", "sourceType": "issuer-disclosure",
            "title": "股票交易异常波动公告", "sourceUrl": "https://static.cninfo.com.cn/ordinary.pdf",
            "monitorEndDate": "2026-11-05",
        }
        delisting = {
            "monitorKey": "delisting-key", "riskTone": "delisting-warning", "sourceType": "zts-risk-alert",
            "title": "进入退市整理期的风险警示", "sourceUrl": "https://static.cninfo.com.cn/delisting.pdf",
            "monitorEndDate": "2026-11-05",
        }
        generic_risk = {
            "monitorKey": "risk-key", "riskTone": "ordinary", "sourceType": "issuer-disclosure",
            "title": "股票交易风险提示公告", "sourceUrl": "https://static.cninfo.com.cn/risk.pdf",
            "monitorEndDate": "2026-11-05",
        }
        self.service.repository.active_snapshot = lambda: {"items": [ordinary, delisting, generic_risk]}
        with patch("server.services.monitor_service.urlopen", side_effect=lambda *_args, **_kwargs: BytesIO(b"%PDF-1.7 test")) as fetch:
            self.service._cache_active_pdfs([ordinary, delisting, generic_risk], today)

        self.assertEqual(fetch.call_count, 2)
        self.assertIsNotNone(self.service.announcement_pdf_path("ordinary-key"))
        self.assertIsNotNone(self.service.announcement_pdf_path("delisting-key"))
        self.assertIsNone(self.service.announcement_pdf_path("risk-key"))
        self.assertTrue(self.service._pdf_path("ordinary-key").read_bytes().startswith(b"%PDF"))

    def test_pdf_is_lazily_fetched_when_request_hits_an_uncached_instance(self):
        self.service.pdf_dir = Path(self.temp_dir.name) / "instance-b-pdfs"
        self.service._clock = lambda: datetime(2026, 10, 29, 12, tzinfo=SHANGHAI_TZ)
        item = {
            "monitorKey": "ordinary-key", "riskTone": "ordinary", "sourceType": "issuer-disclosure",
            "title": "股票交易异常波动公告", "sourceUrl": "https://static.cninfo.com.cn/ordinary.pdf",
            "monitorEndDate": "2026-11-05",
        }
        self.service.repository.active_snapshot = lambda: {"items": [item]}
        with patch("server.services.monitor_service.urlopen", return_value=BytesIO(b"%PDF-1.7 uncached-instance")) as fetch:
            path = self.service.announcement_pdf_path("ordinary-key", fetch_if_missing=True)

        self.assertIsNotNone(path)
        self.assertTrue(path.read_bytes().startswith(b"%PDF"))
        fetch.assert_called_once()

    def test_pdf_list_availability_does_not_eagerly_download(self):
        self.service.pdf_dir = Path(self.temp_dir.name) / "instance-b-pdfs"
        self.service._clock = lambda: datetime(2026, 10, 29, 12, tzinfo=SHANGHAI_TZ)
        item = {
            "monitorKey": "ordinary-key", "riskTone": "ordinary", "sourceType": "issuer-disclosure",
            "title": "股票交易异常波动公告", "sourceUrl": "https://static.cninfo.com.cn/ordinary.pdf",
            "monitorEndDate": "2026-11-05", "monitorStartDate": "2026-10-28",
            "symbol": "600825", "name": "新华传媒", "monitorStart": "10-28", "monitorEnd": "11-05",
        }
        self.service.repository.active_snapshot = lambda: {"items": [item], "updatedAt": "2026-10-29"}
        with patch("server.services.monitor_service.urlopen") as fetch:
            result = self.service.read("current", "all")

        self.assertTrue(result["items"][0]["pdfAvailable"])
        self.assertFalse(result["items"][0]["pdfCached"])
        fetch.assert_not_called()

    def test_signed_pdf_token_allows_another_instance_without_its_local_snapshot(self):
        secret = "x" * 40
        self.service.pdf_dir = Path(self.temp_dir.name) / "instance-a-pdfs"
        self.service._clock = lambda: datetime(2026, 10, 29, 12, tzinfo=SHANGHAI_TZ)
        item = {
            "monitorKey": "ordinary-key", "riskTone": "ordinary", "sourceType": "issuer-disclosure",
            "title": "股票交易异常波动公告", "sourceUrl": "https://static.cninfo.com.cn/ordinary.pdf",
            "monitorEndDate": "2026-11-05",
        }
        self.service.repository.active_snapshot = lambda: {"items": [item]}
        other_instance = OfficialMonitorService(client=object(), announcements=object())
        other_instance.pdf_dir = Path(self.temp_dir.name) / "instance-b-pdfs"
        other_instance._clock = lambda: datetime(2026, 10, 29, 12, tzinfo=SHANGHAI_TZ)
        other_instance.repository.active_snapshot = lambda: None
        try:
            with patch.dict(os.environ, {"MONITOR_PDF_TOKEN_SECRET": secret}):
                token = self.service.create_pdf_token(item)
                with patch("server.services.monitor_service.urlopen", return_value=BytesIO(b"%PDF-1.7 token-fetch")) as fetch:
                    path = other_instance.announcement_pdf_path_from_token(token)
                self.assertIsNotNone(path)
                self.assertTrue(path.read_bytes().startswith(b"%PDF"))
                fetch.assert_called_once()
                self.assertIsNone(other_instance.announcement_pdf_path_from_token(token + "x"))
        finally:
            other_instance.close()

    def test_pdf_cache_removes_files_after_monitor_period_ends(self):
        self.service.pdf_dir = Path(self.temp_dir.name) / "pdfs"
        self.service.pdf_dir.mkdir()
        self.service._clock = lambda: datetime(2026, 10, 29, 12, tzinfo=SHANGHAI_TZ)
        expired = {
            "monitorKey": "expired-key", "riskTone": "delisting-warning", "sourceType": "zts-risk-alert",
            "title": "退市整理公告", "sourceUrl": "https://static.cninfo.com.cn/expired.pdf",
            "monitorEndDate": "2026-10-28",
        }
        expired_path = self.service._pdf_path("expired-key")
        expired_path.write_bytes(b"%PDF-old")
        self.service.repository.active_snapshot = lambda: {"items": [expired]}

        self.service._cache_active_pdfs([expired], "2026-10-29")

        self.assertFalse(expired_path.exists())
        self.assertIsNone(self.service.announcement_pdf_path("expired-key"))

    def test_collapse_preserves_pdf_links_only_for_supported_notice_types(self):
        items = [
            {
                "sourceId": "ordinary-primary", "symbol": "600825", "announcementDate": "2026-10-29",
                "monitorStartDate": "2026-10-29", "monitorEndDate": "2026-11-12",
                "riskTone": "ordinary", "sourceType": "broker-risk-alert",
                "title": "股票交易异常波动风险提示", "sourceUrl": "", "sourcePriority": 1,
            },
            {
                "sourceId": "ordinary", "symbol": "600825", "announcementDate": "2026-10-29",
                "monitorStartDate": "2026-10-29", "monitorEndDate": "2026-11-12",
                "riskTone": "ordinary", "sourceType": "issuer-disclosure",
                "title": "股票交易异常波动公告", "sourceUrl": "https://static.cninfo.com.cn/ordinary.pdf",
                "sourcePriority": 2,
            },
            {
                "sourceId": "delisting", "symbol": "002731", "announcementDate": "2026-10-29",
                "monitorStartDate": "2026-10-29", "monitorEndDate": "2026-11-12",
                "riskTone": "delisting-warning", "sourceType": "zts-risk-alert",
                "title": "进入退市整理期公告", "sourceUrl": "https://static.cninfo.com.cn/delisting.pdf",
            },
            {
                "sourceId": "risk", "symbol": "600826", "announcementDate": "2026-10-29",
                "monitorStartDate": "2026-10-29", "monitorEndDate": "2026-11-12",
                "riskTone": "ordinary", "sourceType": "issuer-disclosure",
                "title": "股票交易风险提示公告", "sourceUrl": "https://static.cninfo.com.cn/risk.pdf",
            },
        ]

        collapsed = self.service._collapse_by_stock(items, "2026-10-29")
        by_symbol = {item["symbol"]: item for item in collapsed}

        self.assertEqual(by_symbol["600825"]["sourceId"], "ordinary-primary")
        self.assertEqual(by_symbol["600825"]["sourceType"], "broker-risk-alert")
        self.assertEqual(self.service._trusted_pdf_url(by_symbol["600825"]), "https://static.cninfo.com.cn/ordinary.pdf")
        self.assertEqual(by_symbol["002731"]["sourceUrl"], "https://static.cninfo.com.cn/delisting.pdf")
        self.assertEqual(by_symbol["600826"]["sourceUrl"], "")

    def test_ordinary_rule_reset_requires_official_three_day_threshold_body(self):
        evidence = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告",
            "截至10月20日连续3个交易日收盘价格涨跌幅偏离值累计达到20%。",
            "600825", "issuer-disclosure", "https://static.cninfo.com.cn/ordinary.pdf",
        )
        self.assertEqual(evidence["code"], "official_ordinary_abnormality_body")
        self.assertIsNone(self.service._ordinary_reset_evidence(
            "股票交易风险提示公告", "连续3个交易日累计上涨20%", "600825",
            "issuer-disclosure", "https://static.cninfo.com.cn/risk.pdf",
        ))
        self.assertIsNone(self.service._ordinary_reset_evidence(
            "关于股票交易异常波动的风险提示公告",
            "截至10月20日连续3个交易日收盘价格涨幅偏离值累计达到30%。",
            "600825", "issuer-disclosure", "https://static.cninfo.com.cn/risk-with-history.pdf",
        ))
        self.assertIsNone(self.service._ordinary_reset_evidence(
            "股票交易异常波动公告", "连续3个交易日偏离值累计达到20%", "600825",
            "broker-risk-alert", "https://static.cninfo.com.cn/broker.pdf",
        ))

    def test_ordinary_rule_reset_accepts_official_two_day_threshold_body(self):
        evidence = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告",
            "截至10月14日连续两个交易日收盘价格涨幅偏离值累计达到21.69%。",
            "000530", "issuer-disclosure", "https://static.cninfo.com.cn/ordinary-two-day.pdf",
        )
        self.assertIsNotNone(evidence)
        self.assertIn("连续2个交易日异常波动", evidence["signals"])

    def test_ordinary_rule_reset_accepts_exceeds_wording(self):
        evidence = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告",
            "截至10月14日连续两个交易日收盘价格涨幅偏离值累计超过20%。",
            "000530", "issuer-disclosure", "https://static.cninfo.com.cn/ordinary-exceeds.pdf",
        )
        self.assertIsNotNone(evidence)

    def test_one_announcement_can_confirm_ordinary_and_severe_facts(self):
        title = "股票交易异常波动公告"
        body = (
            "截至2026年10月23日连续3个交易日收盘价格涨幅偏离值累计超过31.2%。"
            "公司股票连续9个交易日涨幅偏离值累计达到120%，构成严重异常波动。"
        )
        ordinary = self.service._ordinary_reset_evidence(
            title, body, "301313", "issuer-disclosure", "https://static.cninfo.com.cn/mixed.pdf",
        )
        monitor_type, risk_tone = self.service._classify_monitor_text(title, body, "301313")

        self.assertIsNotNone(ordinary)
        self.assertTrue(ordinary["countsForSameDirection"])
        self.assertEqual(self.service._ordinary_event_direction(body), "up")
        self.assertEqual(risk_tone, "severe-10d")

    def test_ambiguous_rise_and_fall_wording_does_not_infer_event_direction(self):
        self.assertEqual(self.service._ordinary_event_direction("涨跌幅偏离值累计达到20%"), "")

    def test_ordinary_event_direction_is_only_counted_when_explicit_in_notice(self):
        self.assertEqual(
            self.service._ordinary_event_direction("连续三个交易日收盘价格涨幅偏离值累计超过20%"),
            "up",
        )
        self.assertEqual(
            self.service._ordinary_event_direction("连续三个交易日收盘价格跌幅偏离值累计超过20%"),
            "down",
        )
        self.assertEqual(self.service._ordinary_event_direction("连续三个交易日换手率异常"), "")

    def test_ordinary_reset_evidence_marks_turnover_notice_non_counting(self):
        evidence = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告",
            "连续3个交易日内，日均换手率与前5个交易日的日均换手率相比达到31.4倍，累计换手率达到20.6%。",
            "600001", "issuer-disclosure", "https://static.cninfo.com.cn/turnover.pdf",
        )
        self.assertFalse(evidence["countsForSameDirection"])

    def test_main_board_turnover_rule_accepts_actual_values_above_threshold(self):
        evidence = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告",
            "连续3个交易日内，日均换手率与前5个交易日的日均换手率相比达到31.4倍，累积换手率达到20.6%。",
            "600825", "issuer-disclosure", "https://static.cninfo.com.cn/turnover.pdf",
        )
        self.assertIsNotNone(evidence)
        below_threshold = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告",
            "连续3个交易日内，日均换手率与前5个交易日的日均换手率相比达到31.4倍，累积换手率达到19.9%。",
            "600825", "issuer-disclosure", "https://static.cninfo.com.cn/turnover-low.pdf",
        )
        self.assertIsNone(below_threshold)

    def test_delisting_period_description_survives_snapshot_collapse(self):
        event = self.event("2026-09-23", "2026-10-27", "delisting-warning")
        event.update({
            "name": "*ST元道", "monitorStartDate": "2026-09-30", "monitorEndDate": "2026-10-27",
            "daysTotal": 15, "monitorType": "退市倒计时", "monitorPeriod": "退市整理期至 2026-10-27",
        })

        result = self.service._collapse_by_stock([event], "2026-10-17")

        self.assertEqual(result[0]["monitorPeriod"], "退市整理期至 2026-10-27")

    def test_same_day_broker_primary_keeps_official_body_reset_confirmation(self):
        broker = self.event("2026-10-08", "2026-10-22", "severe-10d")
        broker.update({"sourceType": "broker-risk-alert", "sourcePriority": 1})
        issuer = self.event("2026-10-08", "2026-10-22", "severe-10d")
        issuer.update({
            "sourceType": "issuer-disclosure", "sourcePriority": 2,
            "ruleResetConfirmed": True, "ruleResetDate": "20261009",
            "monitorDates": ["2026-10-09", "2026-10-12"],
        })

        result = self.service._collapse_by_stock([broker, issuer], "2026-10-17")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["sourceType"], "broker-risk-alert")
        self.assertTrue(result[0]["ruleResetConfirmed"])
        self.assertEqual(result[0]["ruleResetDate"], "20261009")

    def test_broker_prompt_linked_to_same_official_severe_notice_cannot_extend_monitor_period(self):
        issuer = self.event("2026-10-23", "2026-11-06", "severe-10d")
        issuer.update({
            "sourceId": "official-fantuo-20261023", "symbol": "301313", "name": "凡拓数创",
            "sourceType": "issuer-disclosure", "sourcePriority": 2,
            "announcementDate": "2026-10-23", "monitorStartDate": "2026-10-26",
            "monitorEndDate": "2026-11-06", "monitorDates": ["2026-10-26", "2026-10-27", "2026-11-06"],
            "ruleResetConfirmed": True, "ruleResetDate": "20261026",
        })
        broker = self.event("2026-10-27", "2026-11-09", "severe-10d")
        broker.update({
            "sourceId": "broker-prompt-20261026", "symbol": "301313", "name": "凡拓数创",
            "sourceType": "broker-risk-alert", "sourcePriority": 1,
            "announcementDate": "2026-10-26", "monitorStartDate": "2026-10-27",
            "monitorEndDate": "2026-11-09",
            "pdfEvidence": {"sourceId": "official-fantuo-20261023"},
        })

        result = self.service._collapse_by_stock([broker, issuer], "2026-11-02")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["sourceId"], "official-fantuo-20261023")
        self.assertEqual(result[0]["monitorStartDate"], "2026-10-26")
        self.assertEqual(result[0]["monitorEndDate"], "2026-11-06")
        self.assertIn(broker["sourceUrl"], result[0]["supportingSourceUrls"])

    def test_refresh_fresh_broker_row_cannot_override_official_period_in_ledger(self):
        official_url = "https://static.cninfo.com.cn/finalpage/2026-10-23/1225621200.PDF"
        issuer = self.event("2026-10-23", "2026-11-06", "severe-10d")
        issuer.update({
            "sourceId": hashlib.sha256(official_url.encode()).hexdigest()[:24],
            "symbol": "301313", "name": "凡拓数创", "sourceUrl": official_url,
            "sourceType": "issuer-disclosure", "sourcePriority": 2,
            "announcementDate": "2026-10-23", "monitorStartDate": "2026-10-26",
            "monitorEndDate": "2026-11-06", "ruleResetDate": "20261026",
            "monitorDates": ["2026-10-26", "2026-10-27", "2026-11-06"],
            "ruleResetConfirmed": True,
            "resetEvidence": {"code": "official_severe_abnormality_body"},
        })
        broker_url = "https://wap.18.cn/article/detail/818/3637"
        previous = self.event("2026-10-27", "2026-11-09", "severe-10d")
        previous.update({
            "sourceId": hashlib.sha256(broker_url.encode()).hexdigest()[:24],
            "symbol": "301313", "name": "凡拓数创", "sourceUrl": broker_url,
            "sourceType": "broker-risk-alert", "sourcePriority": 1,
            "announcementDate": "2026-10-26", "pdfEvidence": dict(issuer),
        })
        snapshot = {
            "snapshotId": "old-wrong-period", "snapshotDate": "2026-11-02",
            "updatedAt": "2026-11-02 11:00", "startedAt": "2026-11-02 10:59",
            "items": [previous], "resetFacts": [issuer],
            "dataQuality": {"announcementStatus": "source-specific"},
        }
        self.service.repository.publish(snapshot, [], "old-wrong-period")
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": True, "items": [{
            "title": "关于凡拓数创的风险提示", "stockCode": "301313", "stockName": "凡拓数创",
            "date": "2026-10-26", "url": broker_url, "source": "18.cn",
            "sourceType": "broker-risk-alert", "sourceRole": "broker_primary",
            "sourcePriority": 1, "sourceLabel": "18.cn 主源",
            "body": "公司股票连续10个交易日涨幅偏离值累计达到100%，属于严重异常波动。",
        }]}
        announcements.query_zts_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_market.return_value = {"available": True, "partial": False, "items": []}
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 11, 2, 12, tzinfo=SHANGHAI_TZ)
        self.service._cache_active_pdfs = lambda *_: None

        self.assertNotIn("error", self.service.refresh())
        current = self.service.repository.active_snapshot()["items"]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["sourceId"], issuer["sourceId"])
        self.assertEqual(current[0]["monitorStartDate"].replace("-", ""), "20261026")
        self.assertEqual(current[0]["monitorEndDate"].replace("-", ""), "20261106")
        self.assertTrue(current[0]["ruleResetConfirmed"])
        self.assertIn(broker_url, current[0]["supportingSourceUrls"])

    def test_reference_stocks_have_the_attachment_periods(self):
        dates = [
            (date(2026, 9, 1) + timedelta(days=index)).strftime("%Y-%m-%d")
            for index in range(60)
            if (date(2026, 9, 1) + timedelta(days=index)).weekday() < 5
            and not date(2026, 9, 1) + timedelta(days=index) in {
                date(2026, 9, 25),
                *{date(2026, 10, day) for day in range(1, 8)},
            }
        ]
        self.service._trade_dates = lambda source_date, days: dates
        periods = {
            "五洲医疗": self.service._monitor_period("2026-09-22", "broker-risk-alert"),
            "闽东电力": self.service._monitor_period("2026-09-22", "broker-risk-alert"),
            "天普股份": self.service._monitor_period("2026-09-23", "broker-risk-alert"),
        }
        self.assertEqual(periods["五洲医疗"], ("2026-09-23", "2026-10-14"))
        self.assertEqual(periods["闽东电力"], ("2026-09-23", "2026-10-14"))
        self.assertEqual(periods["天普股份"], ("2026-09-24", "2026-10-15"))

    def test_remaining_days_use_frozen_trade_dates(self):
        dates = ["2026-09-28", "2026-09-29", "2026-09-30", "2026-10-08"]
        self.assertEqual(self.service._remaining_trading_days(dates, "2026-09-28"), 4)
        self.assertEqual(self.service._remaining_trading_days(dates, "2026-09-29"), 3)
        self.assertEqual(self.service._remaining_trading_days(dates, "2026-10-01"), 1)

    def test_broker_page_noise_does_not_upgrade_risk_prompt(self):
        noisy_page = "交易所将对以上证券的异常交易行为进行从严认定；页面脚本中的100%不是异动规则。"
        self.assertEqual(OfficialMonitorService._broker_monitor_type("关于股票交易风险提示的公告", noisy_page), ("风险提示", "ordinary"))
        self.assertEqual(OfficialMonitorService._broker_monitor_type("关于股票交易严重异常波动的风险提示", "严重异常波动，但未披露10日或30日阈值"), ("", ""))

    def test_issuer_ordinary_risk_prompt_is_not_a_monitor_record(self):
        self.assertEqual(OfficialMonitorService._monitor_type("股票交易异常波动风险提示公告", "公司基本面未发生重大变化"), ("", ""))
        self.assertEqual(OfficialMonitorService._monitor_type("股票交易严重异常波动公告", "严重异常波动，但未披露10日或30日阈值"), ("", ""))
        self.assertEqual(OfficialMonitorService._monitor_type("股票交易严重异常波动公告", "连续10个交易日涨幅偏离值累计达到100%"), ("10日严重异动", "severe-10d"))
        self.assertEqual(OfficialMonitorService._monitor_type("股票交易异常波动公告", "连续30个交易日涨幅偏离值累计达到200%"), ("30日严重异动", "severe-30d"))

    def test_issuer_repurchase_risk_prompt_without_exchange_wording_is_ignored(self):
        title = "关于股票交易停牌核查结果、股票交易风险提示暨复牌的公告"
        body = "公司股票将于2026年10月16日开市起复牌，敬请投资者关注交易风险。"
        self.assertEqual(OfficialMonitorService._issuer_monitor_type(title, body), ("", ""))

    def test_issuer_risk_prompt_requires_exchange_strict_wording(self):
        self.assertEqual(
            OfficialMonitorService._issuer_monitor_type(
                "关于股票交易风险提示的公告",
                "交易所将对以上证券的异常交易行为进行进一步从严认定。",
            ),
            ("风险提示", "ordinary"),
        )
        self.assertEqual(
            OfficialMonitorService._zts_monitor_type(
                "关于新华传媒（600825）的交易风险提示",
                "上交所将对上述证券上的异常交易行为进行进一步从严认定。",
                "ordinary",
            ),
            ("风险提示", "ordinary"),
        )
        for title, body in (
            (
                "关于“五洲医疗”（301234）的交易风险提示",
                "深交所将“五洲医疗”（301234）列为重点监控证券，对上述证券的异常交易行为进行从严认定。",
            ),
            (
                "关于“善水科技”（301190）的交易风险提示",
                "深交所将“善水科技”（301190）列为重点监控证券，对上述证券的异常交易行为进行从严认定。",
            ),
        ):
            self.assertEqual(OfficialMonitorService._zts_monitor_type(title, body, "ordinary"), ("风险提示", "ordinary"))
        self.assertEqual(
            OfficialMonitorService._zts_monitor_type("关于天普股份（605255）的交易风险提示", "请注意二级市场交易风险。", "ordinary"),
            ("", ""),
        )

    def test_zts_risk_labels_are_separate(self):
        self.assertEqual(
            OfficialMonitorService._zts_monitor_type(
                "关于某股票(600000)交易风险提示",
                "交易所将对以上证券的异常交易行为进行进一步从严认定。",
            ),
            ("风险提示", "ordinary"),
        )
        self.assertEqual(
            OfficialMonitorService._zts_monitor_type("关于“某股票”(600000)进入退市整理期的风险警示", "", "delisting-warning"),
            ("退市倒计时", "delisting-warning"),
        )

    def test_delisting_countdown_uses_entry_and_last_trading_dates_from_article(self):
        body = (
            "该股票将自2026年9月30日起进入退市整理期，退市整理期为15个交易日，"
            "预计最后交易日期为2026年10月27日。"
        )
        self.assertEqual(
            OfficialMonitorService._delisting_dates_from_body(body),
            ("2026-09-30", "2026-10-27"),
        )
        calendar = [
            "2026-09-30", "2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13",
            "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-19", "2026-10-20",
            "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27",
        ]
        self.service._trade_dates = lambda _source_date, _days: calendar
        dates, start, end = self.service._delisting_period_dates(body, "2026-09-23", "301139")
        self.assertEqual((start, end), ("2026-09-30", "2026-10-27"))
        self.assertEqual(len(dates), 15)

    def test_zts_source_fetches_transaction_and_delisting_alerts(self):
        service = AnnouncementService()
        responses = {
            "/article/getArticleList": {
                "rows": [
                    {"id": 1, "title": "关于“新华传媒”（600825）的交易风险提示", "publishTime": "2026-10-16 09:00:00"},
                    {"id": 2, "title": "关于“*ST元道”(301139)进入退市整理期的风险警示", "publishTime": "2026-09-23 08:46:52"},
                ]
            },
            "/article/getArticleDetail": {
                "data": {"id": 1, "title": "关于“新华传媒”（600825）的交易风险提示", "publishTime": "2026-10-16 09:00:00", "content": "交易风险"}
            },
        }
        def request(path, params):
            if params.get("id") == 2:
                return {"data": {"id": 2, "title": "关于“*ST元道”(301139)进入退市整理期的风险警示", "publishTime": "2026-09-23 08:46:52", "content": "自2026年9月30日起进入退市整理期，预计最后交易日期为2026年10月27日。"}}
            return responses[path]
        service._zts_request = request
        result = service.query_zts_risk_alerts("2026-09-01", "2026-10-17")
        self.assertTrue(result["available"])
        self.assertEqual([item["riskToneHint"] for item in result["items"]], ["ordinary", "delisting-warning"])

    def test_monitor_read_adds_standard_ts_code_for_stock_detail_navigation(self):
        snapshot = {"snapshotId": "x", "snapshotDate": "2026-10-17", "updatedAt": "2026-10-17 00:00", "items": [{
            "monitorKey": "x", "symbol": "600825", "name": "新华传媒", "monitorEndDate": "2099-10-29",
            "riskTone": "ordinary", "monitorDates": [], "monitorType": "风险提示",
        }], "dataQuality": {}}
        self.service.repository.active_snapshot = lambda: snapshot
        result = self.service.read("current", "all")
        self.assertEqual(result["items"][0]["ts_code"], "600825.SH")

    def test_api_keeps_all_current_facts_and_leaves_noise_filtering_to_client(self):
        snapshot = {"snapshotId": "x", "snapshotDate": "2026-10-17", "updatedAt": "2026-10-17 00:00", "dataQuality": {}, "items": [
            {"monitorKey": "risk", "symbol": "002731", "name": "*ST萃华", "monitorEndDate": "2099-01-01", "riskTone": "ordinary", "monitorType": "风险提示"},
            {"monitorKey": "severe", "symbol": "002731", "name": "*ST萃华", "monitorEndDate": "2099-01-01", "riskTone": "severe-10d", "monitorType": "10日严重异动"},
            {"monitorKey": "delisting", "symbol": "002731", "name": "*ST萃华", "monitorEndDate": "2099-01-01", "riskTone": "delisting-warning", "monitorType": "退市整理风险警示"},
        ]}
        self.service.repository.active_snapshot = lambda: snapshot
        all_items = self.service.read("current", "all")["items"]
        delisting_items = self.service.read("current", "delisting")["items"]
        risk_items = self.service.read("current", "risk")["items"]
        severe_items = self.service.read("current", "severe")["items"]
        self.assertEqual([item["monitorKey"] for item in all_items], ["risk", "severe", "delisting"])
        self.assertEqual([item["monitorKey"] for item in delisting_items], ["delisting"])
        self.assertEqual([item["monitorKey"] for item in risk_items], ["risk"])
        self.assertEqual([item["monitorKey"] for item in severe_items], ["severe"])

    def test_ingest_does_not_exclude_noise_stocks_from_regulatory_facts(self):
        self.assertTrue(self.service._is_noise_stock("002731", "*ST萃华"))
        # The predicate is only a UI display rule; these securities remain valid facts.
        event = self.event("2026-10-16", "2026-10-30", "ordinary")
        event.update({"symbol": "002731", "name": "*ST萃华"})
        self.assertEqual(self.service._collapse_by_stock([event], "2026-10-17")[0]["symbol"], "002731")

    def test_bse_negative_severe_deviation_is_monitor_record(self):
        body = "股票连续4个交易日内日收盘价跌幅偏离值累计达到-61.39%，属于股票交易严重异常波动情形。"
        self.assertEqual(OfficialMonitorService._severe_event_direction(body), "down")
        self.assertEqual(
            OfficialMonitorService._classify_monitor_text("股票交易严重异常波动公告", body, "920229"),
            ("10日严重异动", "severe-10d"),
        )
        self.assertEqual(
            OfficialMonitorService._classify_monitor_text(
                "郑州新世纪数码科技股份有限公司股票交易严重异常波动公告",
                "连续4个交易日内日收盘价跌幅偏离值累计达到-61.39%，属于股票交易严重异常波动情形。", "920229"
            ),
            ("10日严重异动", "severe-10d"),
        )

    def test_bse_positive_severe_deviation_with_actual_short_window_is_monitor_record(self):
        body = "股票连续4个交易日内日收盘价涨幅偏离值累计达到105.39%，属于股票交易严重异常波动情形。"
        self.assertEqual(OfficialMonitorService._severe_event_direction(body), "up")
        self.assertEqual(
            OfficialMonitorService._monitor_type("股票交易严重异常波动公告", body),
            ("10日严重异动", "severe-10d"),
        )

    def test_real_issuer_severe_notices_preserve_event_direction(self):
        self.assertEqual(
            OfficialMonitorService._severe_event_direction(
                "连续8个交易日内日收盘价格涨幅偏离值累计达到117.06%，属于严重异常波动。"
            ),
            "up",
        )
        self.assertEqual(
            OfficialMonitorService._severe_event_direction(
                "连续4个交易日内日收盘价跌幅偏离值累计达到-61.39%，属于严重异常波动。"
            ),
            "down",
        )
        self.assertEqual(OfficialMonitorService._severe_event_direction("严重异常波动，未披露方向"), "")

    def test_monitor_rule_version_requires_refresh_after_official_notice_identity_fix(self):
        self.assertEqual("20261213-product-policy-v39", MONITOR_RULE_VERSION)

    def test_zts_risk_period_starts_on_announcement_date(self):
        dates = [
            "2026-10-09", "2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15",
            "2026-10-16", "2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22",
            "2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30",
        ]
        self.service._trade_dates = lambda source_date, days: dates
        self.assertEqual(
            self.service._monitor_period("2026-10-09", "zts-risk-alert", "ordinary"),
            ("2026-10-09", "2026-10-22"),
        )
        self.assertEqual(
            self.service._monitor_period("2026-10-15", "zts-risk-alert", "ordinary"),
            ("2026-10-15", "2026-10-28"),
        )
        self.assertEqual(
            self.service._monitor_period("2026-10-16", "zts-risk-alert", "ordinary"),
            ("2026-10-16", "2026-10-29"),
        )

    def test_broker_alert_requires_security_monitoring_wording(self):
        self.assertFalse(OfficialMonitorService._is_accepted_broker_alert("关于股票交易风险提示的公告", "将视情况从重采取被列为重点监控账户措施"))
        self.assertFalse(OfficialMonitorService._is_accepted_broker_alert("关于股票交易风险提示的公告", "交易所已将证券列为重点监控证券"))
        self.assertTrue(OfficialMonitorService._is_accepted_broker_alert("关于股票交易风险提示的公告", "交易所将对以上证券的异常交易行为进行从严认定"))

    def test_semantic_threshold_variants_are_supported(self):
        self.assertEqual(OfficialMonitorService._monitor_type("风险提示", "10 个交易日内涨幅偏离值累计超过100％以上"), ("10日严重异动", "severe-10d"))
        self.assertEqual(OfficialMonitorService._monitor_type("风险提示", "30个交易日内日收盘价格涨幅偏离值累计达到200.15%"), ("30日严重异动", "severe-30d"))

    def test_bse_announcement_classification_uses_bse_thresholds(self):
        cases = [
            ("连续10个交易日涨幅偏离值累计达到100%", ("", "")),
            ("连续10个交易日涨幅偏离值累计达到150%", ("10日严重异动", "severe-10d")),
            ("连续30个交易日涨幅偏离值累计达到200%", ("", "")),
            ("连续30个交易日涨幅偏离值累计达到300%", ("30日严重异动", "severe-30d")),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                self.assertEqual(
                    OfficialMonitorService._classify_monitor_text(
                        "股票交易严重异常波动公告", body, "920229.BJ"
                    ),
                    expected,
                )

    def test_actual_short_severe_windows_are_supported_for_shanghai_and_shenzhen(self):
        self.assertEqual(
            OfficialMonitorService._monitor_type(
                "关于股票交易风险提示的公告",
                "股票自2026年9月23日至2026年10月8日连续6个交易日收盘价格涨幅偏离值累计超过100%，属于股票交易严重异常波动情形。",
            ),
            ("10日严重异动", "severe-10d"),
        )
        self.assertEqual(
            OfficialMonitorService._monitor_type(
                "关于股票交易风险提示的公告",
                "连续8个交易日内日收盘价格涨幅偏离值累计达到117.06%，属于股票交易严重异常波动的情形。",
            ),
            ("10日严重异动", "severe-10d"),
        )
        self.assertEqual(
            OfficialMonitorService._monitor_type(
                "关于股票交易异常波动的公告",
                "连续3个交易日内收盘价格涨幅偏离值累计超过30%，属于股票交易异常波动。",
            ),
            ("", ""),
        )

    def test_same_direction_count_severe_notice_is_classified(self):
        body = (
            "公司A股股票2026年9月21日至2026年10月9日连续9个交易日涨停，"
            "连续9个交易日内出现4次同向异常波动，根据上海证券交易所交易规则，"
            "属于股票交易严重异常波动的情形。"
        )
        self.assertEqual(
            OfficialMonitorService._classify_monitor_text(
                "股票交易异常波动暨严重异常波动公告", body, "600825"
            ),
            ("同向严重异动", "severe-10d"),
        )
        self.assertEqual(OfficialMonitorService._severe_event_direction(body), "up")
        self.assertEqual(
            OfficialMonitorService._event_end_date("2026-10-10", body),
            "2026-10-09",
        )

    def test_same_direction_threshold_differs_by_board(self):
        body3 = "连续9个交易日内出现3次同向异常波动，属于股票交易严重异常波动情形。"
        body4 = "连续9个交易日内出现3次同向异常波动，属于股票交易严重异常波动情形。"
        self.assertEqual(
            OfficialMonitorService._classify_monitor_text("严重异常波动公告", body3, "301190"),
            ("同向严重异动", "severe-10d"),
        )
        self.assertEqual(
            OfficialMonitorService._classify_monitor_text("严重异常波动公告", body4, "600825"),
            ("", ""),
        )

    def test_history_endpoint_is_removed(self):
        with self.assertRaises(ValueError):
            self.service.read("history", "all")

    def test_backup_becomes_primary_when_primary_is_unavailable(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {
            "available": False, "items": [], "error": "primary unavailable"
        }
        announcements.query_market.return_value = {
            "available": True, "partial": False, "items": [{
                "title": "股票交易严重异常波动公告", "date": "2026-10-09", "stockCode": "000993",
                "stockName": "闽东电力", "url": "https://static.cninfo.com.cn/a.PDF",
                "source": "巨潮资讯",
            }]
        }
        announcements.extract_pdf_text.return_value = "连续10个交易日涨幅偏离值累计达到100%"
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._clock = lambda: datetime(2026, 10, 22, 12, tzinfo=SHANGHAI_TZ)
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            announcements.query_market.assert_called_once()
            response = service.read("current", "all")
            self.assertFalse(response["refreshing"])
            self.assertEqual(len(response["items"]), 1)
            self.assertEqual(response["dataQuality"]["activeSource"], "issuer_disclosure_backup")
            item = response["items"][0]
            self.assertEqual(item["sourceType"], "issuer-disclosure")
            self.assertEqual(item["sourceRole"], "issuer_disclosure_backup")
            self.assertEqual(item["confirmationStatus"], "issuer-disclosure-confirmed")
            self.assertEqual(item["riskTone"], "severe-10d")
        finally:
            service.close()

    def test_issuer_severe_body_publishes_reset_evidence(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_market.return_value = {
            "available": True, "partial": False, "items": [{
                "title": "股票交易严重异常波动公告", "date": "2026-10-09", "stockCode": "600825",
                "stockName": "新华传媒", "url": "https://static.cninfo.com.cn/x.PDF",
                "source": "巨潮资讯",
            }],
        }
        announcements.extract_pdf_text.return_value = (
            "公司股票连续10个交易日内涨幅偏离值累计达到100%，构成严重异常波动。"
        )
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._clock = lambda: datetime(2026, 10, 22, 12, tzinfo=SHANGHAI_TZ)
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            item = service.read("current", "all")["items"][0]
            self.assertTrue(item["ruleResetConfirmed"])
            self.assertEqual(item["resetEvidence"]["code"], "official_severe_abnormality_body")
            self.assertEqual(item["resetEvidence"]["sourceType"], "issuer-disclosure")
            quality = service.repository.active_snapshot()["dataQuality"]
            self.assertEqual(quality["issuerBodyVerification"]["resetEvidenceVerified"], 1)
        finally:
            service.close()

    def test_issuer_ordinary_body_publishes_reset_fact_without_monitor_card(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_market.return_value = {
            "available": True, "partial": False, "items": [{
                "title": "股票交易异常波动公告", "date": "2026-10-21", "stockCode": "600825",
                "stockName": "新华传媒", "url": "https://static.cninfo.com.cn/ordinary.PDF",
                "source": "巨潮资讯",
            }],
        }
        announcements.extract_pdf_text.return_value = (
            "公司股票于2026年10月20日连续3个交易日收盘价格涨跌幅偏离值累计达到20%。"
        )
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._trade_dates = lambda _source_date, _days: [
            "2026-10-20", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26",
            "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03",
        ]
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            snapshot = service.repository.active_snapshot()
            self.assertEqual(snapshot["items"], [])
            self.assertEqual(len(snapshot["resetFacts"]), 1)
            fact = snapshot["resetFacts"][0]
            self.assertEqual(fact["ruleResetDate"], "20261021")
            self.assertTrue(fact["ruleResetConfirmed"])
            self.assertEqual(fact["resetEvidence"]["code"], "official_ordinary_abnormality_body")
            self.assertEqual(snapshot["dataQuality"]["issuerBodyVerification"]["resetEvidenceVerified"], 1)
        finally:
            service.close()

    def test_mixed_notice_publishes_ordinary_fact_and_severe_monitor_fact(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_market.return_value = {
            "available": True, "partial": False, "items": [{
                "title": "股票交易异常波动公告", "date": "2026-10-24", "stockCode": "301313",
                "stockName": "凡拓数创", "url": "https://static.cninfo.com.cn/mixed.PDF",
                "source": "巨潮资讯",
            }],
        }
        announcements.extract_pdf_text.return_value = (
            "截至2026年10月23日连续3个交易日收盘价格涨跌幅偏离值累计超过30%。"
            "公司股票连续9个交易日涨幅偏离值累计达到120%，构成严重异常波动。"
        )
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._clock = lambda: datetime(2026, 10, 24, 12, tzinfo=SHANGHAI_TZ)
        service._trade_dates = lambda _source_date, _days: [
            "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30",
            "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06",
        ]
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            snapshot = service.repository.active_snapshot()
            self.assertEqual(len(snapshot["resetFacts"]), 2)
            ordinary = next(fact for fact in snapshot["resetFacts"] if fact["riskTone"] == "ordinary-abnormality")
            severe = next(fact for fact in snapshot["resetFacts"] if fact["riskTone"] == "severe-10d")
            self.assertTrue(ordinary["countsForSameDirection"])
            self.assertTrue(severe["ruleResetConfirmed"])
            self.assertEqual(severe["resetEvidence"]["code"], "official_severe_abnormality_body")
            self.assertEqual(len(snapshot["items"]), 1)
            self.assertEqual(snapshot["items"][0]["riskTone"], "severe-10d")
        finally:
            service.close()

    def test_both_sources_unavailable_keep_old_snapshot_or_return_empty_error(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": [], "error": "primary down"}
        announcements.query_market.return_value = {"available": False, "partial": True, "items": [], "error": "backup down"}
        service = OfficialMonitorService(client=object(), announcements=announcements)
        try:
            result = service.refresh()
            self.assertIn("均不可用", result["error"])
            response = service.read("current", "all")
            self.assertFalse(response["refreshing"])
            self.assertEqual(response["items"], [])
            self.assertIn("均不可用", response["error"])
        finally:
            service.close()

    def test_backup_is_called_only_after_primary_succeeds(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {
            "available": True,
            "items": [{
                "title": "风险提示", "date": "2026-09-27", "stockCode": "000993",
                "stockName": "闽东电力", "url": "https://18.cn/a/1",
                "source": "东方财富证券 18.cn", "sourceType": "broker-risk-alert",
                "sourceRole": "broker_primary", "sourcePriority": 1,
                "sourceLabel": "18.cn 主源",
                "body": "交易所将对以上证券的异常交易行为进行从严认定",
            }],
        }
        announcements.query_market.return_value = {"available": False, "partial": True, "items": []}
        service = OfficialMonitorService(client=object(), announcements=announcements)
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            announcements.query_market.assert_called_once()
            snapshot = service.repository.active_snapshot()
            self.assertIsNotNone(snapshot)
            self.assertEqual(len(snapshot["items"]), 1)
            self.assertEqual(snapshot["dataQuality"]["sourceHealth"]["issuerBackup"], "degraded")
        finally:
            service.close()

    def test_partial_cninfo_rows_are_retained_as_pending_when_body_read_fails(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_market.return_value = {
            "available": False, "partial": True, "items": [{
                "title": "股票交易异常波动公告", "date": "2026-10-21",
                "stockCode": "600825", "stockName": "新华传媒",
                "url": "https://static.cninfo.com.cn/pending.PDF", "source": "巨潮资讯",
            }], "error": "szse keyword timeout",
        }
        announcements.extract_pdf_text.return_value = ""
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._clock = lambda: datetime(2026, 10, 22, 12, tzinfo=SHANGHAI_TZ)
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            snapshot = service.repository.active_snapshot()
            self.assertEqual(len(snapshot["unresolvedFacts"]), 1)
            self.assertEqual(snapshot["unresolvedFacts"][0]["status"], "pending_verification")
            quality = snapshot["dataQuality"]["issuerBodyVerification"]
            self.assertEqual(quality["bodyUnavailable"], 1)
            self.assertEqual(quality["status"], "pending_verification")
            self.assertEqual(snapshot["dataQuality"]["sourceHealth"]["issuerBackup"], "degraded")
        finally:
            service.close()

    def test_inquiry_reply_is_not_retained_as_an_event_or_stale_pending_fact(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": True, "partial": False, "items": []}
        announcements.query_zts_risk_alerts.return_value = {"available": True, "partial": False, "items": []}
        reply = {
            "title": "关于公司股票交易异常波动征询函的回函", "date": "2026-10-24",
            "stockCode": "603728", "stockName": "鸣志电器",
            "url": "https://static.cninfo.com.cn/reply.PDF", "source": "巨潮资讯",
        }
        announcements.query_market.return_value = {
            "available": True, "partial": False, "items": [], "supportingItems": [reply],
        }
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._clock = lambda: datetime(2026, 10, 26, 12, tzinfo=SHANGHAI_TZ)
        pending_id = hashlib.sha256(b"ordinary-reset:https://static.cninfo.com.cn/reply.PDF").hexdigest()[:24]
        service.repository.publish({
            "snapshotId": "prior", "snapshotDate": "2026-10-26", "updatedAt": "2026-10-26 11:00",
            "startedAt": "2026-10-26 10:59",
            "items": [], "dataQuality": {"announcementStatus": "source-specific"},
            "unresolvedFacts": [{
                "sourceId": pending_id, "symbol": "603728", "announcementDate": "2026-10-24",
                "title": reply["title"], "sourceUrl": reply["url"], "status": "pending_verification",
            }],
        }, [], "prior")
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            snapshot = service.repository.active_snapshot()
            self.assertEqual(snapshot["unresolvedFacts"], [])
            self.assertEqual(snapshot["resetFacts"], [])
            self.assertEqual(snapshot["items"], [])
        finally:
            service.close()

    def test_title_confirmed_ordinary_fact_survives_unreadable_body(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_market.return_value = {
            "available": False, "partial": True, "items": [{
                "title": "关于新华传媒股票交易异常波动的公告", "date": "2026-10-21",
                "stockCode": "600825", "stockName": "新华传媒",
                "url": "https://static.cninfo.com.cn/title-only.PDF", "source": "巨潮资讯",
            }], "error": "issuer body timeout",
        }
        announcements.extract_pdf_text.return_value = ""
        service = OfficialMonitorService(client=object(), announcements=announcements)
        service._clock = lambda: datetime(2026, 10, 22, 12, tzinfo=SHANGHAI_TZ)
        try:
            result = service.refresh()
            self.assertTrue(result["started"])
            snapshot = service.repository.active_snapshot()
            self.assertEqual(len(snapshot["resetFacts"]), 1)
            fact = snapshot["resetFacts"][0]
            self.assertEqual(fact["riskTone"], "ordinary-abnormality")
            self.assertTrue(fact["ruleResetConfirmed"])
            self.assertFalse(fact["countsForSameDirection"])
            self.assertTrue(fact["resetEvidence"]["countsForSameDirectionCandidate"])
            self.assertEqual(fact["resetEvidence"]["code"], "official_ordinary_abnormality_title_market")
            self.assertEqual(fact["confirmationStatus"], "official-ordinary-abnormality-title-market-pending-body")
            self.assertEqual(snapshot["unresolvedFacts"][0]["factType"], "ordinary-abnormality")
        finally:
            service.close()

    def test_ocean_king_two_day_notice_is_one_confirmed_ordinary_event(self):
        body = "公司股票连续2个交易日内（2026年10月20日、2026年10月21日）收盘价格涨幅偏离值累计超过20%，属于股票交易异常波动。"
        evidence = self.service._ordinary_reset_evidence("股票交易异常波动公告", body, "002724",
            "issuer-disclosure", "https://static.cninfo.com.cn/finalpage/2026-10-22/1225614919.PDF")
        self.assertTrue(evidence["countsForSameDirection"])
        self.assertEqual(evidence["windowDays"], 2)
        self.assertEqual(self.service._event_end_date("2026-10-22", body), "2026-10-21")

    def test_maifeng_notice_with_chinese二个_confirms_two_day_reset(self):
        body = (
            "连续二个交易日（2026年12月8日、2026年12月9日）收盘价格涨幅偏离值累计超过30%，"
            "连续2个交易日累计偏离35.38%。"
        )
        evidence = self.service._ordinary_reset_evidence(
            "股票交易异常波动公告", body, "300695",
            "issuer-disclosure", "https://static.cninfo.com.cn/finalpage/2026-12-09/1225717497.PDF",
        )
        self.assertEqual(evidence["code"], "official_ordinary_abnormality_body")
        self.assertEqual(evidence["windowDays"], 2)
        self.assertTrue(evidence["countsForSameDirection"])
        self.assertEqual(self.service._ordinary_event_direction(body), "up")
        event_end_date = self.service._event_end_date("2026-12-09", body)
        self.assertEqual(event_end_date, "2026-12-09")
        reset_dates = self.service._monitor_period_dates(
            event_end_date, "issuer-disclosure", "ordinary", "300695", event_end_date=event_end_date,
        )
        self.assertEqual(reset_dates[0], "2026-12-10")

    def test_maifeng_official_pdf_body_reaches_confirmed_ledger_and_metrics(self):
        from server.core.abnormal_rules import BOARD_RULES, Board
        from server.resets.decisions import build_reset_context
        from server.services.market_service import MarketService

        body = (
            "1、浙江兆丰机电股份有限公司（以下简称“公司”或“本公司”）股票（证券简称：兆丰股份；证券代码：300695）"
            "交易连续二个交易日（2026 年 12 月 8 日、2026 年 12 月 9 日）收盘价格涨幅偏离值累计超过 30%，"
            "连续 2 个交易日累计偏离 35.38%。根据《深圳证券交易所交易规则》相关规定，属于股票交易异常波动的情况。"
        )
        source_url = "https://static.cninfo.com.cn/finalpage/2026-12-09/1225717497.PDF"
        previous_fact = {
            "sourceId": "cninfo-maifeng-2026-12-01", "symbol": "300695", "name": "兆丰股份",
            "title": "关于股票交易异常波动的公告", "source": "巨潮资讯",
            "sourceUrl": "https://static.cninfo.com.cn/finalpage/2026-12-01/1225701237.PDF",
            "contentHash": "a" * 64, "confirmationStatus": "official-ordinary-abnormality-body-confirmed",
            "riskTone": "ordinary-abnormality", "sourceType": "issuer-disclosure",
            "announcementDate": "2026-12-01", "eventDate": "2026-12-01", "eventDirection": "up",
            "countsForSameDirection": True, "ruleResetDate": "20261202", "ruleResetConfirmed": True,
            "resetEvidence": {"code": "official_ordinary_abnormality_body", "sourceType": "issuer-disclosure",
                "sourceUrl": "https://static.cninfo.com.cn/finalpage/2026-12-01/1225701237.PDF",
                "bodyHash": "b" * 64, "verifiedRiskTone": "ordinary-abnormality", "windowDays": 3,
                "countsForSameDirection": True},
        }
        self.service.repository.publish({
            "snapshotId": "maifeng-prior", "snapshotDate": "2026-12-10", "updatedAt": "2026-12-10 19:00",
            "startedAt": "2026-12-10 18:59", "items": [],
            "dataQuality": {"announcementStatus": "source-specific"},
            "resetFacts": [previous_fact], "unresolvedFacts": [],
        }, [previous_fact], "maifeng-prior")

        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_zts_risk_alerts.return_value = {"available": False, "items": []}
        announcements.query_market.return_value = {"available": True, "partial": False, "items": [{
            "title": "关于股票交易异常波动的公告", "date": "2026-12-09", "stockCode": "300695",
            "stockName": "兆丰股份", "url": source_url, "source": "巨潮资讯",
        }]}
        announcements.extract_pdf_text.return_value = body
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 12, 10, 20, tzinfo=SHANGHAI_TZ)
        trade_dates = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04",
            "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10",
            "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16"]
        self.service._trade_dates = lambda _source_date, _days: trade_dates

        refreshed = self.service.refresh()
        self.assertTrue(refreshed["started"])
        snapshot = self.service.repository.active_snapshot()
        self.assertEqual(snapshot["unresolvedFacts"], [])
        self.assertEqual(snapshot["dataQuality"]["issuerBodyVerification"]["status"], "verified")
        current_fact = next(fact for fact in snapshot["resetFacts"] if fact["sourceUrl"] == source_url)
        self.assertTrue(current_fact["ruleResetConfirmed"])
        self.assertEqual(current_fact["confirmationStatus"], "official-ordinary-abnormality-body-confirmed")
        self.assertEqual(current_fact["eventDate"], "2026-12-09")
        self.assertEqual(current_fact["eventDirection"], "up")
        self.assertEqual(current_fact["resetEvidence"]["windowDays"], 2)
        self.assertEqual(current_fact["ruleResetDate"], "20261210")

        ledger = self.service.repository.fact_ledger
        facts = ledger.rebuild(symbol="300695", since="2026-12-01")
        self.assertEqual(len(facts), 2)
        ledger.upsert([current_fact])
        self.assertEqual(len(ledger.rebuild(symbol="300695", since="2026-12-01")), 2, "same official URL is idempotent")
        context = build_reset_context(ledger.rebuild(symbol="300695", since="2026-12-01"))
        self.assertEqual(context.ordinary_reset_dates, ["20261202", "20261210"])
        self.assertEqual([(event["endDate"], event["windowDays"], event["direction"]) for event in context.ordinary_events],
            [("2026-12-01", 3, "up"), ("2026-12-09", 2, "up")])

        stock = [{"date": day, "return": 1.0} for day in trade_dates[:8]]
        index = [{"date": day, "return": 0.0} for day in trade_dates[:8]]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.CHINEXT],
            ordinary_reset_dates=context.ordinary_reset_dates, ordinary_events=context.ordinary_events)
        self.assertEqual((metrics["up"], metrics["down"]), (2, 0))
        self.assertEqual(len(metrics["same_direction_events"]), 2)
        self.assertEqual(metrics["unresolved_same_direction_events"], [])
        self.assertEqual(metrics["window_lengths"][3], 0)
        self.assertEqual(metrics["deviations"][3], 0.0)
        self.assertIsNotNone(metrics["deviations"][10], "ordinary notice reset must leave the 10-day deviation history intact")
        self.assertIsNotNone(metrics["deviations"][30], "ordinary notice reset must leave the 30-day deviation history intact")

    def test_explicit_notice_window_end_takes_priority_over_disclosure_date(self):
        samples = (
            ("2026-11-19", "17", "18", "22.24"),
            ("2026-11-21", "19", "20", "26.09"),
        )
        for disclosed, start, end, deviation in samples:
            with self.subTest(disclosed=disclosed):
                body = (
                    f"公司股票自 2026 年 11 月 {start} 日起连续两个交易日"
                    f"（2026 年 11 月 {start} 日、2026 年 11 月 {end} 日）"
                    f"内收盘价格涨幅累计偏离值为 {deviation}%，属于股票交易异常波动。"
                )
                self.assertEqual(self.service._event_end_date(disclosed, body), f"2026-11-{end}")
                self.assertEqual(self.service._ordinary_event_direction(body), "up")
        self.assertEqual(self.service._ordinary_event_direction("跌幅累计偏离值为21%"), "down")
        self.assertEqual(self.service._ordinary_event_direction("涨跌幅累计偏离值为21%"), "")
        self.assertEqual(self.service._event_end_date("2026-11-20",
            "公司股票自2026年11月10日以来连续9个交易日内涨幅偏离值累计超过100%。"), "2026-11-20")

    def test_failed_reread_preserves_confirmed_ordinary_date_and_direction(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_zts_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_market.return_value = {"available": True, "items": [{
            "title": "股票交易异常波动公告", "date": "2026-10-22", "stockCode": "002724",
            "stockName": "海洋王", "source": "巨潮资讯", "url": "https://static.cninfo.com.cn/ordinary.pdf"}]}
        announcements.extract_pdf_text.return_value = "公司股票连续2个交易日内（2026年10月20日、2026年10月21日）收盘价格涨幅偏离值累计超过20%，属于股票交易异常波动。"
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 10, 23, 20, tzinfo=SHANGHAI_TZ)
        self.assertNotIn("error", self.service.refresh())
        original = self.service.repository.active_snapshot()["resetFacts"][0]
        announcements.extract_pdf_text.return_value = ""
        self.service._clock = lambda: datetime(2026, 10, 23, 21, tzinfo=SHANGHAI_TZ)
        self.assertNotIn("error", self.service.refresh())
        snapshot = self.service.repository.active_snapshot()
        self.assertEqual(snapshot["resetFacts"][0], original)
        self.assertEqual(snapshot["unresolvedFacts"], [])

    def test_readable_body_resolves_prior_download_failure_without_inventing_an_event(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_zts_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_market.return_value = {"available": True, "items": [{
            "title": "股票交易风险提示公告", "date": "2026-10-30", "stockCode": "600825",
            "stockName": "新华传媒", "source": "巨潮资讯", "url": "https://static.cninfo.com.cn/risk.pdf"}]}
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 10, 30, 20, tzinfo=SHANGHAI_TZ)
        announcements.extract_pdf_text.return_value = ""
        self.assertNotIn("error", self.service.refresh())
        self.assertEqual(len(self.service.repository.active_snapshot()["unresolvedFacts"]), 1)
        original_result = announcements.query_market.return_value
        announcements.query_market.return_value = {"available": True, "items": []}
        self.service._clock = lambda: datetime(2026, 10, 30, 21, tzinfo=SHANGHAI_TZ)
        self.assertNotIn("error", self.service.refresh())
        self.assertEqual(len(self.service.repository.active_snapshot()["unresolvedFacts"]), 1)
        announcements.query_market.return_value = original_result
        announcements.extract_pdf_text.return_value = "敬请投资者注意投资风险，公司经营正常，本公告未披露新的异常波动事实。"
        self.service._clock = lambda: datetime(2026, 10, 30, 22, tzinfo=SHANGHAI_TZ)
        self.assertNotIn("error", self.service.refresh())
        snapshot = self.service.repository.active_snapshot()
        self.assertEqual(snapshot["unresolvedFacts"], [])
        self.assertEqual(snapshot["resetFacts"], [])
        self.assertEqual(snapshot["dataQuality"]["issuerBodyVerification"]["status"], "verified")

    def test_combined_ordinary_risk_notice_counts_and_resolves_old_pending_identity(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_zts_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_market.return_value = {"available": True, "items": [{
            "title": "股票交易异常波动暨风险提示公告", "date": "2026-10-22", "stockCode": "002724",
            "stockName": "海洋王", "source": "巨潮资讯", "url": "https://static.cninfo.com.cn/combined.pdf"}]}
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 10, 23, 20, tzinfo=SHANGHAI_TZ)
        announcements.extract_pdf_text.return_value = ""
        self.assertNotIn("error", self.service.refresh())
        self.assertEqual(len(self.service.repository.active_snapshot()["unresolvedFacts"]), 1)
        announcements.extract_pdf_text.return_value = "公司股票连续2个交易日内（2026年10月20日、2026年10月21日）收盘价格涨幅偏离值累计超过20%，属于股票交易异常波动。"
        self.service._clock = lambda: datetime(2026, 10, 23, 21, tzinfo=SHANGHAI_TZ)
        self.assertNotIn("error", self.service.refresh())
        snapshot = self.service.repository.active_snapshot()
        self.assertEqual(snapshot["unresolvedFacts"], [])
        self.assertEqual(len(snapshot["resetFacts"]), 1)
        self.assertTrue(snapshot["resetFacts"][0]["countsForSameDirection"])
        self.assertEqual(snapshot["resetFacts"][0]["eventDate"], "2026-10-21")

    def test_next_dated_severe_notice_preserves_independent_broker_card(self):
        announcements = Mock()
        announcements.query_broker_risk_alerts.return_value = {"available": True, "items": [{
            "title": "关于海洋王股票交易风险提示的公告", "stockCode": "002724", "stockName": "海洋王",
            "date": "2026-10-30", "url": "https://wap.18.cn/article/detail/818/3650", "source": "18.cn",
            "sourceType": "broker-risk-alert", "sourceRole": "broker_primary",
            "sourcePriority": 1, "sourceLabel": "18.cn 主源",
            "body": "交易所将对以上证券的异常交易行为进行从严认定。"}]}
        announcements.query_zts_risk_alerts.return_value = {"available": True, "items": []}
        announcements.query_market.return_value = {"available": True, "items": [{
            "title": "关于股票交易严重异常波动的公告", "stockCode": "002724", "stockName": "海洋王",
            "date": "2026-11-02", "url": "https://static.cninfo.com.cn/finalpage/2026-11-02/1225650401.PDF", "source": "巨潮资讯"}]}
        announcements.extract_pdf_text.return_value = "公司股票连续10个交易日内（2026年10月19日至10月30日）收盘价格涨幅偏离值累计超过100%，属于股票交易严重异常波动。"
        self.service.announcements = announcements
        self.service._clock = lambda: datetime(2026, 11, 1, 22, tzinfo=SHANGHAI_TZ)
        days = [(date(2026, 10, 15) + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(45)
                if (date(2026, 10, 15) + timedelta(days=i)).weekday() < 5]
        self.service._trade_dates = lambda *_: days
        self.service._cache_active_pdfs = lambda *_: None
        self.assertNotIn("error", self.service.refresh())
        announcements.query_market.assert_called_once_with("2026-09-01", "2026-11-02")
        snapshot = self.service.repository.active_snapshot()
        self.assertEqual({x["riskTone"] for x in snapshot["items"]}, {"ordinary", "severe-10d"})
        severe = next(x for x in snapshot["resetFacts"] if x["riskTone"] == "severe-10d")
        self.assertEqual(severe["ruleResetDate"], "20261102")


class AnnouncementLookbackTests(unittest.TestCase):
    def service(self, rows):
        service = OfficialMonitorService.__new__(OfficialMonitorService)
        service.client = Mock()
        service.client.trade_cal.return_value = rows
        service.repository = Mock()
        service.repository.active_snapshot.return_value = {}
        return service

    def test_thirty_completed_sessions_not_ninety_natural_days(self):
        dates = [date(2026, 9, 1) + timedelta(days=i) for i in range(70)]
        # Explicit fake exchange holiday: weekdays are not automatically open.
        closed = {date(2026, 10, day) for day in range(1, 8)}
        opens = [day for day in dates if day.weekday() < 5 and day not in closed]
        service = self.service([{"cal_date": day.strftime("%Y%m%d"), "is_open": 1} for day in opens])
        now = datetime(2026, 11, 1, 23, tzinfo=SHANGHAI_TZ)
        expected = [day for day in opens if day <= now.date()][-30]
        self.assertEqual(service._announcement_window_start(now), expected.strftime("%Y-%m-%d"))

    def test_before_close_does_not_count_unfinished_today(self):
        opens = [date(2026, 9, 1) + timedelta(days=i) for i in range(80)]
        opens = [day for day in opens if day.weekday() < 5]
        service = self.service([{"cal_date": day.strftime("%Y%m%d"), "is_open": 1} for day in opens])
        now = datetime(2026, 11, 2, 9, tzinfo=SHANGHAI_TZ)
        expected = [day for day in opens if day < now.date()][-30]
        self.assertEqual(service._announcement_window_start(now), expected.strftime("%Y-%m-%d"))

    def test_missing_calendar_does_not_invent_weekday_coverage(self):
        service = self.service([])
        with self.assertRaisesRegex(RuntimeError, "交易日历"):
            service._announcement_window_start(datetime(2026, 11, 1))

    def test_calendar_outage_reuses_previous_complete_coverage_boundary(self):
        service = self.service([])
        service.repository.active_snapshot.return_value = {"dataQuality": {"sourceHealth": {
            "issuerCoverage": {"complete": True, "startDate": "20260914"}}}}
        self.assertEqual(service._announcement_window_start(datetime(2026, 11, 1)), "2026-09-14")


if __name__ == "__main__":
    unittest.main()
