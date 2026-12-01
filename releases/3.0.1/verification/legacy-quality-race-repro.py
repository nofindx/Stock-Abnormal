"""CODE-008 diagnostic, using only local HTTP and existing isolated fixtures.

Run from the repository root with an activated Python test environment:
python releases/3.0.1/verification/legacy-quality-race-repro.py.
Exit success means the diagnostic completed, not that the product is correct.
It reports whether the known race is reproduced. No production requests/writes.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from server.services.market_service import MarketService
from server.services.test_read_api import ReadApiTests


def run():
    fixture = ReadApiTests()
    fixture.setUp()
    try:
        fixture.service.set_monitor_provider(lambda: {
            "items": [], "resetFacts": [],
            "unresolvedFacts": [{"symbol": "600825", "status": "pending_verification"}],
            "dataQuality": {"sourceHealth": {"issuerBackup": "available"}},
        })
        baseline_status, baseline = fixture.call("/api/stocks/detail", {"ts_code": "600825.SH"})
        assert baseline_status == 200
        assert baseline["data"]["dataQuality"]["ruleFacts"]["status"] == "pending_verification"
        results = {}
        original = MarketService._rule_reset_facts_for_stock
        for mode in ("legacy", "v2"):
            a_ready, b_ready = Event(), Event()

            def interleave(service, stock):
                facts = original(service, stock)
                if stock["symbol"] == "600825":
                    a_ready.set()
                    if not b_ready.wait(4):
                        raise RuntimeError("second request did not reach fact quality calculation")
                else:
                    b_ready.set()
                return facts

            def call(code):
                if mode == "legacy":
                    status, response = fixture.call("/api/stocks/detail", {"ts_code": code})
                    data = response.get("data") or {}
                else:
                    status, response = fixture.call("/api/v2/context", {
                        "page": "stock", "role": "current", "security_id": code,
                        "entry_id": "race-" + code, "include_s1": "1",
                    })
                    data = (response.get("data") or {}).get("s1") or {}
                assert status == 200, (mode, code, status)
                warning = next(w for w in data["warnings"] if w.get("title") == "10 日同向")
                return {"factQuality": data["dataQuality"]["ruleFacts"],
                        "countAvailability": warning.get("availability"),
                        "exactCount": warning.get("exact_count")}

            with patch.object(MarketService, "_rule_reset_facts_for_stock", interleave):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a = pool.submit(call, "600825.SH")
                    assert a_ready.wait(4)
                    b = pool.submit(call, "002724.SZ")
                    results[mode] = {"stockWithPendingNotice": a.result(), "cleanStock": b.result()}
        return {"issue": "CODE-008", "productionRequests": False, "productionWrites": False,
                "reproduced": results["legacy"]["stockWithPendingNotice"]["factQuality"]["status"] == "available",
                "v2Isolated": results["v2"]["stockWithPendingNotice"]["factQuality"]["status"] == "pending_verification",
                "expectedPendingStockQuality": "pending_verification", "results": results}
    finally:
        fixture.tearDown()


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
