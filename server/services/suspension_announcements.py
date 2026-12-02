"""Bounded background-only enrichment of currently suspended securities."""
from datetime import timedelta
from server.data.suspension_notice import suspension_notice_fact


def collect_suspension_facts(client, announcements, previous, now):
    today = now.strftime('%Y%m%d')
    previous = list(previous or [])
    try:
        frame = client.suspend_d(today, today)
        rows = frame.to_dict('records') if hasattr(frame, 'to_dict') else list(frame or [])
        codes = sorted({str(row.get('ts_code') or '').split('.')[0] for row in rows
                        if str(row.get('suspend_type') or '').upper() == 'S'})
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
