"""异动查查 HTTP API 入口。

运行：
    TUSHARE_TOKEN=... python3 -m server.app

接口统一返回 {code, data, message}，便于小程序请求层处理加载、失败和降级状态。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from dataclasses import replace
from html import escape
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from .quote_catalog import quote_manifest, quote_download, QuoteVersionChanged
from .quote_fonts import font_manifest, font_asset
from .client_config import load_client_config, load_launch_ad_config, next_prediction_status
from .services.market_service import CalculationDataUnavailable, MarketService, SHANGHAI_TZ, PREDICTION_RULE_VERSION
from .data.publication_store import PublicationStore, PublicationUnavailable
from .services.read_publications import ReadPublications, watchlist_codes
from .services.read_refresh_jobs import ReadRefreshJobs
from .services.read_performance import READ_PERFORMANCE
from .services.announcement_service import AnnouncementService
from .services.monitor_service import OfficialMonitorService
from .services.tushare_client import TushareUnavailable
from .services.realtime import RealtimeCoordinator
from .services.source_policy import load_source_policies, source_policy_gate
from .services.context_service import ContextService, ContextExpired, IdempotencyConflict
from .services.announcement_maintenance import AnnouncementMaintenance, authorized, maintenance_enabled


SERVICE = MarketService()
ANNOUNCEMENTS = AnnouncementService()
# 重点监控是独立的公告快照链路，不再从全市场预测结果推导。
OFFICIAL_MONITOR = OfficialMonitorService(SERVICE.client, ANNOUNCEMENTS)
SERVICE.set_monitor_provider(OFFICIAL_MONITOR.repository.active_snapshot)
OFFICIAL_MONITOR.set_snapshot_published_callback(SERVICE.rebuild_predictions_from_existing_bases)
REALTIME = RealtimeCoordinator()
_CONTEXT_SECRET = os.getenv("VNEXT_CONTEXT_SECRET", "")
PUBLICATIONS = PublicationStore(SERVICE._calc_repository)
CONTEXTS = ContextService(_CONTEXT_SECRET, store=PUBLICATIONS) if len(_CONTEXT_SECRET.encode("utf-8")) >= 32 else None
READS = ReadPublications(SERVICE, PUBLICATIONS)
READ_JOBS = ReadRefreshJobs(READS, PUBLICATIONS)
MAINTENANCE = AnnouncementMaintenance(OFFICIAL_MONITOR, PUBLICATIONS)
OFFICIAL_MONITOR.maintenance_jobs = MAINTENANCE
RELEASE_INFO = json.loads(Path(__file__).with_name("release_info.json").read_text(encoding="utf-8"))


def _realtime_health() -> dict:
    """Expose G26 and Redis readiness without making Redis authoritative."""

    try:
        policies = load_source_policies("continuous")
        gate = source_policy_gate(policies)
    except ValueError as exc:
        gate = {"gateId": "G26", "status": "block", "count": 0, "errors": [str(exc)]}
    return {"redisEnabled": REALTIME.redis_enabled, "redisPing": REALTIME.ping(), "sourcePolicyGate": gate}


def _realtime_ready() -> bool:
    health = _realtime_health()
    return bool(
        health.get("redisEnabled")
        and health.get("redisPing")
        and (health.get("sourcePolicyGate") or {}).get("status") == "pass"
    )


def _json_bytes(value):
    def business_dates(item):
        if isinstance(item, dict):
            return {key: business_dates(child) for key, child in item.items()}
        if isinstance(item, list):
            return [business_dates(child) for child in item]
        if isinstance(item, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", item):
            return item.replace("-", "")
        return item
    return json.dumps(business_dates(value), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _html_bytes(value: str) -> bytes:
    return value.encode("utf-8")


def _health_ui(payload: dict) -> str:
    """Render a small human-readable health page without changing the JSON contract."""

    data = payload.get("data") or {}
    market = data.get("marketCalc") or {}
    sources = data.get("dataSources") or {}
    prediction = data.get("prediction") or {}
    monitor = data.get("monitor") or {}
    coordination = data.get("realtimeCoordination") or {}
    vnext = data.get("vnext") or {}
    coverage = market.get("stockBasicCoverage") or {}
    migration = market.get("predictionMigration") or {}

    issues = []
    if not data.get("tushareConfigured"):
        issues.append("Tushare 未配置")
    if not vnext.get("contextSigningConfigured", False):
        issues.append("vNext context 签名密钥未配置")
    if not vnext.get("pdfSigningConfigured", False):
        issues.append("PDF 阅读签名密钥未配置")
    source_gate = coordination.get("sourcePolicyGate") or {}
    if source_gate.get("status") != "pass":
        errors = source_gate.get("errors") or []
        issues.append("G26 来源策略门禁阻断" + (f"：{errors[0]}" if errors else ""))
    if market.get("lastErrorActive"):
        issues.append(market.get("lastError") or "基础行情任务失败")
    if coverage and coverage.get("complete") is False:
        issues.append("股票基础资料不完整")
    issuer_coverage = ((monitor.get("dataQuality") or {}).get("sourceHealth") or {}).get("issuerCoverage") or {}
    if issuer_coverage.get("complete") is False:
        issues.append("公告采集覆盖不完整，同向计次可能不可判定")
    if monitor.get("lastError"):
        issues.append("公告后台任务异常，请检查补采与派生重建")
    for scope, label in (("today", "当日"), ("next_day", "次日")):
        state = prediction.get(scope) or {}
        if state.get("status") in {"failed", "missing", "incomplete", "rule_version_mismatch"} or state.get("stale"):
            issues.append(f"{label}预测数据不可用或已过期")
        if state.get("lastError"):
            issues.append(f"{label}预测最近一次生成失败")
        if state.get("datasetQuoteComplete") is False and state.get("available"):
            issues.append(f"{label}行情数据未完整")
    overall = "异常" if issues else "正常"
    overall_class = "bad" if issues else "ok"

    def text(value, fallback="-"):
        return escape(str(value if value not in (None, "") else fallback))

    def status(value):
        return "正常" if value else "不可用"

    def count(scope):
        return text((prediction.get(scope) or {}).get("itemCount", 0), "0")

    def prediction_status(scope):
        value = (prediction.get(scope) or {}).get("status")
        return "交易时段暂不开放" if value == "not_available_in_phase" else (value or "-")

    def source_state(name):
        item = sources.get(name) or {}
        totals = item.get("totals") or {}
        return "正常" if totals.get("failures", 0) == 0 else "有失败"

    issue_html = "".join(f"<li>{text(item)}</li>" for item in issues) or "<li>当前没有需要处理的事项</li>"
    market_class = "ok-text" if market.get("available") else "bad-text"
    coverage_class = "ok-text" if coverage.get("complete") else "bad-text"
    coverage_status = "完整" if coverage.get("complete") else "需检查"
    monitor_status = "正常" if monitor.get("available") else "不可用"
    migration_status = "仍开启" if migration.get("compatReadEnabled") else "已关闭"
    today_state = prediction.get("today") or {}
    next_day_state = prediction.get("next_day") or {}
    return f"""<!doctype html>
<html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">
<title>异动查查 · 健康检查</title>
<style>
:root{{color-scheme:light;--ink:#1f2937;--muted:#667085;--line:#e5e7eb;--bg:#f6f7f9;--ok:#147d57;--bad:#b42318;}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}
main{{max-width:980px;margin:0 auto;padding:32px 20px 48px}}h1{{margin:0;font-size:28px;letter-spacing:0}}h2{{margin:0 0 12px;font-size:17px}}p{{margin:6px 0;color:var(--muted)}}
.hero{{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:20px}}.state{{padding:8px 14px;border-radius:999px;font-weight:700;background:#e8f6ef;color:var(--ok)}}.state.bad{{background:#fdecec;color:var(--bad)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:12px 0 20px}}.card{{padding:17px;border:1px solid var(--line);border-radius:10px;background:#fff}}.label{{font-size:13px;color:var(--muted)}}.value{{margin-top:3px;font-size:20px;font-weight:700}}.sub{{margin-top:5px;font-size:13px;color:var(--muted)}}
ul{{margin:0;padding-left:20px}}li+li{{margin-top:5px}}.ok-text{{color:var(--ok)}}.bad-text{{color:var(--bad)}}footer{{margin-top:24px;color:var(--muted);font-size:12px}}
@media(max-width:560px){{main{{padding:24px 14px 36px}}.hero{{align-items:flex-start;flex-direction:column}}}}
</style></head><body><main>
<div class=\"hero\"><div><h1>异动查查 · 健康检查</h1><p>面向运维和发布验收的服务状态摘要</p></div><div class=\"state {overall_class}\">系统{overall}</div></div>
<section class=\"grid\"><div class=\"card\"><div class=\"label\">行情计算服务</div><div class=\"value {market_class}\">{status(market.get('available'))}</div><div class=\"sub\">数据日期：{text(market.get('latestDataDate'))} · 阶段：{text(market.get('dataStage'))}</div></div>
<div class=\"card\"><div class=\"label\">数据源</div><div class=\"value\">Tushare {source_state('tushare')}</div><div class=\"sub\">实时行情：{source_state('realtime')}</div></div>
<div class=\"card\"><div class=\"label\">股票池完整性</div><div class=\"value {coverage_class}\">{text(coverage.get('total'), '-')} 只 · {coverage_status}</div><div class=\"sub\">活跃股票基础资料覆盖</div></div></section>
<section class=\"card\"><h2>预测数据集</h2><div class=\"grid\"><div><div class=\"label\">当日预测</div><div class=\"value\">{count('today')} 条</div><div class=\"sub\">目标日期：{text(today_state.get('targetTradeDate'))} · {text(prediction_status('today'))}</div></div><div><div class=\"label\">次日预测</div><div class=\"value\">{count('next_day')} 条</div><div class=\"sub\">目标日期：{text(next_day_state.get('targetTradeDate'))} · {text(prediction_status('next_day'))}</div></div></div></section>
<section class=\"card\" style=\"margin-top:12px\"><h2>重点监控</h2><p><strong>{text(monitor.get('itemCount'), '0')}</strong> 条 · {monitor_status} · 快照日期 {text(monitor.get('snapshotDate'))}</p><p>{text((monitor.get('dataQuality') or {}).get('activeSource'), '未提供来源')}</p></section>
<section class=\"card\" style=\"margin-top:12px\"><h2>需要关注的事项</h2><ul>{issue_html}</ul></section>
<footer>原始机器接口：<code>GET /health</code> · 本页面：<code>GET /health/ui</code> · 预测迁移兼容读取：{migration_status}</footer>
</main></body></html>"""


class ApiError(Exception):
    def __init__(self, code: int, message: str, status: int) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class ApiHandler(BaseHTTPRequestHandler):
    """处理小程序需要的只读 API。"""

    server_version = "StockAbnormal/0.1"

    def _respond(self, payload, status=200):
        body = _json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Vary", "Accept")
        if urlparse(self.path).path.startswith(("/api/v2/", "/api/ops/")) or urlparse(self.path).path in ("/api/client-config", "/api/launch-ad-config", "/api/predictions/next-status", "/api/quotes/manifest", "/api/quotes/library", "/api/quotes/fonts"):
            self.send_header("Cache-Control", "no-store")
        if not urlparse(self.path).path.startswith("/api/ops/"):
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _respond_html(self, body: str, status=200):
        encoded = _html_bytes(body)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Vary", "Accept")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(encoded)

    def _issue_context(self, query):
        if CONTEXTS is None:
            raise ApiError(50304, "vNext context 签名密钥未配置", 503)
        page = query.get("page", [""])[0]
        role = query.get("role", ["current"])[0]
        entry_id = query.get("entry_id", [""])[0]
        security_id = query.get("security_id", [""])[0]
        if page not in ("prediction", "stock", "monitor", "watchlist") or role not in ("current", "next") or not entry_id:
            raise ApiError(40001, "page、role、entry_id 参数无效", 400)
        if page == "stock" and (role != "current" or not re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ)", security_id)):
            raise ApiError(40001, "单股读取范围无效", 400)
        if page == "watchlist":
            if role != "current":
                raise ApiError(40001, "自选读取范围无效", 400)
            watchlist_codes(security_id)
        request = {"page": page, "role": role, "security_id": security_id}
        include_s1 = query.get("include_s1", [""])[0] == "1"
        with READ_PERFORMANCE.measure("context.capture"):
            identity, saved, pool_hash, count = READS.capture(request)
        now = datetime.now(SHANGHAI_TZ)
        data = saved["data"]
        target = SERVICE._date_key(data.get("targetTradeDate") or data.get("tradeDate"))
        context, token = CONTEXTS.build_context(
            dataset_id=identity, dataset_version=identity, pool_version=pool_hash,
            pool_hash=pool_hash, pool_count=count, rule_version=PREDICTION_RULE_VERSION,
            time_context_id=now.strftime("%Y%m%d%H%M"), target_date=target,
            role=role, query=request, next_switch_at=READS.next_boundary(now),
            stale_until=now.timestamp() + 300,
        )
        try:
            with READ_PERFORMANCE.measure("context.authorize"):
                context, token = CONTEXTS.idempotent_context(entry_id, request, context)
        except IdempotencyConflict as exc:
            raise ApiError(40901, str(exc), 409) from exc
        response = {**context.as_payload(), "read_token": {"value": token, "expires_at": context.expires_at}, "entry_id": entry_id}
        if include_s1 and page in ("stock", "prediction", "watchlist"):
            # A retried entry may be pinned to an older dataset. Return its
            # exact saved S1, never label today's capture with yesterday's token.
            payload = saved if context.dataset_id == identity else READS.get(context)
            response["s1"] = self._authorized_read_data(context, token, payload)
        with READ_PERFORMANCE.measure("context.response"):
            self._respond({"code": 0, "data": response, "message": "ok"})

    @staticmethod
    def _authorized_read_data(context, token, payload):
        data = dict(payload["data"])
        data.update(dataset_id=context.dataset_id, dataset_version=context.dataset_version,
                    pool_hash=context.pool_hash, pool_version=context.pool_version,
                    rule_version=context.rule_version, time_context_id=context.time_context_id,
                    read_token={"value": token, "expires_at": context.expires_at})
        return data

    def _respond_read_job(self, context, job):
        if job["status"] == "ready":
            context = replace(context, realtime_view_id=job["view_id"])
            token = CONTEXTS.issue(context)
            data = READS.get(context)["data"]
            data.update(dataset_id=context.dataset_id, dataset_version=context.dataset_version,
                        pool_hash=context.pool_hash, pool_version=context.pool_version,
                        rule_version=context.rule_version, time_context_id=context.time_context_id,
                        read_token={"value": token, "expires_at": context.expires_at})
            self._respond({"code": 0, "data": data, "message": "ok"})
        else:
            self._respond({"code": 0, "data": {"job_id": job["job_id"], "refresh_state": "queued",
                "result_state": "stale", "retry_after_ms": 500, "reasons": ["REALTIME_REFRESH_PENDING"]}, "message": "queued"}, status=202)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-WX-SERVICE")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            if parsed.path.startswith("/api/ops/"):
                self._require_maintenance_auth()
                if parsed.query:
                    raise ApiError(40001, "运维接口不接受URL参数", 400)
                prefix = "/api/ops/announcements/jobs/"
                if not parsed.path.startswith(prefix) or not re.fullmatch(r"[a-f0-9]{32}", parsed.path[len(prefix):]):
                    raise ApiError(40401, "运维接口不存在", 404)
                try:
                    job = MAINTENANCE.status(parsed.path[len(prefix):])
                except LookupError:
                    raise ApiError(40401, "任务不存在或已被后续任务替代", 404)
                self._respond({"code": 0, "data": job, "message": "ok"})
                return
            if parsed.path == "/api/quotes/fonts" or parsed.path.startswith("/api/quotes/fonts/"):
                if parsed.query:
                    raise ApiError(40001, "字体请求参数无效", 400)
                try:
                    if parsed.path == "/api/quotes/fonts":
                        self._respond({"code": 0, "data": font_manifest(), "message": "ok"})
                    else:
                        match = re.fullmatch(r"/api/quotes/fonts/([a-f0-9]{64})\.woff", parsed.path)
                        if not match:
                            raise ApiError(40401, "字体资源不存在", 404)
                        body = font_asset(match[1])
                        self.send_response(200)
                        self.send_header("Content-Type", "font/woff")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "public, max-age=31536000, immutable")
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        self.wfile.write(body)
                except KeyError:
                    raise ApiError(40401, "字体资源不存在", 404)
                except (OSError, ValueError, TypeError):
                    raise ApiError(50306, "字体资源暂不可用", 503)
                return
            if parsed.path in ("/api/quotes/manifest", "/api/quotes/library"):
                if (parsed.path.endswith("manifest") and parsed.query) or (parsed.path.endswith("library") and (set(query) != {"version"} or len(query["version"]) != 1)):
                    raise ApiError(40001, "语录请求参数无效", 400)
                try:
                    data = quote_manifest() if parsed.path.endswith("manifest") else quote_download(query["version"][0])
                except QuoteVersionChanged:
                    raise ApiError(40904, "语录版本已更新，请重新同步", 409)
                except (OSError, ValueError, KeyError, TypeError):
                    raise ApiError(50306, "语录库暂不可用", 503)
                self._respond({"code": 0, "data": data, "message": "ok"})
                return
            if parsed.path == "/api/launch-ad-config":
                try:
                    data = load_launch_ad_config()
                except ValueError:
                    self._respond({"code": 50305, "data": None, "message": "启动广告配置暂不可用"}, status=503)
                    return
                self._respond({"code": 0, "data": data, "message": "ok"})
                return
            if parsed.path == "/api/client-config":
                try:
                    data = load_client_config()
                except ValueError:
                    self._respond({"code": 50305, "data": None, "message": "广告配置暂不可用"}, status=503)
                    return
                self._respond({"code": 0, "data": data, "message": "ok"})
                return
            if parsed.path == "/api/predictions/next-status":
                data = next_prediction_status(SERVICE.predictions("next_day"))
                self._respond({"code": 0, "data": data, "message": "ok"})
                return
            if parsed.path in ("/health", "/health/ui"):
                market_calc_error = ""
                now = datetime.now(SHANGHAI_TZ)
                today = now.strftime("%Y%m%d")
                today_is_trade_day = False
                try:
                    market_job = SERVICE._calc_repository.job() if SERVICE._calc_repository.available else None
                    market_calc_available = bool(SERVICE._calc_repository.available)
                    today_is_trade_day = SERVICE._is_trade_day(today) if SERVICE.client.available else False
                except Exception as exc:
                    market_job = None
                    market_calc_available = False
                    market_calc_error = str(exc)[:160]
                calc_config = SERVICE._calc_repository.config
                last_failure_date = str((market_job or {}).get("last_failure_date") or "")
                last_error = market_calc_error or (market_job or {}).get("last_error", "")
                latest_data_date, latest_data_stage = SERVICE._latest_data_stage_date() if market_calc_available else ("", "")
                stock_coverage = None
                prediction_migration = None
                if market_calc_available:
                    try:
                        stock_coverage = SERVICE._calc_repository.stock_basic_coverage()
                        prediction_migration = SERVICE._calc_repository.prediction_migration_status()
                    except Exception as exc:
                        market_calc_error = market_calc_error or str(exc)[:160]
                monitor_health = OFFICIAL_MONITOR.health_stats(today_is_trade_day)
                prediction_health = SERVICE.prediction_health(today_is_trade_day)
                try:
                    publication_health = PUBLICATIONS.health()
                except Exception as exc:
                    publication_health = {"available": False, "backend": "mysql", "errorType": type(exc).__name__}
                health_payload = {"code": 0, "data": {
                    "service": "ok",
                    "release": RELEASE_INFO,
                    "operations": {"announcementBackfill": {"supported": True, "configured": maintenance_enabled()},
                                   "watchlistBatch": {"supported": True, "maxSecurities": 8}},
                    "tushareConfigured": SERVICE.client.available,
                    "marketCalc": {
                        "available": market_calc_available,
                        "configured": {
                            "host": bool(calc_config.get("host")),
                            "user": bool(calc_config.get("user")),
                            "database": bool(calc_config.get("database")),
                            "driver": SERVICE._calc_repository._driver() is not None,
                        },
                        "today": today,
                        "todayIsTradeDay": today_is_trade_day,
                        "lastSuccessDate": SERVICE._confirmed_market_trade_date() if market_calc_available else (market_job or {}).get("last_success_date", ""),
                        "latestDataDate": latest_data_date,
                        "dataStage": latest_data_stage,
                        "lastError": last_error,
                        "lastFailureDate": last_failure_date,
                        "lastErrorActive": bool(last_error) and (last_failure_date == today or bool(market_calc_error)),
                        "stockBasicCoverage": stock_coverage,
                        "predictionMigration": prediction_migration,
                    },
                    "dataSources": {
                        "tushare": SERVICE.client.health_stats(),
                        "realtime": SERVICE._realtime.health_stats(),
                    },
                    "readPerformance": READ_PERFORMANCE.snapshot(),
                    "realtimeCoordination": _realtime_health(),
                    "vnext": {
                        "contextSigningConfigured": CONTEXTS is not None,
                        "pdfSigningConfigured": len(os.getenv("MONITOR_PDF_TOKEN_SECRET", "").encode("utf-8")) >= 32,
                        "publications": publication_health,
                    },
                    "prediction": prediction_health,
                    "monitor": monitor_health,
                    # 保留旧字段，兼容旧版小程序健康检查。
                    "monitorSnapshot": monitor_health["available"],
                    "monitorRefreshing": OFFICIAL_MONITOR.refreshing,
                }, "message": "ok"}
                accept = self.headers.get("Accept", "")
                if parsed.path == "/health/ui" or (parsed.path == "/health" and "text/html" in accept and "application/json" not in accept):
                    self._respond_html(_health_ui(health_payload))
                else:
                    self._respond(health_payload)
                return
            if parsed.path == "/api/v2/context":
                self._issue_context(query)
                return
            if re.fullmatch(r"/api/v2/jobs/[a-f0-9]{64}", parsed.path):
                if CONTEXTS is None:
                    raise ApiError(50304, "读取上下文尚未配置", 503)
                context = CONTEXTS.verify(query.get("read_token", [""])[0])
                READS.get(context)  # validates the still-available saved scope
                self._respond_read_job(context, READ_JOBS.request(context, parsed.path.rsplit("/", 1)[-1]))
                return
            if parsed.path == "/api/v2/predictions":
                if CONTEXTS is None:
                    self._respond({"code": 50304, "data": None, "message": "vNext context 签名密钥未配置"}, status=503)
                    return
                token = query.get("read_token", [""])[0]
                try:
                    context = CONTEXTS.verify(token)
                except ContextExpired as exc:
                    self._respond({"code": 40902, "data": None, "message": str(exc)}, status=409)
                    return
                role = query.get("role", [context.role])[0]
                if role not in ("current", "next") or not CONTEXTS.scope_matches(context, page="prediction", role=role):
                    raise ApiError(40301, "read_token 不包含此预测读取范围", 403)
                data = self._authorized_read_data(context, token, READS.get(context))
                self._respond({"code": 0, "data": data, "message": "ok"})
                return
            if parsed.path == "/api/v2/stocks/detail":
                if CONTEXTS is None:
                    self._respond({"code": 50304, "data": None, "message": "vNext context 签名密钥未配置"}, status=503)
                    return
                token = query.get("read_token", [""])[0]
                try:
                    context = CONTEXTS.verify(token)
                except ContextExpired as exc:
                    self._respond({"code": 40902, "data": None, "message": str(exc)}, status=409)
                    return
                security_id = query.get("security_id", [""])[0]
                if not security_id or not CONTEXTS.scope_matches(context, page="stock", role="current", security_id=security_id):
                    raise ApiError(40301, "read_token 不包含此单股读取范围", 403)
                data = self._authorized_read_data(context, token, READS.get(context))
                self._respond({"code": 0, "data": data, "message": "ok"})
                return
            if parsed.path == "/api/market/history-coverage":
                try:
                    offset = int(query.get("offset", ["0"])[0])
                    limit = int(query.get("limit", ["100"])[0])
                except ValueError as exc:
                    raise ApiError(40001, "offset 和 limit 必须是整数", 400) from exc
                if offset < 0 or limit < 1:
                    raise ApiError(40001, "offset 必须不小于 0，limit 必须大于 0", 400)
                data = SERVICE.history_coverage(offset=offset, limit=limit)
            elif parsed.path == "/api/market/calculation-bases":
                try:
                    offset = int(query.get("offset", ["0"])[0])
                    limit = int(query.get("limit", ["100"])[0])
                except ValueError as exc:
                    raise ApiError(40001, "offset 和 limit 必须是整数", 400) from exc
                if offset < 0 or limit < 1 or limit > 100:
                    raise ApiError(40001, "offset 必须不小于 0，limit 必须为 1～100", 400)
                raw_codes = query.get("ts_codes", [""])[0]
                ts_codes = [item.strip().upper() for item in raw_codes.split(",") if item.strip()]
                if len(ts_codes) > 100:
                    raise ApiError(40001, "ts_codes 最多 100 只股票", 400)
                data = SERVICE.calculation_bases(ts_codes=ts_codes or None, offset=offset, limit=limit)
            elif parsed.path == "/api/market/dataset-status":
                data = SERVICE.persisted_dataset_statuses()
            elif parsed.path == "/api/market/jobs":
                data = SERVICE.persisted_jobs()
            elif parsed.path == "/api/market/status":
                latest = SERVICE.client.latest_trade_date()
                data = {"latestTradeDate": latest, "source": "tushare", "intraday": False}
            elif parsed.path == "/api/stocks/search":
                value = query.get("q", [""])[0]
                if not value:
                    raise ApiError(40001, "缺少 q 参数", 400)
                if len(value.strip()) < 1 or len(value.strip()) > 40:
                    raise ApiError(40001, "q 长度必须为 1～40 个字符", 400)
                data = SERVICE.search(value)
            elif parsed.path == "/api/stocks/detail":
                ts_code = query.get("ts_code", [""])[0]
                if not ts_code:
                    raise ApiError(40001, "缺少 ts_code 参数", 400)
                data = SERVICE.detail(ts_code)
            elif parsed.path == "/api/stocks/announcements":
                stock = SERVICE._stock(query.get("ts_code", [""])[0])
                data = ANNOUNCEMENTS.query(stock["symbol"], stock["name"])
            elif parsed.path.startswith("/api/stocks/") and parsed.path.endswith("/abnormal"):
                ts_code = parsed.path[len("/api/stocks/"):-len("/abnormal")].strip("/")
                data = SERVICE.detail(ts_code)
            elif parsed.path == "/api/predictions":
                scope = query.get("scope", ["today"])[0]
                if scope not in ("today", "next_day"):
                    raise ApiError(40001, "scope 必须是 today 或 next_day", 400)
                data = SERVICE.predictions(scope)
            elif parsed.path == "/api/monitor/announcement":
                # 严重异动期内的 PDF 由后端缓存并以内联方式返回；出监管后路径立即失效。
                monitor_key = query.get("key", [""])[0]
                token = query.get("token", [""])[0]
                # A signed source-bound token supports a request landing on a
                # different instance without trusting a client-provided URL.
                file_path = OFFICIAL_MONITOR.announcement_pdf_path_from_token(token) if token else OFFICIAL_MONITOR.announcement_pdf_path(monitor_key, fetch_if_missing=True)
                if not file_path:
                    self._respond({"code": 40401, "data": None, "message": "公告文件不可用"}, status=404)
                    return
                payload = file_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Content-Disposition", "inline")
                self.send_header("Cache-Control", "private, max-age=3600")
                self.end_headers()
                self.wfile.write(payload)
                return
            elif parsed.path == "/api/monitor":
                # GET 只读最近一次成功快照，不启动公告采集或行情扫描。
                status = query.get("status", ["current"])[0]
                if status != "current":
                    self._respond({"code": 40401, "data": None, "message": "接口不存在"}, status=404)
                    return
                monitor_type = query.get("type", ["all"])[0]
                if monitor_type not in ("all", "risk", "severe", "delisting"):
                    raise ApiError(40001, "type 必须是 all、risk、severe 或 delisting", 400)
                snapshot = OFFICIAL_MONITOR.read(status, monitor_type)
                # Trim a response copy only; resets and replay retain all facts.
                data = {key: value for key, value in snapshot.items()
                        if key not in {"resetFacts", "unresolvedFacts", "suspensionFacts", "items"}}
                data["items"] = [dict(item) for item in snapshot.get("items", [])]
                try:
                    changes = SERVICE.latest_stock_returns(item.get("ts_code") for item in data["items"])
                except Exception:  # display-price failure must retain official facts
                    changes = {}
                for item in data["items"]:
                    change = changes.get(item.get("ts_code"))
                    if change:
                        item["marketChange"] = change["value"]
                        item["marketChangeDate"] = change["tradeDate"]
                # 小程序生产环境通过 callContainer 访问，统一返回可直接打开的公网代理地址。
                public_base = os.getenv("MONITOR_PUBLIC_BASE_URL", "https://flask-9a5y-319926-10-1496305218.sh.run.tcloudbase.com").rstrip("/")
                for item in data.get("items", []):
                    if item.get("pdfAvailable"):
                        token = OFFICIAL_MONITOR.create_pdf_token(item)
                        if token:
                            item["sourceUrl"] = f"{public_base}/api/monitor/announcement?token={quote(token, safe='')}"
                        else:
                            item["pdfAvailable"] = False
                            item["pdfCached"] = False
            else:
                self._respond({"code": 40401, "data": None, "message": "接口不存在"}, status=404)
                return
            self._respond({"code": 0, "data": data, "message": "ok"})
        except (PublicationUnavailable, ContextExpired) as exc:
            self._respond({"code": 40902, "data": None, "message": "读取版本已失效，请重新获取上下文"}, status=409)
        except ApiError as exc:
            self._respond({"code": exc.code, "data": None, "message": str(exc)}, status=exc.status)
        except TushareUnavailable as exc:
            self._respond({"code": 50301, "data": None, "message": str(exc)}, status=503)
        except CalculationDataUnavailable as exc:
            self._respond({"code": 50302, "data": None, "message": str(exc)}, status=503)
        except ValueError as exc:
            code, status = (40401, 404) if "未找到" in str(exc) else (40001, 400)
            self._respond({"code": code, "data": None, "message": str(exc)}, status=status)
        except Exception:
            # 不把上游响应、token 或堆栈泄漏给小程序。
            self._respond({"code": 50001, "data": None, "message": "服务暂时不可用，请稍后重试"}, status=500)

    def _require_maintenance_auth(self):
        if not maintenance_enabled():
            raise ApiError(50306, "运维补采接口尚未配置", 503)
        if not authorized(self.headers.get("Authorization")):
            raise ApiError(40101, "运维鉴权失败", 401)

    def _maintenance_post(self, parsed):
        try:
            self._require_maintenance_auth()
            if parsed.path != "/api/ops/announcements/backfill":
                raise ApiError(40401, "运维接口不存在", 404)
            if parsed.query:
                raise ApiError(40001, "运维接口不接受URL参数", 400)
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > 1024:
                raise ApiError(40001, "补采请求体必须为1～1024字节", 400)
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict) or set(payload) != {"request_id"}:
                raise ApiError(40001, "仅接受request_id，不接受SQL、来源URL或历史清库参数", 400)
            job = MAINTENANCE.request(payload["request_id"])
            status = 202 if job["status"] in {"queued", "running", "rebuilding"} else 200
            self._respond({"code": 0, "data": job, "message": "accepted" if status == 202 else "ok"}, status=status)
        except ApiError as exc:
            self._respond({"code": exc.code, "data": None, "message": str(exc)}, status=exc.status)
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._respond({"code": 40001, "data": None, "message": "补采参数格式错误"}, status=400)
        except PublicationBusy:
            self._respond({"code": 40903, "data": None, "message": "运维队列忙，请用相同request_id重试"}, status=409)
        except Exception:
            self._respond({"code": 50306, "data": None, "message": "运维补采暂不可用"}, status=503)

    def do_POST(self):
        """处理不落盘的盘中行情透传和已有预测池刷新。"""

        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/ops/"):
            self._maintenance_post(parsed)
            return
        if parsed.path not in ("/api/predictions/refresh", "/api/quotes/realtime", "/api/v2/realtime/refresh", "/api/v2/context"):
            self._respond({"code": 40401, "data": None, "message": "接口不存在"}, status=404)
            return
        query = parse_qs(parsed.query)
        payload = {}
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length else b""
            if body:
                payload = json.loads(body.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("请求参数格式错误")
                for key, value in payload.items():
                    query[key] = [str(value)]
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._respond({"code": 40001, "data": None, "message": "请求参数格式错误"}, status=400)
            return
        try:
            if parsed.path == "/api/v2/context":
                self._issue_context(query)
                return
            if parsed.path == "/api/quotes/realtime":
                raw_codes = payload.get("ts_codes") if isinstance(payload, dict) else None
                if not isinstance(raw_codes, list) or not raw_codes:
                    raise ApiError(40001, "ts_codes 必须是非空数组", 400)
                codes = []
                seen = set()
                for raw_code in raw_codes:
                    code = str(raw_code or "").strip().upper()
                    if not re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ)", code):
                        raise ApiError(40001, "ts_codes 包含非法证券代码", 400)
                    if code not in seen:
                        codes.append(code)
                        seen.add(code)
                if len(codes) >= 100:
                    raise ApiError(40001, "ts_codes 必须少于 100 个代码", 400)
                if not _realtime_ready():
                    self._respond({"code": 50303, "data": {"quotes": {}, "refresh_state": "failed", "result_state": "unavailable", "reasons": ["SOURCE_POLICY_OR_REDIS_NOT_READY"]}, "message": "实时行情策略或共享协调服务尚未通过发布门禁"}, status=503)
                    return
                self._respond({"code": 0, "data": SERVICE.realtime_quotes(codes), "message": "ok"})
                return
            if parsed.path == "/api/v2/realtime/refresh":
                if CONTEXTS is None:
                    self._respond({"code": 50304, "data": None, "message": "vNext context 签名密钥未配置"}, status=503)
                    return
                token = str(payload.get("read_token") or "")
                try:
                    context = CONTEXTS.verify(token)
                except ContextExpired as exc:
                    self._respond({"code": 40902, "data": None, "message": str(exc)}, status=409)
                    return
                page = str(payload.get("page") or "prediction")
                if page in ("stock", "watchlist"):
                    allowed = CONTEXTS.scope_matches(context, page=page, role="current", security_id=str(payload.get("security_id") or ""))
                else:
                    scope = str(payload.get("scope") or ("today" if context.role == "current" else "next_day"))
                    role = "next" if scope == "next_day" else "current"
                    allowed = page == "prediction" and scope in ("today", "next_day") and CONTEXTS.scope_matches(context, page="prediction", role=role)
                if not allowed:
                    raise ApiError(40301, "read_token 不包含此实时刷新范围", 403)
                if not _realtime_ready():
                    self._respond({"code": 50303, "data": {"items": [], "refresh_state": "failed", "result_state": "unavailable", "reasons": ["SOURCE_POLICY_OR_REDIS_NOT_READY"]}, "message": "实时行情策略或共享协调服务尚未通过发布门禁"}, status=503)
                    return
                self._respond_read_job(context, READ_JOBS.request(context, wait_seconds=1))
                return
            scope = query.get("scope", ["today"])[0]
            if scope not in ("today", "next_day"):
                raise ApiError(40001, "scope 必须是 today 或 next_day", 400)
            if scope in ("today", "next_day") and not _realtime_ready():
                self._respond({"code": 50303, "data": {"items": [], "refresh_state": "failed", "result_state": "unavailable", "reasons": ["SOURCE_POLICY_OR_REDIS_NOT_READY"]}, "message": "实时行情策略或共享协调服务尚未通过发布门禁"}, status=503)
                return
            data = SERVICE.refresh_predictions(scope)
            self._respond({"code": 0, "data": data, "message": "ok"})
        except (PublicationUnavailable, ContextExpired) as exc:
            self._respond({"code": 40902, "data": None, "message": "读取版本已失效，请重新获取上下文"}, status=409)
        except ApiError as exc:
            self._respond({"code": exc.code, "data": None, "message": str(exc)}, status=exc.status)
        except TushareUnavailable as exc:
            self._respond({"code": 50301, "data": None, "message": str(exc)}, status=503)
        except ValueError as exc:
            self._respond({"code": 40001, "data": None, "message": str(exc)}, status=400)
        except Exception:
            self._respond({"code": 50001, "data": None, "message": "服务暂时不可用，请稍后重试"}, status=500)

    def log_message(self, _format, *_args):
        # 默认不记录 query，避免把股票搜索内容写入日志；需要排障时由进程管理器记录。
        return


def main() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8787"))
    server = ThreadingHTTPServer((host, port), ApiHandler)
    SERVICE.start_scheduler()
    OFFICIAL_MONITOR.start_scheduler()
    print(f"Stock-Abnormal API listening on http://{host}:{port}")
    try:
        server.serve_forever()
    finally:
        OFFICIAL_MONITOR.close()
        READ_JOBS.close()
        SERVICE.close()


if __name__ == "__main__":
    main()
