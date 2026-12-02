"""Capture S1 inputs and serve the exact authorized content in S1/S2."""
from copy import copy, deepcopy
from datetime import timedelta
import hashlib
import re
from types import SimpleNamespace
from server.data.publication_store import canonical, PublicationUnavailable, PublicationStore
from server.services.market_service import PREDICTION_RULE_VERSION, _index_code_for_stock
from server.services.context_service import ContextService
from server.services.read_performance import READ_PERFORMANCE


def watchlist_codes(value):
    codes = str(value or '').split(',')
    if not 1 <= len(codes) <= 8 or codes != sorted(set(codes)) or any(
            not re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ)", code) for code in codes):
        raise ValueError("自选读取范围须为1～8个排序去重后的证券代码")
    return codes


WATCHLIST_FIELDS = frozenset({
    "ts_code", "symbol", "name", "tradeDate", "change", "currentPrice",
    "warnings", "stockState", "dataQuality", "ruleApplicability", "nextDayForecast",
    "monitoring", "monitoringRecords", "monitoringFacts", "realtimeRefreshAllowed",
    "calculationBasisId", "refresh_state", "result_state", "refreshStatus", "reasons", "readError",
})


def watchlist_summary(detail):
    """Drop simulation vectors/unused display fields, retain exact status inputs.

    The frozen calculation basis remains private in the shared read record.
    This projection never changes a warning, fact, quote or expiry.
    """
    return {key: value for key, value in detail.items() if key in WATCHLIST_FIELDS}


class ReadPublications:
    def __init__(self, service, store):
        self.service, self.store = service, store

    def capture(self, scope):
        batch_codes = watchlist_codes(scope["security_id"]) if scope["page"] == "watchlist" else []
        # Pin announcement facts once per request; never let each stock read a
        # different worker's latest snapshot during the same calculation.
        provider = self.service._monitor_provider
        owner = getattr(provider, "__self__", None)
        with READ_PERFORMANCE.measure("s1.monitor"):
            if scope["page"] in ("stock", "watchlist") and isinstance(owner, PublicationStore):
                snapshot = owner.active_snapshot_for(batch_codes or [scope["security_id"]]) or {}
            else:
                snapshot = (provider() or {}) if provider else {}
        service = copy(self.service)
        service._monitor_provider = lambda: snapshot
        page, role = scope["page"], scope["role"]
        if page == "prediction":
            with READ_PERFORMANCE.measure("s1.prediction"):
                data = service.predictions("today" if role == "current" else "next_day")
            codes = sorted({x.get("ts_code") for x in data.get("items", []) if x.get("ts_code")})
        elif page in ("stock", "watchlist"):
            codes = batch_codes or [scope["security_id"]]
            data = None
        else:
            data = deepcopy(snapshot)
            codes = []
        repo = self.service._calc_repository
        if hasattr(repo, "read_inputs"):
            with READ_PERFORMANCE.measure("s1.inputs"):
                calculations, indexes = repo.read_inputs(codes, _index_code_for_stock)
        else:  # injected/local repository adapters retain the same contract
            calculations = {}
            for code in codes:
                try:
                    calculations[code] = repo.get_calc(code)
                except KeyError:
                    calculations[code] = None
            indexes = {code: repo.get_index(code) for code in {
                _index_code_for_stock(row) for row in calculations.values() if row}}
        rows = {code: service._normalise_stock_row(row, default_list_status="") for code, row in calculations.items() if row}
        if page in ("stock", "watchlist"):
            service._calc_repository = SimpleNamespace(available=True,
                get_calc=lambda code: deepcopy(calculations.get(code)),
                get_index=lambda code: deepcopy(indexes.get(code)))
            def render(code):
                with READ_PERFORMANCE.measure("s1.render"):
                    result = service.detail(code, use_realtime=False)
                result.setdefault("realtimeRefreshAllowed", service._detail_realtime_allowed())
                result["calculationBasisId"] = hashlib.sha256(canonical({
                    "simulationBase": result.get("simulationBase"), "thresholds": result.get("simulationThresholds"),
                    "applicability": result.get("simulationApplicability"), "futureDates": result.get("futureTradeDates"),
                }).encode()).hexdigest()
                return result
            if page == "stock":
                data = render(codes[0])
            else:
                items = []
                for code in codes:
                    try:
                        items.append(watchlist_summary(render(code)))
                    except Exception:
                        # A removed/missing member cannot hide the other seven.
                        items.append({"ts_code": code, "readError": True, "realtimeRefreshAllowed": False})
                data = {"items": items, "tradeDate": max((item.get("tradeDate", "") for item in items), default=""),
                        "realtimeRefreshAllowed": any(item.get("realtimeRefreshAllowed") for item in items)}
        symbols = {x.split(".")[0] for x in codes}
        scoped_snapshot = deepcopy({key: value for key, value in snapshot.items()
                                    if key not in {"items", "resetFacts", "unresolvedFacts", "suspensionFacts"}})
        for key in ("items", "resetFacts", "unresolvedFacts", "suspensionFacts"):
            scoped_snapshot[key] = deepcopy([x for x in snapshot.get(key, [])
                if str(x.get("symbol") or x.get("ts_code") or "").split(".")[0] in symbols])
        snapshot = scoped_snapshot
        if page == "stock":
            data["monitoringFacts"] = deepcopy(snapshot["items"])
        basis = {"stocks": rows, "calculations": calculations, "indexes": indexes, "monitor": snapshot}
        payload = {"scope": scope, "data": data, "basis": basis}
        with READ_PERFORMANCE.measure("s1.freeze"):
            identity = self.store.freeze_read(payload, scope)
        members = sorted((str(x.get("ts_code") or ""), str(x.get("ruleKey") or "")) for x in data.get("items", [])) if page == "prediction" else codes
        pool_hash = hashlib.sha256(canonical(members).encode()).hexdigest()
        return identity, payload, pool_hash, len(codes)

    def get(self, context):
        payload = self.store.get(context.realtime_view_id or context.dataset_id, "read")
        # Dataset labels alone are insufficient: bind the actual saved scope.
        if payload["scope"].get("role") != context.role:
            raise PublicationUnavailable("read scope mismatch")
        if getattr(context, "query_hash", None) and context.query_hash != ContextService.query_hash(payload["scope"]):
            raise PublicationUnavailable("read authorization scope mismatch")
        return payload

    def refresh(self, context):
        payload = self.get(context)
        scope, basis = payload["scope"], payload["basis"]
        service = copy(self.service)
        service._monitor_provider = lambda: deepcopy(basis["monitor"])
        service._stock_rows = lambda: list(deepcopy(basis["stocks"]).values())
        saved = deepcopy(payload["data"])
        service._prediction_cache = {}
        records = {"items": saved.get("items") or [], "target_trade_date": saved.get("targetTradeDate") or context.target_date}
        service._calc_repository = SimpleNamespace(
            available=True,
            get_calc=lambda code: deepcopy(basis["calculations"].get(code)),
            get_index=lambda code: deepcopy(basis["indexes"].get(code)),
            all_calculations=lambda: deepcopy(basis["calculations"]),
            all_indexes=lambda: deepcopy(basis["indexes"]),
            get_prediction=lambda *_args, **_kwargs: deepcopy(records),
        )
        if scope["page"] == "prediction":
            forecast_scope = "today" if scope["role"] == "current" else "next_day"
            items = service._refresh_existing_prediction_scope(forecast_scope, forecast_scope)
            allowed = {(x.get("ts_code"), x.get("ruleKey")) for x in records["items"]}
            if any((x.get("ts_code"), x.get("ruleKey")) not in allowed for x in items):
                raise PublicationUnavailable("realtime refresh exceeded authorized pool")
            # Failure must retain S1 contents, never publish an empty success.
            by_key = {(x.get("ts_code"), x.get("ruleKey")): x for x in items if x.get("quoteAvailable")}
            saved["items"] = [by_key.get((x.get("ts_code"), x.get("ruleKey")), x) for x in records["items"]]
            prices_available = not records["items"] or len(items) == len(records["items"]) and all(x.get("quoteAvailable") for x in items)
            fresh = prices_available and all(x.get("calculationQuoteAvailable") for x in items)
            saved.update(refresh_state="ready", result_state="fresh" if fresh else "stale",
                         refreshStatus="applied" if prices_available else "fallback",
                         reasons=[] if fresh else ["INDEX_QUOTE_UNAVAILABLE" if prices_available else "REALTIME_SOURCE_UNAVAILABLE"])
            saved["dataQuality"] = dict(saved.get("dataQuality") or {},
                quoteAvailable=prices_available, source="腾讯/新浪/东方财富" if prices_available else (saved.get("dataQuality") or {}).get("source", ""))
            times = [str(x.get("quoteUpdatedAt")) for x in items if x.get("quoteAvailable") and x.get("quoteUpdatedAt")]
            if times:
                saved["quoteUpdatedAt"] = max(times)
            saved["realtimeRefreshAllowed"] = True
        elif scope["page"] == "stock":
            saved = self._refresh_stock(service, basis, scope["security_id"], saved)
        elif scope["page"] == "watchlist":
            # Fetch all stocks and their indexes once, then reuse the existing
            # per-stock pair validator and calculation. No client-side formula.
            earliest = {}
            for item in saved["items"]:
                code = item["ts_code"]
                if item.get("readError") or item.get("realtimeRefreshAllowed") is False:
                    continue
                calc = basis["calculations"][code]
                index_code = _index_code_for_stock(calc)
                for member, row in ((code, calc), (index_code, basis["indexes"].get(index_code) or {})):
                    day = service._date_key(row.get("as_of_trade_date"))
                    earliest[member] = max(earliest.get(member, ""), day)
            quotes = service._fetch_realtime_many(earliest, earliest) if earliest else {}
            service._fetch_realtime_many = lambda codes, earliest_days=None: {
                code: quotes[code] for code in codes if code in quotes}
            items = []
            for previous in saved["items"]:
                if previous.get("readError") or previous.get("realtimeRefreshAllowed") is False:
                    items.append(previous)
                    continue
                try:
                    items.append(watchlist_summary(self._refresh_stock(service, basis, previous["ts_code"], deepcopy(previous))))
                except Exception:
                    items.append(dict(previous, refresh_state="failed", result_state="stale",
                                      reasons=["REALTIME_REFRESH_FAILED"]))
            saved.update(items=items, refresh_state="ready", result_state="fresh" if all(
                item.get("result_state") == "fresh" or item.get("realtimeRefreshAllowed") is False and not item.get("readError")
                for item in items) else "stale")
        else:
            raise PublicationUnavailable("scope does not support realtime refresh")
        view = self.store.freeze_read({"scope": scope, "data": saved, "basis": basis}, scope)
        return saved, view

    def _refresh_stock(self, service, basis, code, previous):
        saved = previous
        if previous.get("realtimeRefreshAllowed") is False:
            saved.update(refresh_state="ready", result_state="stale", refreshStatus="fallback",
                         reasons=["STOCK_BASIS_NOT_REFRESHABLE"])
            return saved
        status = previous.get("stockState") or {}
        trading = service._trading_state(basis["stocks"][code], basis["calculations"][code],
                                          evidence=status.get("tradingEvidence"))
        saved = service._detail_from_repository(basis["stocks"][code], basis["calculations"][code], trading=trading)
        if saved is None:
            raise PublicationUnavailable("pinned calculation basis unavailable")
        if not (saved.get("dataQuality") or {}).get("quoteAvailable") and (previous.get("dataQuality") or {}).get("quoteUpdatedAt"):
            # A later failed manual refresh retains this authorized view's
            # last price, rather than regressing to its older S1 close.
            saved = previous
            saved["dataQuality"] = dict(saved.get("dataQuality") or {},
                quoteAvailable=False, realtime=False, fallback=True, message="最新行情暂不可用，保留上次数据")
        saved["calculationBasisId"] = previous.get("calculationBasisId", "")
        saved["monitoringFacts"] = deepcopy([item for item in basis["monitor"].get("items") or []
            if str(item.get("symbol") or item.get("ts_code") or "").split(".")[0] == code.split(".")[0]])
        saved["realtimeRefreshAllowed"] = True
        price_available = bool((saved.get("dataQuality") or {}).get("quoteAvailable"))
        fresh = price_available and bool((saved.get("dataQuality") or {}).get("realtime"))
        saved.update(refresh_state="ready", result_state="fresh" if fresh else "stale",
                     refreshStatus="applied" if price_available else "fallback",
                     reasons=[] if fresh else ["INDEX_QUOTE_UNAVAILABLE" if price_available else "REALTIME_SOURCE_UNAVAILABLE"])
        return saved

    @staticmethod
    def next_boundary(now):
        candidates = [now + timedelta(seconds=300)]
        for hour, minute in ((0, 0), (9, 0), (9, 15), (15, 0)):
            value = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if value <= now:
                value += timedelta(days=1)
            candidates.append(value)
        return min(candidates).timestamp()
