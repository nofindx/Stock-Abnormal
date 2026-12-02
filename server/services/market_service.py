"""行情业务层：基础资料、单票计算、重点监控和异动预测。

所有对外字段都在这里转换成小程序需要的中文展示结构；Tushare 字段不会直接泄漏到前端。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from copy import copy, deepcopy
import os
import math
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Thread
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse
try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python 3.8 本地开发环境兼容回退。
    ZoneInfo = None

from server.core.abnormal_rules import (
    BOARD_RULES,
    Board,
    PriceBar,
    calculate_deviation,
    detect_ordinary_abnormal,
    detect_severe_abnormal,
    consolidate_same_direction_events,
    confirmed_same_direction_event_ledger,
)
from server.data.stock_state import build_stock_state
from server.data.trading_state import resolve_trading_state, suspension_display_info
from server.domain.contracts import TradeState
from server.rules.listing import listing_applicability
from server.resets.decisions import (
    ORDINARY_RESET_EVIDENCE_CODE,
    ORDINARY_TITLE_EVIDENCE_CODE,
    RESET_AUTHORIZED_SOURCE_TYPES,
    RESET_EVIDENCE_CODE,
    RESET_EVIDENCE_CODES,
    build_reset_context,
    has_auditable_reset_evidence,
    monitor_reset_date,
)
from server.services.realtime import RealtimeCoordinator, build_realtime_key, quote_bucket
from .realtime.validation import comparable_quotes, quote_time, usable_quote
from .realtime_quote import RealtimeQuoteClient
from .market_calc_repository import MarketCalcRepository
from .background_work import background_task
from .tushare_client import TushareClient, TushareUnavailable


INDEX_BY_MARKET = {"SSE": "000002.SH", "SZSE": "399107.SZ", "BSE": "899050.BJ"}
INDEX_BY_BOARD = {"创业板": "399102.SZ", "科创板": "000688.SH", "北交所": "899050.BJ"}
INDEX_NAMES = {
    "000002.SH": "上证A股指数",
    "399107.SZ": "深证A股指数",
    "399102.SZ": "创业板综合指数",
    "000688.SH": "上证科创板50成份指数",
    "899050.BJ": "北证50成份指数",
}
BOARD_BY_MARKET = {"主板": Board.MAIN, "创业板": Board.CHINEXT, "科创板": Board.STAR, "北交所": Board.BSE}
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai") if ZoneInfo else timezone(timedelta(hours=8))
# 停牌/复牌重置、独立规则候选、上涨同向计数和预测阶段切换属于同一套规则口径。
# 版本变化会触发服务启动时从已确认收盘行情重建计算基础数据与预测集。
# Keep the persisted identifier compact: existing production schemas use a
# 40-character rule-version column; the human-readable rationale lives in docs.
PREDICTION_RULE_VERSION = "v76"
_has_auditable_reset_evidence = has_auditable_reset_evidence


class CalculationDataUnavailable(RuntimeError):
    """单股正式计算依赖完整的 MySQL 收益率基线。"""

# GBK 区位表不依赖第三方拼音包，适合云托管的轻量搜索场景。
_PINYIN_RANGES = (
    (0xB0A1, "A"), (0xB0C5, "B"), (0xB2C1, "C"), (0xB4EE, "D"),
    (0xB6EA, "E"), (0xB7A2, "F"), (0xB8C1, "G"), (0xB9FE, "H"),
    (0xBBF7, "J"), (0xBFA6, "K"), (0xC0AC, "L"), (0xC2E8, "M"),
    (0xC4C3, "N"), (0xC5B6, "O"), (0xC5BE, "P"), (0xC6DA, "Q"),
    (0xC8BB, "R"), (0xC8F5, "S"), (0xCBF9, "T"), (0xCDD9, "W"),
    (0xCEF3, "X"), (0xD1B9, "Y"), (0xD4D1, "Z"),
)


def _name_initials(value: str) -> str:
    """返回中文名称首字母，例如“博杰股份” -> “BJGF”。"""

    # GBK 区位表无法判断多音字；股票简称中“银行”是高频固定词组，
    # ``银行`` 的拼音首字母是 ``YH``，不能被区位表误判为 ``YX``。
    text = str(value or "")
    bank_suffix = "银行"
    suffix_index = text.find(bank_suffix)
    if suffix_index >= 0:
        return _name_initials(text[:suffix_index]) + "YH" + _name_initials(text[suffix_index + len(bank_suffix):])

    result: List[str] = []
    for char in text:
        if "A" <= char.upper() <= "Z":
            result.append(char.upper())
            continue
        if "0" <= char <= "9":
            result.append(char)
            continue
        try:
            encoded = char.encode("gbk")
            if len(encoded) != 2:
                continue
            code = encoded[0] * 256 + encoded[1]
            initial = ""
            for threshold, letter in _PINYIN_RANGES:
                if code >= threshold:
                    initial = letter
                else:
                    break
            result.append(initial or "#")
        except UnicodeEncodeError:
            continue
    return "".join(result)


def _date(value: Any) -> date:
    return datetime.strptime(str(value), "%Y%m%d").date()


def _pct(value: Any, signed: bool = True) -> str:
    if value is None:
        return "--"
    number = float(value)
    return f"{number:+.2f}%" if signed else f"{number:.2f}%"


def _board_label(market: Any, symbol: str) -> str:
    text = str(market or "")
    if text in BOARD_BY_MARKET:
        return text
    if symbol.startswith("688"):
        return "科创板"
    if symbol.startswith("300"):
        return "创业板"
    if symbol.startswith("8") or symbol.startswith("4"):
        return "北交所"
    return "主板"


def _price_limit_enabled(item: Dict[str, Any], board: str, exchange: str) -> Optional[bool]:
    """归一化价格限制标记。

    Tushare ``stock_basic`` 没有稳定的静态 price-limit 字段；对已上市的四个
    A 股板块按常规板块规则填充 ``True``；这是基础属性，目标日IPO资格
    由 _listing_applicability 动态判断，不能据此认为新股期间已有限价。
    显式上游值优先，未知交易所保持 None 并按保守策略排除。
    """

    explicit = item.get("priceLimitEnabled", item.get("price_limit_enabled"))
    if explicit is not None:
        return bool(explicit)
    if str(item.get("list_status") or "L") != "L":
        return False
    if str(exchange or "") in {"SSE", "SZSE", "BSE"} and board in BOARD_BY_MARKET:
        return True
    return None


def _index_code_for_stock(stock: Dict[str, Any]) -> str:
    """按股票板块选择对应指数；主板再区分沪深市场。"""

    board = str(stock.get("board") or "主板")
    if board in INDEX_BY_BOARD:
        return INDEX_BY_BOARD[board]
    return INDEX_BY_MARKET.get(str(stock.get("market") or ""), "000002.SH")


def _subsequence_positions(query: str, candidate: str) -> Optional[List[int]]:
    """返回 query 在 candidate 中按顺序匹配的位置；不匹配返回 None。"""

    positions: List[int] = []
    start = 0
    for char in query:
        position = candidate.find(char, start)
        if position < 0:
            return None
        positions.append(position)
        start = position + 1
    return positions


def _market_label(value: Any) -> str:
    return {"SSE": "沪市", "SZSE": "深市", "BSE": "北交所"}.get(str(value or "").upper(), str(value or ""))


class MarketService:
    """把 Tushare 数据转为产品 API。"""

    def __init__(self, client: Optional[TushareClient] = None) -> None:
        self.client = client or TushareClient()
        self._calc_repository = MarketCalcRepository()
        self._stocks_cache: Optional[tuple[datetime, List[Dict[str, Any]]]] = None
        self._market_context_cache: Optional[tuple[datetime, Dict[str, Any]]] = None
        self._daily_cache: Dict[tuple[str, str, str], Any] = {}
        self._listing_calendar_cache: Dict[tuple[str, str], List[str]] = {}
        self._prediction_cache: Dict[str, tuple[datetime, List[Dict[str, Any]]]] = {}
        self._prediction_last_error: Dict[str, str] = {}
        self._prediction_trade_date: Dict[str, str] = {}
        self._prediction_state_cache: Optional[tuple[datetime, Dict[str, Any]]] = None
        self._prediction_generation_stats: Dict[str, Dict[str, int]] = {}
        self._clock = lambda: datetime.now(SHANGHAI_TZ)
        self._prediction_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="prediction")
        self._intraday_refresh_futures: Dict[str, Any] = {}
        self._intraday_refresh_lock = Lock()
        self._prediction_rebuild_lock = Lock()
        self._realtime = RealtimeQuoteClient()
        # vNext coordination is additive; MySQL/legacy results remain the authority.
        self._realtime_coordinator = RealtimeCoordinator()
        self._market_scheduler_stop = Event()
        self._market_scheduler: Optional[Thread] = None
        self._stock_basic_sync_thread: Optional[Thread] = None
        self._market_update_lock = Lock()
        self._market_last_formal_attempt = ""
        self._market_update_error = ""
        self._monitor_provider = None
        # 重点监控由 OfficialMonitorService 公告快照链路独立负责。

    def set_monitor_provider(self, provider: Any) -> None:
        """注入重点监控当前数据读取器，生成次日数据集时排除同规则状态。"""
        self._monitor_provider = provider

    def _monitored_rule_codes(self, target_trade_date: str = "") -> Dict[str, set]:
        """返回当前重点监控中各规则对应的股票代码。

        `__severe_monitor__` 是产品层资格标记：股票进入 10 日或 30 日
        严重异动监管期后，预测页才允许额外展示普通短窗口卡。
        独立普通风险提示事实不影响 3 日预测资格。
        """
        if not self._monitor_provider:
            return {}
        try:
            snapshot = self._monitor_provider() or {}
            result: Dict[str, set] = {}
            today = self._date_key(target_trade_date) or self._now().strftime("%Y%m%d")
            for item in snapshot.get("items", []):
                dates = sorted(self._date_key(value) for value in item.get("monitorDates", []) if value)
                start = self._date_key(item.get("monitorStartDate")) or (dates[0] if dates else "")
                end = self._date_key(item.get("monitorEndDate")) or (dates[-1] if dates else "")
                if (start and today < start) or (end and today > end):
                    continue
                tone = str(item.get("riskTone") or "")
                rule_keys = {
                    "severe-10d": {"severe_10d"},
                    "severe-30d": {"severe_30d"},
                }.get(tone, set())
                if tone in {"severe-10d", "severe-30d"}:
                    rule_keys = set(rule_keys) | {"__severe_monitor__"}
                elif tone == "ordinary" and str(item.get("sourceRelation") or "") == "ordinary-independent":
                    rule_keys = {"__ordinary_monitor__"}
                for rule_key in rule_keys:
                    symbol = str(item.get("symbol") or item.get("ts_code") or "")
                    result.setdefault(rule_key, set()).update({symbol, symbol.split(".")[0]})
            return result
        except Exception:
            return {}

    @staticmethod
    def _prediction_code_tokens(item: Dict[str, Any]) -> set:
        ts_code = str(item.get("ts_code") or "")
        return {ts_code, ts_code.split(".")[0], str(item.get("symbol") or "")}

    def _prediction_item_allowed(self, item: Dict[str, Any], monitored_codes: Dict[str, set], scope: str = "") -> bool:
        rule_key = str(item.get("ruleKey") or "")
        if rule_key in {"severe_10d", "severe_30d", "same_direction_10d"}:
            if scope == "next_day" and rule_key in {"severe_10d", "same_direction_10d"} and item.get("triggered"):
                return False
            return True
        if rule_key == "ordinary_3d":
            tokens = self._prediction_code_tokens(item)
            return bool(tokens & monitored_codes.get("__severe_monitor__", set()))
        return False

    def start_scheduler(self) -> None:
        """启动单股计算基础数据的每日更新任务。"""

        if self._market_scheduler and self._market_scheduler.is_alive():
            return
        self._market_scheduler_stop.clear()
        self._market_scheduler = Thread(target=self._market_scheduler_loop, name="market-calc", daemon=True)
        self._market_scheduler.start()
        # 基础资料同步与行情计算解耦，服务重启即可补齐价格限制等字段，
        # 且不会篡改 market_calc_job 的行情成功日期。
        self._stock_basic_sync_thread = Thread(
            target=self._sync_stock_basic_on_startup,
            name="stock-basic-sync",
            daemon=True,
        )
        self._stock_basic_sync_thread.start()
        # 规则升级和显式强制重建共用同一任务，避免两个全量任务并行写库。
        Thread(target=self._rebuild_predictions_if_rule_changed, name="prediction-rebuild", daemon=True).start()

    @background_task(update=True)
    def rebuild_formal_history(self) -> Dict[str, Any]:
        """重抓最近 31 个有效收盘点，并按前一交易日到目标日顺序重建预测。"""

        completed_trade_date = self._latest_completed_trade_date()
        completed_day = datetime.strptime(completed_trade_date, "%Y%m%d").date()
        calendar = self.client.trade_cal(
            (completed_day - timedelta(days=10)).strftime("%Y%m%d"), completed_trade_date,
        )
        prior_trade_date = max(
            (
                str(row.get("cal_date") or "")
                for row in calendar.to_dict("records")
                if int(row.get("is_open", 0)) == 1
                and str(row.get("cal_date") or "") < completed_trade_date
            ),
            default="",
        )
        if not prior_trade_date:
            return {"updated": False, "reason": "缺少目标交易日前一交易日，无法按时序重建当日预测"}

        # Empty-database recovery must first seed the candidate set produced
        # from the prior close. That set owns today's candidate identities.
        prior = self.update_market_data(
            data_stage="formal",
            allow_non_trade_day=True,
            force_history=True,
            history_end_date=prior_trade_date,
        )
        if not prior.get("updated") or prior.get("tradeDate") != prior_trade_date:
            return {"updated": False, "reason": f"前一交易日行情回建失败：{prior.get('reason') or prior.get('tradeDate') or '未知原因'}"}
        self._generate_prediction_datasets("formal")

        result = self.update_market_data(
            data_stage="formal",
            allow_non_trade_day=True,
            force_history=True,
            history_end_date=completed_trade_date,
        )
        if result.get("updated") and result.get("tradeDate") == completed_trade_date:
            self._generate_prediction_datasets("formal")
        return result

    def _latest_completed_trade_date(self) -> str:
        """返回最近一个已返回全市场日线的交易日，避免盘中交易日被当作收盘日。"""

        latest_calendar_date = self.client.latest_trade_date()
        calendar = self.client.trade_cal(
            (datetime.strptime(latest_calendar_date, "%Y%m%d") - timedelta(days=20)).strftime("%Y%m%d"),
            latest_calendar_date,
        )
        opened = sorted(
            str(row.get("cal_date") or "")
            for row in calendar.to_dict("records")
            if int(row.get("is_open", 0)) == 1
        )
        for trade_date in reversed(opened):
            frame = self.client.daily(trade_date=trade_date)
            if frame is not None and not frame.empty and any(
                str(row.get("trade_date") or "") == trade_date
                for row in frame.to_dict("records")
            ):
                return trade_date
        raise RuntimeError("没有找到已完成收盘数据的交易日")

    @background_task(retry=True)
    def _sync_stock_basic_on_startup(self) -> None:
        """启动时强制刷新完整 stock_basic，保证生产元数据可用于预测资格判断。"""

        if not self._calc_repository.available:
            return
        try:
            shared_state = None
            synced_at = int(self._now().timestamp())
            if isinstance(self._calc_repository, MarketCalcRepository):
                from server.data.publication_store import PublicationStore
                shared_state = PublicationStore(self._calc_repository)
                last_sync = int(shared_state.states().get("stock_basic_sync_at") or 0)
                if 0 <= synced_at - last_sync < 600:
                    return
            stocks = self._stock_rows(force=True)
            if not stocks:
                raise RuntimeError("Tushare stock_basic 返回空结果")
            self._calc_repository.upsert_stock_basic(stocks)
            self._stocks_cache = (datetime.now(SHANGHAI_TZ), stocks)
            if shared_state:
                shared_state.set_state("stock_basic_sync_at", int(self._now().timestamp()))
        except Exception as exc:  # noqa: BLE001 - 元数据失败由健康接口暴露，不能阻止服务启动
            self._market_update_error = f"stock_basic 启动同步失败：{exc}"

    @background_task(retry=True)
    def _rebuild_predictions_if_rule_changed(self) -> None:
        if not self._calc_repository.available:
            return
        with self._prediction_rebuild_lock:
            try:
                force_history = str(os.getenv("FORCE_MARKET_HISTORY_REBUILD", "")).strip().lower() in {"1", "true", "yes", "on"}
                records = [self._calc_repository.get_prediction(scope) for scope in ("today", "next_day")]
                rules_match = bool(records) and all(
                    record
                    and record.get("rule_version") == PREDICTION_RULE_VERSION
                    and record.get("status") == "ready"
                    and bool(record.get("dataset_quote_complete"))
                    for record in records
                )
                if rules_match and not force_history:
                    return
                if force_history:
                    try:
                        formal = self.rebuild_formal_history()
                    except Exception as exc:  # noqa: BLE001 - preserve stored bases on upstream failure
                        self._prediction_last_error["today"] = f"正式行情刷新失败：{exc}"
                        formal = {"updated": False, "reason": str(exc)}
                    if formal.get("updated"):
                        return
                    return

                # A rule-version change only invalidates derived predictions.
                # Recalculate from the confirmed vectors already in MySQL;
                # do not refetch or overwrite source market data.
                latest_date, stage = self._latest_data_stage_date()
                if latest_date:
                    self._generate_prediction_datasets(stage)
            except Exception as exc:  # noqa: BLE001 - 重建失败不影响旧数据读取
                self._prediction_last_error["today"] = f"预测规则重建失败：{exc}"

    @background_task()
    def rebuild_predictions_from_existing_bases(self) -> bool:
        """Rebuild derived datasets after a new official-fact snapshot is published."""

        if not self._calc_repository.available:
            return False
        with self._prediction_rebuild_lock:
            try:
                latest_date, stage = self._latest_data_stage_date()
                if latest_date:
                    self._recalculate_stored_metrics()
                    self._generate_prediction_datasets(stage)
                    return not any(scope in self._prediction_last_error for scope in ("today", "next_day"))
                return False
            except Exception as exc:  # noqa: BLE001 - keep API serving existing data
                self._prediction_last_error["today"] = f"公告快照后预测重建失败：{exc}"
                raise

    def _recalculate_stored_metrics(self):
        """Refresh derived columns after facts change, preserving source vectors."""
        repository = self._calc_repository
        if not hasattr(repository, "update_derived_metrics"):
            return
        service = copy(self)
        snapshot = self._monitor_provider() if self._monitor_provider else {}
        service._monitor_provider = lambda: snapshot
        calculations = repository.all_calculations() or {}
        indexes = repository.all_indexes() or {}
        updates = []
        for stock in self._stock_rows():
            code = stock["ts_code"]
            calc, index = calculations.get(code), indexes.get(_index_code_for_stock(stock))
            if not calc or not index:
                continue
            sv, iv, context = service._rule_vectors_for_stock(stock,
                self._vector_entries(calc.get("stock_return_vector")),
                self._vector_entries(index.get("index_return_vector")))
            metrics = self._vector_metrics(sv, iv, BOARD_RULES[BOARD_BY_MARKET.get(stock["board"], Board.MAIN)],
                ordinary_reset_dates=context.get("ordinaryResetDates"),
                severe_reset_date=context.get("severeResetDate", ""),
                severe_reset_dates=context.get("severeResetDates"), ordinary_events=context.get("ordinaryEvents"),
                price_reset_dates=context.get("priceResetDates"))
            quality = context.get("ruleFactsQuality") or {}
            count_available = quality.get("status") == "available" and not metrics.get("unresolved_same_direction_events")
            updates.append({"ts_code": code, "date": self._date_key(calc.get("as_of_trade_date")),
                "deviations": metrics["deviations"],
                "up": metrics["up"] if count_available else None, "down": metrics["down"] if count_available else None})
        repository.update_derived_metrics(updates)

    def _repair_prior_candidates(self, source, target_date):
        """Replay a complete prior-close candidate set without refetching prices.

        An absent, incomplete, misdated, or old-rule dataset is rebuilt only
        from persisted vectors strictly before ``target_date``. Quotes from
        the target session are never allowed to select prior-session entries.
        """
        repository = self._calc_repository
        if not repository.available:
            return source
        source = source or {}
        source_is_complete = (
            self._date_key(source.get("target_trade_date")) == self._date_key(target_date)
            and bool(self._date_key(source.get("base_trade_date")))
            and self._date_key(source.get("base_trade_date")) < self._date_key(target_date)
            and source.get("status") == "ready"
            and bool(source.get("dataset_quote_complete"))
            and source.get("rule_version") == PREDICTION_RULE_VERSION
        )
        if source_is_complete:
            return source
        calculations, indexes = repository.all_calculations() or {}, repository.all_indexes() or {}
        common = sorted({self._date_key(point.get("date")) for row in indexes.values()
                         for point in self._vector_entries(row.get("index_return_vector"))
                         if self._date_key(point.get("date")) < target_date})
        base = common[-1] if common else ""
        if not base or base >= target_date:
            return source
        def truncate(rows, key):
            result = {}
            for code, row in rows.items():
                vector = [point for point in self._vector_entries(row.get(key)) if self._date_key(point.get("date")) <= base]
                if not vector or self._vector_latest_date(vector) != base:
                    continue
                result[code] = dict(deepcopy(row), **{key: vector, "as_of_trade_date": base})
            return result
        prior_calcs, prior_indexes = truncate(calculations, "stock_return_vector"), truncate(indexes, "index_return_vector")
        if not prior_calcs or not prior_indexes:
            return source
        service = copy(self)
        snapshot = self._monitor_provider() if self._monitor_provider else {}
        service._monitor_provider = lambda: snapshot
        service._prediction_generation_stats = {}
        service._calc_repository = SimpleNamespace(all_calculations=lambda: prior_calcs, all_indexes=lambda: prior_indexes)
        items = service._compute_prediction_from_repository("next_day", target_trade_date=target_date)
        if items is None:
            return source
        repaired = dict(source or {}, items=items, base_trade_date=base, target_trade_date=target_date,
                        rule_version=PREDICTION_RULE_VERSION, dataset_quote_complete=True, status="ready")
        repository.save_prediction("next_day", base, items, self._now(), data_stage="formal", data_quality="confirmed",
            rule_version=PREDICTION_RULE_VERSION, target_trade_date=target_date, base_trade_date=base,
            dataset_quote_as_of=base, dataset_quote_updated_at=f"{base[:4]}-{base[4:6]}-{base[6:]} 15:00:00", dataset_quote_source="tushare",
            dataset_quote_complete=True, exclusion_stats=service._prediction_generation_stats.get("next_day", {}), status="ready")
        return repaired

    def close(self) -> None:
        """停止每日更新和预测线程池。"""

        self._market_scheduler_stop.set()
        self._prediction_executor.shutdown(wait=False)

    def realtime_quotes(self, ts_codes: Iterable[str]) -> Dict[str, Any]:
        """Return short-lived shared quotes, never formal/regulatory data."""
        requested = sorted({str(code).strip().upper() for code in ts_codes if str(code).strip()})
        quotes, coordination = self._coordinated_realtime_quotes(requested)
        updated = [str(item.get("updatedAt")) for item in quotes.values() if item.get("updatedAt")]
        return {"quotes": quotes, "requestedCount": len(requested), "returnedCount": len(quotes),
                "quoteUpdatedAt": max(updated, default=""), "persisted": False, "coordination": coordination}

    def _fetch_realtime_many(self, ts_codes: Iterable[str], earliest_days=None) -> Dict[str, Dict[str, Any]]:
        return self._coordinated_realtime_quotes(ts_codes, earliest_days)[0]

    def _coordinated_realtime_quotes(self, ts_codes, earliest_days=None):
        codes = sorted({str(code).strip().upper() for code in ts_codes if str(code).strip()})
        if not codes:
            return {}, "leader"
        earliest_days = {code: self._date_key(value) for code, value in (earliest_days or {}).items()}
        policy, bucket = os.getenv("SOURCE_POLICY_HASH", "unfrozen"), quote_bucket()
        coordinator = self._realtime_coordinator
        keys = {code: build_realtime_key("quote", code, policy, bucket) for code in codes}

        def cached():
            hits = coordinator.get_many(keys.values())
            return {code: hits[key] for code, key in keys.items() if self._usable_latest_quote(hits.get(key), earliest_days.get(code, ""))}

        quotes = cached()
        if len(quotes) == len(codes):
            return quotes, "leader"
        missing_codes = [code for code in codes if code not in quotes]
        lease_keys = {code: build_realtime_key("singleflight", code, policy, "continuous", bucket)
                      for code in missing_codes}
        with coordinator.quote_leases(lease_keys.values()) as owned:
            busy = len(owned) < len(missing_codes)
            quotes.update(cached())
            missing = [code for code in missing_codes if lease_keys[code] in owned and code not in quotes]
            if missing:
                fetched = self._realtime.fetch_many(missing, earliest_days=earliest_days, now=self._now)
                new = {code: fetched[code] for code in missing if self._usable_latest_quote(
                    fetched.get(code), earliest_days.get(code, ""))}
                coordinator.put_many({keys[code]: quote for code, quote in new.items()}, ttl_seconds=3)
                quotes.update(new)
            quotes.update(cached())
        # Missing/in-flight/source failures stay missing; S2 retains S1.
        return quotes, "queued" if busy and len(quotes) < len(codes) else "leader"

    def set_clock(self, clock: Any) -> None:
        """Inject a Shanghai-time clock for deterministic phase tests."""

        self._clock = clock
        self._prediction_state_cache = None

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=SHANGHAI_TZ)
        return value.astimezone(SHANGHAI_TZ)

    def _stock_rows(self, force: bool = False) -> List[Dict[str, Any]]:
        now = datetime.now(SHANGHAI_TZ)
        if not force and self._stocks_cache and (now - self._stocks_cache[0]).total_seconds() < 21600:
            return self._stocks_cache[1]
        if not force and self._calc_repository.available:
            try:
                stored = self._calc_repository.list_stocks()
                if stored:
                    rows = [self._normalise_stock_row(item) for item in stored]
                    self._stocks_cache = (now, rows)
                    return rows
            except Exception as exc:  # noqa: BLE001 - 数据库不可用时回退 Tushare
                self._market_update_error = f"MySQL 读取失败：{exc}"
        try:
            frame = self.client.stock_basic(force=force)
        except TypeError:
            # 兼容测试或旧数据源适配器尚未支持 force 参数的情况。
            frame = self.client.stock_basic()
        rows: List[Dict[str, Any]] = []
        for item in frame.to_dict("records"):
            rows.append(self._normalise_stock_row(item))
        self._stocks_cache = (now, rows)
        return rows

    @staticmethod
    def _normalise_stock_row(item: Dict[str, Any], *, default_list_status="L") -> Dict[str, Any]:
        name = str(item.get("name") or "")
        symbol = str(item.get("symbol") or "")
        exchange = str(item.get("exchange") or item.get("market") or "")
        board = str(item.get("board") or _board_label(item.get("market") or item.get("exchange"), symbol))
        price_limit = _price_limit_enabled(item, board, exchange)
        computed_initials = _name_initials(name)
        return {
            "ts_code": str(item.get("ts_code") or ""),
            "symbol": symbol,
            "name": name,
            "market": exchange,
            "marketLabel": _market_label(exchange),
            "board": board,
            "isST": bool(item.get("isST", name.upper().startswith("ST") or name.startswith("*ST"))),
            "nameInitials": computed_initials or str(item.get("nameInitials") or item.get("name_initials") or ""),
            "list_date": item.get("list_date"),
            "list_status": item.get("list_status", default_list_status),
            "delist_date": item.get("delist_date"),
            "priceLimitEnabled": None if price_limit is None else bool(price_limit),
        }

    @staticmethod
    def _prediction_stock_eligible(stock: Dict[str, Any], target_trade_date: str = "") -> bool:
        """基础证券资格；IPO完整期间另由目标日 _listing_applicability 判定。"""

        if not stock or bool(stock.get("isST")):
            return False
        if str(stock.get("list_status") or "L") != "L":
            return False
        if stock.get("priceLimitEnabled") is False:
            return False
        name = str(stock.get("name") or "")
        if "退" in name:
            return False
        list_date = str(stock.get("list_date") or "").replace("-", "")
        if list_date and target_trade_date and list_date >= target_trade_date:
            return False
        return True

    def _listing_applicability(self, stock: Dict[str, Any], target_date: str, history_start: str = "") -> Dict[str, Any]:
        """Resolve recent IPO sessions once per listing, never infer them from N/C names."""
        listing = self._date_key(stock.get("list_date"))
        target = self._date_key(target_date)
        if not listing:
            return {"applicable": None, "effectiveFrom": "",
                    "reason": "LISTING_DATE_UNAVAILABLE", "message": "缺少上市日期，规则适用性暂不可用"}
        if not target:
            return {"applicable": None, "effectiveFrom": "",
                    "reason": "TARGET_DATE_UNAVAILABLE", "message": "缺少计算日期，规则适用性暂不可用"}
        # Avoid per-stock calendar IO for old listings, except when a sparse
        # vector (e.g. after a long suspension) still contains their IPO prefix.
        try:
            listing_day = datetime.strptime(listing, "%Y%m%d")
            target_day = datetime.strptime(target, "%Y%m%d")
            history_day = datetime.strptime(history_start, "%Y%m%d") if history_start else None
        except ValueError:
            return {"applicable": None, "effectiveFrom": "",
                    "reason": "LISTING_DATE_INVALID", "message": "上市或计算日期无效，规则适用性暂不可用"}
        if ((target_day - listing_day).days > 90
                and (history_day is None or (history_day - listing_day).days > 40)):
            return {"applicable": True, "effectiveFrom": "", "reason": "", "message": ""}
        cache = getattr(self, "_listing_calendar_cache", None)
        if cache is None:
            self._listing_calendar_cache = cache = {}
        key = (str(stock.get("board") or "主板"), listing)
        dates = cache.get(key)
        if dates is None:
            try:
                end = (listing_day + timedelta(days=40)).strftime("%Y%m%d")
                frame = self.client.trade_cal(listing, end)
                rows = frame.to_dict("records") if hasattr(frame, "to_dict") else list(frame or [])
                dates = sorted({self._date_key(row.get("cal_date")) for row in rows
                                if int(row.get("is_open", 0)) == 1})
                result = listing_applicability(key[0], listing, target, dates)
                if result["applicable"] is not None:
                    cache[key] = dates
                return result
            except Exception:
                dates = []
        return listing_applicability(key[0], listing, target, dates)

    def _listing_vectors(self, stock, stock_vector, index_vector, target_date=""):
        target_date = target_date or self._vector_latest_date(stock_vector) or self._vector_latest_date(index_vector)
        # Legacy internal callers without stock metadata do not assert IPO status.
        # Production normalisation always supplies list_date, including null.
        if "list_date" not in stock:
            return stock_vector, index_vector, {"applicable": True, "effectiveFrom": ""}
        start_date = min((self._date_key(row.get("date")) for row in stock_vector), default="")
        context = self._listing_applicability(stock, target_date, start_date)
        start = context.get("effectiveFrom", "")
        if context["applicable"] is None:
            return [], [], context
        if start:
            stock_vector = [row for row in stock_vector if self._date_key(row.get("date")) >= start]
            index_vector = [row for row in index_vector if self._date_key(row.get("date")) >= start]
        return stock_vector, index_vector, context

    def _prediction_record(self, scope: str, target_trade_date: str = "") -> Optional[Dict[str, Any]]:
        if not self._calc_repository.available:
            return None
        getter = self._calc_repository.get_prediction
        try:
            return getter(scope, target_trade_date=target_trade_date or None)
        except TypeError:
            # 保持本地旧仓储适配器和测试替身可用。
            return getter(scope)

    def search(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """按代码、名称和首字母做归一化匹配，并按匹配质量稳定排序。"""

        # 搜索输入可能来自微信复制文本，统一去掉空白、连接符和点号，避免
        # ``601881.SH``、``601881 SH``、``601881`` 被分成不同匹配结果。
        value = re.sub(r"[\s._-]+", "", str(query or "")).casefold()
        if not value:
            return {"items": [], "hasMore": False, "total": 0}
        ranked = []
        for index, item in enumerate(self._stock_rows()):
            symbol = re.sub(r"[\s._-]+", "", str(item.get("symbol") or "")).casefold()
            ts_code = re.sub(r"[\s._-]+", "", str(item.get("ts_code") or "")).casefold()
            name = re.sub(r"\s+", "", str(item.get("name") or "")).casefold()
            initials = re.sub(r"\s+", "", str(item.get("nameInitials") or "")).casefold()
            # 代码支持截图所示的顺序模糊匹配，例如 302 可匹配 603020；
            # 但连续代码、精确代码始终优先于跨位匹配。
            candidates = []
            for candidate in (symbol, ts_code):
                positions = _subsequence_positions(value, candidate)
                if positions is None:
                    continue
                contiguous = value in candidate
                prefix = candidate.startswith(value)
                if value == candidate:
                    rank = 0
                elif prefix:
                    rank = 1
                elif contiguous:
                    rank = 2
                else:
                    rank = 3
                span = positions[-1] - positions[0] if positions else 0
                candidates.append((rank, positions[0] if positions else 0, span, candidate))
            for candidate, base_rank in ((name, 4), (initials, 5)):
                positions = _subsequence_positions(value, candidate)
                if positions is None:
                    continue
                contiguous = value in candidate
                prefix = candidate.startswith(value)
                rank = base_rank - 2 if prefix else base_rank - 1 if contiguous else base_rank
                span = positions[-1] - positions[0] if positions else 0
                candidates.append((rank, positions[0] if positions else 0, span, candidate))
            if not candidates:
                continue
            rank, position, span, matched = min(candidates)
            ranked.append((rank, position, span, len(matched), symbol, str(item.get("name") or ""), index, item))
        ranked.sort(key=lambda entry: entry[:7])
        return {
            "items": [entry[7] for entry in ranked[:limit]],
            "hasMore": len(ranked) > limit,
            "total": len(ranked),
        }

    def history_coverage(self, offset: int = 0, limit: int = 100) -> Dict[str, Any]:
        """只读检查活跃股票池最近 30 个共同收益区间的覆盖。"""

        repository = self._calc_repository
        if not repository.available:
            raise CalculationDataUnavailable("MySQL 计算数据仓库不可用，无法审计历史覆盖")
        try:
            stocks, calculations, indexes = repository.history_coverage_snapshot()
        except Exception as exc:  # noqa: BLE001
            raise CalculationDataUnavailable("读取历史计算数据失败，覆盖审计未完成") from exc
        if stocks is None or calculations is None or indexes is None:
            raise CalculationDataUnavailable("历史计算数据不可读，覆盖审计未完成")

        categories: Dict[str, int] = {}
        findings: List[Dict[str, Any]] = []
        complete_count = 0
        special_stock_count = 0
        index_dates_by_code = {
            code: {self._date_key(item.get("date")) for item in self._vector_entries(item.get("index_return_vector")) if self._date_key(item.get("date"))}
            for code, item in indexes.items()
        }
        latest_dates = [
            self._date_key(item.get("as_of_trade_date"))
            for item in indexes.values()
            if self._date_key(item.get("as_of_trade_date"))
        ]
        latest_date = max(latest_dates, default="")
        expected_market_dates = sorted({
            date for dates in index_dates_by_code.values() for date in dates if date <= latest_date
        })[-30:]
        suspension_pairs = set()
        suspension_source_available = False
        if expected_market_dates and latest_date:
            try:
                suspension_rows = []
                for start in range(0, len(expected_market_dates), 10):
                    chunk = expected_market_dates[start:start + 10]
                    suspension_frame = self.client.suspend_d(chunk[0], chunk[-1])
                    chunk_rows = suspension_frame.to_dict("records") if hasattr(suspension_frame, "to_dict") else list(suspension_frame or [])
                    if len(chunk_rows) >= 5000:
                        raise RuntimeError("停复牌数据超过单次接口行数上限")
                    suspension_rows.extend(chunk_rows)
                suspension_pairs = {
                    (str(row.get("ts_code") or "").upper(), self._date_key(row.get("trade_date")))
                    for row in suspension_rows
                    if str(row.get("suspend_type") or "").upper() == "S"
                }
                suspension_source_available = True
            except Exception:  # noqa: BLE001 - 状态源不可用时保留明确的未判定结果
                suspension_source_available = False

        def record(stock: Dict[str, Any], category: str, details: Dict[str, Any]) -> None:
            categories[category] = categories.get(category, 0) + 1
            findings.append({
                "ts_code": stock.get("ts_code", ""), "name": stock.get("name", ""),
                "category": category, "listDate": self._date_key(stock.get("list_date")),
                **details,
            })

        for stock in stocks:
            if bool(stock.get("isST")) or stock.get("priceLimitEnabled") is False:
                special_stock_count += 1
            ts_code = str(stock.get("ts_code") or "")
            calc = calculations.get(ts_code)
            if not calc:
                list_date = self._date_key(stock.get("list_date"))
                listing_dates = [date for date in expected_market_dates if list_date and date >= list_date]
                category = "recent_listing_short_history" if list_date and len(listing_dates) < 30 else "missing_stock_vector"
                missing_dates = listing_dates if category == "recent_listing_short_history" else expected_market_dates
                suspended_dates = [date for date in missing_dates if (ts_code.upper(), date) in suspension_pairs]
                record(stock, category, {
                    "stockReturns": 0,
                    "commonReturns": 0,
                    "expectedReturns": len(expected_market_dates),
                    "missingDates": missing_dates,
                    "suspendedDates": suspended_dates,
                    "statusResolution": "Tushare suspend_d 已核验" if suspension_source_available else "停复牌状态源不可用，停牌与上游缺记录无法区分",
                })
                continue
            index_code = _index_code_for_stock(stock)
            index = indexes.get(index_code)
            stock_vector = self._vector_entries(calc.get("stock_return_vector"))
            if not index:
                record(stock, "missing_index_vector", {
                    "indexCode": index_code, "stockReturns": len(stock_vector), "commonReturns": 0,
                })
                continue

            index_vector = self._vector_entries(index.get("index_return_vector"))
            stock_dates = {self._date_key(item.get("date")) for item in stock_vector if self._date_key(item.get("date"))}
            all_index_dates = index_dates_by_code.get(index_code, set())
            expected_dates = expected_market_dates
            common_dates = sorted(stock_dates & set(expected_dates))
            stock_as_of = self._date_key(calc.get("as_of_trade_date"))
            index_as_of = self._date_key(index.get("as_of_trade_date"))
            missing_dates = [date for date in expected_dates if date not in stock_dates]

            missing_index_dates = [date for date in expected_dates if date not in all_index_dates]
            if len(expected_dates) < 30 or missing_index_dates:
                category = "index_history_incomplete"
            elif len(common_dates) >= 30 and stock_as_of == latest_date and index_as_of == latest_date:
                complete_count += 1
                continue
            else:
                list_date = self._date_key(stock.get("list_date"))
                listing_dates = [date for date in expected_dates if list_date and date >= list_date]
                if len(listing_dates) < 30 and (not list_date or list_date > expected_dates[0]):
                    category = "recent_listing_short_history"
                elif stock_as_of < latest_date:
                    category = "tail_market_data_missing_unclassified"
                elif stock_as_of != index_as_of:
                    category = "stock_index_asof_mismatch"
                else:
                    category = "market_date_gap_unclassified"
                suspended_dates = [
                    date for date in missing_dates
                    if (ts_code.upper(), date) in suspension_pairs
                ]
                source_missing_dates = [date for date in missing_dates if date not in suspended_dates]
                if category not in {"recent_listing_short_history", "index_history_incomplete", "stock_index_asof_mismatch"} and missing_dates:
                    if suspension_source_available and suspended_dates and not source_missing_dates:
                        category = "suspended_history_short"
                    elif suspension_source_available and suspended_dates and source_missing_dates:
                        category = "suspension_and_source_gaps"
                    elif suspension_source_available:
                        category = "upstream_market_data_missing"
                    else:
                        category = "market_date_gap_unclassified"
            record(stock, category, {
                "indexCode": index_code,
                "stockAsOf": stock_as_of,
                "indexAsOf": index_as_of,
                "stockReturns": len(stock_dates),
                "indexReturns": len(expected_dates),
                "commonReturns": len(common_dates),
                "missingDates": missing_dates,
                "missingIndexDates": missing_index_dates,
                "suspendedDates": [date for date in missing_dates if (ts_code.upper(), date) in suspension_pairs],
                "statusResolution": "Tushare suspend_d 已核验" if suspension_source_available else "停复牌状态源不可用，停牌与上游缺记录无法区分",
            })

        findings.sort(key=lambda item: (item["category"], item["ts_code"]))
        start = max(0, int(offset))
        page_size = max(1, min(500, int(limit)))
        return {
            "asOfTradeDate": latest_date,
            "requiredReturnCount": 30,
            "activeStockCount": len(stocks),
            "completeStockCount": complete_count,
            "incompleteStockCount": len(findings),
            "specialStateStockCount": special_stock_count,
            "suspensionStatusSource": "tushare.suspend_d" if suspension_source_available else "unavailable",
            "categoryCounts": categories,
            "classificationLimit": "停牌与上游缺记录需要独立停复牌状态源才能最终区分；本接口不猜测。",
            "items": findings[start:start + page_size],
            "pagination": {"offset": start, "limit": page_size, "total": len(findings)},
        }

    def calculation_bases(self, ts_codes: Optional[List[str]] = None,
                          offset: int = 0, limit: int = 100) -> Dict[str, Any]:
        """直接读取数据库中的股票/指数收益基线，供审计和本地模拟使用。"""

        def scalar(value: Any) -> Any:
            if value is None or isinstance(value, (str, int, float, bool)):
                return value
            if isinstance(value, datetime):
                return self._format_prediction_datetime(value)
            try:
                return float(value)
            except (TypeError, ValueError):
                return str(value)

        repository = self._calc_repository
        if not repository.available:
            raise CalculationDataUnavailable("MySQL 计算数据仓库不可用，无法读取计算基线")
        try:
            payload = repository.calculation_bases(ts_codes=ts_codes, offset=offset, limit=limit)
        except Exception as exc:  # noqa: BLE001
            raise CalculationDataUnavailable("读取计算基线失败") from exc
        if not payload:
            raise CalculationDataUnavailable("计算基线不可读")
        indexes = {str(item.get("index_code")): item for item in payload.get("indexes", [])}
        items: List[Dict[str, Any]] = []
        referenced_indexes = set()
        for stock in payload.get("stocks", []):
            index_code = _index_code_for_stock(stock)
            referenced_indexes.add(index_code)
            index = indexes.get(index_code)
            if index:
                stock_vector, index_vector, reset_meta = self._rule_vectors_for_stock(
                    stock,
                    self._vector_entries(stock.get("stock_return_vector") or []),
                    self._vector_entries(index.get("index_return_vector") or []),
                )
                metrics = self._vector_metrics(
                    stock_vector,
                    index_vector,
                    BOARD_RULES[BOARD_BY_MARKET.get(stock.get("board"), Board.MAIN)],
                    ordinary_reset_dates=reset_meta.get("ordinaryResetDates"),
                    severe_reset_date=reset_meta.get("severeResetDate", ""),
                    ordinary_events=reset_meta.get("ordinaryEvents"),
                    severe_reset_dates=reset_meta.get("severeResetDates"),
                    price_reset_dates=reset_meta.get("priceResetDates"),
                )
                rule_reset_date = reset_meta.get("ruleResetDate", "")
                deviations = {str(window): metrics["deviations"][window] for window in (3, 10, 30)}
                same_direction = {"up": metrics["up"], "down": metrics["down"]}
                same_direction_events = metrics["same_direction_events"]
                if (reset_meta.get("ruleApplicability") or {}).get("applicable") is not True:
                    deviations = {"3": None, "10": None, "30": None}
                    same_direction = {"up": None, "down": None}
            else:
                rule_reset_date = self._monitor_rule_reset_date(self._latest_rule_monitor_for_stock(stock))
                deviations = {"3": None, "10": None, "30": None}
                same_direction = {"up": None, "down": None}
                same_direction_events = []
            items.append({
                "ts_code": stock.get("ts_code", ""),
                "symbol": stock.get("symbol", ""),
                "name": stock.get("name", ""),
                "market": stock.get("market", ""),
                "board": stock.get("board", ""),
                "isST": bool(stock.get("isST")),
                "listStatus": stock.get("list_status", ""),
                "listDate": stock.get("list_date", ""),
                "delistDate": stock.get("delist_date", ""),
                "priceLimitEnabled": stock.get("priceLimitEnabled"),
                "ruleApplicability": reset_meta.get("ruleApplicability", {}) if index else {},
                "indexCode": index_code,
                "asOfTradeDate": stock.get("as_of_trade_date", ""),
                "latestClose": scalar(stock.get("latest_close")),
                "returnVector": stock.get("stock_return_vector") or [],
                "deviations": deviations,
                "sameDirection": same_direction,
                "sameDirectionEvents": same_direction_events,
                "ruleResetDate": rule_reset_date,
                "ordinaryResetDates": reset_meta.get("ordinaryResetDates", []) if index else [],
                "ordinaryEvents": reset_meta.get("ordinaryEvents", []) if index else [],
                "severeResetDate": reset_meta.get("severeResetDate", "") if index else "",
                "dataStage": stock.get("data_stage", "formal"),
                "quoteUpdatedAt": scalar(stock.get("quote_updated_at")),
                "updatedAt": scalar(stock.get("updated_at")),
            })
        index_items = []
        for code in sorted(referenced_indexes):
            index = indexes.get(code)
            if not index:
                continue
            index_items.append({
                "indexCode": index.get("index_code", ""),
                "indexName": INDEX_NAMES.get(str(index.get("index_code") or ""), index.get("index_name", "")),
                "asOfTradeDate": index.get("as_of_trade_date", ""),
                "latestClose": scalar(index.get("latest_close")),
                "returnVector": index.get("index_return_vector") or [],
                "dataStage": index.get("data_stage", "formal"),
                "quoteUpdatedAt": scalar(index.get("quote_updated_at")),
                "updatedAt": scalar(index.get("updated_at")),
            })
        dates = [str(item.get("asOfTradeDate") or "") for item in items + index_items]
        return {
            "items": items,
            "indexes": index_items,
            "activeStockCount": int(payload.get("activeStockCount") or 0),
            "returnedStockCount": len(items),
            "asOfTradeDate": max(dates, default=""),
            "pagination": {"offset": offset, "limit": limit, "total": int(payload.get("activeStockCount") or 0)},
            "source": "stock_calc_base + index_calc_base",
            "containsRawDaily": False,
            "containsIntradaySnapshot": False,
        }

    def persisted_dataset_statuses(self) -> Dict[str, Any]:
        repository = self._calc_repository
        if not repository.available:
            raise CalculationDataUnavailable("MySQL 计算数据仓库不可用，无法读取数据集状态")
        try:
            rows = repository.prediction_dataset_statuses() or []
        except Exception as exc:  # noqa: BLE001
            raise CalculationDataUnavailable("读取预测数据集状态失败") from exc
        for row in rows:
            for key in ("updated_at", "dataset_quote_updated_at"):
                row[key] = self._format_prediction_datetime(row.get(key))
        return {"items": rows, "count": len(rows), "source": "prediction_dataset"}

    def persisted_jobs(self) -> Dict[str, Any]:
        repository = self._calc_repository
        if not repository.available:
            raise CalculationDataUnavailable("MySQL 计算数据仓库不可用，无法读取任务状态")
        try:
            payload = repository.jobs_snapshot() or {"market": [], "prediction": []}
        except Exception as exc:  # noqa: BLE001
            raise CalculationDataUnavailable("读取任务状态失败") from exc
        for rows in payload.values():
            if not isinstance(rows, list):
                continue
            for row in rows:
                for key in ("last_attempt_at", "started_at", "finished_at"):
                    if key in row:
                        row[key] = self._format_prediction_datetime(row.get(key))
        return {**payload, "source": "market_calc_job + prediction_job"}

    def _market_context(self) -> Dict[str, Any]:
        """缓存最近 30 个交易日和板块指数，详情请求复用该上下文。"""

        now = datetime.now(SHANGHAI_TZ)
        if self._market_context_cache and (now - self._market_context_cache[0]).total_seconds() < 300:
            return self._market_context_cache[1]
        latest = self.client.latest_trade_date()
        latest_day = datetime.strptime(latest, "%Y%m%d")
        calendar_start = (latest_day - timedelta(days=60)).strftime("%Y%m%d")
        calendar = self.client.trade_cal(calendar_start, latest)
        open_dates = sorted(
            str(row["cal_date"]) for row in calendar.to_dict("records")
            if int(row.get("is_open", 0)) == 1
        )[-31:]
        if len(open_dates) < 2:
            raise TushareUnavailable("交易日历不足 30 个交易日")
        start_date = open_dates[0]
        index_frames = {
            code: self._index_daily(code, start_date, latest)
            for code in sorted(set(INDEX_BY_MARKET.values()) | set(INDEX_BY_BOARD.values()))
        }
        context = {
            "latest": latest,
            "tradeDates": open_dates,
            "start": start_date,
            "indexFrames": index_frames,
            "indexReturns": {
                code: {
                    days: calculate_deviation(self._bars(frame, code), self._bars(frame, code), days).stock_return
                    if len(self._bars(frame, code)) >= days + 1 else None
                    for days in (3, 10, 30)
                }
                for code, frame in index_frames.items()
            },
        }
        self._market_context_cache = (now, context)
        return context

    def _daily(self, ts_code: str, start_date: str, end_date: str):
        key = (ts_code, start_date, end_date)
        if key not in self._daily_cache:
            self._daily_cache[key] = self.client.daily(ts_code=ts_code, start_date=start_date, end_date=end_date)
        return self._daily_cache[key]

    def _daily_with_turnover(self, ts_code: str, start_date: str, end_date: str):
        """兼容旧调用名；单股计算不再读取 daily_basic 或换手率。"""

        return self._daily(ts_code, start_date, end_date).copy()

    def _index_daily(self, ts_code: str, start_date: str, end_date: str):
        """读取并缓存指数行情，避免把指数误当成股票日线。"""

        key = (f"index:{ts_code}", start_date, end_date)
        if key not in self._daily_cache:
            self._daily_cache[key] = self.client.index_daily(ts_code=ts_code, start_date=start_date, end_date=end_date)
        return self._daily_cache[key]

    def _bars(self, frame: Any, ts_code: str) -> List[PriceBar]:
        if frame is None or frame.empty:
            return []
        rows = sorted(frame.to_dict("records"), key=lambda item: str(item["trade_date"]))
        return [PriceBar(_date(row["trade_date"]), float(row["close"])) for row in rows if row.get("close") is not None and float(row["close"]) > 0]

    def _aligned_bars(self, stock_frame: Any, index_frame: Any, stock_code: str, index_code: str):
        """按交易日内连接股票和指数，避免停牌或缺失数据造成错位。"""

        stock_by_date = {bar.trade_date: bar for bar in self._bars(stock_frame, stock_code)}
        index_by_date = {bar.trade_date: bar for bar in self._bars(index_frame, index_code)}
        dates = sorted(set(stock_by_date).intersection(index_by_date))
        return [stock_by_date[item] for item in dates], [index_by_date[item] for item in dates]

    def _stock(self, ts_code: str) -> Dict[str, Any]:
        rows = [item for item in self._stock_rows() if item["ts_code"] == ts_code or item["symbol"] == ts_code]
        if not rows:
            raise ValueError("未找到对应的 A 股股票")
        return rows[0]

    def _future_trade_dates(self, latest: str, count: int = 10) -> List[str]:
        """根据交易所日历生成 T+1 至 T+N，页面不再使用静态日期。"""

        return [datetime.strptime(value, "%Y%m%d").strftime("%Y-%m-%d") for value in self._future_trade_date_values(latest, count)]

    def _future_trade_date_values(self, latest: str, count: int = 10) -> List[str]:
        """返回完整 YYYYMMDD 交易日，供监控期和剩余交易日复用。"""

        latest_day = datetime.strptime(latest, "%Y%m%d")
        end = latest_day + timedelta(days=30)
        frame = self.client.trade_cal(
            (latest_day + timedelta(days=1)).strftime("%Y%m%d"),
            end.strftime("%Y%m%d"),
        )
        opened = sorted(str(row["cal_date"]) for row in frame.to_dict("records") if int(row.get("is_open", 0)) == 1)
        return opened[:count]

    @staticmethod
    def _display_trade_date(value: str) -> str:
        return datetime.strptime(value, "%Y%m%d").strftime("%m-%d")

    @staticmethod
    def _quote_date(quote: Optional[Dict[str, Any]]) -> Optional[date]:
        stamp = quote_time(quote)
        return stamp.date() if stamp else None

    @classmethod
    def _merge_realtime_bars(cls, stock_bars: List[PriceBar], index_bars: List[PriceBar], stock_quote: Optional[Dict[str, Any]], index_quote: Optional[Dict[str, Any]]):
        """将同一行情时点的股票和板块指数报价并入收盘序列。"""

        if not comparable_quotes(stock_quote, index_quote):
            return stock_bars, index_bars
        try:
            stock_close = float(stock_quote.get("current"))
            index_close = float(index_quote.get("current"))
        except (TypeError, ValueError):
            return stock_bars, index_bars
        if not all(math.isfinite(value) and value > 0 for value in (stock_close, index_close)):
            return stock_bars, index_bars
        quote_date = cls._quote_date(stock_quote) or cls._quote_date(index_quote)
        if not quote_date:
            return stock_bars, index_bars
        stock_result = list(stock_bars)
        index_result = list(index_bars)
        if stock_result and stock_result[-1].trade_date == quote_date and index_result and index_result[-1].trade_date == quote_date:
            stock_result[-1] = PriceBar(quote_date, stock_close, stock_result[-1].turnover_rate)
            index_result[-1] = PriceBar(quote_date, index_close, index_result[-1].turnover_rate)
        elif not stock_result or quote_date > stock_result[-1].trade_date:
            stock_result.append(PriceBar(quote_date, stock_close))
            index_result.append(PriceBar(quote_date, index_close))
        return stock_result, index_result

    @staticmethod
    def _build_alerts(deviations: Dict[int, Optional[float]], severe: Any, board: Board) -> List[Dict[str, Any]]:
        rule = BOARD_RULES[board]
        thresholds = {
            3: (rule.ordinary_deviation, -rule.ordinary_deviation),
            10: (rule.severe_10d_threshold.up, rule.severe_10d_threshold.down),
            30: (rule.severe_30d_threshold.up, rule.severe_30d_threshold.down),
        }
        alerts: List[Dict[str, Any]] = []
        for days in (3, 10, 30):
            value = deviations.get(days)
            up, down = thresholds[days]
            target = up
            distance = max(0.0, target - value) if value is not None else None
            triggered = value is not None and value >= up
            progress = min(100, max(0.0, value) / max(target, 0.01) * 100) if value is not None else 0
            alerts.append({
                "title": f"{days} 日偏离",
                "forecast": "已触发" if triggered else (f"还差 {distance:.2f}%" if distance is not None else "数据不足"),
                "detail": f"当前 {_pct(value)}，阈值 +{up:.0f}%" if value is not None else "暂无足够交易日数据",
                "progressStyle": f"width:{progress:.1f}%",
                "className": "risk" if triggered else "safe" if value is not None else "neutral",
            })
        count = severe.same_direction_count if severe else 0
        limit = severe.same_direction_threshold if severe else rule.severe_same_direction_count
        progress = min(100, count / max(limit, 1) * 100)
        alerts.append({
            "title": "10 日同向",
            "forecast": "已触发" if count >= limit else f"还差 {max(0, limit - count)} 次",
            "detail": f"上涨 {severe.up_count if severe else 0} 次 / 下跌 {severe.down_count if severe else 0} 次，阈值 {limit} 次",
            "progressStyle": f"width:{progress:.1f}%",
            "className": "risk" if count >= limit else "safe",
        })
        return alerts

    @staticmethod
    def _simulation_returns(stock_bars: List[PriceBar], index_bars: List[PriceBar]) -> Dict[str, List[float]]:
        """提供最近 30 个交易日收益率，让前端模拟时只增量追加假设值。"""

        stock_returns: List[float] = []
        index_returns: List[float] = []
        for previous, current in zip(stock_bars, stock_bars[1:]):
            stock_returns.append((current.close / previous.close - 1) * 100)
        for previous, current in zip(index_bars, index_bars[1:]):
            index_returns.append((current.close / previous.close - 1) * 100)
        return {"stock": stock_returns[-30:], "index": index_returns[-30:]}

    @staticmethod
    def _return_entries_from_bars(stock_bars: List[PriceBar], index_bars: List[PriceBar]) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """把冷启动路径的收盘价转换成与计算仓库完全相同的日期化收益向量。"""

        stock_entries: List[Dict[str, Any]] = []
        index_entries: List[Dict[str, Any]] = []
        for stock_previous, stock_current, index_previous, index_current in zip(stock_bars, stock_bars[1:], index_bars, index_bars[1:]):
            if stock_current.trade_date != index_current.trade_date:
                continue
            stock_entries.append({"date": stock_current.trade_date.isoformat(), "return": (stock_current.close / stock_previous.close - 1) * 100})
            index_entries.append({"date": index_current.trade_date.isoformat(), "return": (index_current.close / index_previous.close - 1) * 100})
        return stock_entries[-30:], index_entries[-30:]

    @staticmethod
    def _vector_entries(value: Any) -> List[Dict[str, Any]]:
        """统一解析数据库中的滚动收益率；新格式带日期，旧格式仍可读。"""

        if isinstance(value, str):
            try:
                import json
                value = json.loads(value)
            except (TypeError, ValueError):
                value = []
        entries: List[Dict[str, Any]] = []
        for index, item in enumerate(value or []):
            if isinstance(item, dict):
                raw_date = item.get("date") or item.get("tradeDate") or ""
                raw_return = item.get("return", item.get("value"))
            else:
                raw_date = ""
                raw_return = item
            try:
                number = float(raw_return)
            except (TypeError, ValueError):
                continue
            entries.append({"date": str(raw_date), "return": number, "order": index})
        return entries[-30:]

    @staticmethod
    def _date_key(value: Any) -> str:
        """将收益率向量中的 YYYY-MM-DD/yyyymmdd 统一成可排序键。"""

        return str(value or "").replace("-", "")[:8]

    @classmethod
    def _trim_vectors_after_suspension(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        """识别停牌缺口与首个复牌收益日，供偏离基线重置使用。

        停牌日不补零。复牌边界只重置价格偏离基线；已确认的普通异动事件
        是否清零由严重异动公告/停牌事实的有效日期单独决定。
        """

        stock_entries = list(stock or [])
        index_entries = list(index or [])
        stock_dates = {cls._date_key(item.get("date")) for item in stock_entries if item.get("date")}
        index_dates = sorted({cls._date_key(item.get("date")) for item in index_entries if item.get("date")})
        ordered_stock = sorted(
            (item for item in stock_entries if item.get("date")),
            key=lambda item: cls._date_key(item.get("date")),
        )
        ordered_index = sorted(
            (item for item in index_entries if item.get("date")),
            key=lambda item: cls._date_key(item.get("date")),
        )
        if not ordered_stock or not ordered_index:
            return stock_entries, index_entries, {"resetDate": "", "suspended": False}

        stock_latest = cls._date_key(ordered_stock[-1].get("date"))
        index_latest = cls._date_key(ordered_index[-1].get("date"))
        # 两条滚动向量起点可能不同（停牌会使股票有效收益日少于指数）。
        # 起点之前是历史覆盖差异，不能据此推断一次停复牌。
        stock_first = cls._date_key(ordered_stock[0].get("date"))
        missing = [day for day in index_dates if stock_first < day < stock_latest and day not in stock_dates]
        reset_date = ""
        last_gap_date = ""
        last_stock_before_gap = ""
        if missing:
            last_gap_date = missing[-1]
            # 最近一段缺口的前一个股票交易日，而非所有缺口之前的日期。
            last_stock_before_gap = max((day for day in stock_dates if day < last_gap_date), default="")
            resumed = [cls._date_key(item.get("date")) for item in ordered_stock if cls._date_key(item.get("date")) > last_gap_date]
            reset_date = resumed[0] if resumed else ""

        return ordered_stock[-30:], ordered_index[-30:], {
            "resetDate": reset_date,
            "lastGapDate": last_gap_date,
            "lastStockDateBeforeGap": last_stock_before_gap,
            "missingDates": missing,
            "suspended": bool(stock_latest < index_latest),
        }

    @classmethod
    def _trim_bars_after_suspension(
        cls,
        stock: List[PriceBar],
        index: List[PriceBar],
    ) -> tuple[List[PriceBar], List[PriceBar], Dict[str, Any]]:
        """PriceBar 版本的复牌重置，供无 MySQL 的冷启动路径使用。"""

        stock_entries = [{"date": item.trade_date.isoformat(), "bar": item} for item in stock]
        index_entries = [{"date": item.trade_date.isoformat(), "bar": item} for item in index]
        stock_trimmed, index_trimmed, meta = cls._trim_vectors_after_suspension(stock_entries, index_entries)
        return (
            [item["bar"] for item in stock_trimmed],
            [item["bar"] for item in index_trimmed],
            meta,
        )

    @staticmethod
    def _status_for_metrics(
        deviations: Dict[int, Optional[float]],
        same_up: int,
        rule: Any,
        down_deviations: Optional[Dict[int, Optional[float]]] = None,
        same_down: int = 0,
    ) -> tuple[str, str]:
        """单股状态覆盖交易所上涨、下跌两方向的偏离阈值和同向次数。"""

        down_deviations = down_deviations or {}
        if (deviations.get(30) is not None and rule.severe_30d_threshold.triggered(deviations[30])) or (down_deviations.get(30) is not None and down_deviations[30] <= rule.severe_30d_threshold.down):
            return "触及", "severe"
        if (deviations.get(10) is not None and rule.severe_10d_threshold.triggered(deviations[10])) or (down_deviations.get(10) is not None and down_deviations[10] <= rule.severe_10d_threshold.down):
            return "触及", "severe"
        # 3 日普通异动是警示；10 日同向达到次数阈值属于 10 日严重异常。
        if max(same_up, same_down) >= rule.severe_same_direction_count:
            return "触及", "severe"
        if (deviations.get(3) is not None and deviations[3] >= rule.ordinary_deviation) or (down_deviations.get(3) is not None and down_deviations[3] <= -rule.ordinary_deviation):
            return "警示", "risk"
        return "正常", "safe"

    @staticmethod
    def _status_reason_for_metrics(deviations: Dict[int, Optional[float]], same_up: int, rule: Any, down_deviations: Optional[Dict[int, Optional[float]]] = None, same_down: int = 0) -> str:
        down_deviations = down_deviations or {}
        reasons = []
        if (deviations.get(30) is not None and rule.severe_30d_threshold.triggered(deviations[30])) or (down_deviations.get(30) is not None and down_deviations[30] <= rule.severe_30d_threshold.down):
            reasons.append("30 日严重异动")
        if (deviations.get(10) is not None and rule.severe_10d_threshold.triggered(deviations[10])) or (down_deviations.get(10) is not None and down_deviations[10] <= rule.severe_10d_threshold.down):
            reasons.append("10 日严重异动")
        if max(same_up, same_down) >= rule.severe_same_direction_count:
            reasons.append("10 日同向次数")
        if (deviations.get(3) is not None and deviations[3] >= rule.ordinary_deviation) or (down_deviations.get(3) is not None and down_deviations[3] <= -rule.ordinary_deviation):
            reasons.append("3 日普通异动")
        return "、".join(f"{reason}已触发" for reason in reasons)

    def _active_monitor_for_stock(self, stock: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        return next(iter(self._visible_monitors_for_stock(stock)), None)

    def _visible_monitors_for_stock(self, stock: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Return effective facts and confirmed severe facts not yet started."""
        if not self._monitor_provider:
            return []
        symbol = str(stock.get("symbol") or stock.get("ts_code") or "").split(".")[0]
        today = self._now().strftime("%Y%m%d")
        try:
            snapshot = self._monitor_provider() or {}
        except Exception:
            return []
        matches = []
        seen = set()
        for item in snapshot.get("items", []):
            item_symbol = str(item.get("symbol") or item.get("ts_code") or "").split(".")[0]
            if item_symbol != symbol or item.get("active") is False:
                continue
            dates = sorted(filter(None, (self._date_key(value) for value in (item.get("monitorDates") or []))))
            start = self._date_key(item.get("monitorStartDate")) or (dates[0] if dates else "")
            end = self._date_key(item.get("monitorEndDate")) or (dates[-1] if dates else "")
            if end and today > end:
                continue
            in_effect = not start or start <= today
            announced = self._date_key(item.get("announcementDate"))
            if end and start and end < start:
                continue
            if not in_effect and not (item.get("riskTone") in {"severe-10d", "severe-30d"} and announced and announced <= today):
                continue
            identity = item.get("monitorKey") or item.get("sourceId") or (
                item.get("riskTone"), start, end, announced, item.get("title"), item.get("ruleText") or item.get("monitorReason"))
            if identity in seen:
                continue
            seen.add(identity)
            matches.append({
                **{key: item[key] for key in ("sourceId", "monitorKey", "title", "announcementDate", "eventDirection",
                   "sourceType", "sourceRole", "sourceRelation", "supportingFacts", "recognitionBasis", "days", "daysTotal") if key in item},
                "active": in_effect, "confirmedPendingStart": not in_effect,
                "monitorType": "一般异动" if item.get("riskTone") == "ordinary" else item.get("monitorType") or "重点监控",
                "riskTone": item.get("riskTone") or "ordinary",
                "ruleText": item.get("ruleText") or item.get("monitorReason") or "",
                "monitorStartDate": start, "monitorEndDate": end, "monitorDates": dates,
            })
        return sorted(matches, key=lambda item: (item["active"], self._monitor_priority(item),
                      item["monitorEndDate"], str(item.get("sourceId") or item.get("title") or "")), reverse=True)

    @staticmethod
    def _monitor_priority(item: Dict[str, Any]) -> int:
        return {"delisting-warning": 5, "severe-30d": 4, "severe-10d": 3, "ordinary": 1}.get(item.get("riskTone"), 0)

    @staticmethod
    def _monitor_rule_reset_date(monitoring: Optional[Dict[str, Any]]) -> str:
        """返回正式普通/严重异动公告后的规则累计起点。

        正文明确异常区间截至日时使用经确认的显式起点；否则监管交易日
        序列的第二个有效交易日作为新一轮偏离的首个收益日。普通风险提示
        不改变行情规则累计起点。
        """

        return monitor_reset_date(monitoring)

    def _rule_reset_facts_for_stock(
        self, stock: Dict[str, Any],
    ) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """将本次读取的公告事实与质量一起返回，避免跨请求共享状态。"""

        if not self._monitor_provider:
            return [], {
                "status": "not_configured",
                "available": False,
                "message": "公告事实提供器未配置",
                "pendingCount": 0,
            }
        symbol = str(stock.get("symbol") or stock.get("ts_code") or "").split(".")[0]
        try:
            snapshot = self._monitor_provider() or {}
            if not snapshot:
                return [], {
                    "status": "unavailable",
                    "available": False,
                    "message": "公告事实快照不可用，不能判定为无公告",
                    "pendingCount": 0,
                }
            quality = snapshot.get("dataQuality") or {}
            source_health = quality.get("sourceHealth") or {}
            health_values = [str(value) for value in source_health.values() if value]
            body_quality = quality.get("issuerBodyVerification") or {}
            # 公告源质量按当前股票计算；另一只股票的正文读取失败，不能让
            # 全市场每个详情页都进入“未知状态”。
            pending_facts = list(snapshot.get("unresolvedFacts") or body_quality.get("unreadFacts") or [])
            pending_facts = [
                item for item in pending_facts
                if str(item.get("symbol") or item.get("ts_code") or "").split(".")[0] == symbol
            ]
            pending_count = len(pending_facts)
            stock_facts = [
                item for item in [*(snapshot.get("items") or []), *(snapshot.get("resetFacts") or [])]
                if str(item.get("symbol") or item.get("ts_code") or "").split(".")[0] == symbol
            ]
            if (
                health_values
                and all(value in {"degraded", "unavailable", "failed"} for value in health_values)
                and not stock_facts
                and not pending_facts
            ):
                status = "unavailable"
                message = "公告事实源不可用，不能判定为无公告"
            elif pending_count:
                status = "pending_verification"
                message = "存在公告命中但正文待核验"
            elif str(source_health.get("issuerBackup") or "") == "available":
                # Ordinary deviation facts are covered by the issuer source;
                # an optional broker failure does not invalidate that coverage.
                status = "available"
                message = "发行人公告覆盖完整"
            elif any(value in {"degraded", "unavailable", "failed"} for value in health_values):
                status = "partial"
                message = "部分公告源不可用，事实覆盖可能不完整"
            else:
                status = "available"
                message = "公告事实快照可用"
            facts_quality = {
                "status": status,
                "available": status in {"available", "partial", "pending_verification"},
                "message": message,
                "pendingCount": pending_count,
                "snapshotUpdatedAt": str(snapshot.get("updatedAt") or ""),
            }
            matches = []
            for item in [*(snapshot.get("items") or []), *(snapshot.get("resetFacts") or [])]:
                item_symbol = str(item.get("symbol") or item.get("ts_code") or "").split(".")[0]
                if item_symbol != symbol or str(item.get("riskTone") or "") not in {"severe-10d", "severe-30d", "ordinary-abnormality"}:
                    continue
                # 来源标签可能因同日去重落在 broker 主记录上；只有公告正文
                # 单独确认的重置事实可以跨过来源标签，普通券商提示不能重置。
                evidence = item.get("resetEvidence") or {}
                if (
                    not item.get("ruleResetConfirmed")
                    or evidence.get("code") not in RESET_EVIDENCE_CODES
                    or not _has_auditable_reset_evidence(item)
                ):
                    # 官方普通异动标题是事实候选，但必须由行情模块确认
                    # 三日阈值后才形成正式重置；保留它供方向核验，不改
                    # 写 3 日基线。
                    if (
                        str(item.get("riskTone") or "") == "ordinary-abnormality"
                        and evidence.get("code") == ORDINARY_TITLE_EVIDENCE_CODE
                        and len(str(evidence.get("bodyHash") or "")) == 64
                        and str(evidence.get("verifiedRiskTone") or "") == "ordinary-abnormality"
                        and str(evidence.get("sourceType") or "") in RESET_AUTHORIZED_SOURCE_TYPES
                        and any(
                            (urlparse(str(evidence.get("sourceUrl") or "")).hostname or "").lower() == domain
                            or (urlparse(str(evidence.get("sourceUrl") or "")).hostname or "").lower().endswith(f".{domain}")
                            for domain in ("cninfo.com.cn", "sse.com.cn", "szse.cn", "bse.cn")
                        )
                    ):
                        matches.append(item)
                    continue
                matches.append(item)
            return sorted(matches, key=lambda value: (
                str(value.get("ruleResetDate") or "").replace("-", ""),
                str(value.get("announcementDate") or value.get("monitorStartDate") or "").replace("-", ""),
            )), facts_quality
        except Exception as exc:
            return [], {
                "status": "unavailable",
                "available": False,
                "message": f"读取公告事实失败：{str(exc)[:120]}",
                "pendingCount": 0,
            }

    def _latest_rule_monitor_for_stock(self, stock: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """读取该股票最近一条正式异动公告重置事实（兼容旧消费者）。"""

        facts, _quality = self._rule_reset_facts_for_stock(stock)
        return facts[-1] if facts else None

    @classmethod
    def _trim_vectors_after_rule_reset(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
        reset_date: str,
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        """应用公告后的统一规则重置，并保留审计元数据。"""

        if not reset_date:
            return stock, index, {"ruleResetDate": ""}
        stock_trimmed = [item for item in stock if cls._date_key(item.get("date")) >= reset_date]
        index_trimmed = [item for item in index if cls._date_key(item.get("date")) >= reset_date]
        return stock_trimmed, index_trimmed, {"ruleResetDate": reset_date}

    def _rule_vectors_for_stock(
        self,
        stock: Dict[str, Any],
        stock_vector: List[Dict[str, Any]],
        index_vector: List[Dict[str, Any]],
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        """统一应用停牌重置和正式普通/严重异动公告后的规则重置。"""

        stock_vector, index_vector, listing = self._listing_vectors(stock, stock_vector, index_vector)
        stock_vector, index_vector, suspension = self._trim_vectors_after_suspension(stock_vector, index_vector)
        reset_facts, facts_quality = self._rule_reset_facts_for_stock(stock)
        reset_context = build_reset_context(reset_facts)
        ordinary_reset_dates = reset_context.ordinary_reset_dates
        severe_reset_dates = reset_context.severe_reset_dates
        paired_dates = {self._date_key(row.get("date")) for row in stock_vector} & {
            self._date_key(row.get("date")) for row in index_vector
        }
        cutoff = max(paired_dates, default="")
        full_reset = max((day for day in severe_reset_dates if day <= cutoff), default="")
        missing_dates = suspension.get("missingDates") or []
        if suspension.get("resetDate") and missing_dates:
            candidate_resume = self._date_key(suspension["resetDate"])
            preceding = self._date_key(suspension.get("lastStockDateBeforeGap"))
            latest_gap = [day for day in missing_dates if day > preceding]
            # 旧缺口仍保留在审计信息中，但不能跨已生效的全量价格重置
            # 污染当前窗口。普通异动仅重置 3 日，不能豁免 10/30 日缺口。
            relevant = [day for day in missing_dates if not full_reset or day >= full_reset]
            needed = sorted(set(relevant + (latest_gap if candidate_resume > full_reset else [])))
            confirmed = set()
            try:
                frame = self.client.suspend_d(needed[0], needed[-1]) if needed else []
                rows = frame.to_dict("records") if hasattr(frame, "to_dict") else list(frame or [])
                code = str(stock.get("ts_code") or "").upper()
                confirmed = {
                    self._date_key(row.get("trade_date"))
                    for row in rows
                    if str(row.get("ts_code") or "").upper() == code
                    and str(row.get("suspend_type") or "").upper() == "S"
                }
            except Exception:  # noqa: BLE001 - never infer a reset from a data gap alone
                confirmed = set()
            if not set(latest_gap).issubset(confirmed) or candidate_resume <= full_reset:
                suspension["resetDate"] = ""
            verified_resume = self._date_key(suspension.get("resetDate"))
            baseline = max(full_reset, verified_resume)
            unresolved = [day for day in missing_dates if day not in confirmed and (not baseline or day >= baseline)]
            suspension["suspensionGapUnverified"] = bool(unresolved)
            suspension["unverifiedMissingDates"] = unresolved
        suspension_reset_date = self._date_key(suspension.get("resetDate"))
        last_stock_before_gap = self._date_key(suspension.get("lastStockDateBeforeGap"))
        # A verified severe reset effective inside a suspension gap identifies
        # the severe-abnormality pause path. Reapply the full reset on the first
        # valid resumed session; an ordinary pause only resets price windows.
        if suspension_reset_date and last_stock_before_gap and any(
            last_stock_before_gap < value <= suspension_reset_date
            for value in severe_reset_dates
        ):
            severe_reset_dates = sorted(set(severe_reset_dates) | {suspension_reset_date})
        reset_date = reset_context.latest_reset_date
        reset_scope = reset_context.latest_reset_scope
        rule_reset = {
            "ruleApplicability": listing,
            "ruleResetDate": reset_date,
            "ruleResetWindow": 30 if reset_scope == "severe" else (3 if reset_scope == "ordinary" else None),
            "ruleResetScope": reset_scope,
            "ordinaryResetDates": ordinary_reset_dates,
            "ordinaryEvents": reset_context.ordinary_events,
            "severeResetDate": severe_reset_dates[-1] if severe_reset_dates else "",
            "severeResetDates": severe_reset_dates,
            "priceResetDates": [suspension_reset_date] if suspension_reset_date else [],
            "resetEvidence": reset_context.reset_evidence,
            "ruleFactsQuality": facts_quality,
        }
        return stock_vector, index_vector, {**suspension, **rule_reset}

    @staticmethod
    def _vector_numbers(entries: List[Dict[str, Any]]) -> List[float]:
        return [float(item["return"]) for item in entries]

    @classmethod
    def _simulation_base(cls, stock, index, context):
        """Publish paired simulation inputs and every confirmed reset date.

        Historical arrays retain the latest already-effective baseline for
        older clients. Dates let the current client apply a confirmed future
        reset on its own simulated effective session, rather than using an
        out-of-date pre-reset baseline throughout T+1..T+10.
        """
        stock_map = {cls._date_key(item.get("date")): item for item in stock if cls._date_key(item.get("date"))}
        index_map = {cls._date_key(item.get("date")): item for item in index if cls._date_key(item.get("date"))}
        dates = sorted(set(stock_map) & set(index_map))
        cutoff = dates[-1] if dates else ""
        ordinary = {cls._date_key(value) for value in (context.get("ordinaryResetDates") or []) if cls._date_key(value)}
        severe = {cls._date_key(value) for value in [*(context.get("severeResetDates") or []), context.get("severeResetDate", "")]
                  if cls._date_key(value)}
        resumed = {cls._date_key(value) for value in (context.get("priceResetDates") or []) if cls._date_key(value)}
        resets = {
            3: sorted(ordinary | severe | resumed),
            10: sorted(severe | resumed),
            30: sorted(severe | resumed),
        }
        window_dates = {}
        for window, values in resets.items():
            effective = max((value for value in values if value <= cutoff), default="")
            window_dates[str(window)] = [day for day in dates if not effective or day >= effective]
        return {
            "stock": [float(stock_map[day]["return"]) for day in dates],
            "index": [float(index_map[day]["return"]) for day in dates],
            "dates": dates,
            "stockByWindow": {key: [float(stock_map[day]["return"]) for day in days] for key, days in window_dates.items()},
            "indexByWindow": {key: [float(index_map[day]["return"]) for day in days] for key, days in window_dates.items()},
            "datesByWindow": window_dates,
            "resetDatesByWindow": {str(window): values for window, values in resets.items()},
        }

    @staticmethod
    def _compound(values: Iterable[float]) -> float:
        result = 1.0
        for value in values:
            result *= 1.0 + float(value) / 100.0
        return (result - 1.0) * 100.0

    @classmethod
    def _vector_deviation(cls, stock: List[Dict[str, Any]], index: List[Dict[str, Any]], window: int) -> Optional[float]:
        if not stock or not index:
            return None
        stock_dates = {item["date"] for item in stock if item.get("date")}
        index_dates = {item["date"] for item in index if item.get("date")}
        if stock_dates and index_dates:
            dates = sorted(stock_dates & index_dates)[-window:]
            stock_map = {item["date"]: item["return"] for item in stock}
            index_map = {item["date"]: item["return"] for item in index}
            if len(dates) < window:
                return None
            return cls._compound(stock_map[item] for item in dates) - cls._compound(index_map[item] for item in dates)
        if len(stock) < window or len(index) < window:
            return None
        return cls._compound(cls._vector_numbers(stock[-window:])) - cls._compound(cls._vector_numbers(index[-window:]))

    @classmethod
    def _best_vector_deviation(cls, stock: List[Dict[str, Any]], index: List[Dict[str, Any]], max_window: int) -> tuple[Optional[float], Optional[int]]:
        """计算截至最新共同交易日的最大上涨偏离及实际窗口。

        当前状态只能由以最新交易日为终点的连续区间决定；回看范围内
        已经结束的历史高点不能继续作为当前异动。单股、预测和模拟共用此口径。
        """
        if not stock or not index:
            return None, None
        stock_map = {item.get("date"): float(item.get("return")) for item in stock if item.get("date")}
        index_map = {item.get("date"): float(item.get("return")) for item in index if item.get("date")}
        dates = sorted(set(stock_map) & set(index_map))
        if len(dates) < 1:
            return None, None
        # Window sizes count daily return intervals. A 10-day rule can use up
        # to 10 dated returns; its price baseline is the close before them.
        upper_limit = max_window
        dates = dates[-max_window:]
        upper = min(upper_limit, len(dates))
        if upper < 1:
            return None, None
        results = []
        for window in range(1, min(upper, len(dates)) + 1):
            interval = dates[-window:]
            value = cls._compound(stock_map[day] for day in interval) - cls._compound(index_map[day] for day in interval)
            results.append((value, window))
        positive = [item for item in results if item[0] > 0]
        if positive:
            return max(positive, key=lambda item: (item[0], -item[1]))
        return min(results, key=lambda item: (item[0], item[1]))

    @classmethod
    def _vector_deviation_values(cls, stock: List[Dict[str, Any]], index: List[Dict[str, Any]], max_window: int) -> List[tuple[float, int]]:
        """Return every valid subwindow deviation so the single-stock view can expose both tails."""
        stock_map = {item.get("date"): float(item.get("return")) for item in stock if item.get("date")}
        index_map = {item.get("date"): float(item.get("return")) for item in index if item.get("date")}
        dates = sorted(set(stock_map) & set(index_map))[-max_window:]
        values = []
        for window in range(1, len(dates) + 1):
            interval = dates[-window:]
            values.append((
                cls._compound(stock_map[day] for day in interval)
                - cls._compound(index_map[day] for day in interval),
                window,
            ))
        return values

    @classmethod
    def _required_change_percent(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
        actual_window: int,
        target_deviation: float,
        forecast_scope: str = "next_day",
        rule_window: Optional[int] = None,
        rule_reset_date: str = "",
        reset_window: Optional[int] = None,
        direction: str = "up",
    ) -> Optional[float]:
        """反推达到目标偏离阈值所需的目标日股票涨跌幅。

        ``today`` 卡是在当前交易日收盘前反推：最新股票日收益是待求的
        未知量，所以对每个可能起点都只使用目标日前的股票收益，指数最新日
        收益仍纳入基准。``next_day`` 卡以次日为目标，最多保留 N-1 个已知
        股票收益，再反推下一交易日收益。两条路径共用复合收益公式，但未知日不同，不能把当日
        卡也按“追加下一日”计算。触发条件是目标日相对前收盘的涨跌幅，
        不是从当前报价起还需上涨的幅度；上涨阈值的边界也可能为负。
        上涨方向取有效区间边界的最小值，下跌方向取最大值，均保留符号。
        """
        stock_map = {item.get("date"): float(item.get("return")) for item in stock if item.get("date")}
        index_map = {item.get("date"): float(item.get("return")) for item in index if item.get("date")}
        dates = sorted(set(stock_map) & set(index_map))
        if not dates:
            return None
        horizon = int(rule_window or actual_window)
        if rule_reset_date and not (forecast_scope == "today" and rule_reset_date > cls._date_key(dates[-1])) and (reset_window is None or horizon <= reset_window):
            # The reset session is a zero reference in _vector_metrics. Do not
            # show an intraday trigger solved against a pre-reset history.
            if forecast_scope == "today" and rule_reset_date == cls._date_key(dates[-1]):
                return None
            stock = [item for item in stock if cls._date_key(item.get("date")) >= rule_reset_date]
            index = [item for item in index if cls._date_key(item.get("date")) >= rule_reset_date]
            stock_map = {item.get("date"): float(item.get("return")) for item in stock if item.get("date")}
            index_map = {item.get("date"): float(item.get("return")) for item in index if item.get("date")}
            dates = sorted(set(stock_map) & set(index_map))
            if not dates:
                return None
        today_scope = forecast_scope == "today"
        # An N-day boundary always covers the N-1 sessions before its unknown
        # target session. This is true for both today and next-day forecasts;
        # counting N known sessions here accidentally projects an N+1-day
        # window (most visible in the same-direction 3-day counter).
        max_prior_returns = max(0, horizon - 1)
        max_prior_returns = min(max_prior_returns, len(dates) - 1 if today_scope else len(dates))
        distances = []
        # 触发距离是从最新有效日向目标日延伸的区间，不能拿一个早于最新日
        # 结束的最大历史区间反推目标日涨幅；分别尝试各个可用起点并取最小值。
        # 当日区间还包含目标日指数收益，但目标日股票收益未知，因此指数侧比
        # 股票已知收益多一个区间，不能对两边使用相同的切片长度。
        for window in range(0, max_prior_returns + 1):
            if today_scope:
                interval_dates = dates[-(window + 1):]
                stock_dates = interval_dates[:-1]
            else:
                interval_dates = dates[-window:] if window else []
                stock_dates = interval_dates
            stock_total = cls._compound(stock_map[day] for day in stock_dates)
            index_total = cls._compound(index_map[day] for day in interval_dates)
            distance = ((1.0 + (index_total + target_deviation) / 100.0) / (1.0 + stock_total / 100.0) - 1.0) * 100.0
            distances.append(distance)
        if not distances:
            return None
        if direction == "down":
            return max(distances)
        return min(distances)

    @staticmethod
    def _prediction_trigger_fields(required_change: Optional[float]) -> Dict[str, str]:
        """Keep one signed target-day boundary across generation and quote refresh."""
        if required_change is None:
            value = "--"
            condition = "重置基准日，暂无有效触发条件"
        else:
            # Normalize display-only negative zero, not negative boundaries.
            display_change = round(float(required_change), 2) or 0.0
            value = _pct(display_change)
            condition = f"涨幅达 {display_change:.2f}%"
        return {"triggerValue": value, "triggerCondition": condition, "trigger": condition}

    @classmethod
    def _prediction_reset_arguments(cls, context, window, target_date=""):
        """Use the same ordinary/severe boundary for a metric and its inverse."""
        dates = [*(context.get("severeResetDates") or []), context.get("severeResetDate", ""), *(context.get("priceResetDates") or [])]
        if window == 3:
            dates.extend(context.get("ordinaryResetDates") or [])
        dates = [cls._date_key(value) for value in dates if cls._date_key(value)]
        if target_date:
            dates = [value for value in dates if value <= cls._date_key(target_date)]
        return {"rule_reset_date": max(dates, default=""), "reset_window": 3 if window == 3 else 30}

    @classmethod
    def _required_up_percent(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
        actual_window: int,
        target_deviation: float,
        forecast_scope: str = "next_day",
        rule_window: Optional[int] = None,
        rule_reset_date: str = "",
        reset_window: Optional[int] = None,
    ) -> Optional[float]:
        return cls._required_change_percent(
            stock, index, actual_window, target_deviation, forecast_scope,
            rule_window, rule_reset_date, reset_window, "up",
        )

    @classmethod
    def _required_down_percent(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
        actual_window: int,
        target_deviation: float,
        forecast_scope: str = "next_day",
        rule_window: Optional[int] = None,
        rule_reset_date: str = "",
        reset_window: Optional[int] = None,
    ) -> Optional[float]:
        return cls._required_change_percent(
            stock, index, actual_window, target_deviation, forecast_scope,
            rule_window, rule_reset_date, reset_window, "down",
        )

    @classmethod
    def _next_day_rule_candidates(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
        rule: Any,
        next_trade_date: str,
        metrics: Dict[str, Any],
        rule_reset_date: str = "",
        reset_window: Optional[int] = None,
        limit_price_ratio: Optional[float] = None,
        ordinary_reset_dates: Optional[Iterable[str]] = None,
        severe_reset_date: str = "",
        ordinary_events: Optional[Iterable[Dict[str, Any]]] = None,
        severe_reset_dates: Optional[Iterable[str]] = None,
        price_reset_dates: Optional[Iterable[str]] = None,
    ) -> List[Dict[str, str]]:
        """按对应板块阈值列出下一交易日可能触及的上涨、下跌和同向规则。"""
        stock_map = {item.get("date"): float(item.get("return")) for item in stock if item.get("date")}
        index_map = {item.get("date"): float(item.get("return")) for item in index if item.get("date")}
        common_dates = sorted(set(stock_map) & set(index_map))
        if not common_dates or not next_trade_date:
            return []
        prediction_date = cls._date_key(next_trade_date)
        ordinary_reset_candidates = {
            cls._date_key(value) for value in (ordinary_reset_dates or ()) if cls._date_key(value)
        }
        severe_reset_candidates = {
            cls._date_key(value) for value in (severe_reset_dates or ()) if cls._date_key(value)
        }
        if severe_reset_date:
            severe_reset_candidates.add(cls._date_key(severe_reset_date))
        price_reset_candidates = {
            cls._date_key(value) for value in (price_reset_dates or ()) if cls._date_key(value)
        }
        effective_ordinary_reset = max(
            (value for value in ordinary_reset_candidates if value <= prediction_date), default=""
        )
        effective_severe_reset = max(
            (value for value in severe_reset_candidates if value <= prediction_date), default=""
        )
        effective_price_reset = max(
            (value for value in price_reset_candidates if value <= prediction_date), default=""
        )
        limit = float(limit_price_ratio or rule.limit_price_ratio or 10.0)
        candidates: List[Dict[str, str]] = []
        rule_specs = (
            ("ordinary_3d", 3, rule.ordinary_deviation, -rule.ordinary_deviation, "3日"),
            ("severe_10d", 10, rule.severe_10d_threshold.up, rule.severe_10d_threshold.down, "10日"),
            ("severe_30d", 30, rule.severe_30d_threshold.up, rule.severe_30d_threshold.down, "30日"),
        )
        for rule_key, window, up_target, down_target, label in rule_specs:
            if window == 3:
                effective_reset_date = max(effective_ordinary_reset, effective_severe_reset, effective_price_reset)
                effective_reset_window = 3 if effective_reset_date else None
            else:
                effective_reset_date = max(effective_severe_reset, effective_price_reset)
                effective_reset_window = 30 if effective_reset_date else None
            up_current = metrics.get("up_deviations", {}).get(window)
            if up_current is not None and up_current < up_target:
                distance = cls._required_up_percent(
                    stock, index, min(window, len(common_dates)), up_target,
                    rule_window=window, rule_reset_date=effective_reset_date, reset_window=effective_reset_window,
                )
                if distance is not None and distance <= limit:
                    candidates.append({
                        "ruleKey": rule_key, "direction": "up",
                        "rule": f"连续{label}个交易日内收盘价涨幅偏离值累计达到 +{up_target:.0f}%",
                    })
            down_current = metrics.get("down_deviations", {}).get(window)
            if down_current is not None and down_current > down_target:
                distance = cls._required_down_percent(
                    stock, index, min(window, len(common_dates)), down_target,
                    rule_window=window, rule_reset_date=effective_reset_date, reset_window=effective_reset_window,
                )
                if distance is not None and -limit <= distance:
                    candidates.append({
                        "ruleKey": rule_key, "direction": "down",
                        "rule": f"连续{label}个交易日内收盘价涨幅偏离值累计达到 {down_target:.0f}%",
                    })

        same_threshold = int(rule.severe_same_direction_count)
        scenario_specs = (
            ("up", limit, int(metrics.get("up", 0) or 0), "上涨"),
            ("down", -limit, int(metrics.get("down", 0) or 0), "下跌"),
        )
        for direction, daily_return, current_count, direction_label in scenario_specs:
            if current_count >= same_threshold:
                continue
            latest_source_date = str(stock[-1].get("date") or "") if stock else ""
            projected_date = next_trade_date if "-" in latest_source_date else cls._date_key(next_trade_date)
            projected_stock = stock + [{"date": projected_date, "return": daily_return}]
            projected_index = index + [{"date": projected_date, "return": 0.0}]
            projected = cls._vector_metrics(
                projected_stock, projected_index, rule, rule_reset_date, False,
                ordinary_reset_dates=ordinary_reset_dates,
                severe_reset_date=severe_reset_date,
                ordinary_events=ordinary_events,
                severe_reset_dates=severe_reset_dates,
                price_reset_dates=price_reset_dates,
            )
            projected_count = int(projected.get(direction, 0) or 0)
            # A T+1 forecast may project one new ordinary event when the
            # closing-price window ending on that forecast date qualifies.
            # Keep this virtual event out of the confirmed ledger and current
            # metric; it is only a forecast candidate until an official notice
            # confirms it.
            if ordinary_events is not None:
                projected_date_key = cls._date_key(projected_date)
                has_new_market_event = any(
                    item.get("direction") == direction
                    and cls._date_key(item.get("endDate")) == projected_date_key
                    for item in projected.get("same_direction_candidates", [])
                )
                if has_new_market_event:
                    projected_count += 1
            if projected_count >= same_threshold:
                candidates.append({
                    "ruleKey": "same_direction_10d", "direction": direction,
                    "rule": f"10个交易日内出现{same_threshold}次{direction_label}同向普通异动",
                })
        return candidates

    @classmethod
    def _vector_metrics(
        cls,
        stock: List[Dict[str, Any]],
        index: List[Dict[str, Any]],
        rule: Any,
        rule_reset_date: str = "",
        reset_all: bool = False,
        ordinary_reset_dates: Optional[Iterable[str]] = None,
        severe_reset_date: str = "",
        ordinary_events: Optional[Iterable[Dict[str, Any]]] = None,
        severe_reset_dates: Optional[Iterable[str]] = None,
        price_reset_dates: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """从日期化收益率向量计算偏离和 10 日同向异动次数。

        偏离指标由行情向量计算；正式同向账本只接收巨潮官方确认的普通
        三日偏离公告。正文可读时优先使用正文；标题明确但正文暂时不可读
        时由对应三日行情完成核验。行情窗口单独保留为候选证据，不因重叠而计入账本。
        普通公告仅重置三日基线；严重公告生效后重置全部四项指标。
        """

        # 数据库存储、行情源和测试向量可能分别使用 YYYYMMDD 与 YYYY-MM-DD；
        # 先规范化日期，保证所有窗口都以同一组共同交易日配对。
        stock = [
            {**item, "date": cls._date_key(item.get("date"))}
            for item in stock if cls._date_key(item.get("date")) and item.get("return") is not None
        ]
        index = [
            {**item, "date": cls._date_key(item.get("date"))}
            for item in index if cls._date_key(item.get("date")) and item.get("return") is not None
        ]

        # Preserve the old private-call shape while migrating every production
        # caller to explicit ordinary/severe reset scopes.
        ordinary_resets = {
            cls._date_key(value) for value in (ordinary_reset_dates or ()) if cls._date_key(value)
        }
        if rule_reset_date and not ordinary_resets and not severe_reset_date:
            if reset_all:
                ordinary_resets.add(cls._date_key(rule_reset_date))
                severe_reset_date = cls._date_key(rule_reset_date)
            else:
                ordinary_resets.add(cls._date_key(rule_reset_date))
        severe_reset_candidates = {
            cls._date_key(value) for value in (severe_reset_dates or ()) if cls._date_key(value)
        }
        price_reset_candidates = {
            cls._date_key(value) for value in (price_reset_dates or ()) if cls._date_key(value)
        }
        if severe_reset_date:
            severe_reset_candidates.add(cls._date_key(severe_reset_date))
        stock_map = {item["date"]: item["return"] for item in stock if item.get("date")}
        index_map = {item["date"]: item["return"] for item in index if item.get("date")}
        common_dates = sorted(set(stock_map) & set(index_map))
        latest_data_date = common_dates[-1] if common_dates else ""
        # Announced resets begin on their effective trade date. A future reset
        # must not erase the just-completed session's baseline or event ledger.
        active_ordinary_resets = {value for value in ordinary_resets if not latest_data_date or value <= latest_data_date}
        active_severe_resets = {value for value in severe_reset_candidates if not latest_data_date or value <= latest_data_date}
        active_price_resets = {value for value in price_reset_candidates if not latest_data_date or value <= latest_data_date}
        latest_ordinary_reset = max(active_ordinary_resets, default="")
        severe_reset_date = max(active_severe_resets, default="")
        latest_price_reset = max(active_price_resets, default="")

        deviations = {}
        up_deviations = {}
        down_deviations = {}
        window_lengths = {}
        up_window_lengths = {}
        down_window_lengths = {}
        for window in (3, 10, 30):
            # A severe notice resets all indicators; an ordinary notice resets
            # only the three-day baseline and leaves the ten-day event ledger.
            reset_date = max(latest_ordinary_reset, severe_reset_date, latest_price_reset) if window == 3 else max(severe_reset_date, latest_price_reset)
            window_stock = stock
            window_index = index
            if reset_date:
                window_stock = [item for item in stock if cls._date_key(item.get("date")) >= reset_date]
                window_index = [item for item in index if cls._date_key(item.get("date")) >= reset_date]
            deviations[window], window_lengths[window] = cls._best_vector_deviation(window_stock, window_index, window)
            pairs = cls._vector_deviation_values(window_stock, window_index, window)
            up_pair = max(pairs, default=(None, None), key=lambda item: item[0])
            down_pair = min(pairs, default=(None, None), key=lambda item: item[0])
            up_deviations[window], up_window_lengths[window] = up_pair
            down_deviations[window], down_window_lengths[window] = down_pair

        # The effective session establishes the new reference point.  On that
        # date the reset metric is zero, not a one-session deviation.  A future
        # reset is filtered out above, preserving the current pre-reset value.
        if latest_data_date:
            if latest_data_date in active_ordinary_resets:
                deviations[3] = up_deviations[3] = down_deviations[3] = 0.0
                window_lengths[3] = up_window_lengths[3] = down_window_lengths[3] = 0
            if latest_data_date in active_severe_resets:
                for window in (3, 10, 30):
                    deviations[window] = up_deviations[window] = down_deviations[window] = 0.0
                    window_lengths[window] = up_window_lengths[window] = down_window_lengths[window] = 0
            elif latest_data_date in active_price_resets:
                for window in (3, 10, 30):
                    deviations[window] = up_deviations[window] = down_deviations[window] = 0.0
                    window_lengths[window] = up_window_lengths[window] = down_window_lengths[window] = 0

        # A reset on the latest common close is an explicit zero baseline;
        # earlier effective resets continue from their post-reset observations.
        # Event count uses common sessions and is reset only by a severe-event
        # reset. A normal reset invalidates a three-day window that straddles
        # its new calculation baseline, but does not erase earlier events.
        # Never pair stock and index returns by array position: missing or
        # mismatched dates are unavailable data, not evidence of no risk.
        stock_values = [stock_map[item] for item in common_dates]
        index_values = [index_map[item] for item in common_dates]
        # 统计范围按最近一次达标确认日落在最近 10 个共同交易日内确定。
        # 为计算统计窗首日结束的三日事件，必须保留首日前两个收益区间。
        recent_start = common_dates[max(0, len(common_dates) - 10)] if common_dates else ""
        candidate_events = []
        for start in range(0, max(0, len(common_dates) - 2)):
            window_dates = common_dates[start : start + 3]
            if len(window_dates) < 3:
                continue
            if severe_reset_date and window_dates[0] < severe_reset_date:
                continue
            if any(window_dates[0] < reset_date <= window_dates[-1] for reset_date in active_price_resets):
                continue
            if any(window_dates[0] < reset_date <= window_dates[-1] for reset_date in active_ordinary_resets):
                continue
            deviation = (
                cls._compound(stock_values[start : start + 3])
                - cls._compound(index_values[start : start + 3])
            )
            direction = (
                "up" if deviation >= rule.ordinary_deviation
                else "down" if deviation <= -rule.ordinary_deviation
                else ""
            )
            if direction:
                candidate_events.append({
                    "startDate": window_dates[0],
                    "endDate": window_dates[-1],
                    "windowDays": 3,
                    "deviation": round(deviation, 6),
                    "direction": direction,
                })
        # Market candidates are only forecasts/direction evidence. Formal
        # counts below come from confirmed notices, irrespective of whether
        # this calculation reproduces their numerical threshold.
        boundaries = [
            cls._date_key(value) for value in sorted(ordinary_resets)
            if cls._date_key(value) and (not severe_reset_date or cls._date_key(value) >= severe_reset_date)
        ]
        if severe_reset_date:
            candidate_events = [item for item in candidate_events if item["startDate"] >= severe_reset_date]
        consolidated_events = []
        segment_start = severe_reset_date or ""
        for boundary in [*boundaries, ""]:
            segment = [
                item for item in candidate_events
                if (not segment_start or item["startDate"] >= segment_start)
                and (not boundary or item["endDate"] < boundary)
            ]
            consolidated_events.extend(consolidate_same_direction_events(
                [
                    {
                        "start_date": item["startDate"],
                        "end_date": item["endDate"],
                        "direction": item["direction"],
                        "deviation": item["deviation"],
                        "counts_for_same_direction": True,
                    }
                    for item in segment
                ],
                common_dates,
            ))
            segment_start = boundary
        calculated_events = [
            {
                "startDate": item["start_date"],
                "endDate": item["end_date"],
                "episodeStartDate": item.get("episode_start_date", item["start_date"]),
                "episodeEndDate": item.get("episode_end_date", item["end_date"]),
                "windowDays": 3,
                "deviation": item.get("deviation"),
                "direction": item["direction"],
            }
            for item in consolidated_events
        ]
        def market_direction_for_event(event: Dict[str, Any], event_date: str) -> tuple[str, Optional[float]]:
            """Resolve an ambiguous notice direction from its 3-day fact window.

            Issuer notices often say only ``涨跌幅偏离值``.  The notice still
            identifies the fact date; when the aligned stock/index closes are
            available, calculate that exact three-session deviation rather
            than guessing a direction or treating it as zero.
            """
            key = cls._date_key(event_date)
            if not key or key not in common_dates:
                return "", None
            end_index = common_dates.index(key)
            length = int(event.get("windowDays") or 3)
            if end_index < length - 1:
                return "", None
            window_dates = common_dates[end_index - length + 1:end_index + 1]
            deviation = (
                cls._compound(stock_map[day] for day in window_dates)
                - cls._compound(index_map[day] for day in window_dates)
            )
            if deviation > 0:
                return "up", deviation
            if deviation < 0:
                return "down", deviation
            return "", deviation

        confirmed_events = []
        unresolved_events = []
        for item in ordinary_events or ():
            event_date = cls._date_key(item.get("endDate") or item.get("eventDate"))
            # Expired, future and pre-severe-reset events are outside this
            # counter. They must not turn an otherwise known count into unknown.
            if not event_date or event_date > latest_data_date or (recent_start and event_date < recent_start) or (severe_reset_date and event_date < severe_reset_date):
                continue
            direction = str(item.get("direction") or "")
            direction_source = "announcement" if direction in {"up", "down"} else ""
            market_deviation = None
            if direction not in {"up", "down"} and event_date:
                direction, market_deviation = market_direction_for_event(item, event_date)
                if direction:
                    direction_source = "market-calculation"
            if direction not in {"up", "down"} and event_date:
                direction = next((
                    str(candidate.get("direction"))
                    for candidate in calculated_events
                    # The notice's fact date is the closing date of its
                    # three-session window.  Do not borrow direction from a
                    # different overlapping episode merely because the date
                    # falls inside its span.
                    if cls._date_key(candidate.get("endDate")) == event_date
                    or cls._date_key(candidate.get("episodeEndDate")) == event_date
                ), "")
                if direction:
                    direction_source = "market-candidate"
            if (
                event_date and direction in {"up", "down"}
                and (not recent_start or event_date >= recent_start)
                and (not severe_reset_date or event_date >= severe_reset_date)
            ):
                confirmed_events.append({
                    "sourceId": item.get("sourceId", ""),
                    "symbol": item.get("symbol", ""),
                    "startDate": event_date,
                    "endDate": event_date,
                    "direction": direction,
                    "windowDays": int(item.get("windowDays") or 3),
                    "deviation": None,
                    "contentHash": item.get("contentHash", ""),
                    "bodyHash": item.get("bodyHash", ""),
                    "directionSource": direction_source,
                    "directionStatus": "resolved",
                    "marketDeviation": round(market_deviation, 6) if market_deviation is not None else None,
                })
            elif event_date:
                unresolved_events.append({
                    "sourceId": item.get("sourceId", ""),
                    "eventDate": event_date,
                    "direction": "",
                    "directionSource": "pending_verification",
                    "directionStatus": "pending_verification",
                    "reason": "aligned_three_day_market_window_or_direction_unavailable",
                    "marketDeviation": round(market_deviation, 6) if market_deviation is not None else None,
                })
        # With monitor metadata, the formal count is announcement-backed;
        # calculated windows are only candidates/evidence. Standalone pure
        # calculation callers (no metadata argument) retain data-only output.
        if ordinary_events is not None:
            same_direction_events = list(confirmed_same_direction_event_ledger(confirmed_events))
            same_direction_events = [
                item for item in same_direction_events
                if not recent_start or cls._date_key(item.get("endDate")) >= recent_start
            ]
        else:
            same_direction_events = [
                item for item in calculated_events
                if not recent_start or cls._date_key(item.get("startDate")) >= recent_start
            ]
        up_count = sum(1 for item in same_direction_events if item["direction"] == "up")
        down_count = sum(1 for item in same_direction_events if item["direction"] == "down")
        return {
            "deviations": deviations,
            "up_deviations": up_deviations,
            "down_deviations": down_deviations,
            "window_lengths": window_lengths,
            "up_window_lengths": up_window_lengths,
            "down_window_lengths": down_window_lengths,
            "up": up_count,
            "down": down_count,
            "same_direction_events": same_direction_events,
            "same_direction_candidates": calculated_events,
            "unresolved_same_direction_events": unresolved_events,
            # Compatibility consumers use ``same`` as the direction-neutral
            # severe trigger. It must represent either direction reaching the
            # board threshold, not only the upside count.
            "same": max(up_count, down_count),
        }

    @staticmethod
    def _prediction_sort_key(item: Dict[str, Any]) -> tuple:
        """按产品顺序返回预测卡排序键：30 日、10 日、其他；同类按触发条件升序。"""
        priority = {"severe_30d": 0, "severe_10d": 1}.get(str(item.get("ruleKey") or ""), 2)
        value = item.get("triggerValue")
        try:
            trigger = float(re.search(r"[-+]?\d+(?:\.\d+)?", str(value)).group(0))
        except (AttributeError, ValueError):
            trigger = float("inf")
        return priority, trigger, str(item.get("ts_code") or ""), str(item.get("predictionKey") or "")

    @classmethod
    def _sort_prediction_items(cls, items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return sorted(list(items or []), key=cls._prediction_sort_key)

    @staticmethod
    def _quote_date_string(quote: Optional[Dict[str, Any]]) -> str:
        stamp = quote_time(quote)
        return stamp.date().isoformat() if stamp else ""

    def _usable_latest_quote(self, quote: Optional[Dict[str, Any]], base_date: str = "") -> bool:
        return usable_quote(quote, now=self._now(), earliest_day=self._date_key(base_date))

    _quotes_share_snapshot = staticmethod(comparable_quotes)

    @classmethod
    def _vector_latest_date(cls, vector: List[Dict[str, Any]]) -> str:
        return max((cls._date_key(item.get("date")) for item in vector if item.get("date")), default="")

    @classmethod
    def _apply_quote_to_vector(cls, entries: List[Dict[str, Any]], latest_close: Any, quote: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """把当前报价转为一个当日收益率，替换或追加最后一个向量元素。"""

        if not quote:
            return list(entries)
        try:
            current = float(quote.get("current"))
        except (TypeError, ValueError):
            return list(entries)
        if not math.isfinite(current) or current <= 0:
            return list(entries)
        quote_date_text = cls._quote_date_string(quote)
        quote_date = "".join(character for character in quote_date_text if character.isdigit())[:8]
        if len(quote_date) != 8:
            return list(entries)
        result = list(entries)
        last_date = "".join(character for character in str(result[-1].get("date") or "") if character.isdigit())[:8] if result else ""
        try:
            previous_close = float(quote.get("preClose") or latest_close)
        except (TypeError, ValueError):
            return list(entries)
        if not math.isfinite(previous_close) or previous_close <= 0:
            return list(entries)
        if result and last_date == quote_date:
            if not quote.get("preClose") and len(result) >= 2:
                last_return = float(result[-1]["return"])
                previous_close = previous_close / (1.0 + last_return / 100.0)
            result[-1] = {"date": quote_date, "return": (current / previous_close - 1.0) * 100.0}
        elif not result or quote_date > last_date:
            result.append({"date": quote_date, "return": (current / previous_close - 1.0) * 100.0})
        return result[-30:]

    def _refresh_initial_snapshot_after_formal_failure(self, trade_date: str) -> bool:
        """正式行情未就绪时，用最新实时初态快照重建预测，避免沿用旧初态数据。"""
        latest_date, stage = self._latest_data_stage_date()
        if latest_date != trade_date or stage != "initial":
            return False
        result = self.update_initial_data()
        if not result.get("updated") or result.get("tradeDate") != trade_date:
            return False
        self._generate_prediction_datasets("initial")
        return True

    def _detail_from_repository(self, stock: Dict[str, Any], calc: Dict[str, Any], *, use_realtime: bool = True, trading=None) -> Optional[Dict[str, Any]]:
        index_code = _index_code_for_stock(stock)
        try:
            index = self._calc_repository.get_index(index_code)
        except Exception as exc:  # noqa: BLE001 - 数据库不可用时由调用方回退
            self._market_update_error = f"MySQL 读取失败：{exc}"
            return None
        if not index:
            return None
        stock_vector = self._vector_entries(calc.get("stock_return_vector"))
        raw_current_change = stock_vector[-1].get("return") if stock_vector else None
        index_vector = self._vector_entries(index.get("index_return_vector"))
        stored_stock_date = self._date_key(calc.get("as_of_trade_date"))
        stored_index_date = self._date_key(index.get("as_of_trade_date"))
        trading = trading or self._trading_state(stock, calc, stored_index_date)
        if trading[0] == TradeState.TERMINATED:
            return self._detail_without_basis(stock, calc, trading, "终止上市，当前规则计算不可用")
        stock_vector_date = self._vector_latest_date(stock_vector)
        index_vector_date = self._vector_latest_date(index_vector)
        if (
            not stored_stock_date
            or not stored_index_date
            # 每一侧的向量必须和自己的基准日期一致；股票停牌时股票与指数
            # 的基准日期允许不同，后续统一按共同日期计算有效窗口。
            or (stock_vector_date and stock_vector_date != stored_stock_date)
            or (index_vector_date and index_vector_date != stored_index_date)
        ):
            return None
        stock_vector, index_vector, suspension = self._rule_vectors_for_stock(stock, stock_vector, index_vector)
        monitoring_records = self._visible_monitors_for_stock(stock)
        monitoring = next((item for item in monitoring_records if item["active"]), None)
        forecast_stock_vector = list(stock_vector)
        forecast_index_vector = list(index_vector)
        board = BOARD_BY_MARKET.get(stock["board"], Board.MAIN)
        rule = BOARD_RULES[board]
        quotes = self._fetch_realtime_many(
            [stock["ts_code"], index_code], {stock["ts_code"]: stored_stock_date, index_code: stored_index_date}
        ) if use_realtime and self._detail_realtime_allowed() else {}
        quote = quotes.get(stock["ts_code"].upper())
        index_quote = quotes.get(index_code.upper())
        quote = quote if self._usable_latest_quote(quote, stored_stock_date) else None
        index_quote = index_quote if self._usable_latest_quote(index_quote, stored_index_date) else None
        realtime = self._quotes_share_snapshot(quote, index_quote)
        # The stock price remains useful even when its index quote is missing.
        # Only paired observations may change regulatory calculation vectors.
        display_quote = quote
        if realtime:
            stock_vector = self._apply_quote_to_vector(stock_vector, calc.get("latest_close"), quote)
            index_vector = self._apply_quote_to_vector(index_vector, index.get("latest_close"), index_quote)
        latest_rule_date = (self._quote_date_string(quote) if realtime else "") or stored_stock_date
        stock_vector, index_vector, applicability = self._listing_vectors(
            stock, stock_vector, index_vector, latest_rule_date
        )
        # 停牌、刚上市或上游缺记录都会造成两侧向量长度/终点不同。正式计算
        # 绝不能按数组位置配对，统一裁剪到共同日期；没有共同日期才判定为
        # 数据集不可用。这样详情页仍能展示已有 1 日、2 日等有效结果。
        stock_by_date = {self._date_key(item.get("date")): item for item in stock_vector if item.get("date")}
        index_by_date = {self._date_key(item.get("date")): item for item in index_vector if item.get("date")}
        common_dates = sorted(set(stock_by_date) & set(index_by_date))
        if not common_dates and stock_vector and index_vector:
            return None
        stock_vector = [stock_by_date[date] for date in common_dates]
        index_vector = [index_by_date[date] for date in common_dates]
        metrics = self._vector_metrics(
            stock_vector, index_vector, rule,
            ordinary_reset_dates=suspension.get("ordinaryResetDates"),
            severe_reset_date=suspension.get("severeResetDate", ""),
            ordinary_events=suspension.get("ordinaryEvents"),
            severe_reset_dates=suspension.get("severeResetDates"),
            price_reset_dates=suspension.get("priceResetDates"),
        )
        deviations = metrics["deviations"]
        down_deviations = metrics["down_deviations"]
        same_count = max(metrics["up"], metrics["down"])
        severe = SimpleNamespace(
            same_direction_count=same_count,
            same_direction_threshold=rule.severe_same_direction_count,
            up_count=metrics["up"],
            down_count=metrics["down"],
            triggered=(
                deviations.get(10) is not None and rule.severe_10d_threshold.triggered(deviations[10])
            ) or (
                deviations.get(30) is not None and rule.severe_30d_threshold.triggered(deviations[30])
            ) or (
                down_deviations.get(10) is not None and down_deviations[10] <= rule.severe_10d_threshold.down
            ) or (
                down_deviations.get(30) is not None and down_deviations[30] <= rule.severe_30d_threshold.down
            ) or same_count >= rule.severe_same_direction_count,
        )
        status, status_class = self._status_for_metrics(deviations, metrics["up"], rule, down_deviations, metrics["down"])
        status_reason = self._status_reason_for_metrics(deviations, metrics["up"], rule, down_deviations, metrics["down"])
        display_status = "监管中" if monitoring else ("状态安全" if status == "正常" else "状态异常")
        display_status_class = "monitoring" if monitoring else status_class
        market_status_display = f"已触发 · {status_reason}" if status_reason else "当前行情规则未触发"
        current_price = display_quote.get("current") if display_quote else calc.get("latest_close")
        if display_quote and display_quote.get("pctChg") is not None:
            current_change = display_quote.get("pctChg")
        elif stock_vector:
            current_change = stock_vector[-1].get("return")
        else:
            current_change = raw_current_change
        # A stock-only quote must not advance the calculation/simulation date.
        latest_date = (self._quote_date_string(quote) if realtime else "") or str(calc.get("as_of_trade_date") or "")
        try:
            future_dates = self._future_trade_dates(latest_date.replace("-", ""), 10)
        except Exception:
            future_dates = []
        forecast_base_date = self._date_key(calc.get("as_of_trade_date"))
        latest_date_key = self._date_key(latest_date)
        if latest_date_key > forecast_base_date:
            forecast_target_date = latest_date
        else:
            forecast_target_date = future_dates[0] if future_dates else ""
        forecast_metrics = self._vector_metrics(
            forecast_stock_vector, forecast_index_vector, rule,
            ordinary_reset_dates=suspension.get("ordinaryResetDates"),
            severe_reset_date=suspension.get("severeResetDate", ""),
            ordinary_events=suspension.get("ordinaryEvents"),
            severe_reset_dates=suspension.get("severeResetDates"),
            price_reset_dates=suspension.get("priceResetDates"),
        )
        is_st = str(stock.get("isST") or "").strip().lower() in {"1", "true", "yes", "y"}
        forecast_limit = 5.0 if is_st else rule.limit_price_ratio
        next_day_rules = self._next_day_rule_candidates(
            forecast_stock_vector, forecast_index_vector, rule, forecast_target_date,
            forecast_metrics, suspension.get("ruleResetDate", ""),
            suspension.get("ruleResetWindow"), forecast_limit,
            suspension.get("ordinaryResetDates"), suspension.get("severeResetDate", ""),
            suspension.get("ordinaryEvents"),
            suspension.get("severeResetDates"),
            suspension.get("priceResetDates"),
        )
        forecast_stock_date = self._vector_latest_date(forecast_stock_vector)
        forecast_index_date = self._vector_latest_date(forecast_index_vector)
        forecast_available = bool(
            forecast_base_date and forecast_target_date
            and forecast_stock_date == forecast_base_date
            and forecast_index_date == forecast_base_date
            and not suspension.get("suspensionGapUnverified")
        )
        forecast_applicability = (self._listing_applicability(stock, forecast_target_date)
                                  if "list_date" in stock else {"applicable": True})
        # On the fifth session the next limited session has a valid empty IPO
        # baseline. Its first daily return must be included, never zeroed.
        if (forecast_applicability.get("applicable") is True
                and forecast_applicability.get("effectiveFrom") == self._date_key(forecast_target_date)
                and stored_stock_date == stored_index_date and not suspension.get("suspensionGapUnverified")):
            forecast_available = True
        forecast_unavailable_reason = ""
        if not forecast_available:
            if suspension.get("suspensionGapUnverified"):
                forecast_unavailable_reason = "停牌状态未能核实，不能确定复牌收益基线"
            elif not forecast_base_date or not forecast_target_date:
                forecast_unavailable_reason = "缺少有效的收盘基准日或下一交易日"
            elif forecast_stock_date != forecast_base_date or forecast_index_date != forecast_base_date:
                forecast_unavailable_reason = (
                    f"股票与所属指数的有效行情基准未对齐（股票 {forecast_stock_date or '缺失'}，"
                    f"指数 {forecast_index_date or '缺失'}，要求 {forecast_base_date}）"
                )
        if forecast_applicability.get("applicable") is not True:
            forecast_available = False
            next_day_rules = []
            forecast_unavailable_reason = forecast_applicability.get("message", "规则适用性暂不可用")
        common_days = len(common_dates)
        warnings = [
            self._single_warning(3, metrics["up_deviations"][3], down_deviations[3], metrics["up_window_lengths"][3], metrics["down_window_lengths"][3], rule.ordinary_deviation, -rule.ordinary_deviation),
            {"title": "10 日同向", "value": "", "up": str(metrics["up"]), "down": str(metrics["down"]), "upEvents": [item for item in metrics["same_direction_events"] if item["direction"] == "up"], "downEvents": [item for item in metrics["same_direction_events"] if item["direction"] == "down"], "pendingEvents": metrics.get("unresolved_same_direction_events", []), "target": f"阈值 {rule.severe_same_direction_count} 次", "upThreshold": rule.severe_same_direction_count, "downThreshold": -rule.severe_same_direction_count, "className": "risk" if max(metrics["up"], metrics["down"]) >= rule.severe_same_direction_count else "safe"},
            self._single_warning(10, metrics["up_deviations"][10], down_deviations[10], metrics["up_window_lengths"][10], metrics["down_window_lengths"][10], rule.severe_10d_threshold.up, rule.severe_10d_threshold.down),
            self._single_warning(30, metrics["up_deviations"][30], down_deviations[30], metrics["up_window_lengths"][30], metrics["down_window_lengths"][30], rule.severe_30d_threshold.up, rule.severe_30d_threshold.down),
        ]
        rule_facts_quality = suspension.get("ruleFactsQuality") or {}
        same_available = not metrics.get("unresolved_same_direction_events") and rule_facts_quality.get("status") not in {"partial", "unavailable", "not_configured", "pending_verification"}
        warnings[1].update({"availability": "available" if same_available else "unavailable", "exact_count": same_count if same_available else None})
        if not same_available:
            reasons = []
            if rule_facts_quality.get("status") in {"partial", "unavailable", "not_configured"}:
                reasons.append("ANNOUNCEMENT_COVERAGE_UNAVAILABLE")
            if metrics.get("unresolved_same_direction_events"):
                reasons.append("ANNOUNCEMENT_DIRECTION_UNAVAILABLE")
            if rule_facts_quality.get("status") == "pending_verification":
                reasons.append("ANNOUNCEMENT_BODY_UNVERIFIED")
            warnings[1].update({"up": None, "down": None, "className": "unknown", "reasons": reasons})
        if applicability.get("applicable") is not True:
            for warning in warnings:
                warning.update({"applicability": applicability,
                    "availability": "not_applicable" if applicability.get("applicable") is False else "unavailable",
                    "value": "--", "upValue": "--", "downValue": "--",
                    "up": None, "down": None, "exact_count": None,
                    "upTriggered": False, "downTriggered": False, "className": "unknown"})
            status, status_class, status_reason = ("暂不适用" if applicability.get("applicable") is False else "状态未知"), "unknown", ""
            market_status_display = applicability.get("message", "规则适用性暂不可用")
            display_status = "监管中" if monitoring else status
            display_status_class = "monitoring" if monitoring else "unknown"
        projection_facts = [item for item in [*(item for item in monitoring_records if item["active"]), *suspension.get("ordinaryEvents", [])] if item]
        facts_status = str(rule_facts_quality.get("status") or "unknown")
        # 公告源的其他股票正文读取失败，不能把当前股票误投影成未知；
        # 当前股票已有官方监控/普通异动事实时，仍按事实展示，同时在
        # dataQuality 中保留 pending_verification 供页面审计。
        projection_available = facts_status not in {"unavailable", "not_configured"} and (
            facts_status != "pending_verification" or bool(projection_facts)
        )
        # 部分公告源失败且当前股票没有可核验事实时，覆盖范围不足，不能
        # 投影为安全；页面应显示未知/待核验，而不是把抓取失败当成无公告。
        if facts_status == "partial" and not projection_facts:
            projection_available = False
        stock_state = build_stock_state(
            {"warnings": warnings, "status": status, "ruleApplicability": applicability},
            projection_facts,
            data_available=projection_available,
            data_error=(
                "股票行情存在未核实的交易日缺口，不能确定复牌收益基线"
                if suspension.get("suspensionGapUnverified") else
                ("股票与指数缺少共同有效行情" if not common_days else rule_facts_quality.get("message", ""))
            ),
            market_data_state="complete" if (common_days or applicability.get("applicable") is False) and not suspension.get("suspensionGapUnverified") else "unavailable",
            facts_data_state=facts_status, trading_state=trading[0], trading_reason=trading[1],
        )
        stock_state["tradingEvidence"] = trading[2]
        stock_state["suspension"] = suspension_display_info(trading[0], trading[2], [*projection_facts, *(self._suspension_facts_for_stock(stock) if trading[0] == TradeState.SUSPENDED else [])])
        return {
            **stock,
            "ruleApplicability": applicability,
            "simulationApplicability": applicability,
            "priceLimitEnabled": applicability.get("applicable") if applicability.get("applicable") is not True else stock.get("priceLimitEnabled"),
            "status": status,
            "marketStatus": status,
            "marketStatusClass": status_class,
            "marketStatusDisplay": market_status_display,
            "statusReason": status_reason,
            "statusDisplay": display_status,
            "statusClass": display_status_class,
            "statusIcon": "!" if display_status_class != "safe" else "✓",
            "monitoringStatus": "active" if monitoring else "inactive",
            "monitoringStatusDisplay": "监管中" if monitoring else "未在监管期",
            "monitoring": monitoring,
            "monitoringRecords": monitoring_records,
            "stockState": stock_state,
            "currentPrice": f"{float(current_price):.2f}" if current_price is not None else "--",
            "change": _pct(current_change),
            "tradeDate": latest_date,
            "quoteTradeDate": self._quote_date_string(display_quote),
            "futureTradeDates": future_dates,
            "nextDayForecast": {
                "ruleApplicability": forecast_applicability,
                "baseTradeDate": forecast_base_date,
                "targetTradeDate": forecast_target_date,
                "available": forecast_available,
                "unavailableReason": forecast_unavailable_reason,
                "rules": next_day_rules,
            },
            "warnings": warnings,
            "alerts": self._build_alerts(deviations, severe, board) if applicability.get("applicable") is True else [],
            "simulationBase": self._simulation_base(stock_vector, index_vector, suspension),
            "calculationInput": {"stock": stock_vector, "index": index_vector, "ordinaryDeviation": rule.ordinary_deviation, "severe10": {"up": rule.severe_10d_threshold.up, "down": rule.severe_10d_threshold.down}, "severe30": {"up": rule.severe_30d_threshold.up, "down": rule.severe_30d_threshold.down}, "sameDirectionThreshold": rule.severe_same_direction_count, "ordinaryResetDates": suspension.get("ordinaryResetDates", []), "ordinaryEvents": suspension.get("ordinaryEvents", []), "severeResetDate": suspension.get("severeResetDate", ""), "severeResetDates": suspension.get("severeResetDates", []), "priceResetDates": suspension.get("priceResetDates", []), "sameDirectionWindowPolicy": "product-inference: formal-10d-ledger-counts-idempotent-cninfo-confirmed-ordinary-3d-notices; market-windows-are-candidates-only; ordinary-reset-3d-baseline; severe-reset-all-four", "ruleVersion": PREDICTION_RULE_VERSION},
            "simulationThresholds": {
                "3": {"up": rule.ordinary_deviation, "down": -rule.ordinary_deviation},
                "10": {"up": rule.severe_10d_threshold.up, "down": rule.severe_10d_threshold.down},
                "30": {"up": rule.severe_30d_threshold.up, "down": rule.severe_30d_threshold.down},
            },
            "dataQuality": {
                "source": "CloudBase MySQL + 实时行情" if realtime else "CloudBase MySQL",
                "tradeDate": latest_date,
                "asOfTradeDate": str(calc.get("as_of_trade_date") or ""),
                "stage": str(calc.get("data_stage") or "formal"),
                "intraday": realtime,
                "realtime": realtime,
                "quoteAvailable": bool(display_quote),
                "quoteSource": display_quote.get("source", "") if display_quote else "",
                "fallback": not realtime,
                # A reset starts a valid shorter baseline. Thirty rows are not
                # a prerequisite for displaying the available calculations.
                "isComplete": applicability.get("applicable") is False or (bool(common_days) and not suspension.get("suspensionGapUnverified") and all(
                    warning.get("upValue") not in (None, "--") and warning.get("downValue") not in (None, "--")
                    for warning in (warnings[0], warnings[2], warnings[3])
                )),
                "commonDays": common_days,
                "requiredCommonDays": 30,
                "suspensionResetDate": suspension.get("resetDate", ""),
                "ruleResetDate": suspension.get("ruleResetDate", ""),
                "ruleResetWindow": suspension.get("ruleResetWindow"),
                "ruleResetScope": suspension.get("ruleResetScope", ""),
                "ruleFacts": rule_facts_quality or {
                    "status": "unknown",
                    "available": False,
                    "message": "公告事实状态未知",
                    "pendingCount": 0,
                },
                "ordinaryResetDates": suspension.get("ordinaryResetDates", []),
                "severeResetDate": suspension.get("severeResetDate", ""),
                "resetEvidence": suspension.get("resetEvidence"),
                "suspended": trading[0] == TradeState.SUSPENDED,
                "quoteUpdatedAt": display_quote.get("updatedAt", "") if display_quote else "",
                "message": applicability.get("message") or (
                    f"历史数据覆盖 {common_days} 个共同交易日，按现有数据计算"
                    if common_days < 30 else ""
                ) + (("；" if common_days < 30 else "") + (
                    "价格已更新，指数行情未匹配，规则计算保留已确认基线" if display_quote else "最新行情暂不可用"
                ) if use_realtime and not realtime else ""),
            },
        }

    @staticmethod
    def _single_warning(days: int, up_value: Optional[float], down_value: Optional[float], up_window: Optional[int], down_window: Optional[int], up_threshold: float, down_threshold: float) -> Dict[str, Any]:
        up_triggered = up_value is not None and up_value >= up_threshold
        down_triggered = down_value is not None and down_value <= down_threshold
        # Zero is a valid post-reset baseline.  Keep it visible as 0.00%
        # instead of treating it as a missing positive-side value.
        display_value = up_value
        display_down_value = down_value
        return {
            "title": f"{days} 日偏离",
            "value": _pct(display_value),
            "upValue": _pct(display_value),
            "downValue": _pct(display_down_value),
            "actualWindow": up_window,
            "upWindow": up_window,
            "downWindow": down_window,
            "target": f"阈值 +{up_threshold:.0f}% / {down_threshold:.0f}%",
            "upThreshold": up_threshold,
            "downThreshold": down_threshold,
            "upTriggered": up_triggered,
            "downTriggered": down_triggered,
            "className": "risk" if up_triggered or down_triggered else "safe",
        }

    def _market_scheduler_loop(self) -> None:
        """Run a whole update-and-publish workflow under one heavy-work lease."""
        self._market_scheduler_stop.wait(0.5)
        while not self._market_scheduler_stop.is_set():
            try:
                self._market_scheduler_tick()
            except Exception as exc:
                self._market_update_error = str(exc)
            self._market_scheduler_stop.wait(60)

    @background_task()
    def _market_scheduler_tick(self):
        if self._calc_repository.available:
            now = datetime.now(SHANGHAI_TZ)
            today = now.strftime("%Y%m%d")
            # 周末、法定节假日和临时休市日不请求行情源，也不刷新基础资料。
            # 交易日历本身由 TushareClient 缓存，正常情况下每天只请求一次。
            if not self._is_trade_day(today):
                # 休息日只允许把最近已完成交易日的初态补确认为正式收盘数据。
                # 不把休市日当成行情日，也不在空库时触发全市场初始化。
                latest = self.client.latest_trade_date()
                latest_date, latest_stage = self._latest_data_stage_date()
                if latest_date and latest_date <= latest and latest_stage == "initial":
                    catch_up_slot = now.strftime("%Y%m%d-%H-%M")[:-1]
                    marker = f"rest-formal-{latest}-{catch_up_slot}"
                    if self._market_last_formal_attempt != marker:
                        self._market_last_formal_attempt = marker
                        result = self.update_market_data(data_stage="formal", allow_non_trade_day=True)
                        if result.get("updated") and result.get("tradeDate") == latest:
                            self._generate_prediction_datasets("formal")
                return
            if 15 <= now.hour <= 23:
                # 容器可能在 15:00 后冷启动；只要当日尚未成功生成初态，
                # 在当前允许时段补做一次，避免错过整天的初态数据。
                # 正式数据已成功写入当日时不重复覆盖为初态。
                initial_marker = f"{today}-initial"
                latest_stage_date = self._latest_data_stage_date()
                if latest_stage_date not in ((today, "initial"), (today, "formal")) and self._market_last_formal_attempt != initial_marker:
                    self._market_last_formal_attempt = initial_marker
                    if self.update_initial_data().get("updated"):
                        self._generate_prediction_datasets("initial")
            if 16 <= now.hour <= 23:
                # 16:00-18:00 每 30 分钟，18:00-23:00 每小时；
                # 正式数据成功后当天不再重复请求，23:00 是最后一次尝试。
                latest = self.client.latest_trade_date()
                needs_formal = self._latest_data_stage() != "formal" or self._confirmed_market_trade_date() != latest
                retry_due = self._formal_retry_due(now)
                # 冷启动错过整点时，在当前小时的前 30 分钟补做一次；
                # 23:00 后不再补请求，避免突破当日最后重试边界。
                catch_up = self._formal_catch_up_due(now)
                slot_marker = f"{today}-{now.hour:02d}-{now.minute:02d}"
                catch_up_marker = f"{today}-catchup-{now.hour:02d}"
                marker = slot_marker if retry_due else catch_up_marker
                if needs_formal and (retry_due or catch_up) and self._market_last_formal_attempt != marker:
                    self._market_last_formal_attempt = marker
                    try:
                        result = self.update_market_data(data_stage="formal")
                    except Exception as exc:  # noqa: BLE001 - formal failure keeps provisional data usable
                        self._market_update_error = str(exc)
                        result = {"updated": False, "reason": str(exc)}
                    if result.get("updated") and result.get("tradeDate") == latest:
                        self._generate_prediction_datasets("formal")
                    else:
                        self._refresh_initial_snapshot_after_formal_failure(today)

    def _is_trade_day(self, trade_date: str) -> bool:
        """使用交易所日历判断日期是否开市，避免休市日触发行情请求。"""

        value = str(trade_date or "")
        if len(value) != 8 or not value.isdigit():
            return False
        calendar = self.client.trade_cal(value, value)
        return any(
            str(row.get("cal_date") or "") == value and int(row.get("is_open", 0)) == 1
            for row in calendar.to_dict("records")
        )

    @staticmethod
    def _market_update_allowed(today_is_trade_day: bool, allow_non_trade_day: bool = False) -> bool:
        """仅显式的历史正式回补可以越过当前自然日休市闸门。"""

        return bool(today_is_trade_day or allow_non_trade_day)

    @staticmethod
    def _formal_retry_due(now: datetime) -> bool:
        """判断当前分钟是否命中正式数据重试时段。"""

        if now.hour in (16, 17):
            return now.minute in (0, 30)
        if 18 <= now.hour <= 23:
            return now.minute == 0
        return False

    @staticmethod
    def _formal_catch_up_due(now: datetime) -> bool:
        """冷启动补做当前小时已错过的正式重试，23:31 后不再补做。"""

        return 16 <= now.hour <= 23 and 0 < now.minute <= 30

    @staticmethod
    def _return_entry(date_value: str, previous: float, current: float) -> Dict[str, Any]:
        return {"date": str(date_value), "return": (float(current) / float(previous) - 1.0) * 100.0}

    @staticmethod
    def _daily_return_entry(row: Dict[str, Any], date_value: str) -> Optional[Dict[str, Any]]:
        """Use the source's daily comparison basis, including ex-rights days.

        A cached previous close may be unadjusted, or may already be today's
        provisional close. It is never an adequate fallback comparison basis.
        """
        try:
            value = float(row.get("pct_chg"))
            if math.isfinite(value) and value >= -100:
                return {"date": str(date_value), "return": value}
        except (TypeError, ValueError):
            pass
        try:
            close, base = float(row.get("close")), float(row.get("pre_close"))
            if math.isfinite(close) and math.isfinite(base) and close > 0 and base > 0:
                return {"date": str(date_value), "return": (close / base - 1) * 100}
        except (TypeError, ValueError):
            pass
        return None

    def _append_daily_rows(self, calculations: Dict[str, Dict[str, Any]], daily_frames: Dict[str, Any], latest_dates: List[str]) -> None:
        for trade_date in latest_dates:
            frame = daily_frames.get(trade_date)
            if frame is None or frame.empty:
                continue
            for row in frame.to_dict("records"):
                ts_code = str(row.get("ts_code") or "")
                close = row.get("close")
                if not ts_code or close is None or float(close) <= 0:
                    continue
                item = calculations.get(ts_code)
                if not item:
                    continue
                vector = self._vector_entries(item.get("stock_return_vector"))
                row_date = str(trade_date)
                # 初态和正式收盘都写同一个交易日。此时 latest_close 是初态价，
                # 不能拿它作为“前收”再次计算，否则正式涨跌会被写成初态到收盘的
                # 伪收益，甚至在某些回补路径中落成 0%。正式日线自身的 pct_chg
                # 才是该交易日相对前收的权威结果。
                vector = [entry for entry in vector if entry.get("date") != row_date]
                entry = self._daily_return_entry(row, row_date)
                if entry is not None:
                    vector.append(entry)
                item["stock_return_vector"] = vector[-30:]
                item["latest_close"] = float(close)
                item["as_of_trade_date"] = row_date
                item["quote_updated_at"] = f"{row_date[:4]}-{row_date[4:6]}-{row_date[6:]} 15:00:00"

    @background_task(update=True)
    def update_market_data(self, data_stage: str = "formal", allow_non_trade_day: bool = False, force_history: bool = False, history_end_date: str = "") -> Dict[str, Any]:
        """生成或增量更新最小计算数据，不保存原始日线。"""

        if not self._calc_repository.available:
            return {"updated": False, "reason": "MySQL 计算数据仓库未配置"}
        with self._market_update_lock:
            try:
                self._calc_repository.ensure_schema()
                today = datetime.now(SHANGHAI_TZ).strftime("%Y%m%d")
                if not self._market_update_allowed(self._is_trade_day(today), allow_non_trade_day):
                    return {"updated": False, "reason": "今天不是交易日", "tradeDate": ""}
                latest = str(history_end_date or self.client.latest_trade_date()) if force_history else self.client.latest_trade_date()
                try:
                    stock_frame = self.client.stock_basic(force=True)
                except TypeError:
                    stock_frame = self.client.stock_basic()
                stocks = [self._normalise_stock_row(item) for item in stock_frame.to_dict("records")]
                existing = self._calc_repository.all_calculations() or {}
                indexes_existing = self._calc_repository.all_indexes() or {}
                previous_date = max((str(item.get("as_of_trade_date") or "") for item in existing.values()), default="")
                calendar = self.client.trade_cal(
                    (datetime.strptime(latest, "%Y%m%d") - timedelta(days=70)).strftime("%Y%m%d"), latest,
                )
                open_dates = sorted(str(row["cal_date"]) for row in calendar.to_dict("records") if int(row.get("is_open", 0)) == 1)
                rebuild_history = bool(force_history)
                if rebuild_history:
                    # 丢弃旧向量，只保留最新 stock_basic；后续用 31 个正式收盘点重建。
                    existing = {}
                    indexes_existing = {}
                bootstrap = not existing or rebuild_history
                if bootstrap:
                    needed_dates = open_dates[-31:]
                else:
                    needed_dates = [item for item in open_dates if item > previous_date]
                    # 初态已经写入当前交易日时，正式任务仍必须重新拉取该日
                    # Tushare 收盘数据，不能因日期相同而提前返回。
                    if data_stage == "formal" and (self._latest_data_stage() == "initial" or allow_non_trade_day) and latest not in needed_dates:
                        needed_dates.append(latest)
                    if not needed_dates:
                        # 即使没有新增交易日，也要把当日 stock_basic 替换写入，识别新上市和状态变化。
                        # 但不能因此把尚未入盘的日历日期记成成功日期。
                        data_trade_date = previous_date or latest
                        self._calc_repository.upsert_market(stocks, [], [], data_trade_date, data_stage=data_stage)
                        if data_trade_date != latest:
                            self._calc_repository.record_failure("Tushare 当日收盘数据尚未入盘")
                        self._stocks_cache = (datetime.now(SHANGHAI_TZ), stocks)
                        return {"updated": False, "tradeDate": data_trade_date, "stockCount": len(stocks)}
                if bootstrap:
                    existing = {stock["ts_code"]: {"ts_code": stock["ts_code"], "stock_return_vector": []}
                                for stock in stocks}
                latest_stock_ok = False
                # Consume one full-market day at a time. Do not retain 31
                # DataFrames plus a second all-days dict during cold rebuilds.
                for trade_date in needed_dates:
                    frame = self.client.daily(trade_date=trade_date)
                    if trade_date == latest:
                        latest_stock_ok = frame is not None and not frame.empty and any(
                            str(row.get("trade_date")) == latest for row in frame.to_dict("records"))
                    self._append_daily_rows(existing, {trade_date: frame}, [trade_date])
                    if hasattr(self.client, "release_daily_cache"):
                        self.client.release_daily_cache(trade_date)
                    del frame
                if bootstrap:
                    for item in existing.values():
                        item["stock_return_vector"] = [
                            {"date": point["date"], "return": point["return"]}
                            for point in item["stock_return_vector"]]
                if not bootstrap:
                    # 新上市股票不在旧计算池中时，只为这些新增代码补取近 30 个交易日价格。
                    history_start = needed_dates[0] if len(needed_dates) >= 30 else open_dates[-31]
                    for stock in stocks:
                        if stock["ts_code"] in existing:
                            continue
                        frame = self.client.daily(ts_code=stock["ts_code"], start_date=history_start, end_date=latest)
                        rows = [] if frame is None or frame.empty else sorted(frame.to_dict("records"), key=lambda row: str(row.get("trade_date")))
                        vector = []
                        for current in rows:
                            entry = self._daily_return_entry(current, str(current["trade_date"]))
                            if entry is not None:
                                vector.append(entry)
                        if rows and vector:
                            existing[stock["ts_code"]] = {
                                "ts_code": stock["ts_code"], "as_of_trade_date": str(rows[-1]["trade_date"]),
                                "latest_close": float(rows[-1]["close"]), "stock_return_vector": vector[-30:], "quote_updated_at": f"{str(rows[-1]['trade_date'])[:4]}-{str(rows[-1]['trade_date'])[4:6]}-{str(rows[-1]['trade_date'])[6:]} 15:00:00",
                            }
                index_codes = sorted(set(INDEX_BY_MARKET.values()) | set(INDEX_BY_BOARD.values()))
                indexes: List[Dict[str, Any]] = []
                index_latest_flags: List[bool] = []
                for index_code in index_codes:
                    frame = self._index_daily(index_code, needed_dates[0], needed_dates[-1]) if needed_dates else None
                    rows = [] if frame is None or frame.empty else sorted(frame.to_dict("records"), key=lambda row: str(row.get("trade_date")))
                    index_latest_flags.append(any(str(row.get("trade_date")) == latest for row in rows))
                    item = indexes_existing.get(index_code, {"index_code": index_code, "index_name": INDEX_NAMES.get(index_code, index_code), "index_return_vector": []})
                    vector = self._vector_entries(item.get("index_return_vector"))
                    previous_close = item.get("latest_close")
                    if bootstrap:
                        vector = []
                        previous_close = None
                    for row in rows:
                        close = row.get("close")
                        if close is None or float(close) <= 0:
                            continue
                        row_date = str(row["trade_date"])
                        vector = [entry for entry in vector if entry.get("date") != row_date]
                        entry = self._daily_return_entry(row, row_date)
                        if entry is not None:
                            vector.append(entry)
                        previous_close = float(close)
                        item["as_of_trade_date"] = row_date
                    if previous_close:
                        item["latest_close"] = previous_close
                    item["index_return_vector"] = vector[-30:]
                    item["data_stage"] = data_stage
                    item["quote_updated_at"] = f"{str(item.get('as_of_trade_date') or latest)[:4]}-{str(item.get('as_of_trade_date') or latest)[4:6]}-{str(item.get('as_of_trade_date') or latest)[6:]} 15:00:00"
                    item["index_name"] = INDEX_NAMES.get(index_code, item.get("index_name") or index_code)
                    item["indexName"] = item["index_name"]
                    indexes.append(item)
                # 正式数据必须同时拿到目标交易日的股票日线和全部对应指数日线。
                # 失败时只更新基础资料，保留已有初态/正式计算行，不能伪造成功。
                if data_stage == "formal" and latest in needed_dates:
                    latest_index_ok = bool(index_latest_flags) and all(index_latest_flags)
                    if not latest_stock_ok or not latest_index_ok:
                        self._calc_repository.upsert_market(stocks, [], [], previous_date or latest, data_stage="initial" if previous_date == latest else "formal")
                        self._calc_repository.record_failure("Tushare 当日股票或指数收盘数据尚未完整入盘")
                        self._market_update_error = "Tushare 当日股票或指数收盘数据尚未完整入盘"
                        return {"updated": False, "tradeDate": previous_date or latest, "stockCount": len(stocks), "reason": self._market_update_error}
                calculations = []
                index_map = {item["index_code"]: item for item in indexes}
                for stock in stocks:
                    item = existing.get(stock["ts_code"])
                    if not item or not item.get("latest_close"):
                        continue
                    index_item = index_map.get(_index_code_for_stock(stock))
                    if not index_item:
                        continue
                    board = BOARD_BY_MARKET.get(stock["board"], Board.MAIN)
                    stock_vector, index_vector, reset_meta = self._rule_vectors_for_stock(
                        stock,
                        self._vector_entries(item.get("stock_return_vector")),
                        self._vector_entries(index_item.get("index_return_vector")),
                    )
                    metrics = self._vector_metrics(
                        stock_vector,
                        index_vector,
                        BOARD_RULES[board],
                        ordinary_reset_dates=reset_meta.get("ordinaryResetDates"),
                        severe_reset_date=reset_meta.get("severeResetDate", ""),
                        ordinary_events=reset_meta.get("ordinaryEvents"),
                        severe_reset_dates=reset_meta.get("severeResetDates"),
                        price_reset_dates=reset_meta.get("priceResetDates"),
                    )
                    item.update({"deviation3": metrics["deviations"][3], "deviation10": metrics["deviations"][10], "deviation30": metrics["deviations"][30], "sameDirectionUp": metrics["up"], "sameDirectionDown": metrics["down"]})
                    item["data_stage"] = data_stage
                    calculations.append(item)
                # 任务日期取实际写入的股票/指数收盘数据日期。交易日历中的
                # 当天可能尚未入盘，不能把它写成已确认日期。
                actual_dates = [str(item.get("as_of_trade_date") or "") for item in calculations + indexes]
                data_trade_date = max((value for value in actual_dates if value), default=previous_date or latest)
                self._calc_repository.upsert_market(stocks, calculations, indexes, data_trade_date, data_stage=data_stage)
                if data_trade_date != latest:
                    self._calc_repository.record_failure("Tushare 当日收盘数据尚未入盘")
                self._stocks_cache = (datetime.now(SHANGHAI_TZ), stocks)
                self._market_update_error = "" if data_trade_date == latest else "Tushare 当日收盘数据尚未入盘"
                return {"updated": True, "tradeDate": data_trade_date, "stockCount": len(stocks), "calculationCount": len(calculations), "historyRebuilt": rebuild_history, "historyWindow": len(needed_dates) if rebuild_history else None}
            except Exception as exc:  # noqa: BLE001
                self._market_update_error = str(exc)
                self._calc_repository.record_failure(str(exc))
                raise

    def _latest_data_stage(self) -> str:
        """返回当前计算数据的阶段；空库返回空字符串。"""
        try:
            rows = list((self._calc_repository.all_calculations() or {}).values())
            latest = max((str(item.get("as_of_trade_date") or "") for item in rows), default="")
            stages = [str(item.get("data_stage") or "") for item in rows if str(item.get("as_of_trade_date") or "") == latest]
            return "formal" if "formal" in stages else (stages[0] if stages else "")
        except Exception:
            return ""

    def _latest_data_stage_date(self) -> tuple[str, str]:
        try:
            rows = list((self._calc_repository.all_calculations() or {}).values())
            if not rows:
                return "", ""
            latest = max(str(item.get("as_of_trade_date") or "") for item in rows)
            stages = [str(item.get("data_stage") or "") for item in rows if str(item.get("as_of_trade_date") or "") == latest]
            stage = "formal" if "formal" in stages else (stages[0] if stages else "")
            return latest, stage
        except Exception:
            return "", ""

    @background_task(update=True)
    def update_initial_data(self) -> Dict[str, Any]:
        """15:00 生成初态数据，只覆盖当前交易日的报价。

        初态与正式数据共用计算基础表；盘中实时报价不调用本方法，也不落库。
        正式数据失败时，初态继续作为最近可用数据保留到下一次初态/正式更新。
        """
        if not self._calc_repository.available:
            return {"updated": False, "reason": "MySQL 计算数据仓库未配置"}
        with self._market_update_lock:
            self._calc_repository.ensure_schema()
            now = datetime.now(SHANGHAI_TZ)
            today = now.strftime("%Y%m%d")
            calendar = self.client.trade_cal((now.date() - timedelta(days=3)).strftime("%Y%m%d"), (now.date() + timedelta(days=3)).strftime("%Y%m%d"))
            if not any(str(row.get("cal_date")) == today and int(row.get("is_open", 0)) == 1 for row in calendar.to_dict("records")):
                return {"updated": False, "reason": "今天不是交易日"}
            stocks = self._stock_rows(force=True)
            existing = self._calc_repository.all_calculations() or {}
            indexes_existing = self._calc_repository.all_indexes() or {}
            index_codes = sorted(set(INDEX_BY_MARKET.values()) | set(INDEX_BY_BOARD.values()))
            codes = [item["ts_code"] for item in stocks] + index_codes
            quotes = self._realtime.fetch_many(codes, earliest_days=dict.fromkeys(codes, today))
            indexes: List[Dict[str, Any]] = []
            observed_at = datetime.now(SHANGHAI_TZ)
            for code in index_codes:
                item = dict(indexes_existing.get(code) or {"index_code": code, "index_name": INDEX_NAMES.get(code, code), "index_return_vector": []})
                quote = quotes.get(code.upper())
                if not usable_quote(quote, now=observed_at, earliest_day=today) or self._date_key(self._quote_date_string(quote)) != today:
                    continue
                vector = self._apply_quote_to_vector(self._vector_entries(item.get("index_return_vector")), item.get("latest_close"), quote)
                item.update({"index_code": code, "index_name": INDEX_NAMES.get(code, item.get("index_name") or code), "latest_close": float(quote["current"]), "as_of_trade_date": today, "index_return_vector": vector[-30:], "data_stage": "initial", "quote_updated_at": quote_time(quote).strftime("%Y-%m-%d %H:%M:%S")})
                indexes.append(item)
            index_map = {item["index_code"]: item for item in indexes}
            calculations: List[Dict[str, Any]] = []
            for stock in stocks:
                item = existing.get(stock["ts_code"])
                quote = quotes.get(stock["ts_code"].upper())
                index_item = index_map.get(_index_code_for_stock(stock))
                index_quote = quotes.get(_index_code_for_stock(stock).upper())
                if (
                    not item
                    or not index_item
                    or not usable_quote(quote, now=observed_at, earliest_day=today)
                    or self._date_key(self._quote_date_string(quote)) != today
                    or not self._quotes_share_snapshot(quote, index_quote)
                ):
                    continue
                quote = dict(quote)
                vector = self._apply_quote_to_vector(self._vector_entries(item.get("stock_return_vector")), item.get("latest_close"), quote)
                item = dict(item)
                item.update({"ts_code": stock["ts_code"], "latest_close": float(quote["current"]), "as_of_trade_date": today, "stock_return_vector": vector[-30:], "data_stage": "initial", "quote_updated_at": quote_time(quote).strftime("%Y-%m-%d %H:%M:%S")})
                stock_vector, reset_index_vector, reset_meta = self._rule_vectors_for_stock(
                    stock,
                    vector,
                    self._vector_entries(index_item.get("index_return_vector")),
                )
                metrics = self._vector_metrics(
                    stock_vector,
                    reset_index_vector,
                    BOARD_RULES[BOARD_BY_MARKET.get(stock["board"], Board.MAIN)],
                    ordinary_reset_dates=reset_meta.get("ordinaryResetDates"),
                    severe_reset_date=reset_meta.get("severeResetDate", ""),
                    ordinary_events=reset_meta.get("ordinaryEvents"),
                    severe_reset_dates=reset_meta.get("severeResetDates"),
                    price_reset_dates=reset_meta.get("priceResetDates"),
                )
                item.update({"deviation3": metrics["deviations"][3], "deviation10": metrics["deviations"][10], "deviation30": metrics["deviations"][30], "sameDirectionUp": metrics["up"], "sameDirectionDown": metrics["down"]})
                calculations.append(item)
            if not calculations or not indexes:
                return {"updated": False, "reason": "初态行情源未返回完整股票和指数数据"}
            self._calc_repository.upsert_market(stocks, calculations, indexes, today, data_stage="initial")
            self._stocks_cache = (now, stocks)
            return {"updated": True, "tradeDate": today, "dataStage": "initial", "calculationCount": len(calculations)}

    @background_task()
    def _generate_prediction_datasets(self, data_stage: str) -> None:
        """盘中沿用已发布池；收盘归档补齐当日正式计算进入范围的卡片。"""
        base_trade_date = self._latest_data_stage_date()[0] or self._confirmed_market_trade_date()
        if not base_trade_date:
            return
        try:
            base_day = datetime.strptime(base_trade_date, "%Y%m%d").date()
            calendar = self.client.trade_cal(
                (base_day - timedelta(days=3)).strftime("%Y%m%d"),
                (base_day + timedelta(days=15)).strftime("%Y%m%d"),
            )
            open_dates = sorted(str(row.get("cal_date")) for row in calendar.to_dict("records") if int(row.get("is_open", 0)) == 1)
            next_trade_date = next((value for value in open_dates if value > base_trade_date), "")
        except Exception:
            next_trade_date = ""
        for scope in ("today", "next_day"):
            target_trade_date = base_trade_date if scope == "today" else next_trade_date
            try:
                if scope == "today":
                    # The prior-day next_day set determines candidate identities;
                    # the target-day vectors determine every displayed calculation.
                    source = self._prediction_record("next_day", target_trade_date)
                    source = self._repair_prior_candidates(source, target_trade_date)
                    source_target = str((source or {}).get("target_trade_date") or "")
                    source_base = str((source or {}).get("base_trade_date") or "")
                    if (
                        not source
                        or source_target != target_trade_date
                        or not source_base
                        or source_base >= target_trade_date
                        or source.get("status") != "ready"
                        or not source.get("dataset_quote_complete", False)
                    ):
                        raise RuntimeError(f"缺少 {target_trade_date} 前一交易日生成的完整次日候选集，拒绝发布当日预测")
                    # The prior-day next_day dataset owns candidate selection, not
                    # the target-day quote or calculation fields. Recompute from
                    # the target day's persisted stock/index vectors, then retain
                    # only the prior-day candidate identities.
                    source_items = [
                        item for item in (source.get("items") or [])
                        if self._prediction_item_allowed(item, self._monitored_rule_codes(target_trade_date), "today")
                    ]
                    candidate_keys = {
                        (str(item.get("ts_code") or ""), str(item.get("ruleKey") or ""))
                        for item in source_items
                    }
                    items = self._compute_prediction_from_repository(
                        "today", use_realtime=False, target_trade_date=target_trade_date,
                        candidate_keys=candidate_keys, include_close_candidates=True,
                    ) or []
                    recalculated_keys = {
                        (str(item.get("ts_code") or ""), str(item.get("ruleKey") or ""))
                        for item in items
                    }
                    # Prior-session cards are only forecast candidates. Once
                    # target-session quotes are available, a candidate may
                    # naturally leave the risk range; requiring every prior
                    # card to survive would incorrectly fail the whole dataset.
                    # The target-date computation (including close candidates)
                    # is authoritative for both the published cards and the
                    # coverage checks below.
                    candidate_keys = recalculated_keys
                    for item in items:
                        item["targetTradeDate"] = target_trade_date
                        item["scope"] = "当日"
                        item["predictionKey"] = f"{item.get('ts_code', '')}-{item.get('ruleKey', '')}-{target_trade_date}"
                    updated_at = self._now()
                    if self._calc_repository.available:
                        calculations = self._calc_repository.all_calculations() or {}
                        indexes = self._calc_repository.all_indexes() or {}
                        active_stocks = self._stock_rows()
                        candidate_stock_codes = {code for code, _rule_key in candidate_keys}
                        candidate_stocks = [
                            stock for stock in active_stocks
                            if str(stock.get("ts_code") or "") in candidate_stock_codes
                        ]
                        if len(candidate_stocks) != len(candidate_stock_codes):
                            raise RuntimeError(
                                f"{target_trade_date} 前序候选股票不在当前股票基础资料中，拒绝发布 today 数据集"
                            )
                        missing_stock_bases = [
                            stock.get("ts_code") for stock in candidate_stocks
                            if self._date_key((calculations.get(stock.get("ts_code")) or {}).get("as_of_trade_date"))
                            != target_trade_date
                        ]
                        required_index_codes = {_index_code_for_stock(stock) for stock in candidate_stocks}
                        missing_index_bases = [
                            code for code in required_index_codes
                            if self._date_key((indexes.get(code) or {}).get("as_of_trade_date")) != target_trade_date
                        ]
                        target_quotes = [
                            str(row.get("quote_updated_at") or "")
                            for row in list(calculations.values()) + list(indexes.values())
                            if self._date_key(row.get("as_of_trade_date")) == target_trade_date
                            and row.get("quote_updated_at")
                        ]
                        if missing_stock_bases or missing_index_bases or not target_quotes or any(
                            str(item.get("tradeDate") or "") != target_trade_date for item in items
                        ):
                            raise RuntimeError(
                                f"{target_trade_date} 股票/指数基线不完整或日期不匹配"
                                f"（缺股票 {len(missing_stock_bases)} 只，缺指数 {len(missing_index_bases)} 个），拒绝发布 today 数据集"
                            )
                        target_quote_updated_at = max(target_quotes)
                        target_data_stage = str(data_stage or "formal")
                        self._calc_repository.save_prediction(
                            scope,
                            target_trade_date,
                            items,
                            updated_at,
                            data_stage=target_data_stage,
                            data_quality="confirmed" if target_data_stage == "formal" else "provisional",
                            rule_version=PREDICTION_RULE_VERSION,
                            target_trade_date=target_trade_date,
                            base_trade_date=str(source.get("base_trade_date") or ""),
                            dataset_quote_updated_at=target_quote_updated_at,
                            dataset_quote_as_of=target_trade_date,
                            dataset_quote_source="tushare" if target_data_stage == "formal" else "initial",
                            dataset_quote_complete=True,
                            exclusion_stats=source.get("exclusion_stats") or {},
                            status="ready",
                        )
                    self._prediction_cache[scope] = (updated_at, items)
                    self._prediction_trade_date[scope] = target_trade_date
                    self._prediction_last_error.pop(scope, None)
                    continue
                items = self._compute_prediction_from_repository(scope, use_realtime=False, target_trade_date=target_trade_date) or []
                for item in items:
                    item["targetTradeDate"] = target_trade_date
                    item["scope"] = "当日" if scope == "today" else "次日"
                    item["predictionKey"] = f"{item.get('ts_code', '')}-{item.get('ruleKey', '')}-{target_trade_date}"
                updated_at = self._now()
                self._prediction_cache[scope] = (updated_at, items)
                self._prediction_trade_date[scope] = target_trade_date
                if self._calc_repository.available:
                    calculations = self._calc_repository.all_calculations() or {}
                    indexes = self._calc_repository.all_indexes() or {}
                    quote_times = [str(row.get("quote_updated_at") or "") for row in list(calculations.values()) + list(indexes.values()) if row.get("quote_updated_at")]
                    dataset_quote_updated_at = max(quote_times, default="")
                    # The tables retain historical rows for stocks that are no
                    # longer in the active stock pool. Completeness is about
                    # the rows that can participate in this dataset, not those
                    # orphaned rows. Mismatched active rows remain excluded by
                    # _compute_prediction_from_repository and are counted in
                    # exclusionStats.
                    stocks_by_code = {item["ts_code"]: item for item in self._stock_rows()}
                    valid_calculations = {
                        code: row for code, row in calculations.items()
                        if code in stocks_by_code
                        and self._date_key(row.get("as_of_trade_date")) == base_trade_date
                        and self._vector_latest_date(self._vector_entries(row.get("stock_return_vector"))) == base_trade_date
                    }
                    required_indexes = {
                        _index_code_for_stock(stock)
                        for stock in stocks_by_code.values()
                        if stock.get("ts_code") in valid_calculations
                    }
                    valid_indexes = {
                        code: row for code, row in indexes.items()
                        if code in required_indexes
                        and self._date_key(row.get("as_of_trade_date")) == base_trade_date
                        and self._vector_latest_date(self._vector_entries(row.get("index_return_vector"))) == base_trade_date
                    }
                    snapshot_complete = bool(valid_calculations and required_indexes) and required_indexes.issubset(valid_indexes)
                    self._calc_repository.save_prediction(
                        scope,
                        base_trade_date,
                        items,
                        updated_at,
                        data_stage=data_stage,
                        data_quality="provisional" if data_stage == "initial" else "confirmed",
                        rule_version=PREDICTION_RULE_VERSION,
                        target_trade_date=target_trade_date,
                        base_trade_date=base_trade_date,
                        dataset_quote_updated_at=dataset_quote_updated_at,
                        dataset_quote_as_of=base_trade_date,
                        dataset_quote_source="tushare" if data_stage == "formal" else "intraday-initial",
                        dataset_quote_complete=snapshot_complete,
                        exclusion_stats=self._prediction_generation_stats.get(scope, {}),
                        status="ready" if snapshot_complete else "incomplete",
                    )
                if not self._calc_repository.available or snapshot_complete:
                    self._prediction_last_error.pop(scope, None)
            except Exception as exc:  # noqa: BLE001 - 保留上一份成功数据并记录任务失败
                self._prediction_last_error[scope] = str(exc)
                if self._calc_repository.available:
                    # A failed recomputation must not overwrite the last
                    # published dataset with an empty or partial snapshot.
                    self._calc_repository.fail_prediction(scope, str(exc))

    def _suspension_facts_for_stock(self, stock):
        code = str(stock.get("symbol") or stock.get("ts_code") or "").split(".")[0]
        try:
            snapshot = self._monitor_provider() if self._monitor_provider else {}
            return [item for item in (snapshot or {}).get("suspensionFacts", [])
                    if str(item.get("symbol") or "") == code]
        except Exception:
            return []

    def _trading_state(self, stock, calc, index_day="", *, evidence=None):
        now = self._now()
        today = now.strftime("%Y%m%d")
        if evidence is not None:
            state, reason = resolve_trading_state(evidence["listStatus"], evidence["delistDate"],
                today, now.strftime("%H:%M"), evidence["events"], known_recent_trade=evidence["knownTrade"])
            return state, reason, evidence
        code = str(stock.get("ts_code") or "").upper()
        status = str(stock.get("list_status") or "").upper()
        def confirmed_date(value):
            day = self._date_key(value)
            if len(day) != 8:
                return ""
            try:
                datetime.strptime(day, "%Y%m%d")
                return day
            except (TypeError, ValueError):
                return ""
        delisted = confirmed_date(stock.get("delist_date"))
        if status == "D" and not delisted:
            try:
                frame = self.client.delisted_stock(code)
                rows = frame.to_dict("records") if hasattr(frame, "to_dict") else list(frame or [])
                delisted = next((confirmed_date(row.get("delist_date")) for row in rows
                                if str(row.get("ts_code") or "").upper() == code and row.get("list_status") == "D"), "")
            except Exception:
                pass
        close_day = self._date_key(calc.get("as_of_trade_date"))
        trading_day = close_day if calc.get("latest_close") and close_day <= today else ""
        week = (now - timedelta(days=7)).strftime("%Y%m%d")
        floor = (now - timedelta(days=45)).strftime("%Y%m%d")
        # Common starts reuse Tushare's process cache across symbols. For a stale
        # security close, inspect a bounded wider interval; no event is not proof.
        start = week if trading_day >= week and trading_day >= index_day else floor
        recent_trade = trading_day if trading_day >= start else ""
        rows = None
        if status == "L":
            try:
                frame = (self.client.suspend_d(start, today)
                         if start == week else self.client.suspend_d(start, today, ts_code=code))
                rows = frame.to_dict("records") if hasattr(frame, "to_dict") else list(frame) if frame is not None else None
                if rows is not None:
                    rows = [(day, str(row.get("suspend_type") or "").upper(), str(row.get("suspend_timing") or ""))
                            for row in rows if str(row.get("ts_code") or "").upper() == code
                            and (day := confirmed_date(row.get("trade_date"))) >= max(start, trading_day) and day <= today]
            except Exception:
                rows = None
        evidence = {"listStatus": status, "delistDate": delisted, "events": rows, "knownTrade": recent_trade}
        state, reason = resolve_trading_state(status, delisted, today, now.strftime("%H:%M"), rows,
                                              known_recent_trade=recent_trade)
        return state, reason, evidence

    def _detail_without_basis(self, stock, calc, trading, reason):
        records = self._visible_monitors_for_stock(stock)
        effective = [item for item in records if item["active"]]
        warnings = [{"title": title, "availability": "unavailable", "className": "unknown"}
                    for title in ("3 日偏离", "10 日同向", "10 日偏离", "30 日偏离")]
        state = build_stock_state({"warnings": warnings}, effective, data_available=False,
                                  data_error=reason, market_data_state="unavailable", facts_data_state="unknown",
                                  trading_state=trading[0], trading_reason=trading[1])
        state["tradingEvidence"] = trading[2]
        state["suspension"] = suspension_display_info(trading[0], trading[2], [*effective, *(self._suspension_facts_for_stock(stock) if trading[0] == TradeState.SUSPENDED else [])])
        return {**stock, "monitoring": next(iter(effective), None), "monitoringRecords": records,
                "stockState": state, "currentPrice": f"{float(calc['latest_close']):.2f}" if calc.get("latest_close") else "--",
                "change": "--", "tradeDate": self._date_key(calc.get("as_of_trade_date")), "warnings": warnings,
                "futureTradeDates": [], "nextDayForecast": {"available": False, "unavailableReason": reason},
                "realtimeRefreshAllowed": False, "dataQuality": {"isComplete": False, "message": reason}}

    def detail(self, ts_code: str, *, use_realtime: bool = True) -> Dict[str, Any]:
        """返回单股当前状态、四项预警和模拟计算基础数据。"""

        if not self._calc_repository.available:
            raise CalculationDataUnavailable("MySQL 计算数据仓库不可用，单股计算已停止")
        try:
            stored = self._calc_repository.get_calc(str(ts_code or "").strip().upper())
        except Exception as exc:  # noqa: BLE001 - 不允许静默切换到另一套历史数据
            self._market_update_error = f"MySQL 读取失败：{exc}"
            raise CalculationDataUnavailable("MySQL 计算数据读取失败，单股计算已停止") from exc
        if not stored:
            raise CalculationDataUnavailable("数据库中缺少该股票的基础资料或历史计算基线，单股计算已停止")
        stock = self._normalise_stock_row(stored, default_list_status="")
        if "stock_return_vector" not in stored or (
            not stored.get("stock_return_vector") and not stored.get("as_of_trade_date")
        ):
            return self._detail_without_basis(stock, stored, self._trading_state(stock, stored), "数据库中缺少该股票的历史收益向量")
        try:
            result = self._detail_from_repository(stock, stored, use_realtime=use_realtime)
        except Exception as exc:  # noqa: BLE001 - 不允许静默切换到另一套历史数据
            self._market_update_error = f"MySQL 读取失败：{exc}"
            raise CalculationDataUnavailable("MySQL 计算数据读取失败，单股计算已停止") from exc
        if not result:
            return self._detail_without_basis(stock, stored, self._trading_state(stock, stored), "股票或指数基线缺失或不一致")
        return result

    def latest_stock_returns(self, ts_codes):
        """Attach monitor display prices in one deduplicated database read."""
        codes = sorted({str(code).strip().upper() for code in ts_codes if code})
        if not codes or not self._calc_repository.available:
            return {}
        repository = self._calc_repository
        calculations = repository.get_calcs(codes) if hasattr(repository, "get_calcs") else {
            code: repository.get_calc(code) for code in codes}
        result = {}
        for code, calc in calculations.items():
            vector = self._vector_entries((calc or {}).get("stock_return_vector"))
            if vector:
                latest = max(vector, key=lambda item: self._date_key(item.get("date")))
                result[code] = {"value": float(latest["return"]), "tradeDate": self._date_key(latest.get("date"))}
        return result

    def latest_stock_return(self, ts_code: str) -> Optional[Dict[str, Any]]:
        """读取重点监控展示所需的最新已落盘股票日涨跌，不请求实时行情。"""

        if not self._calc_repository.available:
            return None
        calc = self._calc_repository.get_calc(str(ts_code or "").strip().upper())
        if not calc:
            return None
        vector = self._vector_entries(calc.get("stock_return_vector"))
        if not vector:
            return None
        latest = max(vector, key=lambda item: self._date_key(item.get("date")))
        return {"value": float(latest["return"]), "tradeDate": self._date_key(latest.get("date"))}

    def _compute_prediction_from_repository(
        self,
        scope: str,
        use_realtime: bool = False,
        target_trade_date: str = "",
        candidate_keys: Optional[set] = None,
        _facts_pinned: bool = False,
        include_close_candidates: bool = False,
    ) -> Optional[List[Dict[str, Any]]]:
        """从统一行情规则计算普通、同向和严重异动预测卡。"""

        if self._monitor_provider and not _facts_pinned:
            service = copy(self)
            snapshot = self._monitor_provider() or {}
            service._monitor_provider = lambda: snapshot
            return service._compute_prediction_from_repository(scope, use_realtime, target_trade_date,
                candidate_keys, _facts_pinned=True, include_close_candidates=include_close_candidates)

        calculations = self._calc_repository.all_calculations()
        indexes = self._calc_repository.all_indexes()
        if calculations is None or indexes is None or not calculations or not indexes:
            return None
        stocks = {item["ts_code"]: item for item in self._stock_rows()}
        monitored_codes = self._monitored_rule_codes(target_trade_date)
        stats = {"excludedByTriggered": 0, "excludedByMonitor": 0, "excludedBySpecialStock": 0,
                 "excludedByDataQuality": 0, "excludedByLimit": 0}
        self._prediction_generation_stats[scope] = stats
        candidates: List[Dict[str, Any]] = []
        for ts_code, calc in calculations.items():
            candidate_rule_keys = {
                rule_key for candidate_code, rule_key in (candidate_keys or set())
                if candidate_code == ts_code
            }
            if candidate_keys is not None and not candidate_rule_keys and not include_close_candidates:
                continue
            stock = stocks.get(ts_code)
            if not stock:
                continue
            if not self._prediction_stock_eligible(stock, target_trade_date):
                stats["excludedBySpecialStock"] += 1
                continue
            applicability = self._listing_applicability(
                stock, target_trade_date or self._date_key(calc.get("as_of_trade_date"))
            ) if "list_date" in stock else {"applicable": True}
            if applicability.get("applicable") is not True:
                stats["excludedBySpecialStock"] += 1
                continue
            index_code = _index_code_for_stock(stock)
            index = indexes.get(index_code)
            if not index:
                stats["excludedByDataQuality"] += 1
                continue
            board_rule = BOARD_RULES[BOARD_BY_MARKET.get(stock["board"], Board.MAIN)]
            stock_vector, index_vector, suspension = self._rule_vectors_for_stock(
                stock,
                self._vector_entries(calc.get("stock_return_vector")),
                self._vector_entries(index.get("index_return_vector")),
            )
            stock_as_of = self._date_key(calc.get("as_of_trade_date"))
            index_as_of = self._date_key(index.get("as_of_trade_date"))
            if (
                suspension.get("suspended")
                or suspension.get("suspensionGapUnverified")
                or not stock_as_of
                or stock_as_of != index_as_of
                or self._vector_latest_date(stock_vector) != stock_as_of
                or self._vector_latest_date(index_vector) != index_as_of
            ):
                stats["excludedByDataQuality"] += 1
                continue
            metrics = self._vector_metrics(
                stock_vector, index_vector, board_rule,
                ordinary_reset_dates=suspension.get("ordinaryResetDates"),
                severe_reset_date=suspension.get("severeResetDate", ""),
                ordinary_events=suspension.get("ordinaryEvents"),
                severe_reset_dates=suspension.get("severeResetDates"),
                price_reset_dates=suspension.get("priceResetDates"),
            )
            limit = float(board_rule.limit_price_ratio or 10.0)
            # 规则逐项判定。10 日同向、10 日偏离和 30 日偏离是独立条件；
            # 任一条件触发不能屏蔽同股的其他规则卡。公告监管事实只通过
            # _rule_vectors_for_stock 的正式重置证据改变计算基线。
            # 普通短窗口卡只对已进入 10 日或 30 日监管期的股票开放。
            stock_keys = {str(stock.get("symbol") or ""), ts_code.split(".")[0]}
            severe_monitored = bool(stock_keys & monitored_codes.get("__severe_monitor__", set()))
            rules = [
                ("same_direction_10d", 3, board_rule.severe_same_direction_count, "count", board_rule.ordinary_deviation),
                ("severe_10d", 10, board_rule.severe_10d_threshold.up, "deviation", board_rule.severe_10d_threshold.up),
                ("severe_30d", 30, board_rule.severe_30d_threshold.up, "deviation", board_rule.severe_30d_threshold.up),
            ]
            if severe_monitored or "ordinary_3d" in candidate_rule_keys:
                rules.insert(0, ("ordinary_3d", 3, board_rule.ordinary_deviation, "deviation", board_rule.ordinary_deviation))
            if candidate_keys is not None and not include_close_candidates:
                rules = [option for option in rules if option[0] in candidate_rule_keys]
            rule_options: List[Dict[str, Any]] = []
            for rule_key, rule_window, threshold, kind, target in rules:
                if kind == "count":
                    count = int(metrics.get("up", 0) or 0)
                    facts_quality = suspension.get("ruleFactsQuality") or {}
                    if metrics.get("unresolved_same_direction_events") or facts_quality.get("status") in {"partial", "unavailable", "not_configured", "pending_verification"}:
                        stats["excludedByDataQuality"] += 1
                        continue
                    triggered = count >= threshold
                    if scope == "next_day" and triggered:
                        continue
                    distance = self._required_up_percent(
                        stock_vector, index_vector, 3, target, forecast_scope=scope, rule_window=3,
                        **self._prediction_reset_arguments(suspension, 3, target_trade_date or (stock_as_of if scope == "today" else "")),
                    )
                    if not triggered:
                        # An official event is never manufactured by projection.
                        # Only one possible NEW ordinary event may be forecast.
                        end_date = self._date_key(target_trade_date) or stock_as_of
                        if scope == "next_day" and end_date > stock_as_of:
                            projected = self._vector_metrics(
                                stock_vector + [{"date": end_date, "return": 0.0}],
                                index_vector + [{"date": end_date, "return": 0.0}], board_rule,
                                ordinary_reset_dates=suspension.get("ordinaryResetDates"),
                                severe_reset_dates=suspension.get("severeResetDates"),
                                severe_reset_date=suspension.get("severeResetDate", ""),
                                ordinary_events=suspension.get("ordinaryEvents"),
                                price_reset_dates=suspension.get("priceResetDates"),
                            )
                            count = int(projected.get("up", 0) or 0)
                        confirmed_today = any(self._date_key(e.get("endDate")) == end_date for e in metrics.get("same_direction_events", []))
                        if count + (0 if confirmed_today else 1) < threshold or distance is None or distance > limit:
                            continue
                    rule_options.append({"ruleKey": rule_key, "ruleWindow": 3, "actualWindow": 10,
                        "deviation": count, "threshold": threshold, "distance": 0.0 if triggered else distance,
                        "kind": kind, "triggered": triggered})
                    continue
                deviation = metrics["deviations"].get(rule_window)
                actual_window = metrics.get("window_lengths", {}).get(rule_window)
                # Candidate identity is only a seed for the target-day
                # recalculation. It must not keep a stale, no-longer-risky
                # card alive after the target close. A non-positive deviation
                # has no upward prediction candidate regardless of whether
                # the rule appeared in the prior published pool.
                if deviation is None or actual_window is None or deviation <= 0:
                    stats["excludedByDataQuality"] += 1
                    continue
                distance = self._required_up_percent(
                    stock_vector,
                    index_vector,
                    actual_window,
                    target,
                    forecast_scope=scope,
                    rule_window=rule_window,
                    **self._prediction_reset_arguments(suspension, rule_window, target_trade_date or (stock_as_of if scope == "today" else "")),
                )
                if distance is None:
                    stats["excludedByDataQuality"] += 1
                    continue
                triggered = deviation >= threshold
                # A 10-day severe trigger at today's close enters the monitoring
                # state from the next session, so do not repeat the already
                # triggered +100% rule as a next-day prediction. The independent
                # 30-day rule remains eligible.
                if scope == "next_day" and rule_key == "severe_10d" and triggered:
                    stats["excludedByTriggered"] += 1
                    continue
                # An untriggered card is shown only when its target-day
                # boundary is reachable within the board's one-day limit.
                # Previously retained candidates must obey the same rule;
                # otherwise a card such as +10.85% on a main-board stock
                # (whose limit is +10%) remained in today's prediction.
                if not triggered and distance > limit:
                    stats["excludedByLimit"] += 1
                    continue
                rule_options.append({"ruleKey": rule_key, "ruleWindow": rule_window, "actualWindow": actual_window, "deviation": deviation, "threshold": threshold, "distance": distance, "kind": kind, "triggered": triggered})

            for option in rule_options:
                triggered = bool(option["triggered"])
                kind = option["kind"]
                deviation = option.get("deviation")
                deviation_label = (f"10日 +{int(deviation)}次" if kind == "count" else f"{option['actualWindow']}日 {_pct(deviation)}")
                # 展示目标日相对前收盘的涨跌幅边界，保留负值；是否已经
                # 触发仍由实际偏离/公告计数决定，不由边界的正负推断。
                if kind == "count":
                    rule_text = f"连续10个交易日内出现{int(option['threshold'])}次同向普通异动"
                elif option["ruleKey"] == "ordinary_3d":
                    rule_text = f"连续3个交易日内收盘价涨幅偏离值累计达到 +{option['threshold']:.0f}%"
                elif option["ruleKey"] == "severe_30d":
                    rule_text = f"连续30个交易日内收盘价涨幅偏离值累计达到 +{option['threshold']:.0f}%"
                else:
                    rule_text = f"连续10个交易日内收盘价涨幅偏离值累计达到 +{option['threshold']:.0f}%"
                candidate = {
                    **stock,
                    "predictionKey": f"{ts_code}-{option['ruleKey']}-{str(calc.get('as_of_trade_date') or '')}",
                    "ruleKey": option["ruleKey"],
                    "predictionWindow": option["ruleWindow"],
                    "scope": "当日" if scope == "today" else "次日",
                    "targetTradeDate": "",
                    "currentPrice": f"{float(calc.get('latest_close')):.2f}" if calc.get("latest_close") is not None else "--",
                    "change": _pct(stock_vector[-1].get("return") if stock_vector else None),
                    "changeSource": str(calc.get("data_stage") or "formal"),
                    "deviation": deviation_label,
                    "deviationLabel": deviation_label,
                    "deviationPercent": float(deviation),
                    "deviationWindow": option["actualWindow"],
                    **self._prediction_trigger_fields(option["distance"]),
                    "rule": rule_text,
                    "tradeDate": str(calc.get("as_of_trade_date") or ""),
                    "quoteUpdatedAt": self._format_prediction_datetime(calc.get("quote_updated_at")) or (
                        f"{str(calc.get('as_of_trade_date') or '')[:4]}-{str(calc.get('as_of_trade_date') or '')[4:6]}-{str(calc.get('as_of_trade_date') or '')[6:]} 15:00"
                        if str(calc.get("as_of_trade_date") or "") else ""
                    ),
                    "suspensionResetDate": suspension.get("resetDate", ""),
                    "ruleResetDate": suspension.get("ruleResetDate", ""),
                    "ruleResetWindow": suspension.get("ruleResetWindow"),
                    "ruleResetScope": suspension.get("ruleResetScope", ""),
                    "ordinaryResetDates": suspension.get("ordinaryResetDates", []),
                    "ordinaryEvents": suspension.get("ordinaryEvents", []),
                    "severeResetDate": suspension.get("severeResetDate", ""),
                    "severeResetDates": suspension.get("severeResetDates", []),
                    "priceResetDates": suspension.get("priceResetDates", []),
                    "triggered": triggered,
                    "alertText": "已触发" if triggered else "",
                    "cardTone": "triggered" if triggered else "",
                    "_stockVector": stock_vector,
                    "_indexVector": index_vector,
                    "_indexCode": index_code,
                    "_indexLatestClose": index.get("latest_close"),
                    "_deviation": deviation,
                    "_window": option["actualWindow"],
                    "_rule_window": option["ruleWindow"],
                    "_threshold": option["threshold"],
                    "_trigger_kind": kind,
                }
                candidates.append(candidate)

        if use_realtime and candidates:
            codes = []
            for item in candidates:
                codes.extend((item["ts_code"], item["_indexCode"]))
            earliest_days = {key: self._vector_latest_date(vector) for item in candidates for key, vector in (
                (item["ts_code"], item["_stockVector"]), (item["_indexCode"], item["_indexVector"]))}
            quotes = self._fetch_realtime_many(codes, earliest_days)
            updated: List[Dict[str, Any]] = []
            for item in candidates:
                quote = quotes.get(item["ts_code"].upper())
                index_quote = quotes.get(item["_indexCode"].upper())
                if self._quotes_share_snapshot(quote, index_quote):
                    stock_vector = self._apply_quote_to_vector(item["_stockVector"], item.get("currentPrice"), quote)
                    index_vector = self._apply_quote_to_vector(item["_indexVector"], item.get("_indexLatestClose"), index_quote)
                    threshold = float(item["_threshold"])
                    rule_window = int(item.get("_rule_window", item["_window"]))
                    reset_date = str(item.get("ruleResetDate") or "")
                    reset_window = item.get("ruleResetWindow")
                    metric = self._vector_metrics(
                        stock_vector, index_vector, BOARD_RULES[BOARD_BY_MARKET.get(item.get("board"), Board.MAIN)],
                        ordinary_reset_dates=item.get("ordinaryResetDates"),
                        severe_reset_date=item.get("severeResetDate", ""),
                        ordinary_events=item.get("ordinaryEvents"),
                        severe_reset_dates=item.get("severeResetDates"),
                        price_reset_dates=item.get("priceResetDates"),
                    )
                    is_count = item.get("_trigger_kind") == "count"
                    deviation = metric.get("up") if is_count else metric["deviations"].get(rule_window)
                    actual_window = metric["window_lengths"].get(rule_window)
                    if deviation is not None:
                        item["_deviation"] = deviation
                        item["_window"] = actual_window if actual_window is not None else item["_window"]
                        item["deviationWindow"] = item["_window"]
                        item["deviation"] = f"{item['_window']}日 {_pct(deviation)}" if item["_window"] else f"{rule_window}日 {_pct(deviation)}（重置）"
                        item["deviationLabel"] = item["deviation"]
                        item["deviationPercent"] = float(deviation)
                        item["triggered"] = deviation >= threshold
                        if is_count:
                            item["deviation"] = item["deviationLabel"] = f"10日 +{int(deviation)}次"
                        distance = self._required_up_percent(
                            stock_vector,
                            index_vector,
                            actual_window or item["_window"],
                            BOARD_RULES[BOARD_BY_MARKET.get(item.get("board"), Board.MAIN)].ordinary_deviation if is_count else threshold,
                            forecast_scope=scope,
                            rule_window=rule_window,
                            **self._prediction_reset_arguments(item, rule_window, self._vector_latest_date(stock_vector) if scope == "today" else ""),
                        )
                        item.update(self._prediction_trigger_fields(distance))
                    if deviation is not None:
                        item["alertText"] = "已触发" if item["triggered"] else ""
                        item["cardTone"] = "triggered" if item["triggered"] else ""
                if quote:
                    item["change"] = _pct(quote.get("pctChg"))
                    item["changeSource"] = "realtime"
                    item["quoteUpdatedAt"] = quote.get("updatedAt", "")
                    item["quoteSource"] = quote.get("source", "腾讯行情")
                updated.append(item)
            candidates = updated
        for item in candidates:
            for key in ("_stockVector", "_indexVector", "_indexCode", "_indexLatestClose", "_deviation", "_window", "_rule_window", "_threshold", "_trigger_kind"):
                item.pop(key, None)
            item.pop("currentPrice", None)
        return self._sort_prediction_items(candidates)

    def _compute_prediction_from_daily(self, scope: str) -> List[Dict[str, Any]]:
        """初始化数据集前的兼容回退；仅作为冷启动临时路径。"""

        latest = self.client.latest_trade_date()
        latest_day = datetime.strptime(latest, "%Y%m%d")
        start = (latest_day - timedelta(days=70)).strftime("%Y%m%d")
        stocks = self._stock_rows()
        # Tushare daily 支持 trade_date 全市场查询；按日期拉取并按股票聚合。
        trade_dates = self.client.trade_cal(start, latest)
        # 30 日规则只需要最近 31 个交易日，减少一次全市场日线请求。
        open_dates = [str(item["cal_date"]) for item in trade_dates.to_dict("records") if int(item["is_open"]) == 1][-31:]
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for trade_date in open_dates:
            frame = self.client.daily(trade_date=trade_date)
            for row in frame.to_dict("records"):
                grouped.setdefault(str(row.get("ts_code")), []).append(row)
        stock_index = {item["ts_code"]: item for item in stocks}
        result: List[Dict[str, Any]] = []
        for ts_code, rows in grouped.items():
            stock = stock_index.get(ts_code)
            if not stock or not rows:
                continue
            board = BOARD_BY_MARKET.get(stock["board"], Board.MAIN)
            index_code = _index_code_for_stock(stock)
            index_frame = self._index_daily(index_code, start, latest)
            stock_bars = self._bars(type("Frame", (), {"empty": not rows, "to_dict": lambda self, _=None: rows})(), ts_code)
            index_bars = self._bars(index_frame, index_code)
            index_by_date = {bar.trade_date: bar for bar in index_bars}
            aligned = [(bar, index_by_date[bar.trade_date]) for bar in stock_bars if bar.trade_date in index_by_date]
            if len(aligned) < 4:
                continue
            stock_bars = [pair[0] for pair in aligned]
            index_bars = [pair[1] for pair in aligned]
            window = 3
            if len(stock_bars) >= 31 and board in (Board.MAIN, Board.CHINEXT, Board.STAR, Board.BSE):
                window = 30 if scope == "next_day" else 10
            elif len(stock_bars) >= 11:
                window = 10
            elif len(stock_bars) >= 4:
                window = 3
            deviation = calculate_deviation(stock_bars, index_bars, window).deviation
            threshold = BOARD_BY_MARKET.get(stock["board"], Board.MAIN)
            board_rule = BOARD_RULES[threshold]
            if window == 30:
                target_up = board_rule.severe_30d_threshold.up
                target_down = board_rule.severe_30d_threshold.down
            elif window == 10:
                target_up = board_rule.severe_10d_threshold.up
                target_down = board_rule.severe_10d_threshold.down
            else:
                target_up = board_rule.ordinary_deviation
                target_down = -board_rule.ordinary_deviation
            # 预测只保留上涨方向，并按板块单日涨幅上限过滤；旧的固定
            # 20% 放宽会让主板不可能在下一交易日触线的股票进入列表。
            if deviation <= 0:
                continue
            target = target_up
            distance = max(0.0, target - deviation)
            if scope == "today":
                if deviation < target_up and distance > float(board_rule.limit_price_ratio or 10.0):
                    continue
            elif not (0 < distance <= float(board_rule.limit_price_ratio or 10.0)):
                continue
            last = sorted(rows, key=lambda item: str(item["trade_date"]))[-1]
            result.append({
                **stock,
                "scope": "当日" if scope == "today" else "次日",
                "currentPrice": f"{float(last.get('close')):.2f}" if last.get("close") is not None else "--",
                "change": _pct(last.get("pct_chg")),
                "trigger": f"{window}日偏离达到 +{target_up:.2f}%",
                "deviation": f"{window}日 {_pct(deviation)}",
                "deviationLabel": f"{window}日 {_pct(deviation)}",
                "triggerCondition": f"{window}日偏离达到 +{target_up:.2f}%",
                "triggerValue": f"+{target_up:.2f}%",
                "rule": f"连续{window}个交易日内偏离值达到 +{target_up:.0f}%",
                "tradeDate": latest,
                "triggered": bool(deviation >= target_up),
                "alertText": "⚠️已触发" if deviation >= target_up else "",
                "cardTone": "triggered" if deviation >= target_up else "",
            })
        if self._prediction_state()["phase"] == "intraday":
            quotes = self._fetch_realtime_many((item["ts_code"] for item in result),
                                               {item["ts_code"]: latest for item in result})
            for item in result:
                quote = quotes.get(item["ts_code"])
                if quote:
                    item["currentPrice"] = f"{float(quote.get('current')):.2f}"
                    item["change"] = _pct(quote["pctChg"])
                    item["quoteUpdatedAt"] = quote.get("updatedAt", "")
                    item["quoteSource"] = quote.get("source", "腾讯行情")
        result.sort(key=lambda item: abs(float(item["deviation"].split()[-1].replace("日", "").replace("%", ""))) if item.get("deviation") else 999, reverse=True)
        output = result
        # 更新时间以扫描完成为准，避免把后台计算耗时误算进快照年龄。
        self._prediction_cache[scope] = (self._now(), output)
        self._prediction_trade_date[scope] = latest
        return output

    def _detail_realtime_allowed(self) -> bool:
        # Quote retrieval is independent of the market calendar. The provider
        # supplies its actual latest timestamp, including outside sessions.
        return True

    def _prediction_state(self) -> Dict[str, Any]:
        """按上海交易日和时钟决定预测页的显示状态。

        00:00-09:00 属于盘前；09:00-09:14 等待当日数据集切换；
        09:15-15:00 允许用户刷新实时行情；15:00 后等待后台初态/正式数据。
        """

        now = self._now()
        today = now.date()
        calendar = self.client.trade_cal(
            (today - timedelta(days=10)).strftime("%Y%m%d"),
            (today + timedelta(days=15)).strftime("%Y%m%d"),
        )
        opened = sorted(str(row["cal_date"]) for row in calendar.to_dict("records") if int(row.get("is_open", 0)) == 1)
        today_value = today.strftime("%Y%m%d")
        is_trade_day = today_value in opened
        # 非交易日把“当前 T”定义为下一交易日，避免周末/节假日把
        # 周一错误地展示成“次日”或复用周五之后的旧日期。
        target_trade_date = today_value if is_trade_day else min((item for item in opened if item > today_value), default="")
        previous = max((item for item in opened if item < target_trade_date), default=self.client.latest_trade_date())
        following = min((item for item in opened if item > target_trade_date), default="")
        if not is_trade_day:
            phase = "rest_day"
        elif now.hour < 9:
            phase = "pre_open"
        elif now.hour == 9 and now.minute < 15:
            phase = "dataset_open_pending"
        elif now.hour < 15:
            phase = "intraday"
        else:
            # 交易日历只说明今天应当交易；是否已经入盘必须看计算数据集
            # 的真实 as_of_trade_date，不能用 calendar 的日期代替。
            phase = "post_close_confirmed" if self._confirmed_market_trade_date() == today_value else "post_close_pending"
        # tradeDate 是当前业务基准日 D；休市时回到最近完成交易日。
        # targetTradeDate 是当前预测目标日，休市时指向下一交易日 N。
        state = {
            "tradeDate": previous if not is_trade_day else target_trade_date,
            "targetTradeDate": target_trade_date,
            "previousTradeDate": previous,
            "nextTradeDate": following,
            "phase": phase,
            # 09:00 切换前继续保留上一交易日收盘的 today（包括已触发卡）；
            # 09:00 后上一轮 next_day 才成为当前 today。
            "todaySourceScope": "next_day" if phase in ("dataset_open_pending", "intraday") else "today",
            "realtimeRefreshAllowed": True,
        }
        self._prediction_state_cache = (now, state)
        return state

    @staticmethod
    def _next_day_dataset_available(
        phase: str,
        state: Dict[str, Any],
        dataset_date: str,
        has_dataset: bool,
        data_stage: str = "formal",
    ) -> bool:
        """判断次日页是否可见，不把“有数据”与“当前阶段”混为一谈。

        下一交易日 09:00 前展示已生成的下一个交易日数据集；09:00
        切换后该数据集成为 today，交易时间内不显示尚未生成的新次日集。
        收盘待确认期间若已有下一交易日初态数据则开放；正式收盘确认后
        必须使用下一交易日正式数据集。
        """

        if not has_dataset or not dataset_date:
            return False
        if phase in ("rest_day", "pre_open"):
            return data_stage in ("initial", "formal") and dataset_date == str(state.get("targetTradeDate") or "")
        if phase in ("dataset_open_pending", "intraday"):
            return False
        if phase == "post_close_pending":
            return data_stage == "initial" and dataset_date == str(state.get("nextTradeDate") or "")
        if phase == "post_close_confirmed":
            return data_stage == "formal" and dataset_date == str(state.get("nextTradeDate") or "")
        return False

    def _confirmed_market_trade_date(self) -> str:
        """返回已经落入基础数据集的最近交易日，不把日历日期当收盘日期。"""

        if self._calc_repository.available:
            try:
                dates = []
                for item in (self._calc_repository.all_calculations() or {}).values():
                    value = str(item.get("as_of_trade_date") or "")
                    if value and str(item.get("data_stage") or "formal") == "formal":
                        dates.append(value)
                for item in (self._calc_repository.all_indexes() or {}).values():
                    value = str(item.get("as_of_trade_date") or "")
                    if value and str(item.get("data_stage") or "formal") == "formal":
                        dates.append(value)
                if dates:
                    return max(dates)
                # 只有初态数据时不能把 T 误报为 Tushare 已入盘。
                if self._calc_repository.all_calculations():
                    return ""
            except Exception as exc:  # noqa: BLE001 - 失败时保留 Tushare 兼容路径
                self._market_update_error = f"行情确认日期读取失败：{exc}"
        return self.client.latest_trade_date()

    @staticmethod
    def _format_prediction_datetime(value: Any) -> str:
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=SHANGHAI_TZ)
            return value.astimezone(SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M")
        text = str(value or "")
        return text[:16].replace("T", " ") if text else ""

    @staticmethod
    def _parse_prediction_datetime(value: Any) -> Optional[datetime]:
        if not value:
            return None
        if isinstance(value, datetime):
            parsed = value
        else:
            try:
                parsed = datetime.fromisoformat(str(value).replace("T", " "))
            except ValueError:
                return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=SHANGHAI_TZ)
        return parsed.astimezone(SHANGHAI_TZ)

    @staticmethod
    def _normalize_prediction_item(item: Dict[str, Any]) -> Dict[str, Any]:
        """只补齐旧数据缺失的安全默认值，不改写触发条件。"""

        normalized = dict(item or {})
        if normalized.get("deviationLabel") is None and normalized.get("deviation"):
            normalized["deviationLabel"] = normalized.get("deviation")
        normalized.setdefault("triggerValue", "--")
        normalized.setdefault("triggerCondition", normalized.get("trigger", ""))
        normalized.setdefault("alertText", "已触发" if normalized.get("triggered") else "")
        normalized.setdefault("cardTone", "triggered" if normalized.get("triggered") else "")
        return normalized

    @classmethod
    def _normalize_prediction_items(cls, items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [cls._normalize_prediction_item(item) for item in (items or [])]

    @staticmethod
    def _merge_prediction_items(primary: Iterable[Dict[str, Any]], secondary: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """合并同一展示日的已触发卡和临界卡，按窗口键去重。"""
        merged: Dict[str, Dict[str, Any]] = {}
        for item in list(primary or []) + list(secondary or []):
            item = MarketService._normalize_prediction_item(item)
            key = item.get("predictionKey") or f"{item.get('ts_code', '')}-{item.get('ruleKey', item.get('predictionWindow', ''))}-{item.get('targetTradeDate', '')}"
            if key not in merged:
                merged[key] = item
        return list(merged.values())

    @staticmethod
    def _age_seconds(value: Any) -> Optional[int]:
        """把持久化更新时间转成健康检查可读的数据年龄。"""

        if not value:
            return None
        if isinstance(value, datetime):
            parsed = value if value.tzinfo else value.replace(tzinfo=SHANGHAI_TZ)
        else:
            text = str(value).strip().replace("T", " ")
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError:
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=SHANGHAI_TZ)
        return max(0, int((datetime.now(SHANGHAI_TZ) - parsed.astimezone(SHANGHAI_TZ)).total_seconds()))

    def prediction_health(self, today_is_trade_day: Optional[bool] = None) -> Dict[str, Any]:
        """返回两个预测数据集的更新时间、年龄和错误状态。"""

        # 健康检查必须观察公开预测接口实际使用的数据集。盘中 today
        # 复用上一交易日生成的 next_day 候选集；直接读取 scope=today
        # 的旧记录会把合法的盘中状态误报为过期。
        state: Optional[Dict[str, Any]] = None
        if today_is_trade_day is not None:
            try:
                state = self._prediction_state()
            except Exception:
                state = None
        result: Dict[str, Any] = {}
        for scope in ("today", "next_day"):
            effective_scope = scope
            lookup_date = ""
            if state:
                effective_scope = state["todaySourceScope"] if scope == "today" else "next_day"
                lookup_date = str(state.get("targetTradeDate") or "")
                if scope == "next_day" and state.get("phase") in ("post_close_pending", "post_close_confirmed"):
                    lookup_date = str(state.get("nextTradeDate") or "")
                if effective_scope == "today" and state.get("phase") in ("rest_day", "pre_open"):
                    lookup_date = str(state.get("previousTradeDate") or lookup_date)
            record: Optional[Dict[str, Any]] = None
            job: Optional[Dict[str, Any]] = None
            if self._calc_repository.available:
                try:
                    record = self._prediction_record(effective_scope, lookup_date)
                    status_reader = getattr(self._calc_repository, "prediction_job_status", None)
                    if status_reader:
                        job = status_reader(effective_scope)
                except Exception as exc:  # noqa: BLE001 - 健康接口不能影响业务接口
                    result[scope] = {"available": False, "error": str(exc)[:160]}
                    continue
            cached = self._prediction_cache.get(effective_scope)
            updated = (record or {}).get("updated_at") or (cached[0] if cached else None)
            items = (record or {}).get("items")
            if items is None and cached:
                items = cached[1]
            version_mismatch = bool(
                record
                and str(record.get("rule_version") or "") != PREDICTION_RULE_VERSION
            )
            phase_available = not (state and scope == "next_day" and state.get("phase") in ("dataset_open_pending", "intraday"))
            if not phase_available or version_mismatch:
                items = []
            age_seconds = self._age_seconds(updated)
            phase = str((state or {}).get("phase") or "")
            realtime_phase = phase in ("dataset_open_pending", "intraday")
            # 盘中使用上一份已确认收盘集作为实时刷新基线，这是预期状态；
            # 次日预测在交易时段按产品规则暂不开放，也不应被标成过期故障。
            expected_phase_state = realtime_phase and (scope == "today" or scope == "next_day")
            result[scope] = {
                "available": bool(record or cached) and phase_available,
                "phaseAvailable": phase_available,
                "tradeDate": str((record or {}).get("base_trade_date") or (record or {}).get("trade_date") or self._prediction_trade_date.get(effective_scope, "")),
                "targetTradeDate": str((record or {}).get("target_trade_date") or ""),
                "updatedAt": self._format_prediction_datetime(updated),
                "ageSeconds": age_seconds,
                # 节假日允许沿用最近成功数据，不把自然日年龄误报成故障。
                "stale": bool(not expected_phase_state and (age_seconds is None or (age_seconds > 36 * 3600 and today_is_trade_day is not False))),
                "effectiveScope": effective_scope,
                "phase": phase,
                "itemCount": len(items or []),
                "datasetQuoteUpdatedAt": self._format_prediction_datetime((record or {}).get("dataset_quote_updated_at")),
                "datasetQuoteComplete": bool((record or {}).get("dataset_quote_complete", False)),
                "exclusionStats": (record or {}).get("exclusion_stats") or self._prediction_generation_stats.get(effective_scope, {}),
                "status": str(
                    "not_available_in_phase" if not phase_available else
                    "rule_version_mismatch" if version_mismatch else
                    "failed" if (job or {}).get("status") == "failed" else
                    (record or {}).get("status") or ("ready" if record else "missing")
                ),
                "dataStage": str((record or {}).get("data_stage") or "formal"),
                "dataQuality": str((record or {}).get("data_quality") or "confirmed"),
                "ruleVersion": str((record or {}).get("rule_version") or PREDICTION_RULE_VERSION),
                "lastError": str(
                    (job or {}).get("last_error")
                    or (record or {}).get("last_error")
                    or self._prediction_last_error.get(effective_scope, "")
                )[:160],
            }
        return result

    def predictions(self, scope: str, force: bool = False) -> Dict[str, Any]:
        if scope not in ("today", "next_day"):
            raise ValueError("scope 必须是 today 或 next_day")
        now = self._now()
        state = self._prediction_state()
        source_scope = state["todaySourceScope"] if scope == "today" else "next_day"
        lookup_date = str(state.get("targetTradeDate") or "")
        if scope == "next_day" and state["phase"] in ("post_close_pending", "post_close_confirmed"):
            lookup_date = str(state.get("nextTradeDate") or "")
        if source_scope == "today" and state.get("phase") in ("rest_day", "pre_open"):
            lookup_date = str(state.get("previousTradeDate") or lookup_date)
        persistent = None
        prediction_job: Optional[Dict[str, Any]] = None
        if self._calc_repository.available:
            try:
                persistent = self._prediction_record(source_scope, lookup_date)
                status_reader = getattr(self._calc_repository, "prediction_job_status", None)
                if status_reader:
                    prediction_job = status_reader(source_scope)
            except Exception as exc:
                self._prediction_last_error[source_scope] = str(exc)
        if persistent:
            updated = persistent.get("updated_at")
            updated_dt = updated.replace(tzinfo=SHANGHAI_TZ) if isinstance(updated, datetime) and updated.tzinfo is None else updated
            persistent_rule_mismatch = str(persistent.get("rule_version") or "") != PREDICTION_RULE_VERSION
            if isinstance(updated_dt, datetime) and persistent.get("status") != "failed" and not persistent_rule_mismatch:
                self._prediction_cache[source_scope] = (updated_dt, persistent.get("items") or [])
            self._prediction_trade_date[source_scope] = str(persistent.get("target_trade_date") or persistent.get("trade_date") or "")
            if persistent.get("last_error"):
                self._prediction_last_error[source_scope] = str(persistent.get("last_error"))
        dataset_date = str((persistent or {}).get("target_trade_date") or self._prediction_trade_date.get(source_scope, ""))
        # 接口顶层日期必须对应本次实际展示的数据集。休息日/盘前的 today
        # 展示上一交易日，不能把阶段状态里的下一交易日误报给前端。
        display_target_date = dataset_date or lookup_date
        cached = self._prediction_cache.get(source_scope)
        # GET 只读已生成的数据集；盘中实时结果由 POST refresh 直接返回，不进入缓存或数据库。
        dataset_rule_mismatch = bool(
            persistent
            and str(persistent.get("rule_version") or "") != PREDICTION_RULE_VERSION
        )
        items = list(cached[1] if cached and not dataset_rule_mismatch else [])
        target_date = str(state.get("targetTradeDate") or "")
        dataset_matches_target = dataset_date == target_date
        next_data_stage = str((persistent or {}).get("data_stage") or "formal")
        next_record = persistent if scope == "next_day" else None
        next_dataset_date = lookup_date if scope == "next_day" else str(state.get("targetTradeDate") or "")
        if scope != "next_day" and state["phase"] in ("post_close_pending", "post_close_confirmed"):
            next_dataset_date = str(state.get("nextTradeDate") or "")
        if scope != "next_day" and self._calc_repository.available and next_dataset_date:
            try:
                next_record = self._prediction_record("next_day", next_dataset_date)
            except Exception as exc:
                self._prediction_last_error["next_day"] = str(exc)
        next_trade_available = bool(
            next_record
            and self._next_day_dataset_available(
                state["phase"], state,
                str(next_record.get("target_trade_date") or ""),
                True,
                str(next_record.get("data_stage") or "formal"),
            )
        )
        if scope == "next_day" and not next_trade_available:
            items = []
        if dataset_rule_mismatch:
            items = []
        if scope == "today" and source_scope == "next_day" and not dataset_matches_target:
            items = []
        # 普通/同向卡只有在股票仍处于 10 日或 30 日重点监控期时才展示。
        monitored_codes = self._monitored_rule_codes(display_target_date)
        items = [item for item in items if self._prediction_item_allowed(item, monitored_codes, scope)]
        items = [item for item in items if "list_date" not in item or self._listing_applicability(
            item, display_target_date
        ).get("applicable") is True]
        items = self._sort_prediction_items(self._normalize_prediction_items(items))
        # 交易时段 today 允许复用上一交易日的 next_day 候选池；对外展示范围
        # 仍必须是“当日”，不能把底层数据集名称泄漏到卡片字段。
        if scope == "today" and source_scope == "next_day":
            for item in items:
                item["scope"] = "当日"
        refreshing = False
        dataset_updated = self._format_prediction_datetime((persistent or {}).get("dataset_quote_updated_at")) or self._format_prediction_datetime((persistent or {}).get("updated_at") or (cached[0] if cached else None))
        has_realtime = False
        stored_stage = str((persistent or {}).get("data_stage") or "formal")
        quality = str((persistent or {}).get("data_quality") or ("provisional" if stored_stage == "initial" else "confirmed"))
        job_failed = str((prediction_job or {}).get("status") or "") == "failed"
        dataset_status = (
            "rule_version_mismatch" if dataset_rule_mismatch else
            "failed" if job_failed else
            str((persistent or {}).get("status") or ("ready" if persistent else "missing"))
        )
        dataset_error = str(
            (prediction_job or {}).get("last_error")
            or (persistent or {}).get("last_error")
            or self._prediction_last_error.get(source_scope, "")
        )
        dataset_incomplete = bool(persistent and (persistent.get("status") == "incomplete" or not persistent.get("dataset_quote_complete", True)))
        if dataset_incomplete:
            items = []
        return {
            "scope": scope,
            "items": items,
            "tradeDate": str((persistent or {}).get("base_trade_date") or (persistent or {}).get("trade_date") or self._prediction_trade_date.get(source_scope, "")),
            "baseTradeDate": str((persistent or {}).get("base_trade_date") or (persistent or {}).get("trade_date") or ""),
            "targetTradeDate": display_target_date,
            "previousTradeDate": state["previousTradeDate"],
            "nextTradeDate": state["nextTradeDate"],
            "phase": state["phase"],
            "todaySourceScope": state["todaySourceScope"],
            "realtimeRefreshAllowed": state["realtimeRefreshAllowed"],
            "nextDayAvailable": next_trade_available,
            "nextDayReason": (
                "交易时间内暂不开放次日预测" if state["phase"] in ("intraday", "dataset_open_pending") else
                "等待当日初态数据" if state["phase"] == "post_close_pending" else
                "次日预测数据暂不可用"
            ) if not next_trade_available else "",
            "quoteUpdatedAt": dataset_updated,
            "datasetQuoteUpdatedAt": self._format_prediction_datetime((persistent or {}).get("dataset_quote_updated_at")) or dataset_updated,
            "datasetQuoteComplete": bool((persistent or {}).get("dataset_quote_complete", True)),
            "exclusionStats": (persistent or {}).get("exclusion_stats") or self._prediction_generation_stats.get(source_scope, {}),
            # 任务失败时保留上一份 items，但明确告诉前端更新时间位置显示不可用。
            "dataUnavailable": bool(dataset_rule_mismatch or job_failed or (persistent or {}).get("status") in {"failed", "incomplete"} or dataset_incomplete or ((persistent is None) and not items)),
            "datasetStatus": dataset_status,
            "updatedAt": dataset_updated,
            "dataStage": stored_stage,
            "refreshStatus": "not_allowed",
            "refreshing": refreshing,
            "error": dataset_error,
            "dataQuality": {
                "source": "腾讯/新浪/东方财富" if has_realtime else ("Tushare" if stored_stage == "formal" else "腾讯/新浪/东方财富"),
                "intraday": False,
                "quality": quality,
                "stage": stored_stage,
                "complete": bool((persistent or {}).get("dataset_quote_complete", True)),
                # 质量字段保留给监控和兼容调用方；预测页不展示实时行情延迟提示。
                "message": "初态数据，待 Tushare 正式数据确认" if stored_stage == "initial" else "基于最近已确认收盘数据",
            },
        }

    def _refresh_existing_prediction_scope(self, source_scope: str, forecast_scope: str = "") -> List[Dict[str, Any]]:
        """只刷新已有预测池，不重新扫描全市场，也不保存盘中结果。"""
        forecast_scope = forecast_scope or source_scope
        persistent = self._calc_repository.get_prediction(source_scope) if self._calc_repository.available else None
        base_items = list(self._merge_prediction_items(
            (persistent or {}).get("items") or [],
            self._prediction_cache.get(source_scope, (self._now(), []))[1],
        ))
        # 旧数据集可能残留短窗口卡；只有当前仍在严重异动监管期才放行。
        target = str((persistent or {}).get("target_trade_date") or "")
        base_items = [item for item in base_items if self._prediction_item_allowed(item, self._monitored_rule_codes(target), forecast_scope)]
        base_items = [item for item in base_items if "list_date" not in item or self._listing_applicability(
            item, target or item.get("targetTradeDate", "")
        ).get("applicable") is True]
        if not base_items:
            return []
        calculations = self._calc_repository.all_calculations() if self._calc_repository.available else {}
        indexes = self._calc_repository.all_indexes() if self._calc_repository.available else {}
        stocks = {item["ts_code"]: item for item in self._stock_rows()}
        codes: List[str] = []
        for item in base_items:
            stock = stocks.get(item.get("ts_code"))
            if stock:
                codes.extend((item["ts_code"], _index_code_for_stock(stock)))
        earliest_days = {code: row.get("as_of_trade_date") for code in codes
                         if (row := (calculations or {}).get(code) or (indexes or {}).get(code))}
        quotes = self._fetch_realtime_many(codes, earliest_days)
        output: List[Dict[str, Any]] = []
        for original in base_items:
            item = dict(original)
            stock = stocks.get(item.get("ts_code"))
            calc = (calculations or {}).get(item.get("ts_code"))
            index_code = _index_code_for_stock(stock) if stock else ""
            index = (indexes or {}).get(index_code)
            quote = quotes.get(str(item.get("ts_code") or "").upper())
            index_quote = quotes.get(index_code.upper()) if index_code else None
            quote = quote if self._usable_latest_quote(quote, str((calc or {}).get("as_of_trade_date") or "")) else None
            index_quote = index_quote if self._usable_latest_quote(index_quote, str((index or {}).get("as_of_trade_date") or "")) else None
            paired_quote = self._quotes_share_snapshot(quote, index_quote)
            item["quoteAvailable"] = bool(quote)
            item["calculationQuoteAvailable"] = bool(paired_quote and calc and index)
            if quote:
                item["currentPrice"] = f"{float(quote.get('current')):.2f}"
                item["change"] = _pct(quote.get("pctChg"))
                item["changeSource"] = "realtime"
                item["quoteUpdatedAt"] = quote.get("updatedAt", "")
                item["quoteSource"] = quote.get("source", "腾讯行情")
            # 只有股票和对应指数同时成功，才临时修正偏离值，避免混合时点。
            # Refresh display prices at any time, but never turn Friday's
            # quote into Monday's return or recompute next-day thresholds as
            # if that future trading day had already happened.
            quote_matches_target = self._date_key(self._quote_date_string(quote)) == self._date_key(target)
            if paired_quote and quote_matches_target and forecast_scope == "today" and calc and index:
                stock_vector = self._apply_quote_to_vector(self._vector_entries(calc.get("stock_return_vector")), calc.get("latest_close"), quote)
                index_vector = self._apply_quote_to_vector(self._vector_entries(index.get("index_return_vector")), index.get("latest_close"), index_quote)
                stock_vector, index_vector, suspension = self._rule_vectors_for_stock(
                    stock, stock_vector, index_vector
                )
                if suspension.get("suspended") or suspension.get("suspensionGapUnverified"):
                    item["calculationQuoteAvailable"] = False
                    output.append(item)
                    continue
                rule = BOARD_RULES[BOARD_BY_MARKET.get(stock.get("board"), Board.MAIN)]
                metrics = self._vector_metrics(
                    stock_vector, index_vector, rule,
                    ordinary_reset_dates=suspension.get("ordinaryResetDates"),
                    severe_reset_date=suspension.get("severeResetDate", ""),
                    ordinary_events=suspension.get("ordinaryEvents"),
                    severe_reset_dates=suspension.get("severeResetDates"),
                    price_reset_dates=suspension.get("priceResetDates"),
                )
                rule_key = str(item.get("ruleKey") or "")
                rule_window = {"ordinary_3d": 3, "same_direction_10d": 3, "severe_10d": 10, "severe_30d": 30}.get(rule_key, int(item.get("predictionWindow") or 10))
                deviation = metrics.get("deviations", {}).get(rule_window)
                actual_window = metrics.get("window_lengths", {}).get(rule_window)
                actual_window = rule_window if actual_window is None else actual_window
                # 盘中只修正已经生成的候选，不重新扫描全市场；但修正必须使用
                # 与后台生成、单股详情相同的有效窗口和复牌重置逻辑。
                if deviation is not None:
                    threshold = rule.ordinary_deviation if rule_key in {"ordinary_3d", "same_direction_10d"} else (rule.severe_30d_threshold.up if rule_key == "severe_30d" else rule.severe_10d_threshold.up)
                    distance = self._required_up_percent(
                        stock_vector,
                        index_vector,
                        actual_window,
                        threshold,
                        forecast_scope=forecast_scope,
                        rule_window=rule_window,
                        **self._prediction_reset_arguments(suspension, rule_window, self._vector_latest_date(stock_vector) if forecast_scope == "today" else ""),
                    )
                    item["deviationWindow"] = actual_window
                    item["deviation"] = f"{actual_window}日 {_pct(deviation)}" if actual_window else f"{rule_window}日 {_pct(deviation)}（重置）"
                    item["deviationLabel"] = item["deviation"]
                    item["deviationPercent"] = float(deviation)
                    item["triggered"] = (int(metrics.get("same", 0) or 0) >= rule.severe_same_direction_count) if rule_key == "same_direction_10d" else deviation >= threshold
                    if rule_key == "same_direction_10d":
                        count = int(metrics.get("up", 0) or 0)
                        item["deviation"] = item["deviationLabel"] = f"10日 +{count}次"
                        item["deviationPercent"] = count
                        item["triggered"] = count >= rule.severe_same_direction_count
                        item["exactCount"] = None if metrics.get("unresolved_same_direction_events") else count
                        if (suspension.get("ruleFactsQuality") or {}).get("status") != "available":
                            item["exactCount"] = None
                            item["availability"] = "unavailable"
                    item.update(self._prediction_trigger_fields(distance))
                if deviation is not None:
                    item["alertText"] = "已触发" if item["triggered"] else ""
                    item["cardTone"] = "triggered" if item["triggered"] else ""
            if forecast_scope == "today":
                item["scope"] = "当日"
            output.append(item)
        return output

    def refresh_predictions(self, requested_scope: str = "today") -> Dict[str, Any]:
        """Refresh only the published pool's latest quotes, in every session."""

        state = self._prediction_state()
        # 只请求已发布名单，多个用户共享 in-flight 工作；行情日期由来源提供。
        if requested_scope in ("today", "next_day"):
            # 盘中当日页映射到当前目标日的 next_day 数据集；只刷新该数据集已有卡片。
            source_scope = state["todaySourceScope"] if requested_scope == "today" else "next_day"
            result = self.predictions(requested_scope)
            if result.get("dataUnavailable") or requested_scope == "next_day" and result.get("nextDayAvailable") is False:
                return result
            with self._intraday_refresh_lock:
                future = self._intraday_refresh_futures.get(source_scope)
                if future is None or future.done():
                    future = self._prediction_executor.submit(
                        self._refresh_existing_prediction_scope,
                        source_scope,
                        requested_scope,
                    )
                    self._intraday_refresh_futures[source_scope] = future
            items: List[Dict[str, Any]] = []
            refresh_succeeded = False
            try:
                items = future.result(timeout=10)
                refresh_succeeded = True
                # 盘中结果只随本次响应返回，不写入 MySQL、Redis 或进程缓存。
            except Exception as exc:
                self._prediction_last_error[source_scope] = str(exc)
            if not refresh_succeeded:
                result.update(refresh_state="failed", result_state="stale", refreshStatus="fallback", reasons=["REALTIME_REFRESH_FAILED"])
                return result
            by_key = {(x.get("ts_code"), x.get("ruleKey")): x for x in items if x.get("quoteAvailable")}
            originals = result["items"]
            result["items"] = self._sort_prediction_items(self._normalize_prediction_items([
                by_key.get((x.get("ts_code"), x.get("ruleKey")), x) for x in originals
            ]))
            prices_available = not originals or len(items) == len(originals) and all(item.get("quoteAvailable") for item in items)
            fresh = prices_available and all(item.get("calculationQuoteAvailable") for item in items)
            quote_times = [str(item.get("quoteUpdatedAt") or "") for item in items if item.get("quoteAvailable") and item.get("quoteUpdatedAt")]
            quote_updated_at = max(quote_times, default="")
            result.update({
                "quoteUpdatedAt": quote_updated_at or result.get("quoteUpdatedAt", ""),
                "refresh_state": "ready",
                "result_state": "fresh" if fresh else "stale",
                "refreshStatus": "applied" if prices_available else "fallback",
                "reasons": [] if fresh else ["INDEX_QUOTE_UNAVAILABLE" if prices_available else "REALTIME_SOURCE_UNAVAILABLE"],
                "dataQuality": {
                    **(result.get("dataQuality") or {}),
                    "source": "腾讯/新浪/东方财富",
                    "quoteAvailable": prices_available,
                },
                "dataUnavailable": False,
                "refreshing": False,
            })
            return result
        result = self.predictions(requested_scope)
        return result
