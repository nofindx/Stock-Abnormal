import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from server.services.market_calc_repository import MarketCalcRepository
from server.services.market_service import (
    CalculationDataUnavailable,
    MarketService,
    PREDICTION_RULE_VERSION,
    _index_code_for_stock,
)
from server.core.abnormal_rules import BOARD_RULES, Board, PriceBar, detect_severe_abnormal


def reset_evidence(risk_tone="severe-10d"):
    is_ordinary = risk_tone == "ordinary-abnormality"
    return {
        "code": "official_ordinary_abnormality_body" if is_ordinary else "official_severe_abnormality_body",
        "sourceType": "issuer-disclosure",
        "sourceUrl": "https://static.cninfo.com.cn/test.PDF",
        "bodyHash": "0" * 64,
        "verifiedRiskTone": "ordinary-abnormality" if is_ordinary else risk_tone,
    }


class MarketVectorTests(unittest.TestCase):
    """最小收益率向量计算回归测试。"""

    def test_prediction_rule_version_fits_persisted_schema(self):
        self.assertLessEqual(len(PREDICTION_RULE_VERSION), 40)

    def setUp(self):
        self.service = MarketService()

    def tearDown(self):
        self.service.close()

    def test_rule_fact_provider_failure_is_explicit_not_empty_fact_success(self):
        self.service.set_monitor_provider(lambda: (_ for _ in ()).throw(RuntimeError("公告库暂时不可用")))
        stock = {"symbol": "600825", "ts_code": "600825.SH"}
        _, _, reset_meta = self.service._rule_vectors_for_stock(
            stock,
            [{"date": "20261022", "return": 0.0}],
            [{"date": "20261022", "return": 0.0}],
        )
        self.assertEqual(reset_meta["ruleFactsQuality"]["status"], "unavailable")
        self.assertFalse(reset_meta["ruleFactsQuality"]["available"])

    def test_unreadable_fact_for_another_stock_does_not_poison_current_quality(self):
        self.service.set_monitor_provider(lambda: {
            "items": [],
            "resetFacts": [{
                "symbol": "600825", "riskTone": "ordinary-abnormality",
                "ruleResetConfirmed": True, "ruleResetDate": "20261023",
                "eventDate": "20261022", "countsForSameDirection": True,
                "resetEvidence": {
                    "code": "official_ordinary_abnormality_title_market",
                    "sourceType": "issuer-disclosure",
                    "sourceUrl": "https://static.cninfo.com.cn/title-only.PDF",
                    "bodyHash": "0" * 64,
                    "verifiedRiskTone": "ordinary-abnormality",
                },
            }],
            "unresolvedFacts": [{
                "symbol": "000001", "status": "pending_verification",
                "title": "另一只股票交易异常波动公告",
            }],
            "dataQuality": {
                "sourceHealth": {"issuerBackup": "available"},
                "issuerBodyVerification": {"status": "pending_verification"},
            },
        })
        _, _, reset_meta = self.service._rule_vectors_for_stock(
            {"symbol": "600825", "ts_code": "600825.SH"},
            [{"date": "20261022", "return": 0.0}],
            [{"date": "20261022", "return": 0.0}],
        )
        self.assertEqual(reset_meta["ruleFactsQuality"]["status"], "available")
        self.assertEqual(reset_meta["ruleFactsQuality"]["pendingCount"], 0)

    def test_partial_announcement_coverage_without_stock_fact_is_not_safe_projection(self):
        self.service.set_monitor_provider(lambda: {
            "items": [], "resetFacts": [], "unresolvedFacts": [],
            "dataQuality": {"sourceHealth": {"issuerBackup": "degraded"}},
        })
        _, _, reset_meta = self.service._rule_vectors_for_stock(
            {"symbol": "600825", "ts_code": "600825.SH"},
            [{"date": "20261022", "return": 0.0}],
            [{"date": "20261022", "return": 0.0}],
        )
        self.assertIn(reset_meta["ruleFactsQuality"]["status"], {"partial", "unavailable"})
        self.assertIsNone(self.service._active_monitor_for_stock({"symbol": "600825"}))

    def test_recovered_source_coverage_restores_confirmed_count_not_zero(self):
        service = self.service
        dates = ["20261014", "20261015"]
        stock = {"ts_code": "301686.SZ", "symbol": "301686", "name": "测试股票", "board": "创业板", "isST": False}
        calc = {"latest_close": 20.0, "as_of_trade_date": dates[-1], "data_stage": "formal",
                "stock_return_vector": [{"date": day, "return": 1.0} for day in dates]}
        service._calc_repository = SimpleNamespace(get_index=lambda _: {
            "index_code": "399102.SZ", "latest_close": 100.0, "as_of_trade_date": dates[-1],
            "index_return_vector": [{"date": day, "return": 0.0} for day in dates]})
        service._realtime = SimpleNamespace(fetch_many=lambda *_args, **_kwargs: {})
        service._future_trade_dates = lambda *_args: ["20261016"]
        snapshot = {"items": [], "unresolvedFacts": [], "resetFacts": [{
            "sourceId": "confirmed-up-event", "symbol": stock["symbol"], "riskTone": "ordinary-abnormality",
            "ruleResetConfirmed": True, "ruleResetDate": "20261015", "eventDate": "20261014",
            "announcementDate": "20261014", "eventDirection": "up", "countsForSameDirection": True,
            "resetEvidence": reset_evidence("ordinary-abnormality"),
        }], "dataQuality": {"sourceHealth": {"issuerBackup": "degraded"}}}
        service.set_monitor_provider(lambda: snapshot)
        incomplete = service._detail_from_repository(stock, calc, use_realtime=False)
        count = incomplete["warnings"][1]
        self.assertEqual(count["availability"], "unavailable")
        self.assertEqual(count["reasons"], ["ANNOUNCEMENT_COVERAGE_UNAVAILABLE"])
        self.assertIsNone(count["up"])
        self.assertEqual(len(count["upEvents"]), 1, "confirmed evidence survives temporary coverage failure")
        snapshot["dataQuality"]["sourceHealth"]["issuerBackup"] = "available"
        repaired = service._detail_from_repository(stock, calc, use_realtime=False)["warnings"][1]
        self.assertEqual(repaired["availability"], "available")
        self.assertEqual((repaired["up"], repaired["down"], repaired["exact_count"]), ("1", "0", 1))
        self.assertEqual(repaired["upEvents"][0]["sourceId"], "confirmed-up-event")

    def test_single_stock_detail_fails_instead_of_fetching_daily_when_database_unavailable(self):
        service = self.service
        service._stock = lambda _code: self.fail("must fail before querying stock data")
        service._calc_repository = SimpleNamespace(available=False)
        service._market_context = lambda: self.fail("must not fall back to remote daily data")

        with self.assertRaisesRegex(CalculationDataUnavailable, "MySQL 计算数据仓库不可用"):
            service.detail("000001.SZ")

    def test_single_stock_detail_returns_independent_status_when_database_baseline_is_missing(self):
        service = self.service
        service._stock = lambda _code: self.fail("must not fall back to another stock source")
        service._calc_repository = SimpleNamespace(available=True, get_calc=lambda _code: {
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "stock_return_vector": [],
        })
        service._market_context = lambda: self.fail("must not fall back to remote daily data")

        detail = service.detail("000001.SZ")
        self.assertEqual(detail["stockState"]["tradingState"], "unknown")
        self.assertEqual(detail["stockState"]["marketDataState"], "unavailable")
        self.assertEqual(len(detail["warnings"]), 4)
        self.assertFalse(detail["realtimeRefreshAllowed"])

    def test_today_dataset_recomputes_candidate_fields_from_target_day_baseline(self):
        service = self.service
        service._prediction_last_error = {"today": "previous failure", "next_day": "previous failure"}
        archived_forecast = {
            "scope": "next_day", "target_trade_date": "20261016", "base_trade_date": "20261015",
            "items": [{"ts_code": "002242.SZ", "ruleKey": "severe_10d", "deviationLabel": "9日 +94.43%"}],
            "status": "ready", "data_stage": "formal", "data_quality": "confirmed",
            "dataset_quote_complete": True, "dataset_quote_as_of": "20261015",
            "dataset_quote_source": "tushare", "dataset_quote_updated_at": "2026-10-15 15:00:00",
            "exclusion_stats": {},
        }
        service._calc_repository = SimpleNamespace(available=False)
        service._latest_data_stage_date = lambda: ("20261016", "formal")
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261016", "is_open": 1}, {"cal_date": "20261019", "is_open": 1},
        ])
        service._prediction_record = lambda scope, target_trade_date="": (
            archived_forecast if scope == "next_day" and target_trade_date == "20261016" else None
        )
        computed_scopes = []

        def compute(scope, **_kwargs):
            computed_scopes.append(scope)
            if scope == "today":
                self.assertEqual(_kwargs["candidate_keys"], {("002242.SZ", "severe_10d")})
                return [{
                    "ts_code": "002242.SZ", "ruleKey": "severe_10d",
                    "deviationLabel": "8日 +96.04%", "deviation": "8日 +96.04%",
                    "change": "+2.77%",
                    "quoteUpdatedAt": "2026-10-16 15:00", "tradeDate": "20261016",
                    "triggerValue": "+2.22%", "scope": "当日",
                }]
            return []

        service._compute_prediction_from_repository = compute
        service._generate_prediction_datasets("formal")

        today_items = service._prediction_cache["today"][1]
        self.assertEqual(computed_scopes, ["today", "next_day"])
        self.assertEqual(today_items[0]["deviationLabel"], "8日 +96.04%")
        self.assertEqual(today_items[0]["change"], "+2.77%")
        self.assertEqual(today_items[0]["quoteUpdatedAt"], "2026-10-16 15:00")
        self.assertEqual(today_items[0]["triggerValue"], "+2.22%")
        self.assertEqual(today_items[0]["targetTradeDate"], "20261016")
        self.assertEqual(today_items[0]["scope"], "当日")
        self.assertEqual(service._prediction_trade_date["today"], "20261016")
        self.assertEqual(service._prediction_last_error, {})

    def test_successful_retry_clears_missing_candidate_failure(self):
        service = self.service
        service._calc_repository = SimpleNamespace(available=False)
        service._latest_data_stage_date = lambda: ("20261016", "formal")
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261016", "is_open": 1}, {"cal_date": "20261019", "is_open": 1},
        ])
        service._prediction_record = lambda *_args, **_kwargs: None
        service._compute_prediction_from_repository = lambda *_args, **_kwargs: []

        service._generate_prediction_datasets("formal")

        self.assertIn("缺少 20261016", service._prediction_last_error["today"])
        self.assertNotIn("today", service._prediction_cache)
        source = {
            "scope": "next_day", "target_trade_date": "20261016", "base_trade_date": "20261015",
            "items": [], "status": "ready", "dataset_quote_complete": True,
        }
        service._prediction_record = lambda scope, target_trade_date="": (
            source if scope == "next_day" and target_trade_date == "20261016" else None
        )

        service._generate_prediction_datasets("formal")

        self.assertIn("today", service._prediction_cache)
        self.assertEqual(service._prediction_trade_date["today"], "20261016")
        self.assertEqual(service._prediction_last_error, {})

    def test_today_dataset_allows_prior_candidate_to_leave_risk_after_target_close(self):
        service = self.service
        archived_forecast = {
            "scope": "next_day", "target_trade_date": "20261016", "base_trade_date": "20261015",
            "items": [
                {"ts_code": "002242.SZ", "ruleKey": "severe_10d"},
                {"ts_code": "600825.SH", "ruleKey": "severe_10d"},
            ],
            "status": "ready", "dataset_quote_complete": True,
        }
        service._calc_repository = SimpleNamespace(available=False)
        service._latest_data_stage_date = lambda: ("20261016", "formal")
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261016", "is_open": 1}, {"cal_date": "20261019", "is_open": 1},
        ])
        service._prediction_record = lambda scope, target_trade_date="": (
            archived_forecast if scope == "next_day" and target_trade_date == "20261016" else None
        )
        service._compute_prediction_from_repository = lambda scope, **_kwargs: (
            [{"ts_code": "002242.SZ", "ruleKey": "severe_10d", "tradeDate": "20261016"}]
            if scope == "today" else []
        )

        service._generate_prediction_datasets("formal")

        self.assertIn("today", service._prediction_cache)
        self.assertEqual(len(service._prediction_cache["today"][1]), 1)
        self.assertEqual(service._prediction_cache["today"][1][0]["ts_code"], "002242.SZ")
        self.assertNotIn("today", service._prediction_last_error)

    def test_today_dataset_ignores_unrelated_suspended_stock_missing_target_day_quote(self):
        service = self.service
        source = {
            "scope": "next_day", "target_trade_date": "20261016", "base_trade_date": "20261015",
            "items": [{"ts_code": "002242.SZ", "ruleKey": "severe_10d"}],
            "status": "ready", "dataset_quote_complete": True, "exclusion_stats": {},
        }
        candidate_stock = {"ts_code": "002242.SZ", "symbol": "002242", "market": "SZSE", "board": "主板"}
        suspended_stock = {"ts_code": "000016.SZ", "symbol": "000016", "market": "SZSE", "board": "主板"}
        calculations = {
            "002242.SZ": {"as_of_trade_date": "20261016", "quote_updated_at": "2026-10-16 15:00"},
            "000016.SZ": {"as_of_trade_date": "20260903", "quote_updated_at": "2026-09-03 15:00"},
        }
        indexes = {"399107.SZ": {"as_of_trade_date": "20261016", "quote_updated_at": "2026-10-16 15:00"}}
        saved = []
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: calculations,
            all_indexes=lambda: indexes,
            save_prediction=lambda *args, **kwargs: saved.append((args, kwargs)),
        )
        service._latest_data_stage_date = lambda: ("20261016", "formal")
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261016", "is_open": 1}, {"cal_date": "20261019", "is_open": 1},
        ])
        service._prediction_record = lambda scope, target_trade_date="": (
            source if scope == "next_day" and target_trade_date == "20261016" else None
        )
        service._stock_rows = lambda: [candidate_stock, suspended_stock]

        def compute(scope, **_kwargs):
            if scope == "today":
                return [{
                    "ts_code": "002242.SZ", "ruleKey": "severe_10d", "tradeDate": "20261016",
                    "quoteUpdatedAt": "2026-10-16 15:00",
                }]
            return []

        service._compute_prediction_from_repository = compute
        service._generate_prediction_datasets("formal")

        self.assertEqual(service._prediction_cache["today"][1][0]["ts_code"], "002242.SZ")
        self.assertTrue(saved)

    def test_today_dataset_refuses_same_day_baseline_when_prior_forecast_missing(self):
        service = self.service
        service._calc_repository = SimpleNamespace(available=False)
        service._latest_data_stage_date = lambda: ("20261016", "formal")
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261016", "is_open": 1}, {"cal_date": "20261019", "is_open": 1},
        ])
        service._prediction_record = lambda *_args, **_kwargs: None
        computed_scopes = []
        service._compute_prediction_from_repository = lambda scope, **_kwargs: computed_scopes.append(scope) or []

        service._generate_prediction_datasets("formal")

        self.assertEqual(computed_scopes, ["next_day"])
        self.assertNotIn("today", service._prediction_cache)
        self.assertIn("缺少 20261016 前一交易日生成的完整次日候选集", service._prediction_last_error["today"])

    def test_single_stock_detail_accepts_partial_common_history(self):
        service = self.service
        service._calc_repository = SimpleNamespace(get_index=lambda _code: {
            "index_code": "399102.SZ", "latest_close": 100.0, "as_of_trade_date": "20261015",
            "index_return_vector": [{"date": "20261015", "return": 0.0}],
        })
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service._future_trade_dates = lambda *_args: ["2026-10-16"]
        stock = {"ts_code": "301686.SZ", "symbol": "301686", "name": "中塑股份", "market": "SZSE", "board": "创业板", "isST": False}
        calc = {
            "latest_close": 20.0, "as_of_trade_date": "20261015", "data_stage": "formal",
            "stock_return_vector": [{"date": "20261015", "return": 1.0}],
        }

        result = service._detail_from_repository(stock, calc)

        self.assertEqual(result["dataQuality"]["commonDays"], 1)
        self.assertTrue(result["dataQuality"]["isComplete"])
        self.assertEqual(result["warnings"][0]["value"], "+1.00%")
        self.assertEqual(result["nextDayForecast"]["baseTradeDate"], "20261015")
        self.assertEqual(result["nextDayForecast"]["targetTradeDate"], "2026-10-16")
        self.assertTrue(result["nextDayForecast"]["available"])
        self.assertEqual(result["nextDayForecast"]["unavailableReason"], "")

    def test_single_stock_detail_accepts_stock_index_asof_mismatch_when_common_history_exists(self):
        """停牌导致股票只到旧日期时，详情仍按共同日期返回有效窗口。"""
        service = self.service
        service._calc_repository = SimpleNamespace(get_index=lambda _code: {
            "index_code": "399107.SZ", "latest_close": 100.0, "as_of_trade_date": "20261016",
            "index_return_vector": [
                {"date": "20260828", "return": 0.0},
                {"date": "20260831", "return": 0.0},
                {"date": "20260901", "return": 0.0},
                {"date": "20261016", "return": 0.0},
            ],
        })
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service._future_trade_dates = lambda *_args: ["2026-10-19"]
        stock = {"ts_code": "002731.SZ", "symbol": "002731", "name": "*ST萃华", "market": "SZSE", "board": "主板", "isST": True}
        calc = {
            "latest_close": 8.0, "as_of_trade_date": "20260831", "data_stage": "formal",
            "stock_return_vector": [
                {"date": "20260828", "return": 1.0},
                {"date": "20260831", "return": 2.0},
            ],
        }

        result = service._detail_from_repository(stock, calc)

        self.assertEqual(result["dataQuality"]["commonDays"], 2)
        self.assertTrue(result["dataQuality"]["isComplete"])
        self.assertEqual(result["warnings"][0]["value"], "+3.02%")
        self.assertEqual(result["calculationInput"]["stock"][-1]["date"], "20260831")
        self.assertEqual(result["calculationInput"]["index"][-1]["date"], "20260831")

    def test_single_stock_detail_keeps_first_listing_with_empty_stock_vector(self):
        """首个交易日没有可计算收益点时仍返回股票详情，而不是 503。"""
        service = self.service
        service._calc_repository = SimpleNamespace(get_index=lambda _code: {
            "index_code": "399107.SZ", "latest_close": 100.0, "as_of_trade_date": "20261016",
            "index_return_vector": [{"date": "20261016", "return": 0.0}],
        })
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service._future_trade_dates = lambda *_args: ["2026-10-19"]
        stock = {"ts_code": "000196.SZ", "symbol": "000196", "name": "新股", "market": "SZSE", "board": "主板", "isST": False}
        calc = {
            "latest_close": 12.0, "as_of_trade_date": "20261016", "data_stage": "formal",
            "stock_return_vector": [],
        }

        result = service._detail_from_repository(stock, calc)

        self.assertEqual(result["dataQuality"]["commonDays"], 0)
        self.assertFalse(result["dataQuality"]["isComplete"])
        deviation_warnings = [item for item in result["warnings"] if item["title"] in {"3 日偏离", "10 日偏离", "30 日偏离"}]
        self.assertTrue(all(item["value"] == "--" for item in deviation_warnings))

    def test_search_normalises_input_and_returns_total_matches(self):
        service = self.service
        service._stock_rows = lambda: [
            {"ts_code": "601881.SH", "symbol": "601881", "name": "中国银河", "nameInitials": "ZGYH"},
            {"ts_code": "601988.SH", "symbol": "601988", "name": "中国银行", "nameInitials": "ZGYH"},
            {"ts_code": "601999.SH", "symbol": "601999", "name": "出口银行", "nameInitials": "CKYH"},
            {"ts_code": "000001.SZ", "symbol": "000001", "name": "平安银行", "nameInitials": "PAYH"},
        ]

        result = service.search("  zgyh ")

        self.assertEqual(result["total"], 2)
        self.assertFalse(result["hasMore"])
        self.assertEqual([item["name"] for item in result["items"]], ["中国银河", "中国银行"])

    def test_shanghai_main_board_uses_shanghai_a_share_index(self):
        self.assertEqual("000002.SH", _index_code_for_stock({"market": "SSE", "board": "主板"}))

    def test_board_index_names_follow_exchange_classification_names(self):
        service = self.service
        service._calc_repository = SimpleNamespace(
            available=True,
            calculation_bases=lambda **_kwargs: {
                "activeStockCount": 1,
                "stocks": [{"ts_code": "000001.SZ", "symbol": "000001", "name": "测试", "market": "SZSE", "board": "主板"}],
                "indexes": [{"index_code": "399107.SZ", "index_name": "旧名称", "as_of_trade_date": "20261016", "index_return_vector": []}],
            },
        )
        result = service.calculation_bases(ts_codes=["000001.SZ"], limit=1)
        self.assertEqual(result["indexes"][0]["indexName"], "深证A股指数")

    def test_history_coverage_classifies_missing_recent_listing_and_unresolved_gaps(self):
        service = self.service
        dates = [f"202608{day:02d}" for day in range(1, 31)]
        vector = [{"date": value, "return": 0.0} for value in dates]
        stocks = [
            {"ts_code": "000001.SZ", "name": "完整", "market": "SSE", "board": "主板", "list_date": "20000101", "isST": False, "priceLimitEnabled": True},
            {"ts_code": "000002.SZ", "name": "新股", "market": "SSE", "board": "主板", "list_date": dates[-5], "isST": False, "priceLimitEnabled": True},
            {"ts_code": "000003.SZ", "name": "缺日", "market": "SSE", "board": "主板", "list_date": "20000101", "isST": False, "priceLimitEnabled": True},
            {"ts_code": "000004.SZ", "name": "缺向量", "market": "SSE", "board": "主板", "list_date": "20000101", "isST": False, "priceLimitEnabled": True},
            {"ts_code": "000005.SZ", "name": "源缺记录", "market": "SSE", "board": "主板", "list_date": "20000101", "isST": False, "priceLimitEnabled": True},
        ]
        calculations = {
            "000001.SZ": {"as_of_trade_date": dates[-1], "stock_return_vector": vector},
            "000002.SZ": {"as_of_trade_date": dates[-1], "stock_return_vector": vector[-5:]},
            "000003.SZ": {"as_of_trade_date": dates[-1], "stock_return_vector": [item for index, item in enumerate(vector) if index != 12]},
            "000005.SZ": {"as_of_trade_date": dates[-1], "stock_return_vector": [item for index, item in enumerate(vector) if index != 14]},
        }
        service._calc_repository = SimpleNamespace(
            available=True,
            history_coverage_snapshot=lambda: (
                stocks,
                calculations,
                {"000002.SH": {"as_of_trade_date": dates[-1], "index_return_vector": vector}},
            ),
        )
        service.client.suspend_d = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"ts_code": "000003.SZ", "trade_date": dates[12], "suspend_type": "S"},
        ])

        result = service.history_coverage(limit=2)

        self.assertEqual(result["asOfTradeDate"], dates[-1])
        self.assertEqual(result["requiredReturnCount"], 30)
        self.assertEqual(result["activeStockCount"], 5)
        self.assertEqual(result["completeStockCount"], 1)
        self.assertEqual(result["incompleteStockCount"], 4)
        self.assertEqual(result["suspensionStatusSource"], "tushare.suspend_d")
        self.assertEqual(result["categoryCounts"], {
            "recent_listing_short_history": 1,
            "suspended_history_short": 1,
            "missing_stock_vector": 1,
            "upstream_market_data_missing": 1,
        })
        self.assertEqual(len(result["items"]), 2)
        self.assertEqual(result["pagination"]["total"], 4)

    def test_calculation_bases_returns_persisted_vectors_and_index_without_intraday_data(self):
        service = self.service
        service._calc_repository = SimpleNamespace(
            available=True,
            calculation_bases=lambda **_kwargs: {
                "activeStockCount": 1,
                "stocks": [{
                    "ts_code": "000001.SZ", "symbol": "000001", "name": "测试",
                    "market": "SZSE", "board": "主板", "isST": 0,
                    "list_status": "L", "list_date": "20200101", "delist_date": "",
                    "priceLimitEnabled": True, "as_of_trade_date": "20261015",
                    "latest_close": 10.0, "stock_return_vector": [{"date": "20261015", "return": 1.2}],
                    "deviation_3": 1.2, "deviation_10": 2.3, "deviation_30": 4.5,
                    "same_direction_up": 3, "same_direction_down": 0,
                    "data_stage": "formal", "quote_updated_at": None, "updated_at": None,
                }],
                "indexes": [{
                    "index_code": "399107.SZ", "index_name": "深证成指",
                    "as_of_trade_date": "20261015", "latest_close": 1000,
                    "index_return_vector": [{"date": "20261015", "return": 0.5}],
                    "data_stage": "formal", "quote_updated_at": None, "updated_at": None,
                }],
            },
        )
        result = service.calculation_bases(ts_codes=["000001.SZ"], limit=1)
        self.assertEqual(result["returnedStockCount"], 1)
        self.assertEqual(result["items"][0]["indexCode"], "399107.SZ")
        self.assertEqual(result["indexes"][0]["returnVector"][0]["return"], 0.5)
        self.assertEqual(result["indexes"][0]["indexName"], "深证A股指数")
        self.assertEqual(result["items"][0]["sameDirection"], {"up": 0, "down": 0})
        self.assertEqual(result["items"][0]["sameDirectionEvents"], [])
        self.assertAlmostEqual(result["items"][0]["deviations"]["3"], 0.7)
        self.assertFalse(result["containsRawDaily"])
        self.assertFalse(result["containsIntradaySnapshot"])

    def test_persisted_dataset_and_jobs_are_read_only_wrappers(self):
        service = self.service
        service._calc_repository = SimpleNamespace(
            available=True,
            prediction_dataset_statuses=lambda: [{"scope": "today", "target_trade_date": "20261015", "item_count": 3}],
            jobs_snapshot=lambda: {"market": [{"job_name": "daily"}], "prediction": [{"job_name": "today"}]},
        )
        self.assertEqual(service.persisted_dataset_statuses()["count"], 1)
        jobs = service.persisted_jobs()
        self.assertEqual(jobs["market"][0]["job_name"], "daily")
        self.assertEqual(jobs["prediction"][0]["job_name"], "today")

    def test_compound_return_uses_composite_formula(self):
        self.assertAlmostEqual(MarketService._compound([10.0, 10.0]), 21.0)

    def test_simulation_baselines_pair_dates_and_keep_future_reset_metadata(self):
        stock = [{"date": "20261029", "return": 80}, {"date": "20261030", "return": 10}]
        index = [{"date": "2026-10-29", "return": 0}, {"date": "2026-10-30", "return": 0},
                 {"date": "20261102", "return": 1}]
        base = MarketService._simulation_base(stock, index, {
            "ordinaryResetDates": ["20261030"], "severeResetDate": "20261102",
        })
        self.assertEqual(base["dates"], ["20261029", "20261030"])
        self.assertEqual(base["stockByWindow"]["10"], [80, 10])
        self.assertEqual(base["indexByWindow"]["10"], [0, 0])
        self.assertEqual(base["datesByWindow"]["3"], ["20261030"])
        self.assertEqual(base["resetDatesByWindow"]["10"], ["20261102"])
        self.assertEqual(base["resetDatesByWindow"]["3"], ["20261030", "20261102"])

    def test_simulation_uses_latest_severe_boundary_even_without_plural_metadata(self):
        stock = [{"date": "20261029", "return": 80}, {"date": "20261030", "return": 10}]
        index = [{"date": item["date"], "return": 0} for item in stock]
        base = MarketService._simulation_base(stock, index, {
            "ordinaryResetDates": ["20261029"], "severeResetDate": "20261030",
        })
        self.assertEqual(base["datesByWindow"]["3"], ["20261030"])
        self.assertEqual(base["datesByWindow"]["10"], ["20261030"])
        self.assertEqual(base["stockByWindow"]["30"], [10])

    def test_simulation_accepts_nullable_reset_collections(self):
        stock = [{"date": "20261103", "return": 1}]
        base = MarketService._simulation_base(stock, stock, {
            "ordinaryResetDates": None, "severeResetDates": None,
        })
        self.assertEqual(base["resetDatesByWindow"], {"3": [], "10": [], "30": []})

    def test_resume_price_reset_is_shared_by_all_simulation_windows_and_inverse_thresholds(self):
        stock = [{"date": "20261029", "return": 8}, {"date": "20261030", "return": 5}]
        context = {"priceResetDates": ["20261030"]}
        base = MarketService._simulation_base(stock, stock, context)
        self.assertEqual(base["resetDatesByWindow"], {
            "3": ["20261030"], "10": ["20261030"], "30": ["20261030"],
        })
        self.assertEqual(base["datesByWindow"], {"3": ["20261030"], "10": ["20261030"], "30": ["20261030"]})
        for window in (3, 10, 30):
            self.assertEqual(
                MarketService._prediction_reset_arguments(context, window, "20261030")["rule_reset_date"],
                "20261030",
            )

    def test_required_up_percent_today_solves_current_day_not_next_day(self):
        """当日卡的触发涨幅必须把最新股票日收益作为未知量。"""
        stock = [{"date": f"2026-10-{index:02d}", "return": value} for index, value in enumerate([10.0, 10.0, 5.0], 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        # 目标 +30%，前两日股票累计 +21%，当日需要约 7.44%。
        self.assertAlmostEqual(
            MarketService._required_up_percent(stock, index, 3, 30.0, forecast_scope="today"),
            7.4380165,
            places=5,
        )
        # 次日三日窗口以目标日结束，只能使用前两日已知股票收益；
        # 与当日解法同窗口长度，但待求的目标日和指数基准日不同。
        self.assertAlmostEqual(
            MarketService._required_up_percent(stock, index, 3, 30.0, forecast_scope="next_day"),
            12.5541126,
            places=5,
        )

    def test_today_threshold_uses_n_prior_stock_returns_and_target_day_index(self):
        stock = [{"date": f"2026-10-{index:02d}", "return": 5.0} for index in range(1, 11)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        index[-1]["return"] = 1.0
        stock_total = MarketService._compound([5.0] * 9)
        expected = ((1.0 + (1.0 + 100.0) / 100.0) / (1.0 + stock_total / 100.0) - 1.0) * 100.0
        actual = MarketService._required_up_percent(stock, index, 8, 100.0, "today", 10)
        self.assertAlmostEqual(actual, expected, places=5)

    def test_today_three_day_threshold_caps_known_stock_returns_at_two(self):
        stock = [{"date": f"2026-10-{day:02d}", "return": value} for day, value in enumerate([0.0] * 7 + [5.0, 5.0, 0.0], 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        index[-4]["return"] = 1.0
        index[-1]["return"] = 1.0
        stock_total = MarketService._compound([5.0, 5.0])
        index_total = MarketService._compound([0.0, 0.0, 1.0])
        expected = ((1.0 + (index_total + 30.0) / 100.0) / (1.0 + stock_total / 100.0) - 1.0) * 100.0

        actual = MarketService._required_up_percent(stock, index, 3, 30.0, "today", 3)

        self.assertAlmostEqual(actual, expected, places=5)

    def test_force_history_rebuild_is_explicitly_supported(self):
        service = self.service
        calls = []
        service._latest_completed_trade_date = lambda: "20261009"
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261008", "is_open": 1}, {"cal_date": "20261009", "is_open": 1},
        ])
        service.update_market_data = lambda **kwargs: calls.append(kwargs) or {"updated": False, "reason": "test"}
        result = service.rebuild_formal_history()
        self.assertFalse(result["updated"])
        self.assertEqual(calls, [{"data_stage": "formal", "allow_non_trade_day": True, "force_history": True, "history_end_date": "20261008"}])

    def test_inverse_threshold_uses_the_latest_applicable_severe_boundary_for_three_day_rule(self):
        context = {"ordinaryResetDates": ["20261026"],
                   "severeResetDate": "20261102", "severeResetDates": ["20261020", "20261102"]}
        self.assertEqual(MarketService._prediction_reset_arguments(context, 3, "20261102")["rule_reset_date"], "20261102")
        self.assertEqual(MarketService._prediction_reset_arguments(context, 3, "20261030")["rule_reset_date"], "20261026")
        self.assertEqual(MarketService._prediction_reset_arguments(context, 10, "20261030")["rule_reset_date"], "20261020")

    def test_reset_session_has_zero_metric_and_no_pre_reset_intraday_threshold(self):
        stock = [{"date": day, "return": change} for day, change in
                 [("20261029", 5), ("20261030", 8), ("20261102", -10)]]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        metric = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN], severe_reset_date="20261102")
        self.assertEqual(metric["deviations"][3], 0)
        self.assertIsNone(MarketService._required_up_percent(stock, index, 0, 20, "today", 3, "20261102", 3))
        self.assertIsNone(MarketService._required_down_percent(stock, index, 0, -20, "today", 3, "20261102", 3))
        self.assertIsNone(MarketService._required_up_percent(stock[:-1], index[:-1], 3, 20, "next_day", 3, "20261102", 3))
        self.assertAlmostEqual(MarketService._required_up_percent(stock, index, 0, 20, "next_day", 3, "20261102", 3), 20)

    def test_one_observation_can_solve_today_threshold_without_prior_returns(self):
        stock = [{"date": "20261102", "return": 8}]
        index = [{"date": "20261102", "return": 1}]
        self.assertAlmostEqual(MarketService._required_up_percent(stock, index, 1, 20, "today", 3), 21)

    def test_full_history_rebuild_seeds_previous_day_before_target_day(self):
        service = self.service
        service._latest_completed_trade_date = lambda: "20261009"
        service.client.trade_cal = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"cal_date": "20261008", "is_open": 1}, {"cal_date": "20261009", "is_open": 1},
        ])
        calls = []

        def update(**kwargs):
            calls.append(kwargs["history_end_date"])
            return {"updated": True, "tradeDate": kwargs["history_end_date"]}

        service.update_market_data = update
        generated = []
        service._generate_prediction_datasets = lambda stage: generated.append(stage)

        result = service.rebuild_formal_history()

        self.assertTrue(result["updated"])
        self.assertEqual(calls, ["20261008", "20261009"])
        self.assertEqual(generated, ["formal", "formal"])

    def test_rule_upgrade_recalculates_from_existing_confirmed_bases(self):
        service = self.service
        service._calc_repository = SimpleNamespace(
            available=True,
            get_prediction=lambda _scope: {"rule_version": "old-version"},
        )
        calls = []
        service.rebuild_formal_history = lambda: self.fail("rule-only upgrade must not refetch source行情")
        service._latest_data_stage_date = lambda: ("20261023", "formal")
        service._generate_prediction_datasets = lambda stage: calls.append(("recalculate", stage))

        with patch.dict("os.environ", {"FORCE_MARKET_HISTORY_REBUILD": "0"}):
            service._rebuild_predictions_if_rule_changed()

        self.assertEqual(calls, [("recalculate", "formal")])

    def test_failed_dataset_rebuilds_even_when_rule_version_matches(self):
        service = self.service
        records = {
            "today": {"rule_version": PREDICTION_RULE_VERSION, "status": "failed", "dataset_quote_complete": False},
            "next_day": {"rule_version": PREDICTION_RULE_VERSION, "status": "ready", "dataset_quote_complete": True},
        }
        service._calc_repository = SimpleNamespace(
            available=True,
            get_prediction=lambda scope: records[scope],
        )
        service._latest_data_stage_date = lambda: ("20261030", "formal")
        calls = []
        service._generate_prediction_datasets = lambda stage: calls.append(stage)

        with patch.dict("os.environ", {"FORCE_MARKET_HISTORY_REBUILD": "0"}):
            service._rebuild_predictions_if_rule_changed()

        self.assertEqual(calls, ["formal"])

    def test_new_announcement_snapshot_recalculates_without_history_fetch(self):
        service = self.service
        service._calc_repository = SimpleNamespace(available=True)
        service.rebuild_formal_history = lambda: self.fail("announcement refresh must not refetch market history")
        service._latest_data_stage_date = lambda: ("20261023", "formal")
        calls = []
        service._generate_prediction_datasets = lambda stage: calls.append(stage)

        service.rebuild_predictions_from_existing_bases()

        self.assertEqual(calls, ["formal"])

    def test_explicit_history_rebuild_failure_does_not_recalculate(self):
        service = self.service
        service._calc_repository = SimpleNamespace(
            available=True,
            get_prediction=lambda _scope: {"rule_version": "old-version"},
        )
        service.rebuild_formal_history = lambda: {"updated": False, "reason": "incomplete upstream data"}
        generated = []
        service._generate_prediction_datasets = lambda stage: generated.append(stage)

        with patch.dict("os.environ", {"FORCE_MARKET_HISTORY_REBUILD": "1"}):
            service._rebuild_predictions_if_rule_changed()

        self.assertEqual(generated, [])

    def test_deviation_aligns_same_trade_dates(self):
        stock = [
            {"date": "2026-09-25", "return": 10.0},
            {"date": "2026-09-28", "return": 0.0},
        ]
        index = [
            {"date": "2026-09-25", "return": 2.0},
            {"date": "2026-09-28", "return": 0.0},
        ]
        value = MarketService._vector_deviation(stock, index, 2)
        self.assertAlmostEqual(value, 8.0)

    def test_quote_replaces_same_day_return(self):
        entries = [
            {"date": "2026-09-25", "return": 5.0},
            {"date": "2026-09-28", "return": 3.0},
        ]
        result = MarketService._apply_quote_to_vector(
            entries,
            108.15,
            {"current": 109.23, "updatedAt": "2026-09-28T10:00:00"},
        )
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result[-1]["return"], 4.0285714286, places=6)

    def test_iso_quote_date_appends_compact_trade_date_using_preclose(self):
        entries = [{"date": "20261012", "return": 9.98}]
        result = MarketService._apply_quote_to_vector(
            entries,
            109.98,
            {"current": 106.19, "preClose": 100.0, "updatedAt": "2026-10-13T16:14:30"},
        )
        self.assertEqual(result[-1]["date"], "20261013")
        self.assertAlmostEqual(result[-1]["return"], 6.19, places=6)

    def test_iso_quote_date_replaces_same_compact_trade_date(self):
        entries = [
            {"date": "20261012", "return": 2.0},
            {"date": "20261013", "return": 9.98},
        ]
        result = MarketService._apply_quote_to_vector(
            entries,
            109.98,
            {"current": 106.19, "preClose": 100.0, "updatedAt": "2026-10-13T16:14:30"},
        )
        self.assertEqual(len(result), 2)
        self.assertAlmostEqual(result[-1]["return"], 6.19, places=6)

    def test_live_quotes_must_share_source_date_and_nearby_time(self):
        stock = {"source": "腾讯行情", "updatedAt": "2026-10-13T14:55:00"}
        same_snapshot = {"source": "腾讯行情", "updatedAt": "2026-10-13T14:56:00"}
        different_time = {"source": "腾讯行情", "updatedAt": "2026-10-13T14:40:00"}
        different_source = {"source": "新浪行情", "updatedAt": "2026-10-13T14:55:00"}
        different_day = {"source": "腾讯行情", "updatedAt": "2026-10-12T14:55:00"}
        self.assertTrue(MarketService._quotes_share_snapshot(stock, same_snapshot))
        self.assertFalse(MarketService._quotes_share_snapshot(stock, different_time))
        self.assertFalse(MarketService._quotes_share_snapshot(stock, different_source))
        self.assertFalse(MarketService._quotes_share_snapshot(stock, different_day))
        self.assertFalse(MarketService._quotes_share_snapshot(stock, {"source": "腾讯行情"}))

    def test_detail_quote_and_calculation_vectors_share_current_trade_date(self):
        service = self.service
        service._detail_realtime_allowed = lambda: True
        service._calc_repository = SimpleNamespace(get_index=lambda _code: {
            "index_code": "399107.SZ",
            "latest_close": 100.0,
            "as_of_trade_date": "20261012",
            "index_return_vector": [
                {"date": "20261011", "return": 0.0},
                {"date": "20261012", "return": 0.0},
            ],
        })
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {
            "000001.SZ": {"current": 106.19, "preClose": 100.0, "pctChg": 6.19, "source": "腾讯行情", "updatedAt": "2026-10-13T16:14:30"},
            "399107.SZ": {"current": 101.0, "preClose": 100.0, "pctChg": 1.0, "source": "腾讯行情", "updatedAt": "2026-10-13T16:14:30"},
        })
        service._future_trade_dates = lambda *_args: []
        stock = {"ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票", "market": "SZSE", "board": "主板", "isST": False}
        calc = {
            "latest_close": 100.0,
            "as_of_trade_date": "20261012",
            "data_stage": "formal",
            "stock_return_vector": [
                {"date": "20261011", "return": 0.0},
                {"date": "20261012", "return": 0.0},
            ],
        }
        result = service._detail_from_repository(stock, calc)
        self.assertEqual(result["change"], "+6.19%")
        self.assertEqual(result["calculationInput"]["stock"][-1]["date"], "20261013")
        self.assertEqual(result["calculationInput"]["index"][-1]["date"], "20261013")
        self.assertAlmostEqual(result["calculationInput"]["stock"][-1]["return"], 6.19, places=6)

    def test_detail_keeps_monitoring_fact_and_market_trigger_visible_together(self):
        service = self.service
        dates = [f"202610{day:02d}" for day in range(1, 16)]
        stock_vector = [{"date": day, "return": 10.0} for day in dates]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(get_index=lambda _code: {
            "index_code": "000002.SH", "latest_close": 10.0, "as_of_trade_date": dates[-1],
            "index_return_vector": index_vector,
        })
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service._clock = lambda: datetime(2026, 10, 15)
        service._future_trade_dates = lambda *_args: []
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "600000", "monitorType": "10日严重异动", "title": "严重异常波动",
            "monitorDates": ["2026-10-15"], "monitorEndDate": "2026-10-20",
        }]})
        stock = {"ts_code": "600000.SH", "symbol": "600000", "name": "测试股票", "market": "SSE", "board": "主板", "isST": False}
        calc = {"latest_close": 10.0, "as_of_trade_date": dates[-1], "data_stage": "formal", "stock_return_vector": stock_vector}

        result = service._detail_from_repository(stock, calc)

        self.assertEqual(result["statusDisplay"], "监管中")
        self.assertEqual(result["statusClass"], "monitoring")
        self.assertEqual(result["statusIcon"], "!")
        self.assertEqual(result["monitoringStatus"], "active")
        self.assertEqual(result["monitoringStatusDisplay"], "监管中")
        self.assertTrue(result["monitoring"])
        self.assertIn("已触发", result["marketStatusDisplay"])
        self.assertIn("10 日严重异动", result["statusReason"])
        self.assertIn("3 日普通异动", result["statusReason"])
        self.assertEqual([item["title"] for item in result["warnings"]], ["3 日偏离", "10 日同向", "10 日偏离", "30 日偏离"])
        self.assertTrue(all(item["upTriggered"] for item in (result["warnings"][0], result["warnings"][2], result["warnings"][3])))
        self.assertEqual(
            int(result["warnings"][1]["up"]),
            len(result["warnings"][1]["upEvents"]),
        )
        self.assertEqual(int(result["warnings"][1]["up"]), 0)
        self.assertTrue(all("上涨阈值" not in item["target"] for item in result["warnings"]))

    def test_detail_keeps_monitoring_fact_on_weekend_between_monitor_dates(self):
        service = self.service
        service._clock = lambda: datetime(2026, 10, 18)  # Sunday
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "301190", "riskTone": "severe-10d", "monitorType": "10日严重异动",
            "monitorStartDate": "2026-10-09", "monitorEndDate": "2026-10-22",
            "monitorDates": ["2026-10-16", "2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22"],
            "days": 4,
        }]})
        stock = {"ts_code": "301190.SZ", "symbol": "301190", "name": "善水科技", "market": "SZSE", "board": "创业板", "isST": False}
        active = service._active_monitor_for_stock(stock)

        self.assertIsNotNone(active)
        self.assertEqual(active["monitorType"], "10日严重异动")
        self.assertEqual(active["monitorStartDate"], "20261009")
        self.assertEqual(active["monitorEndDate"], "20261022")
        self.assertTrue(all(len(value) == 8 for value in active["monitorDates"]))

    def test_compact_monitor_dates_are_active_and_expire_consistently(self):
        service = self.service
        service._clock = lambda: datetime(2026, 11, 8)
        stock = {"symbol": "002724", "ts_code": "002724.SZ"}
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "002724", "riskTone": "severe-10d",
            "announcementDate": "20261106", "monitorStartDate": "20261109",
            "monitorEndDate": "20261120", "monitorDates": ["20261109", "2026-11-10"],
        }]})
        active = service._active_monitor_for_stock(stock)
        self.assertIsNotNone(active)
        self.assertEqual(active["monitorStartDate"], "20261109")
        service._clock = lambda: datetime(2026, 11, 21)
        self.assertIsNone(service._active_monitor_for_stock(stock))

    def test_detail_monitoring_prefers_severe_fact_over_ordinary_risk_prompt(self):
        """同一股票同时有风险提示和严重异动时，详情卡片优先显示严重异动。"""
        service = self.service
        service._clock = lambda: datetime(2026, 10, 18)
        service.set_monitor_provider(lambda: {"items": [
            {
                "symbol": "600825", "riskTone": "ordinary", "monitorType": "风险提示",
                "monitorStartDate": "2026-10-16", "monitorEndDate": "2026-10-29",
            },
            {
                "symbol": "600825", "riskTone": "severe-10d", "monitorType": "10日严重异动",
                "monitorStartDate": "2026-10-10", "monitorEndDate": "2026-10-23",
            },
        ]})
        stock = {"ts_code": "600825.SH", "symbol": "600825", "name": "新华传媒"}

        active = service._active_monitor_for_stock(stock)

        self.assertIsNotNone(active)
        self.assertEqual(active["riskTone"], "severe-10d")
        self.assertEqual(active["monitorType"], "10日严重异动")

    def test_detail_does_not_mix_unpaired_realtime_quotes_into_calculation(self):
        service = self.service
        service._calc_repository = SimpleNamespace(get_index=lambda _code: {
            "index_code": "399107.SZ", "latest_close": 100.0, "as_of_trade_date": "20261012",
            "index_return_vector": [{"date": "20261011", "return": 0.0}, {"date": "20261012", "return": 0.0}],
        })
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {
            "000001.SZ": {"current": 106.19, "preClose": 100.0, "pctChg": 6.19, "source": "腾讯行情", "updatedAt": "2026-10-13T16:14:30"},
            "399107.SZ": {"current": 101.0, "preClose": 100.0, "pctChg": 1.0, "source": "新浪行情", "updatedAt": "2026-10-13T16:14:30"},
        })
        service._future_trade_dates = lambda *_args: []
        stock = {"ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票", "market": "SZSE", "board": "主板", "isST": False}
        calc = {
            "latest_close": 100.0, "as_of_trade_date": "20261012", "data_stage": "formal",
            "stock_return_vector": [{"date": "20261011", "return": 0.0}, {"date": "20261012", "return": 0.0}],
        }
        result = service._detail_from_repository(stock, calc)
        self.assertEqual(result["change"], "+6.19%")
        self.assertEqual(result["currentPrice"], "106.19")
        self.assertEqual(result["calculationInput"]["stock"][-1]["date"], "20261012")
        self.assertEqual(result["dataQuality"]["source"], "CloudBase MySQL")

    def test_prediction_excludes_stock_and_index_with_different_snapshot_dates(self):
        service = self.service
        vector = [{"date": f"2026-10-{day:02d}", "return": 8.0 if day >= 3 else 0.0} for day in range(1, 13)]
        service._calc_repository = SimpleNamespace(
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0, "as_of_trade_date": "20261012",
                "stock_return_vector": vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20261011",
                "index_return_vector": vector[:-1],
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        items = service._compute_prediction_from_repository("today")
        self.assertEqual(items, [])
        self.assertEqual(service._prediction_generation_stats["today"]["excludedByDataQuality"], 1)

    def test_formal_backfill_replaces_same_day_initial_return_with_pct_chg(self):
        calculations = {
            "000001.SZ": {
                "latest_close": 110.0,
                "as_of_trade_date": "20260930",
                "stock_return_vector": [{"date": "20260930", "return": 5.0}],
            }
        }

        class Frame:
            empty = False

            @staticmethod
            def to_dict(_orient):
                return [{"ts_code": "000001.SZ", "trade_date": "20260930", "close": 120.0, "pct_chg": 20.0}]

        self.service._append_daily_rows(calculations, {"20260930": Frame()}, ["20260930"])
        self.assertEqual(calculations["000001.SZ"]["stock_return_vector"][-1]["return"], 20.0)

    def test_history_bootstrap_and_new_stock_keep_first_source_return(self):
        """首条日线已有pct_chg/pre_close，不应为了相邻收盘配对而丢掉。"""
        def frame(rows):
            return SimpleNamespace(empty=not rows, to_dict=lambda *_args: rows)
        dates = ["20260921", "20260922"]
        stock = {"ts_code": "600825.SH", "symbol": "600825", "name": "新华传媒", "board": "主板", "market": "SSE"}
        rows = [
            {"ts_code": "600825.SH", "trade_date": dates[0], "close": 5.84, "pre_close": 5.31, "pct_chg": 9.9812},
            {"ts_code": "600825.SH", "trade_date": dates[1], "close": 6.42, "pre_close": 5.84, "pct_chg": 9.9315},
        ]
        for new_stock in (False, True):
            with self.subTest(new_stock=new_stock):
                saved = []
                existing = {"000001.SZ": {"as_of_trade_date": "20260921"}} if new_stock else {}
                self.service._calc_repository = SimpleNamespace(
                    available=True, ensure_schema=lambda: None, all_calculations=lambda: existing,
                    all_indexes=lambda: {}, upsert_market=lambda *args, **_kwargs: saved.append(args),
                    record_failure=lambda message: self.fail(message),
                )
                self.service.client.latest_trade_date = lambda: dates[-1]
                self.service.client.stock_basic = lambda **_kwargs: frame([stock])
                calendar = [(date(2026, 9, 22) - timedelta(days=offset)).strftime("%Y%m%d") for offset in range(45)]
                self.service.client.trade_cal = lambda *_args: frame([{"cal_date": day, "is_open": 1} for day in calendar])
                self.service.client.daily = lambda **kwargs: frame(rows if kwargs.get("ts_code") else [r for r in rows if r["trade_date"] == kwargs["trade_date"]])
                self.service._normalise_stock_row = lambda row: row
                self.service._is_trade_day = lambda _day: True
                self.service._latest_data_stage = lambda: "formal"
                self.service._index_daily = lambda *_args: frame(rows)
                self.service._rule_vectors_for_stock = lambda _stock, sv, iv: (sv, iv, {})
                result = self.service.update_market_data()
                self.assertTrue(result["updated"])
                calc = next(item for item in saved[-1][1] if item["ts_code"] == "600825.SH")
                self.assertEqual(calc["stock_return_vector"], [
                    {"date": "20260921", "return": 9.9812}, {"date": "20260922", "return": 9.9315},
                ])

    def test_same_direction_consolidates_overlapping_qualifying_windows(self):
        """同一个持续达标区间中的重叠窗口只计一次。"""
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": 10.0 if 3 <= index <= 5 else 0.0} for index, day in enumerate(dates, 1)]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertEqual(metrics["up"], 1)
        self.assertEqual(metrics["down"], 0)

    def test_same_direction_sustained_limit_up_counts_as_one_event(self):
        """连续上涨期间的重叠达标窗口归为一次事件。"""
        dates = [f"2026-08-{index:02d}" for index in range(1, 8)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertEqual(metrics["up"], 1)

    def test_episode_start_slides_out_of_rolling_ten_day_window(self):
        """连续事件的起始交易日离开最近十日后不再计入。"""
        dates = [f"2026-08-{index:02d}" for index in range(1, 17)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])

        self.assertEqual(metrics["up"], 0)
        self.assertEqual(len(metrics["same_direction_events"]), 0)

    def test_same_direction_counts_a_new_episode_after_threshold_cools(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        values = [10.0, 10.0, 10.0, 0.0, 0.0, 10.0, 10.0, 10.0, 0.0, 0.0]
        stock = [{"date": day, "return": value} for day, value in zip(dates, values)]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])

        self.assertEqual(metrics["up"], 2)
        self.assertEqual([item["endDate"] for item in metrics["same_direction_events"]], ["20260803", "20260807"])

    def test_price_bar_and_vector_paths_emit_the_same_same_direction_events(self):
        daily_returns = [10.0, 10.0, 10.0, 0.0, 0.0, 10.0, 10.0, 10.0, 0.0, 0.0, 10.0, 10.0, 10.0]
        vector_dates = [date(2026, 8, 1) + timedelta(days=index) for index in range(len(daily_returns))]
        stock_vector = [{"date": day.isoformat(), "return": value} for day, value in zip(vector_dates, daily_returns)]
        index_vector = [{"date": day.isoformat(), "return": 0.0} for day in vector_dates]
        close = 100.0
        stock_bars = [PriceBar(vector_dates[0] - timedelta(days=1), close)]
        for day, value in zip(vector_dates, daily_returns):
            close *= 1.0 + value / 100.0
            stock_bars.append(PriceBar(day, close))
        index_bars = [PriceBar(vector_dates[0] - timedelta(days=1), 100.0)] + [
            PriceBar(day, 100.0) for day in vector_dates
        ]

        vector_metrics = MarketService._vector_metrics(stock_vector, index_vector, BOARD_RULES[Board.MAIN])
        bar_metrics = detect_severe_abnormal(stock_bars, index_bars, Board.MAIN)

        vector_events = [
            (item["startDate"], item["endDate"], item["direction"])
            for item in vector_metrics["same_direction_events"]
        ]
        bar_events = [
            (item.start_date.strftime("%Y%m%d"), item.end_date.strftime("%Y%m%d"), "up" if item.direction.value == "上涨" else "down")
            for item in bar_metrics.same_direction_events
        ]
        self.assertEqual(vector_events, bar_events)

    def test_same_direction_excludes_event_started_before_ten_day_window(self):
        """10日计数按事件起始日，窗口前已开始的事件不计入。"""
        dates = [f"2026-08-{index:02d}" for index in range(1, 13)]
        stock = [{"date": day, "return": 10.0 if index <= 3 else 0.0} for index, day in enumerate(dates, 1)]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])

        self.assertEqual(metrics["same_direction_events"], [])
        self.assertEqual(metrics["up"], 0)

    def test_vector_dates_are_normalized_before_common_session_alignment(self):
        stock = [{"date": f"2026-08-{index:02d}", "return": 10.0} for index in range(1, 5)]
        index = [{"date": f"202608{index:02d}", "return": 0.0} for index in range(1, 5)]

        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.CHINEXT])

        self.assertEqual(metrics["up"], 1)
        self.assertEqual(metrics["same_direction_events"][0]["startDate"], "20260801")
        self.assertEqual(metrics["same_direction_events"][0]["endDate"], "20260803")

    def test_same_direction_count_is_not_reset_by_severe_window_reset(self):
        """普通公告重置只切三日基线，不清除十日内已有同向事件。"""
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN], ordinary_reset_dates=["20260806"])
        self.assertEqual(metrics["up"], 2)
        self.assertEqual(metrics["down"], 0)

    def test_iceberg_cold_like_market_events_split_by_verified_ordinary_resets(self):
        """连续窗口在两个正式普通重置边界处分段，得到三个独立事件。"""
        dates = [f"2026-10-{day:02d}" for day in range(13, 23)]
        stock = [{"date": day, "return": 10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            ordinary_reset_dates=["20261016", "20261020"],
        )

        self.assertEqual(metrics["up"], 3)
        self.assertEqual(len(metrics["same_direction_events"]), 3)

    def test_severe_reset_restarts_same_direction_ledger_at_reset_date(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": 10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], severe_reset_date="20260806"
        )

        self.assertEqual(metrics["up"], 1)
        self.assertEqual([event["startDate"] for event in metrics["same_direction_events"]], ["20260806"])
        self.assertEqual(metrics["window_lengths"][10], 5)

    def test_severe_reset_rebases_ordinary_three_day_metric(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], severe_reset_date="20260810"
        )

        self.assertEqual(metrics["window_lengths"][3], 0)
        self.assertEqual(metrics["deviations"][3], 0.0)

    def test_verified_ordinary_notice_adds_one_directional_event_and_does_not_reset_ledger(self):
        dates = [f"2026-10-{day:02d}" for day in range(13, 23)]
        stock = [{"date": day, "return": 0.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            ordinary_reset_dates=["20261017"],
            ordinary_events=[{
                "sourceId": "ordinary-notice-1", "startDate": "20261016",
                "endDate": "20261016", "direction": "up",
            }],
        )

        self.assertEqual(metrics["up"], 1)
        self.assertEqual(metrics["same_direction_events"][0]["endDate"], "20261016")
        self.assertEqual(metrics["window_lengths"][3], 1)

    def test_market_windows_are_candidates_not_formal_same_direction_count(self):
        dates = [f"2026-10-{day:02d}" for day in range(13, 23)]
        stock = [{"date": day, "return": 10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], ordinary_events=[],
        )

        self.assertGreater(metrics["same_direction_candidates"], [])
        self.assertEqual(metrics["up"], 0)
        self.assertEqual(metrics["same_direction_events"], [])

    def test_confirmed_notice_ids_are_idempotent_but_distinct_notices_count_separately(self):
        dates = [f"2026-10-{day:02d}" for day in range(13, 23)]
        stock = [{"date": day, "return": 0.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        confirmed = [
            {"sourceId": "notice-a", "endDate": "20261016", "direction": "up"},
            {"sourceId": "notice-a", "endDate": "20261016", "direction": "up"},
            {"sourceId": "notice-b", "endDate": "20261017", "direction": "up"},
        ]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], ordinary_events=confirmed,
        )

        self.assertEqual(metrics["up"], 2)
        self.assertEqual(len(metrics["same_direction_events"]), 2)

    def test_same_ordinary_fact_from_multiple_source_ids_counts_once(self):
        dates = [f"2026-10-{day:02d}" for day in range(13, 23)]
        stock = [{"date": day, "return": 0.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        facts = [
            {"sourceId": "cninfo-url-a", "eventDate": "20261016", "direction": "up", "contentHash": "a" * 64},
            {"sourceId": "cninfo-mirror-url-b", "eventDate": "20261016", "direction": "up", "contentHash": "a" * 64},
            {"sourceId": "cninfo-next-event", "eventDate": "20261017", "direction": "up", "contentHash": "a" * 64},
            {"sourceId": "cninfo-second-event-same-day", "eventDate": "20261016", "direction": "up", "contentHash": "b" * 64},
            {"sourceId": "cninfo-url-a", "eventDate": "20261016", "direction": "up", "contentHash": "c" * 64},
        ]

        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], ordinary_events=facts,
        )

        self.assertEqual(metrics["up"], 3)
        self.assertEqual([item["endDate"] for item in metrics["same_direction_events"]], ["20261016", "20261016", "20261017"])

    def test_next_day_same_direction_forecast_projects_one_unconfirmed_window_event(self):
        dates = [f"2026-10-{day:02d}" for day in range(1, 9)]
        stock = [{"date": day, "return": 0.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        stock[-2]["return"] = 12.0
        stock[-1]["return"] = 12.0
        ordinary_events = [
            {"sourceId": "ordinary-a", "endDate": "20261005", "direction": "up"},
            {"sourceId": "ordinary-b", "endDate": "20261006", "direction": "up"},
        ]
        rule = BOARD_RULES[Board.CHINEXT]
        metrics = MarketService._vector_metrics(
            stock, index, rule, ordinary_events=ordinary_events,
        )

        candidates = MarketService._next_day_rule_candidates(
            stock, index, rule, "2026-10-09", metrics,
            ordinary_events=ordinary_events, limit_price_ratio=20,
        )

        self.assertEqual(metrics["up"], 2)
        self.assertIn(
            ("same_direction_10d", "up"),
            {(item["ruleKey"], item["direction"]) for item in candidates},
        )

    def test_severe_reset_restarts_three_day_baseline_too(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            ordinary_reset_dates=["20260803"], severe_reset_date="20260810",
        )

        self.assertEqual(metrics["window_lengths"][3], 0)
        self.assertEqual(metrics["deviations"][3], 0.0)
        self.assertEqual(metrics["window_lengths"][10], 0)
        self.assertEqual(metrics["window_lengths"][30], 0)

    def test_future_severe_reset_preserves_current_ledger_until_effective_session(self):
        dates = [f"2026-10-{day:02d}" for day in range(14, 24)]
        stock = [{"date": day, "return": 2.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        ordinary = [{"sourceId": "notice-1", "endDate": "20261020", "direction": "up"}]

        current = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], ordinary_events=ordinary,
            severe_reset_date="20261026", severe_reset_dates=["20261016", "20261026"],
        )
        self.assertEqual(current["up"], 1)
        self.assertEqual(current["window_lengths"][10], 8)
        self.assertIsNotNone(current["deviations"][10])
        self.assertIsNotNone(current["deviations"][30])

        projected_stock = stock + [{"date": "20261026", "return": 2.0}]
        projected_index = index + [{"date": "20261026", "return": 0.0}]
        next_session = MarketService._vector_metrics(
            projected_stock, projected_index, BOARD_RULES[Board.MAIN], ordinary_events=ordinary,
            severe_reset_date="20261026", severe_reset_dates=["20261016", "20261026"],
        )
        self.assertEqual(next_session["up"], 0)
        self.assertEqual(next_session["window_lengths"][10], 0)
        self.assertEqual(next_session["deviations"][10], 0.0)
        self.assertEqual(next_session["deviations"][30], 0.0)

    def test_effective_reset_shows_zero_on_effective_session(self):
        dates = [f"2026-10-{day:02d}" for day in range(20, 24)]
        stock = [{"date": day, "return": 2.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], severe_reset_date="20261023",
        )

        warning = MarketService._single_warning(
            3, metrics["up_deviations"][3], metrics["down_deviations"][3],
            metrics["up_window_lengths"][3], metrics["down_window_lengths"][3], 20, -20,
        )
        self.assertEqual(metrics["window_lengths"][3], 0)
        self.assertEqual(warning["value"], "+0.00%")
        self.assertFalse(warning["upTriggered"])

    def test_future_ordinary_reset_preserves_current_three_day_metric(self):
        dates = [f"2026-10-{day:02d}" for day in range(20, 24)]
        stock = [{"date": day, "return": 2.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        current = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], ordinary_reset_dates=["20261026"],
        )
        self.assertEqual(current["window_lengths"][3], 3)

        projected = MarketService._vector_metrics(
            stock + [{"date": "20261026", "return": 2.0}],
            index + [{"date": "20261026", "return": 0.0}],
            BOARD_RULES[Board.MAIN], ordinary_reset_dates=["20261026"],
        )
        self.assertEqual(projected["window_lengths"][3], 0)
        self.assertEqual(projected["deviations"][3], 0.0)

    def test_announced_future_severe_monitor_is_visible_before_monitor_start(self):
        service = self.service
        service._clock = lambda: datetime(2026, 10, 25)  # Sunday before first monitoring session
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "301313", "riskTone": "severe-10d", "monitorType": "10日严重异动",
            "announcementDate": "2026-10-23", "monitorStartDate": "2026-10-26",
            "monitorEndDate": "2026-11-06", "monitorDates": ["2026-10-26", "2026-10-27"],
            "ruleResetConfirmed": True,
        }]})
        stock = {"ts_code": "301313.SZ", "symbol": "301313", "name": "凡拓数创"}

        monitoring = service._active_monitor_for_stock(stock)

        self.assertIsNotNone(monitoring)
        self.assertFalse(monitoring["active"])
        self.assertTrue(monitoring["confirmedPendingStart"])
        self.assertEqual(monitoring["riskTone"], "severe-10d")
        self.assertEqual(monitoring["monitorStartDate"], "20261026")

    def test_ordinary_reset_does_not_reset_severe_deviation_windows(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]

        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], ordinary_reset_dates=["20260810"]
        )

        self.assertEqual(metrics["window_lengths"][3], 0)
        self.assertEqual(metrics["deviations"][3], 0.0)
        self.assertEqual(metrics["window_lengths"][10], 10)
        self.assertAlmostEqual(metrics["deviations"][10], 115.8925, places=3)

    def test_three_day_same_direction_uses_each_boards_ordinary_threshold(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 5)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]

        main = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        chinext = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.CHINEXT])
        star = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.STAR])
        bse = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.BSE])

        self.assertEqual(main["up"], 1)
        self.assertEqual(chinext["up"], 0)
        self.assertEqual(star["up"], 0)
        self.assertEqual(bse["up"], 0)

    def test_single_stock_metrics_keep_downside_extremes_and_same_direction_count(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": -10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertLessEqual(metrics["down_deviations"][10], -50.0)
        self.assertEqual(metrics["down"], 1)
        status, _ = MarketService._status_for_metrics(
            metrics["deviations"], metrics["up"], BOARD_RULES[Board.MAIN],
            metrics["down_deviations"], metrics["down"],
        )
        self.assertEqual(status, "触及")

    def test_same_compatibility_count_uses_either_direction(self):
        """兼容字段 same 必须覆盖下跌同向达到阈值的情况。"""
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock = [{"date": day, "return": -10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertEqual(metrics["up"], 0)
        self.assertEqual(metrics["down"], 1)
        self.assertEqual(metrics["same"], 1)

    def test_same_direction_does_not_pair_returns_without_common_dates(self):
        """无共同日期时不能按数组位置错配股票和指数收益。"""
        stock = [{"date": f"2026-08-{index:02d}", "return": 10.0} for index in range(1, 5)]
        index = [{"date": f"2026-09-{index:02d}", "return": 0.0} for index in range(1, 5)]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertEqual(metrics["up"], 0)
        self.assertIsNone(metrics["deviations"][3])

    def test_ten_day_vector_window_can_use_ten_daily_returns(self):
        dates = [f"2026-08-{index:02d}" for index in range(1, 12)]
        stock = [{"date": day, "return": 8.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertGreaterEqual(metrics["deviations"][10], 100.0)
        self.assertEqual(metrics["window_lengths"][10], 10)

    def test_stock_name_initials_are_recomputed_from_name(self):
        row = MarketService._normalise_stock_row({
            "ts_code": "002975.SZ", "symbol": "002975", "name": "博杰股份",
            "exchange": "SZSE", "name_initials": "WRONG",
        })
        self.assertEqual(row["nameInitials"], "BJGF")

    def test_normalise_stock_derives_price_limit_for_known_active_board(self):
        row = MarketService._normalise_stock_row({
            "ts_code": "000001.SZ", "symbol": "000001", "name": "平安银行",
            "market": "主板", "exchange": "SZSE", "list_status": "L",
        })
        self.assertTrue(row["priceLimitEnabled"])

    def test_normalise_stock_keeps_unknown_exchange_conservative(self):
        row = MarketService._normalise_stock_row({
            "ts_code": "X00001", "symbol": "000001", "name": "未知股票",
            "market": "OTHER", "exchange": "OTHER", "list_status": "L",
        })
        self.assertIsNone(row["priceLimitEnabled"])

    def test_single_stock_next_day_candidates_include_upside_and_downside_rules(self):
        dates = [f"2026-09-{day:02d}" for day in range(1, 31)]
        index = [{"date": day, "return": 0.0} for day in dates]
        up_stock = [{"date": day, "return": 0.0} for day in dates]
        down_stock = [{"date": day, "return": 0.0} for day in dates]
        up_stock[-2]["return"] = up_stock[-1]["return"] = 8.0
        down_stock[-2]["return"] = down_stock[-1]["return"] = -8.0
        rule = BOARD_RULES[Board.MAIN]
        up_metrics = MarketService._vector_metrics(up_stock, index, rule)
        down_metrics = MarketService._vector_metrics(down_stock, index, rule)

        upside = MarketService._next_day_rule_candidates(up_stock, index, rule, "2026-10-01", up_metrics, limit_price_ratio=10)
        downside = MarketService._next_day_rule_candidates(down_stock, index, rule, "2026-10-01", down_metrics, limit_price_ratio=10)

        self.assertIn(("ordinary_3d", "up"), {(item["ruleKey"], item["direction"]) for item in upside})
        self.assertIn(("ordinary_3d", "down"), {(item["ruleKey"], item["direction"]) for item in downside})

    def test_single_stock_next_day_counts_projected_overlapping_window(self):
        stock = [{"date": f"2026-09-{day:02d}", "return": value} for day, value in enumerate((12.0, 12.0, 12.0, 0.0, 0.0, 12.0, 12.0, 12.0), 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        rule = BOARD_RULES[Board.CHINEXT]
        metrics = MarketService._vector_metrics(stock, index, rule)

        candidates = MarketService._next_day_rule_candidates(
            stock, index, rule, "2026-09-09", metrics, limit_price_ratio=20,
        )

        self.assertEqual(metrics["up"], 2)
        self.assertNotIn(("same_direction_10d", "up"), {(item["ruleKey"], item["direction"]) for item in candidates})

    def test_four_consecutive_limit_up_days_count_as_one_overlapping_episode(self):
        """四连板中的连续重叠达标窗口只计一次。"""
        dates = [f"2026-10-{day:02d}" for day in range(1, 5)]
        stock = [{"date": day, "return": 10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = MarketService._vector_metrics(stock, index, BOARD_RULES[Board.MAIN])
        self.assertEqual(metrics["up"], 1)
        self.assertEqual([event["endDate"] for event in metrics["same_direction_events"]], ["20261003"])

    def test_ten_day_reset_does_not_suppress_single_stock_thirty_day_candidate(self):
        dates = [f"2026-09-{day:02d}" for day in range(1, 21)]
        stock = [{"date": day, "return": 0.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        for position in range(9, 20):
            stock[position]["return"] = 10.0
        stock[19]["return"] = 10.0
        rule = BOARD_RULES[Board.CHINEXT]
        metrics = MarketService._vector_metrics(stock, index, rule, "2026-09-11", False)

        candidates = MarketService._next_day_rule_candidates(
            stock, index, rule, "2026-09-21", metrics,
            rule_reset_date="2026-09-11", reset_window=10, limit_price_ratio=20,
        )

        self.assertIn(("severe_30d", "up"), {(item["ruleKey"], item["direction"]) for item in candidates})

    def test_prediction_checks_ten_day_line_for_next_day_scope(self):
        """次日预测不能只检查 30 日线，10 日接近 +100% 也必须入选。"""
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        # One terminal move keeps the 10 日偏离 close to +100% without already
        # reaching the main-board same-direction threshold in the current data.
        stock_vector = [{"date": day, "return": 96.0 if index == 29 else 0.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"001216.SZ": {
                "ts_code": "001216.SZ", "latest_close": 28.04,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"000002.SH": {
                "index_code": "000002.SH", "latest_close": 11.3, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "001216.SZ", "symbol": "001216", "name": "华瓷股份",
            "market": "SSE", "board": "主板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("next_day")
        self.assertEqual({item["ruleKey"] for item in items}, {"severe_10d"})
        self.assertTrue(any(item["ruleKey"] == "severe_10d" for item in items))

    def test_prediction_emits_separate_cards_for_ten_and_thirty_day_lines(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": 6.0 if index < 20 else 9.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("today")
        by_rule = {item["ruleKey"]: item for item in items}
        self.assertEqual(sorted(by_rule), ["severe_10d", "severe_30d"])
        self.assertTrue(by_rule["severe_10d"]["triggerCondition"].startswith("涨幅达 "))
        self.assertTrue(by_rule["severe_30d"]["triggerCondition"].startswith("涨幅达 "))
        self.assertTrue(by_rule["severe_10d"]["triggered"])
        self.assertEqual(by_rule["severe_10d"]["alertText"], "已触发")
        expected_trigger = (2.0 / 1.09 ** 9 - 1.0) * 100.0
        self.assertEqual(by_rule["severe_10d"]["triggerValue"], f"{expected_trigger:+.2f}%")
        # 已触发卡仍显示达到阈值所需的目标日涨幅，不能退化成固定规则阈值。
        self.assertNotEqual(by_rule["severe_10d"]["triggerValue"], "+100.00%")
        self.assertNotEqual(by_rule["severe_30d"]["triggerValue"], "+200.00%")

    def test_today_prediction_drops_unreachable_pending_thirty_day_card(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": 0.0 if index < 20 else 8.5} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("today")
        by_rule = {item["ruleKey"]: item for item in items}
        self.assertIn("severe_10d", by_rule)
        self.assertTrue(by_rule["severe_10d"]["triggered"])
        self.assertNotIn("severe_30d", by_rule)

    def test_same_direction_is_a_prediction_card(self):
        service = self.service
        service.set_monitor_provider(lambda: {"items": [], "dataQuality": {"sourceHealth": {"issuerBackup": "available"}}})
        vector = [{"date": f"2026-09-{index:02d}", "return": 0.0} for index in range(1, 11)]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {"ts_code": "000001.SZ", "latest_close": 10.0, "as_of_trade_date": "20260910", "stock_return_vector": vector}},
            all_indexes=lambda: {"399107.SZ": {"index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260910", "index_return_vector": vector}},
        )
        service._stock_rows = lambda: [{"ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票", "market": "SZSE", "board": "主板", "isST": False}]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service._vector_metrics = lambda *_args, **_kwargs: {"deviations": {3: None, 10: 0.0, 30: None}, "window_lengths": {3: None, 10: 10, 30: None}, "up": 4, "down": 0}
        items = service._compute_prediction_from_repository("today")
        self.assertTrue(any(item["ruleKey"] == "same_direction_10d" and item["triggered"] for item in items))

    def test_monitored_stock_adds_only_ordinary_short_window_prediction_card(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock_vector = [{"date": day, "return": 8.0 if index >= 8 else 0.0} for index, day in enumerate(dates, 1)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {"ts_code": "000001.SZ", "latest_close": 10.0, "as_of_trade_date": "20260810", "stock_return_vector": stock_vector}},
            all_indexes=lambda: {"399107.SZ": {"index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260810", "index_return_vector": index_vector}},
        )
        service._stock_rows = lambda: [{"ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票", "market": "SZSE", "board": "主板", "isST": False}]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service.set_monitor_provider(lambda: {"items": [{"symbol": "000001", "riskTone": "severe-10d"}]})
        keys = {item["ruleKey"] for item in service._compute_prediction_from_repository("today")}
        self.assertIn("ordinary_3d", keys)
        self.assertNotIn("same_direction_10d", keys)

    def test_independent_risk_prompt_keeps_ordinary_prediction_card(self):
        """独立风险提示事实不抑制严重监管股票的普通预警卡。"""
        service = self.service
        service.set_clock(lambda: datetime(2026, 10, 19))
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock_vector = [{"date": day, "return": 8.0 if index >= 8 else 0.0} for index, day in enumerate(dates, 1)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"600825.SH": {"ts_code": "600825.SH", "latest_close": 10.0, "as_of_trade_date": "20260810", "stock_return_vector": stock_vector}},
            all_indexes=lambda: {"000002.SH": {"index_code": "000002.SH", "latest_close": 10.0, "as_of_trade_date": "20260810", "index_return_vector": index_vector}},
        )
        service._stock_rows = lambda: [{"ts_code": "600825.SH", "symbol": "600825", "name": "新华传媒", "market": "SSE", "board": "主板", "isST": False}]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service.set_monitor_provider(lambda: {"items": [
            {"symbol": "600825", "riskTone": "severe-10d", "monitorDates": ["2026-10-19"], "monitorEndDate": "2026-10-23"},
            {"symbol": "600825", "riskTone": "ordinary", "sourceRelation": "ordinary-independent", "monitorDates": ["2026-10-19"], "monitorEndDate": "2026-10-29"},
        ]})
        keys = {item["ruleKey"] for item in service._compute_prediction_from_repository("today")}
        self.assertIn("ordinary_3d", keys)

    def test_same_dataset_merge_deduplicates_by_rule_and_target_date(self):
        merged = MarketService._merge_prediction_items(
            [{"predictionKey": "688137.SH-severe_10d-20261008", "triggered": True}],
            [
                {"predictionKey": "688137.SH-severe_30d-20261008", "triggered": False},
                {"predictionKey": "688137.SH-severe_10d-20261008", "triggered": False},
                {"predictionKey": "301190.SZ-severe_10d-20261008", "triggered": False},
            ],
        )
        self.assertEqual([item["predictionKey"] for item in merged], [
            "688137.SH-severe_10d-20261008", "688137.SH-severe_30d-20261008", "301190.SZ-severe_10d-20261008",
        ])

    def test_legacy_trigger_text_is_not_rewritten(self):
        merged = MarketService._merge_prediction_items(
            [{"predictionKey": "301190.SZ-10d", "trigger": "已达到阈值", "triggered": True}],
            [],
        )
        self.assertEqual(merged[0]["trigger"], "已达到阈值")

    def test_best_window_can_be_shorter_than_rule_horizon(self):
        # 历史不足 10 日时，在全部可用尾部区间中选择最大上涨偏离。
        stock = [{"date": f"2026-09-{index:02d}", "return": value} for index, value in enumerate([0, 0, 0, 0, 0, 0, 0, 10], 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        value, window = MarketService._best_vector_deviation(stock, index, 10)
        self.assertEqual(window, 1)
        self.assertAlmostEqual(value, 10.0)

    def test_ten_day_window_uses_maximum_tail_interval(self):
        # 10 日规则允许在最近 10 个交易日内选择最大上涨区间。
        stock = [{"date": f"2026-10-{index:02d}", "return": value} for index, value in enumerate([0, 0, 0, 0, 0, 0, 10], 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        value, window = MarketService._best_vector_deviation(stock, index, 10)
        self.assertEqual(window, 1)
        self.assertAlmostEqual(value, 10.0)

    def test_window_must_end_at_latest_common_day(self):
        # 早期峰值已结束，不能继续作为当前偏离；只比较以最新日为终点的区间。
        values = [0.0, 0.0, 10.0, 10.0, 1.0, 1.0, 1.0, 1.0, -5.0, -50.0]
        stock = [{"date": f"2026-10-{index:02d}", "return": value} for index, value in enumerate(values, 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        value, window = MarketService._best_vector_deviation(stock, index, 10)
        self.assertEqual(window, 2)
        self.assertAlmostEqual(value, -52.5)

    def test_best_trailing_window_matches_nearshore_october_16_reference(self):
        # 10/16 正式股票/指数向量的最佳、且以当日为终点的 30 日窗口为 23 日 +142.33%。
        stock_values = [-11.288566243194207, -6.205673758865249, 5.40933546604625, 0.3172851427783119, -12.307480748074806,
            -2.540379488787836, -0.933226065969428, 15.332142277082994, 0.9012815096465232,
            -2.763433356594558, -8.138366585330846, 19.999999999999996, 0.390625,
            8.949416342412464, 18.75, -0.7218045112781901, 20.00403918004645,
            4.76270615954224, -1.3333333333333308, 1.9619016606968296, 2.259481037924171,
            10.360712054965626, 13.47010965688007, -6.47795997256686, 7.453333333333334,
            -8.81623030152625, -6.674831598285369, 4.403616214639827, 5.572625698324041,
            -7.785421352030697]
        index_values = [-1.8500547629862083, 1.3379062879610215, -2.1878816113135025, -1.8171511875105129, -0.3975960138890122,
            -2.098146111894672, 2.419858845212697, -1.5187023705216407, -0.6874061358065564,
            -0.6860883911408822, -1.0084129791510188, -1.6176127885134115, 1.5502535847651044,
            4.138481573697117, -0.6124729734010681, 2.8851695173508496, 0.29368927485928786,
            0.4559439043958502, -0.2515011935436129, -2.347117525427578, -4.062688054297759,
            0.8584941044244676, -2.5063236839167446, -4.815785980405163, 0.06472461242996719,
            -2.096040772226626, 0.03195437708378712, -3.287593869718375, -1.5023498872710483,
            -0.06399317406142746]
        dates = [f"2026-10-{index:02d}" for index in range(1, 31)]
        stock = [{"date": day, "return": value} for day, value in zip(dates, stock_values)]
        index = [{"date": day, "return": value} for day, value in zip(dates, index_values)]
        value, window = MarketService._best_vector_deviation(stock, index, 30)
        self.assertEqual(window, 23)
        self.assertAlmostEqual(value, 142.3258, places=3)

    def test_today_severe_card_is_retained_when_same_rule_is_in_monitor(self):
        service = self.service
        service.set_monitor_provider(lambda: {"items": [{"symbol": "301190", "riskTone": "severe-10d"}]})
        monitored = service._monitored_rule_codes()
        severe = {"ts_code": "301190.SZ", "symbol": "301190", "ruleKey": "severe_10d"}
        ordinary = {"ts_code": "301190.SZ", "symbol": "301190", "ruleKey": "ordinary_3d"}
        self.assertTrue(service._prediction_item_allowed(severe, monitored, "today"))
        self.assertTrue(service._prediction_item_allowed(ordinary, monitored, "today"))

    def test_seven_valid_days_can_trigger_ten_day_prediction(self):
        stock = [{"date": f"2026-09-{index:02d}", "return": 0.0 if index < 7 else 100.0} for index in range(1, 8)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        value, window = MarketService._best_vector_deviation(stock, index, 10)
        self.assertEqual(window, 1)
        self.assertGreaterEqual(value, 100.0)

    def test_three_day_window_uses_maximum_interval_ending_at_latest_date(self):
        stock = [{"date": f"2026-09-{index:02d}", "return": value} for index, value in enumerate([80.0, 0.0, 0.0, 0.0, 0.0], 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        value, window = MarketService._best_vector_deviation(stock, index, 3)
        self.assertEqual(window, 1)
        self.assertAlmostEqual(value, 0.0)

    def test_index_mapping_uses_market_benchmarks(self):
        self.assertEqual("399107.SZ", _index_code_for_stock({"market": "SZSE", "board": "主板"}))
        self.assertEqual("399102.SZ", _index_code_for_stock({"market": "SZSE", "board": "创业板"}))

    def test_expired_monitor_snapshot_does_not_grant_short_card_eligibility(self):
        service = self.service
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "000001", "riskTone": "severe-10d",
            "monitorDates": ["2026-09-01", "2026-09-02"], "monitorEndDate": "2026-09-02",
        }]})
        self.assertNotIn("__severe_monitor__", service._monitored_rule_codes())

    def test_today_prediction_accepts_seven_valid_days_at_ten_day_threshold(self):
        service = self.service
        dates = [f"2026-09-{index:02d}" for index in range(1, 8)]
        stock_vector = [{"date": day, "return": 12.0} for day in dates]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"600825.SH": {
                "ts_code": "600825.SH", "latest_close": 10.0,
                "as_of_trade_date": "20260907", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"000002.SH": {
                "index_code": "000002.SH", "latest_close": 100.0, "as_of_trade_date": "20260907",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "600825.SH", "symbol": "600825", "name": "新华传媒",
            "market": "SSE", "board": "主板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("today")
        severe = [item for item in items if item["ruleKey"] == "severe_10d"]
        self.assertEqual(len(severe), 1)
        self.assertTrue(severe[0]["triggered"])
        self.assertTrue(severe[0]["deviation"].startswith("7日 "))

    def test_suspension_gap_retains_raw_vectors_for_event_ledger(self):
        """原始向量供同向事件账本复核；偏离窗口另按 resetDate 起算。"""
        index = [{"date": day, "return": 0.0} for day in ("2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25")]
        stock = [
            {"date": "2026-09-21", "return": 80.0},
            {"date": "2026-09-22", "return": 10.0},
            {"date": "2026-09-25", "return": 5.0},
        ]
        trimmed_stock, trimmed_index, meta = MarketService._trim_vectors_after_suspension(stock, index)
        self.assertEqual([item["date"] for item in trimmed_stock], ["2026-09-21", "2026-09-22", "2026-09-25"])
        self.assertEqual([item["date"] for item in trimmed_index], ["2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25"])
        self.assertEqual(meta["resetDate"], "20260925")
        self.assertFalse(meta["suspended"])

    def test_severe_announcement_reset_keeps_partial_windows_calculable(self):
        """公告重置生效日作为新基线，受影响指标归零。"""
        service = self.service
        service._clock = lambda: datetime(2026, 10, 10)
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "301190", "riskTone": "severe-30d",
            "monitorDates": ["2026-10-09", "2026-10-10", "2026-10-13"],
            "monitorEndDate": "2026-10-22",
            "ruleResetConfirmed": True,
            "ruleResetDate": "20261010",
            "resetEvidence": reset_evidence("severe-30d"),
        }]})
        stock = {"ts_code": "301190.SZ", "symbol": "301190"}
        stock_vector = [
            {"date": "2026-10-08", "return": 80.0},
            {"date": "2026-10-09", "return": 10.0},
            {"date": "2026-10-10", "return": 20.0},
        ]
        index_vector = [{"date": item["date"], "return": 0.0} for item in stock_vector]
        trimmed_stock, trimmed_index, meta = service._rule_vectors_for_stock(
            stock, stock_vector, index_vector
        )
        self.assertEqual(meta["ruleResetDate"], "20261010")
        self.assertEqual([item["date"] for item in trimmed_stock], ["2026-10-08", "2026-10-09", "2026-10-10"])
        self.assertEqual(service._active_monitor_for_stock(stock)["riskTone"], "severe-30d")
        self.assertEqual(meta["ruleResetScope"], "severe")
        metrics = service._vector_metrics(trimmed_stock, trimmed_index, BOARD_RULES[Board.CHINEXT], severe_reset_date=meta["severeResetDate"])
        self.assertEqual(metrics["window_lengths"][30], 0)
        self.assertEqual(metrics["deviations"][30], 0.0)

    def test_official_severe_notice_reset_date_survives_broker_primary_label(self):
        """10/08 官方公告确认触发周期结束后，从 10/09 的收益区间重新累计。"""
        service = self.service
        service._clock = lambda: datetime(2026, 10, 16)
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "301190", "riskTone": "severe-10d",
            "sourceType": "broker-risk-alert", "sourceRole": "broker_primary",
            "ruleResetConfirmed": True, "ruleResetDate": "20261009",
            "resetEvidence": reset_evidence("severe-10d"),
            "monitorDates": ["2026-10-09", "2026-10-12", "2026-10-13"],
            "monitorEndDate": "2026-10-22",
        }]})
        stock = {"ts_code": "301190.SZ", "symbol": "301190"}
        dates = ["2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13"]
        stock_vector = [{"date": day, "return": 50.0 if day == dates[0] else 2.0} for day in dates]
        index_vector = [{"date": day, "return": 0.0} for day in dates]

        trimmed_stock, trimmed_index, meta = service._rule_vectors_for_stock(stock, stock_vector, index_vector)

        self.assertEqual(meta["ruleResetDate"], "20261009")
        self.assertEqual([item["date"] for item in trimmed_stock], dates)
        self.assertEqual([item["date"] for item in trimmed_index], dates)
        metrics = service._vector_metrics(trimmed_stock, trimmed_index, BOARD_RULES[Board.CHINEXT], severe_reset_date=meta["severeResetDate"])
        self.assertAlmostEqual(metrics["deviations"][3], 6.1208, places=3)
        self.assertEqual(metrics["window_lengths"][30], 3)

    def test_official_ordinary_reset_fact_is_independent_of_monitoring_cards(self):
        service = self.service
        service.set_monitor_provider(lambda: {"items": [], "resetFacts": [{
            "symbol": "600825", "riskTone": "ordinary-abnormality",
            "ruleResetConfirmed": True, "ruleResetDate": "20261009",
            "resetEvidence": reset_evidence("ordinary-abnormality"),
            "announcementDate": "20261008", "eventDate": "20261008",
            "eventDirection": "up", "countsForSameDirection": True, "monitorDates": [],
        }]})
        stock = {"ts_code": "600825.SH", "symbol": "600825"}
        stock_vector = [{"date": "20261008", "return": 30.0}, {"date": "20261009", "return": 1.0}]
        index_vector = [{"date": "20261008", "return": 0.0}, {"date": "20261009", "return": 0.0}]

        _stock, _index, meta = service._rule_vectors_for_stock(stock, stock_vector, index_vector)

        self.assertEqual(meta["ruleResetDate"], "20261009")
        self.assertEqual(meta["ruleResetScope"], "ordinary")
        self.assertEqual(meta["ordinaryResetDates"], ["20261009"])
        self.assertEqual(meta["ordinaryEvents"][0]["endDate"], "20261008")
        self.assertEqual(meta["ordinaryEvents"][0]["direction"], "up")
        self.assertIsNone(service._active_monitor_for_stock(stock))

    def test_ambiguous_ordinary_notice_direction_is_resolved_from_event_window(self):
        service = self.service
        dates = ["20261001", "20261002", "20261003", "20261006"]
        stock = [{"date": day, "return": 10.0 if day != "20261006" else 0.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = service._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            ordinary_events=[{
                "sourceId": "ordinary-up", "eventDate": "20261003",
                "direction": "", "countsForSameDirection": True,
            }],
        )
        self.assertEqual(metrics["up"], 1)
        self.assertEqual(metrics["down"], 0)
        self.assertEqual(metrics["same_direction_events"][0]["directionSource"], "market-calculation")
        self.assertEqual(metrics["unresolved_same_direction_events"], [])

    def test_ambiguous_ordinary_notice_down_direction_is_resolved_from_event_window(self):
        service = self.service
        dates = ["20261001", "20261002", "20261003"]
        stock = [{"date": day, "return": -10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = service._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            ordinary_events=[{
                "sourceId": "ordinary-down", "eventDate": "20261003",
                "direction": "", "countsForSameDirection": True,
            }],
        )
        self.assertEqual(metrics["up"], 0)
        self.assertEqual(metrics["down"], 1)
        self.assertEqual(metrics["same_direction_events"][0]["directionSource"], "market-calculation")

    def test_ambiguous_ordinary_notice_without_aligned_window_is_pending(self):
        service = self.service
        dates = ["20261001", "20261002"]
        stock = [{"date": day, "return": 10.0} for day in dates]
        index = [{"date": day, "return": 0.0} for day in dates]
        metrics = service._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            ordinary_events=[{
                "sourceId": "ordinary-pending", "eventDate": "20261002",
                "direction": "", "countsForSameDirection": True,
            }],
        )
        self.assertEqual(metrics["up"], 0)
        self.assertEqual(metrics["down"], 0)
        self.assertEqual(metrics["unresolved_same_direction_events"][0]["directionStatus"], "pending_verification")

    def test_latest_reset_summary_scope_matches_latest_fact(self):
        service = self.service
        service.set_monitor_provider(lambda: {"items": [
            {
                "symbol": "600825", "riskTone": "severe-30d",
                "ruleResetConfirmed": True, "ruleResetDate": "20261009",
                "resetEvidence": reset_evidence("severe-30d"),
                "announcementDate": "20261008",
            },
        ], "resetFacts": [{
            "symbol": "600825", "riskTone": "ordinary-abnormality",
            "ruleResetConfirmed": True, "ruleResetDate": "20261012",
            "resetEvidence": reset_evidence("ordinary-abnormality"),
            "announcementDate": "20261011", "monitorDates": [],
        }]})
        stock = {"ts_code": "600825.SH", "symbol": "600825"}
        vector = [{"date": day, "return": 1.0} for day in ("20261009", "20261012")]

        _, _, meta = service._rule_vectors_for_stock(
            stock, vector, [{"date": item["date"], "return": 0.0} for item in vector]
        )

        self.assertEqual(meta["severeResetDate"], "20261009")
        self.assertEqual(meta["ordinaryResetDates"], ["20261012"])
        self.assertEqual(meta["ruleResetDate"], "20261012")
        self.assertEqual(meta["ruleResetScope"], "ordinary")
        self.assertEqual(meta["ruleResetWindow"], 3)

    def test_risk_prompt_cannot_be_used_as_ordinary_reset_even_with_reset_fields(self):
        service = self.service
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "600825", "riskTone": "ordinary",
            "ruleResetConfirmed": True, "ruleResetDate": "20261009",
            "resetEvidence": reset_evidence("ordinary-abnormality"),
        }], "resetFacts": []})
        stock = {"ts_code": "600825.SH", "symbol": "600825"}
        vector = [{"date": "20261008", "return": 30.0}, {"date": "20261009", "return": 1.0}]

        _, _, meta = service._rule_vectors_for_stock(
            stock, vector, [{"date": item["date"], "return": 0.0} for item in vector]
        )

        self.assertEqual(meta["ruleResetDate"], "")

    def test_ten_day_announcement_reset_does_not_cut_rolling_thirty_day_window(self):
        daily_return = ((1 + 142.32581068 / 100) ** (1 / 23) - 1) * 100
        stock = [{"date": f"2026-09-{day:02d}", "return": daily_return} for day in range(1, 24)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.CHINEXT], ordinary_reset_dates=["20260918"]
        )
        self.assertEqual(metrics["window_lengths"][30], 23)
        self.assertAlmostEqual(metrics["deviations"][30], 142.32581068, places=6)
        self.assertEqual(metrics["window_lengths"][10], 10)

    def test_xinhua_resume_retains_raw_vectors_for_event_ledger(self):
        """新华传媒复牌保留原始向量，计算层按复牌首个有效日重置偏离。"""
        service = self.service
        service._clock = lambda: datetime(2026, 10, 16)
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "600825", "riskTone": "severe-10d", "sourceType": "issuer-disclosure",
            "monitorType": "10日严重异动",
            "monitorDates": ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16"],
            "monitorEndDate": "2026-10-23",
            "ruleResetConfirmed": True, "ruleResetDate": "20261013",
            "resetEvidence": reset_evidence("severe-10d"),
        }]})
        service.client.suspend_d = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"ts_code": "600825.SH", "trade_date": day, "suspend_type": "S"}
            for day in ("20261013", "20261014", "20261015")
        ])
        stock = {"ts_code": "600825.SH", "symbol": "600825"}
        stock_vector = [
            {"date": "2026-10-12", "return": 10.0},
            {"date": "2026-10-16", "return": 5.0},
        ]
        index_vector = [{"date": day, "return": 0.0} for day in ("2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16")]
        trimmed_stock, trimmed_index, meta = service._rule_vectors_for_stock(stock, stock_vector, index_vector)
        self.assertEqual([item["date"] for item in trimmed_stock], ["2026-10-12", "2026-10-16"])
        self.assertEqual([item["date"] for item in trimmed_index], ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16"])
        self.assertEqual(meta["resetDate"], "20261016")
        self.assertEqual(meta["ruleResetDate"], "20261013")
        self.assertEqual(service._active_monitor_for_stock(stock)["monitorType"], "10日严重异动")

    def test_history_prefix_is_not_an_internal_suspension_gap(self):
        stock = [{"date": day, "return": 1.0} for day in ("20260922", "20260923")]
        index = [{"date": day, "return": 0.0} for day in ("20260918", "20260921", "20260922", "20260923")]
        self.service.client.suspend_d = lambda *_args: self.fail("prefix coverage must not query suspension")
        _, _, meta = self.service._rule_vectors_for_stock({"ts_code": "600825.SH"}, stock, index)
        self.assertEqual(meta["missingDates"], [])
        self.assertEqual(meta["priceResetDates"], [])
        self.assertFalse(meta.get("suspensionGapUnverified", False))

    def test_xinhua_prefix_does_not_invalidate_confirmed_october_resume(self):
        stock = [{"date": day, "return": 1.0} for day in ("20260922", "20261012", "20261016")]
        index = [{"date": day, "return": 0.0} for day in (
            "20260918", "20260921", "20260922", "20261012", "20261013", "20261014", "20261015", "20261016",
        )]
        calls = []
        def suspend(start, end):
            calls.append((start, end))
            return SimpleNamespace(to_dict=lambda *_args: [
                {"ts_code": "600825.SH", "trade_date": day, "suspend_type": "S"}
                for day in ("20261013", "20261014", "20261015")
            ])
        self.service.client.suspend_d = suspend
        _, _, meta = self.service._rule_vectors_for_stock({"ts_code": "600825.SH"}, stock, index)
        self.assertEqual(calls, [("20261013", "20261015")])
        self.assertEqual(meta["priceResetDates"], ["20261016"])
        self.assertEqual(meta["lastStockDateBeforeGap"], "20261012")
        self.assertFalse(meta.get("suspensionGapUnverified", False))

    def test_old_internal_gap_is_covered_by_effective_severe_reset(self):
        self.service.set_monitor_provider(lambda: {"items": [], "resetFacts": [{
            "symbol": "000001", "riskTone": "severe-10d", "ruleResetConfirmed": True,
            "ruleResetDate": "20261012", "resetEvidence": reset_evidence("severe-10d"),
        }]})
        self.service.client.suspend_d = lambda *_args: self.fail("pre-reset gap must not require suspension lookup")
        stock = [{"date": day, "return": 1.0} for day in ("20261008", "20261012", "20261013")]
        index = [{"date": day, "return": 0.0} for day in ("20261008", "20261009", "20261012", "20261013")]
        _, _, context = self.service._rule_vectors_for_stock({"symbol": "000001", "ts_code": "000001.SZ"}, stock, index)
        self.assertEqual(context["severeResetDate"], "20261012")
        self.assertFalse(context.get("suspensionGapUnverified", False))

    def test_ordinary_or_future_reset_does_not_cover_gap_for_long_windows(self):
        for tone, effective in (("ordinary-abnormality", "20261012"), ("severe-10d", "20261014")):
            with self.subTest(tone=tone):
                self.service.set_monitor_provider(lambda tone=tone, effective=effective: {"items": [], "resetFacts": [{
                    "symbol": "000001", "riskTone": tone, "ruleResetConfirmed": True,
                    "ruleResetDate": effective, "resetEvidence": reset_evidence(tone),
                }]})
                self.service.client.suspend_d = lambda *_args: SimpleNamespace(to_dict=lambda *_a, **_k: [])
                stock = [{"date": day, "return": 1.0} for day in ("20261008", "20261012", "20261013")]
                index = [{"date": day, "return": 0.0} for day in ("20261008", "20261009", "20261012", "20261013")]
                _, _, context = self.service._rule_vectors_for_stock({"symbol": "000001", "ts_code": "000001.SZ"}, stock, index)
                self.assertTrue(context.get("suspensionGapUnverified", False))

    def test_gap_after_effective_severe_reset_remains_unverified(self):
        self.service.set_monitor_provider(lambda: {"items": [], "resetFacts": [{
            "symbol": "000001", "riskTone": "severe-10d", "ruleResetConfirmed": True,
            "ruleResetDate": "20261012", "resetEvidence": reset_evidence("severe-10d"),
        }]})
        self.service.client.suspend_d = lambda *_args: SimpleNamespace(to_dict=lambda *_a, **_k: [])
        stock = [{"date": day, "return": 1.0} for day in ("20261008", "20261012", "20261014")]
        index = [{"date": day, "return": 0.0} for day in ("20261008", "20261012", "20261013", "20261014")]
        _, _, context = self.service._rule_vectors_for_stock({"symbol": "000001", "ts_code": "000001.SZ"}, stock, index)
        self.assertTrue(context.get("suspensionGapUnverified", False))

    def test_latest_suspension_uses_its_own_preceding_stock_date(self):
        stock = [{"date": day, "return": 1.0} for day in ("20261009", "20261013", "20261016")]
        index = [{"date": day, "return": 0.0} for day in (
            "20261009", "20261012", "20261013", "20261014", "20261015", "20261016",
        )]
        _, _, meta = self.service._trim_vectors_after_suspension(stock, index)
        self.assertEqual(meta["lastStockDateBeforeGap"], "20261013")
        self.assertEqual(meta["resetDate"], "20261016")

    def test_severe_notice_effective_during_pause_resets_again_on_first_resumed_session(self):
        self.service.set_monitor_provider(lambda: {
            "items": [],
            "resetFacts": [{
                "sourceId": "severe-during-pause", "symbol": "000001", "riskTone": "severe-10d",
                "ruleResetConfirmed": True, "ruleResetDate": "20260923",
                "resetEvidence": reset_evidence("severe-10d"),
            }],
            "dataQuality": {"sourceHealth": {"issuerBackup": "available"}},
        })
        self.service.client.suspend_d = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [
            {"ts_code": "000001.SZ", "trade_date": day, "suspend_type": "S"}
            for day in ("20260923", "20260924")
        ])
        stock = [
            {"date": "20260921", "return": 8.0},
            {"date": "20260922", "return": 8.0},
            {"date": "20260925", "return": 5.0},
        ]
        index = [{"date": day, "return": 0.0} for day in ("20260921", "20260922", "20260923", "20260924", "20260925")]
        _, _, context = self.service._rule_vectors_for_stock(
            {"symbol": "000001", "ts_code": "000001.SZ"}, stock, index,
        )
        self.assertEqual(context["priceResetDates"], ["20260925"])
        self.assertIn("20260925", context["severeResetDates"])
        metrics = self.service._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN],
            severe_reset_dates=context["severeResetDates"],
            price_reset_dates=context["priceResetDates"],
        )
        self.assertEqual(metrics["deviations"], {3: 0.0, 10: 0.0, 30: 0.0})

    def test_unconfirmed_market_gap_does_not_infer_resume_reset(self):
        self.service.set_monitor_provider(lambda: {
            "items": [], "resetFacts": [],
            "dataQuality": {"sourceHealth": {"issuerBackup": "available"}},
        })
        self.service.client.suspend_d = lambda *_args: SimpleNamespace(to_dict=lambda *_args, **_kwargs: [])
        stock = [
            {"date": "20260921", "return": 8.0},
            {"date": "20260922", "return": 8.0},
            {"date": "20260925", "return": 5.0},
        ]
        index = [{"date": day, "return": 0.0} for day in ("20260921", "20260922", "20260923", "20260924", "20260925")]
        _, _, context = self.service._rule_vectors_for_stock(
            {"symbol": "000001", "ts_code": "000001.SZ"}, stock, index,
        )
        self.assertTrue(context["suspensionGapUnverified"])
        self.assertEqual(context["priceResetDates"], [])

    def test_broker_risk_alert_does_not_reset_market_window(self):
        """18.cn 风险提示不是交易所正文公告，不得截断行情累计。"""
        service = self.service
        service._clock = lambda: datetime(2026, 10, 10)
        service.set_monitor_provider(lambda: {"items": [{
            "symbol": "688137", "riskTone": "severe-10d",
            "sourceType": "broker-risk-alert",
            "monitorDates": ["2026-10-08", "2026-10-09", "2026-10-12"],
            "monitorEndDate": "2026-10-21",
        }]})
        stock = {"ts_code": "688137.SH", "symbol": "688137"}
        values = [{"date": "2026-10-08", "return": 1.0}, {"date": "2026-10-09", "return": 2.0}]
        _, _, meta = service._rule_vectors_for_stock(stock, values, [{"date": x["date"], "return": 0.0} for x in values])
        self.assertEqual(meta["ruleResetDate"], "")

    def test_official_reset_restarts_all_windows_including_same_direction(self):
        stock = [
            {"date": "2026-10-08", "return": 10.0},
            {"date": "2026-10-09", "return": 10.0},
            {"date": "2026-10-10", "return": 10.0},
            {"date": "2026-10-11", "return": 10.0},
            {"date": "2026-10-12", "return": 10.0},
        ]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        metrics = MarketService._vector_metrics(
            stock, index, BOARD_RULES[Board.MAIN], severe_reset_date="20261010"
        )
        self.assertEqual(metrics["window_lengths"][3], 3)
        self.assertEqual(metrics["up"], 1)
        self.assertEqual(metrics["down"], 0)

    def test_tail_suspension_is_not_predicted(self):
        """最新交易日仍停牌时不能把停牌前结果伪装成次日候选。"""
        stock = [{"date": day, "return": 5.0} for day in ("2026-09-21", "2026-09-22")]
        index = [{"date": day, "return": 0.0} for day in ("2026-09-21", "2026-09-22", "2026-09-23")]
        _, _, meta = MarketService._trim_vectors_after_suspension(stock, index)
        self.assertTrue(meta["suspended"])

    def test_prediction_accepts_nine_valid_days_for_ten_day_line(self):
        """10 日规则在有效窗口边界允许 8/9/10 日，善水科技同类情形应入选。"""
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(22, 31)]
        stock_vector = [{"date": day, "return": 6.0} for day in dates]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"301190.SZ": {
                "ts_code": "301190.SZ", "latest_close": 29.94,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399102.SZ": {
                "index_code": "399102.SZ", "latest_close": 100.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "301190.SZ", "symbol": "301190", "name": "善水科技",
            "market": "SZSE", "board": "创业板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("next_day")
        self.assertGreaterEqual(len(items), 1)
        self.assertEqual(items[0]["ts_code"], "301190.SZ")
        self.assertTrue(items[0]["deviation"].startswith("9日 "))

    def test_today_prediction_includes_shanshui_after_ten_day_trigger(self):
        """善水科技触发 10 日 +100% 后，当日快照不能被次日过滤逻辑漏掉。"""
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 30)]
        # 末尾 9 个有效交易日累计相对指数偏离超过 +100%，
        # 与实际善水科技的边界形态一致；30 日线仍未达到 +200%。
        stock_returns = [0.0] * 19 + [12.0] * 10
        stock_vector = [{"date": day, "return": value} for day, value in zip(dates, stock_returns)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"301190.SZ": {
                "ts_code": "301190.SZ", "latest_close": 35.93,
                "as_of_trade_date": "20260829", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399102.SZ": {
                "index_code": "399102.SZ", "latest_close": 3210.0, "as_of_trade_date": "20260829",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "301190.SZ", "symbol": "301190", "name": "善水科技",
            "market": "SZSE", "board": "创业板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("today")
        self.assertGreaterEqual(len(items), 1)
        self.assertEqual(items[0]["ts_code"], "301190.SZ")
        severe_10 = next(item for item in items if item["ruleKey"] == "severe_10d")
        self.assertEqual(severe_10["predictionWindow"], 10)
        self.assertTrue(severe_10["triggered"])

    def test_ten_day_rule_never_uses_a_three_day_spike(self):
        stock = [{"date": f"2026-09-{index:02d}", "return": value} for index, value in enumerate([30, 30, 30], 1)]
        index = [{"date": item["date"], "return": 0.0} for item in stock]
        value, window = MarketService._best_vector_deviation(stock, index, 10)
        self.assertEqual(window, 3)
        self.assertAlmostEqual(value, 119.7, places=1)

    def test_effective_windows_match_next_day_examples(self):
        ten_day_stock = [{"date": f"2026-09-{index:02d}", "return": value} for index, value in enumerate([0.0] + [5.0] * 9, 1)]
        ten_day_index = [{"date": item["date"], "return": 0.0} for item in ten_day_stock]
        _, ten_window = MarketService._best_vector_deviation(ten_day_stock, ten_day_index, 10)
        self.assertEqual(ten_window, 9)

        thirty_day_stock = [{"date": f"2026-08-{index:02d}", "return": value} for index, value in enumerate([0.0] * 8 + [2.0] * 22, 1)]
        thirty_day_index = [{"date": item["date"], "return": 0.0} for item in thirty_day_stock]
        _, thirty_window = MarketService._best_vector_deviation(thirty_day_stock, thirty_day_index, 30)
        self.assertEqual(thirty_window, 22)

    def test_next_day_omits_triggered_ten_day_rule_but_keeps_triggered_thirty_day_rule(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": 10.0} for day in dates]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"301190.SZ": {
                "ts_code": "301190.SZ", "latest_close": 35.93,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399102.SZ": {
                "index_code": "399102.SZ", "latest_close": 3210.0,
                "as_of_trade_date": "20260830", "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "301190.SZ", "symbol": "301190", "name": "善水科技",
            "market": "SZSE", "board": "创业板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        items = service._compute_prediction_from_repository("next_day")
        by_rule = {item["ruleKey"]: item for item in items}
        self.assertEqual(set(by_rule), {"severe_30d"})
        self.assertTrue(by_rule["severe_30d"]["triggered"])

    def test_next_day_keeps_reachable_thirty_day_rule_after_triggered_ten_day_rule(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": 10.0 if index >= 21 else 0.0} for index, day in enumerate(dates, 1)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"301190.SZ": {
                "ts_code": "301190.SZ", "latest_close": 35.93,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399102.SZ": {
                "index_code": "399102.SZ", "latest_close": 3210.0,
                "as_of_trade_date": "20260830", "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "301190.SZ", "symbol": "301190", "name": "善水科技",
            "market": "SZSE", "board": "创业板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})

        items = service._compute_prediction_from_repository("next_day")

        self.assertFalse(any(item["ruleKey"] == "severe_10d" for item in items))
        thirty_day = next(item for item in items if item["ruleKey"] == "severe_30d")
        self.assertFalse(thirty_day["triggered"])

    def test_same_direction_trigger_does_not_suppress_ten_day_deviation_candidate(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 11)]
        stock_vector = [{"date": day, "return": 6.5 if index < 8 else 0.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260810", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 1000.0,
                "as_of_trade_date": "20260810", "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "平安银行",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        service._realtime = SimpleNamespace(fetch_many=lambda _codes, **_options: {})
        service._required_up_percent = lambda *_args, **_kwargs: 5.0
        metrics = service._vector_metrics(stock_vector, index_vector, BOARD_RULES[Board.MAIN])
        self.assertEqual(metrics["up"], 1)
        self.assertLess(metrics["deviations"][10], BOARD_RULES[Board.MAIN].severe_10d_threshold.up)

        items = service._compute_prediction_from_repository("next_day")

        self.assertIn("severe_10d", {item["ruleKey"] for item in items})

    def test_prediction_sort_prioritizes_window_then_trigger_distance(self):
        items = [
            {"ruleKey": "severe_10d", "triggerValue": "+3.02%", "ts_code": "002242.SZ"},
            {"ruleKey": "severe_30d", "triggerValue": "+15.73%", "ts_code": "688137.SH"},
            {"ruleKey": "severe_10d", "triggerValue": "+2.07%", "ts_code": "600241.SH"},
            {"ruleKey": "ordinary_3d", "triggerValue": "+1.00%", "ts_code": "000001.SZ"},
        ]
        ordered = MarketService._sort_prediction_items(items)
        self.assertEqual([item["ts_code"] for item in ordered], ["688137.SH", "600241.SH", "002242.SZ", "000001.SZ"])

    def test_prediction_excludes_downward_direction(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": -7.0 if index >= 20 else 0.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        self.assertEqual(service._compute_prediction_from_repository("today"), [])

    def test_prediction_uses_board_limit_instead_of_fixed_twenty_percent_window(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        # 最优有效区间距离 +100% 仍超过主板单日 +10% 上限。
        stock_vector = [{"date": day, "return": 5.0 if index >= 20 else 0.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        self.assertFalse(any(item["ruleKey"] == "severe_10d" for item in service._compute_prediction_from_repository("next_day")))

    def test_today_recalculation_drops_retained_unreachable_candidate(self):
        """A prior-pool identity cannot bypass today's board-limit filter."""
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": 5.0 if index >= 20 else 0.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]

        items = service._compute_prediction_from_repository(
            "today",
            target_trade_date="20260830",
            candidate_keys={("000001.SZ", "severe_10d")},
            include_close_candidates=True,
        )

        self.assertFalse(any(item["ruleKey"] == "severe_10d" for item in (items or [])))

    def test_today_prediction_includes_nearby_untriggered_upward_candidates(self):
        service = self.service
        dates = [f"2026-08-{index:02d}" for index in range(1, 31)]
        stock_vector = [{"date": day, "return": 6.8 if index >= 20 else 0.0} for index, day in enumerate(dates)]
        index_vector = [{"date": day, "return": 0.0} for day in dates]
        service._calc_repository = SimpleNamespace(
            available=True,
            all_calculations=lambda: {"000001.SZ": {
                "ts_code": "000001.SZ", "latest_close": 10.0,
                "as_of_trade_date": "20260830", "stock_return_vector": stock_vector,
            }},
            all_indexes=lambda: {"399107.SZ": {
                "index_code": "399107.SZ", "latest_close": 10.0, "as_of_trade_date": "20260830",
                "index_return_vector": index_vector,
            }},
        )
        service._stock_rows = lambda: [{
            "ts_code": "000001.SZ", "symbol": "000001", "name": "测试股票",
            "market": "SZSE", "board": "主板", "isST": False,
        }]
        items = service._compute_prediction_from_repository("today")
        self.assertNotIn("ordinary_3d", {item["ruleKey"] for item in items})

    def test_severe_effective_date_excludes_pre_reset_ordinary_candidates(self):
        service = self.service
        stock = {"ts_code": "002724.SZ", "symbol": "002724", "name": "海洋王", "board": "主板", "market": "SZSE", "isST": False}
        sv = [{"date": "20261029", "return": 5}, {"date": "20261030", "return": 8}]
        iv = [{"date": x["date"], "return": 0} for x in sv]
        meta = {"ordinaryResetDates": ["20261026"], "severeResetDate": "20261102",
                "severeResetDates": ["20261102"], "ordinaryEvents": []}
        service._stock_rows = lambda: [stock]
        service._rule_vectors_for_stock = lambda _stock, s, i: (s, i, meta)
        service._monitored_rule_codes = lambda *_: {"__severe_monitor__": {"002724"}}
        service._calc_repository = SimpleNamespace(available=True,
            all_calculations=lambda: {stock["ts_code"]: {"as_of_trade_date": "20261030", "latest_close": 10, "stock_return_vector": sv}},
            all_indexes=lambda: {"399107.SZ": {"as_of_trade_date": "20261030", "latest_close": 100, "index_return_vector": iv}})
        items = service._compute_prediction_from_repository("next_day", target_trade_date="20261102")
        self.assertFalse(any(x["ruleKey"] == "ordinary_3d" for x in items))

        # A client may still hold an S1 issued just before the new publication.
        # Its S2 must not keep the old threshold beside a reset zero badge.
        service._calc_repository.get_prediction = lambda *_: {"target_trade_date": "20261102", "items": [{
            **stock, "ruleKey": "ordinary_3d", "predictionWindow": 3, "deviationWindow": 3,
            "triggerValue": "+5.38%", "triggerCondition": "涨幅达 5.38%"}]}
        service._realtime = SimpleNamespace(fetch_many=lambda _, **_options: {
            "002724.SZ": {"current": 9, "pctChg": -10, "source": "腾讯行情", "updatedAt": "2026-11-02T11:00:00"},
            "399107.SZ": {"current": 100, "pctChg": 0, "source": "腾讯行情", "updatedAt": "2026-11-02T11:00:00"}})
        refreshed = service._refresh_existing_prediction_scope("next_day", "today")[0]
        self.assertEqual(refreshed["deviationWindow"], 0)
        self.assertEqual(refreshed["deviationPercent"], 0)
        self.assertIn("重置", refreshed["deviationLabel"])
        self.assertEqual(refreshed["triggerValue"], "--")
        self.assertFalse(refreshed["triggered"])

    def test_intraday_refresh_only_updates_existing_prediction_codes(self):
        service = self.service
        service._calc_repository = SimpleNamespace(
            available=True,
            get_prediction=lambda scope: {"scope": scope, "target_trade_date": "20260930", "items": [{"ts_code": "001216.SZ", "ruleKey": "severe_10d", "predictionWindow": 10, "scope": "次日", "deviation": "10日 +95.00%", "currentPrice": "28.00", "change": "+1.00%", "trigger": "10日偏离达到 +100.00%", "triggerCondition": "10日偏离达到 +100.00%", "triggerValue": "+100.00%", "triggered": False, "cardTone": ""}]},
            all_calculations=lambda: {"001216.SZ": {"ts_code": "001216.SZ", "latest_close": 28.0, "stock_return_vector": [{"date": f"2026-09-{index:02d}", "return": 0.0} for index in range(1, 31)]}},
            all_indexes=lambda: {"399107.SZ": {"index_code": "399107.SZ", "latest_close": 10.0, "index_return_vector": [{"date": f"2026-09-{index:02d}", "return": 0.0} for index in range(1, 31)]}},
        )
        service._stock_rows = lambda: [{"ts_code": "001216.SZ", "symbol": "001216", "name": "华瓷股份", "market": "SZSE", "board": "主板", "isST": False}]
        requested = []
        quote_state = {"current": 28.2}
        service._realtime = SimpleNamespace(fetch_many=lambda codes, **_options: (requested.extend(list(codes)) or {
            "001216.SZ": {"current": quote_state["current"], "pctChg": 0.71, "updatedAt": "2026-09-30T10:00:00", "source": "腾讯行情"},
            "399107.SZ": {"current": 10.1, "pctChg": 1.0, "updatedAt": "2026-09-30T10:00:00", "source": "腾讯行情"},
        }))
        result = service._refresh_existing_prediction_scope("next_day")
        self.assertEqual(["001216.SZ", "399107.SZ"], requested)
        self.assertEqual(result[0]["currentPrice"], "28.20")
        self.assertFalse(result[0]["triggered"])
        self.assertEqual(result[0]["cardTone"], "")
        self.assertEqual(result[0]["trigger"], result[0]["triggerCondition"])
        self.assertEqual(result[0]["deviation"], "10日 +95.00%", "next-day conditions must remain pinned")
        today_result = service._refresh_existing_prediction_scope("next_day", "today")
        self.assertEqual(today_result[0]["scope"], "当日")
        self.assertTrue(today_result[0]["deviation"].endswith("-0.29%"))
        self.assertNotEqual(today_result[0]["triggerValue"], result[0]["triggerValue"])
        quote_state["current"] = 60.0
        # A changed source quote becomes visible in the next 3-second bucket.
        with patch("server.services.market_service.quote_bucket", return_value="later-quote-bucket"):
            recovered = service._refresh_existing_prediction_scope("next_day", "today")
        self.assertTrue(recovered[0]["triggered"])
        self.assertEqual(recovered[0]["cardTone"], "triggered")
        self.assertEqual(recovered[0]["trigger"], recovered[0]["triggerCondition"])
        self.assertFalse(hasattr(service._calc_repository, "save_prediction"))


class MarketRepositoryConfigTests(unittest.TestCase):
    """未配置 MySQL 时必须保持本地开发可用，不触发网络或数据库连接。"""

    def test_repository_is_disabled_without_mysql_config(self):
        repository = MarketCalcRepository({"host": "", "user": "", "database": ""})
        self.assertFalse(repository.available)
        self.assertIsNone(repository.list_stocks())
        self.assertIsNone(repository.all_calculations())

    def test_formal_retry_windows_skip_non_slot_minutes(self):
        self.assertTrue(MarketService._formal_retry_due(datetime(2026, 9, 30, 16, 0)))
        self.assertTrue(MarketService._formal_retry_due(datetime(2026, 9, 30, 17, 30)))
        self.assertTrue(MarketService._formal_retry_due(datetime(2026, 9, 30, 18, 0)))
        self.assertTrue(MarketService._formal_retry_due(datetime(2026, 9, 30, 23, 0)))
        self.assertFalse(MarketService._formal_retry_due(datetime(2026, 9, 30, 16, 15)))
        self.assertFalse(MarketService._formal_retry_due(datetime(2026, 9, 30, 23, 30)))

    def test_cold_start_catch_up_is_limited_to_first_half_of_allowed_hour(self):
        self.assertTrue(MarketService._formal_catch_up_due(datetime(2026, 9, 30, 16, 15)))
        self.assertTrue(MarketService._formal_catch_up_due(datetime(2026, 9, 30, 23, 30)))
        self.assertFalse(MarketService._formal_catch_up_due(datetime(2026, 9, 30, 23, 31)))
        self.assertFalse(MarketService._formal_catch_up_due(datetime(2026, 9, 30, 15, 45)))

    def test_trade_day_gate_uses_calendar_without_latest_quote_request(self):
        service = MarketService()

        class Calendar:
            @staticmethod
            def to_dict(_orient):
                return [{"cal_date": "20261001", "is_open": 0}, {"cal_date": "20260930", "is_open": 1}]

        calls = []
        service.client = SimpleNamespace(trade_cal=lambda start, end: (calls.append((start, end)) or Calendar()))
        self.assertTrue(service._is_trade_day("20260930"))
        self.assertFalse(service._is_trade_day("20261001"))
        self.assertEqual(calls, [("20260930", "20260930"), ("20261001", "20261001")])
        service.close()

    def test_rest_day_formal_backfill_requires_explicit_opt_in(self):
        self.assertFalse(MarketService._market_update_allowed(False))
        # 显式允许时才会越过自然日闸门；后续行情读取仍由正式数据完整性校验保护。
        self.assertTrue(MarketService._market_update_allowed(False, allow_non_trade_day=True))
        self.assertTrue(MarketService._market_update_allowed(True))

    def test_latest_data_stage_prefers_formal_batch(self):
        service = MarketService()
        service._calc_repository = SimpleNamespace(available=True, all_calculations=lambda: {
            "a": {"as_of_trade_date": "20260930", "data_stage": "initial"},
            "b": {"as_of_trade_date": "20260930", "data_stage": "formal"},
        })
        self.assertEqual(service._latest_data_stage_date(), ("20260930", "formal"))
        service.close()

    def test_formal_failure_refreshes_same_day_initial_snapshot_and_predictions(self):
        service = MarketService()
        service._calc_repository = SimpleNamespace(available=True, all_calculations=lambda: {
            "a": {"as_of_trade_date": "20261013", "data_stage": "initial"},
        })
        calls = []
        service.update_initial_data = lambda: {"updated": True, "tradeDate": "20261013"}
        service._generate_prediction_datasets = lambda stage: calls.append(stage)
        self.assertTrue(service._refresh_initial_snapshot_after_formal_failure("20261013"))
        self.assertEqual(calls, ["initial"])
        service.close()


class PredictionVisibilityTests(unittest.TestCase):
    """次日预测按交易阶段和数据集日期控制可见性。"""

    STATE = {
        "previousTradeDate": "20260930",
        "targetTradeDate": "20261008",
        "nextTradeDate": "20261009",
    }

    def test_rest_day_uses_previous_trade_day_dataset(self):
        self.assertTrue(MarketService._next_day_dataset_available(
            "rest_day", self.STATE, "20261008", True,
        ))

    def test_trade_day_pre_open_uses_previous_trade_day_dataset(self):
        self.assertTrue(MarketService._next_day_dataset_available(
            "pre_open", self.STATE, "20261008", True,
        ))

    def test_dataset_open_pending_hides_dataset_after_today_switch(self):
        self.assertFalse(MarketService._next_day_dataset_available(
            "dataset_open_pending", self.STATE, "20261008", True,
        ))

    def test_intraday_hides_next_day_dataset(self):
        self.assertFalse(MarketService._next_day_dataset_available(
            "intraday", self.STATE, "20260930", True,
        ))

    def test_post_close_pending_shows_current_initial_dataset(self):
        self.assertTrue(MarketService._next_day_dataset_available(
            "post_close_pending", self.STATE, "20261009", True, "initial",
        ))

    def test_post_close_pending_hides_previous_dataset(self):
        self.assertFalse(MarketService._next_day_dataset_available(
            "post_close_pending", self.STATE, "20260930", True, "initial",
        ))

    def test_confirmed_close_requires_current_trade_day_dataset(self):
        self.assertFalse(MarketService._next_day_dataset_available(
            "post_close_confirmed", self.STATE, "20260930", True, "formal",
        ))
        self.assertTrue(MarketService._next_day_dataset_available(
            "post_close_confirmed", self.STATE, "20261009", True, "formal",
        ))

    def test_missing_dataset_is_never_available(self):
        self.assertFalse(MarketService._next_day_dataset_available(
            "rest_day", self.STATE, "20260930", False,
        ))


if __name__ == "__main__":
    unittest.main()
