"""Bounded background-only enrichment of currently suspended securities."""
from datetime import timedelta
from server.data.suspension_notice import suspension_notice_fact
from server.data.trading_state import resolve_trading_state
from server.domain.contracts import TradeState
import re


def collect_suspension_facts(client, announcements, previous, now):
    today = now.strftime('%Y%m%d')
    previous = list(previous or [])
    try:
        # Ongoing suspensions are absent from a daily new-event response.
        # Resolve bounded history with the same classifier as stock details.
        floor = (now - timedelta(days=45)).strftime('%Y%m%d')
        frame = client.suspend_d(floor, today)
        rows = frame.to_dict('records') if hasattr(frame, 'to_dict') else list(frame or [])
        by_code = {}
        for row in rows:
            code = str(row.get('ts_code') or '').split('.')[0]
            day = str(row.get('trade_date') or today).replace('-', '')
            if not re.fullmatch(r'\d{6}', code) or not re.fullmatch(r'\d{8}', day) or day > today:
                continue
            by_code.setdefault(code, []).append((day, str(row.get('suspend_type') or '').upper(),
                                                 str(row.get('suspend_timing') or '')))
        codes = sorted(code for code, events in by_code.items()
            if resolve_trading_state('L', '', today, now.strftime('%H:%M'), events,
                                     known_recent_trade='')[0] == TradeState.SUSPENDED)
    except Exception:
        return previous, {'status': 'unavailable', 'searched': 0}
    codes = [code for code in codes if len(code) == 6 and code.isdigit()]
    facts = {str(item.get('sourceId')): item for item in previous
             if str(item.get('symbol')) in codes}
    # Existing official causes are reused; no page-open PDF work. Each run has
    # a fixed12-security/24-PDF ceiling, and never changes ordinary coverage.
    bucket = today + ('-close' if now.hour >= 15 else '-session')
    needs = [code for code in codes if not any(item.get('symbol') == code
             and item.get('suspensionCheckedBucket') == bucket for item in facts.values())][:12]
    read = 0
    failures = 0
    start = (now - timedelta(days=45)).strftime('%Y-%m-%d')
    for code in needs:
        try:
            result = announcements.query_suspension_notices(code, start, now.strftime('%Y-%m-%d'))
        except Exception:
            failures += 1
            continue
        if not result.get('available'):
            failures += 1
            continue
        # Newest relevant notice wins per episode; cache successful body reads
        # via the same official-PDF extractor as ordinary announcements.
        for notice in (result.get('items') or [])[:2]:
            read += 1
            try:
                body = announcements.extract_pdf_body(notice.get('url', ''))
                fact = suspension_notice_fact(notice, body.get('text', ''))
            except Exception:
                failures += 1
                continue
            if fact:
                fact['suspensionCheckedBucket'] = bucket
                fact['suspensionVerifiedOn'] = today
                facts[fact['sourceId']] = fact
                break
    missing = sum(not any(item.get('symbol') == code and item.get('suspensionCheckedBucket') == bucket
                          for item in facts.values()) for code in codes)
    return list(facts.values()), {'status': 'partial' if failures or missing else 'available',
                                  'suspendedSecurities': len(codes), 'searched': len(needs),
                                  'bodiesRead': read, 'unverifiedSecurities': missing}
