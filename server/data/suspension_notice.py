"""Extract display evidence from issuer suspension notices, never trading rules."""
from datetime import date
import hashlib
import re

_DATE = r'(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日'

def suspension_notice_fact(announcement, body):
    symbol = str(announcement.get('stockCode') or '')
    text = re.sub(r'\s+', '', str(body or ''))
    title = str(announcement.get('title') or '')
    if not re.fullmatch(r'\d{6}', symbol) or not re.search(r'(?<!\d)' + symbol + r'(?!\d)', text):
        return None
    if '停牌' not in title or not text:
        return None
    published = str(announcement.get('date') or '').replace('-', '')
    if not re.fullmatch(r'\d{8}', published):
        return None
    def day(match):
        if not match:
            return ''
        year, month, value = match.groups()
        try:
            return date(int(year or published[:4]), int(month), int(value)).strftime('%Y%m%d')
        except ValueError:
            return ''
    # An official explicit start is required. The notice date is not a start.
    stopped = re.search(r'(?:自|将于|于)' + _DATE + r'(?:[（(][^）)]{0,12}[）)])?(?:开市|开盘)?起?(?:开始|继续)?停牌', text)
    start = day(stopped)
    if not start:
        return None
    resumed = re.search(r'(?:预计|将于|自|于)' + _DATE + r'(?:[（(][^）)]{0,12}[）)])?(?:开市|开盘)?起?(?:恢复交易|复牌)', text)
    resume = day(resumed)
    # Extract the issuer's actual key clause, never infer a cause from risk tone.
    reason = ''
    patterns = [r'((?:公司|本公司)?(?:将)?(?:就|对)[^。；]{2,80}?(?:进行|开展)停牌核查)',
                r'((?:正在筹划|正筹划|拟筹划)[^。；]{4,150})',
                r'(因[^。；]{4,150}?)(?:[，,](?:经|根据|公司股票|本公司股票|为))']
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            # Do not turn "不存在处于筹划阶段的重大事项" or a generic
            # negative risk-disclosure list into an affirmative suspension cause.
            if re.search(r'不存在|未发现|不涉及|并无', text[max(0, match.start()-18):match.start()]):
                continue
            reason = re.split(r'[，,](?:公司股票|本公司股票|经公司申请|为保证|为维护)', match.group(1))[0].strip('，,；。')
            break
        if reason:
            break
    if not reason:
        return None
    url = str(announcement.get('url') or '')
    fact = {'sourceId': hashlib.sha256(('suspension:' + url).encode()).hexdigest()[:24],
            'symbol': symbol, 'title': title, 'announcementDate': published,
            'riskTone': 'suspension', 'sourceType': 'issuer-disclosure', 'sourceUrl': url,
            'suspensionStartDate': start, 'suspensionReason': reason,
            'contentHash': hashlib.sha256(text.encode()).hexdigest()}
    if resume and resume >= start:
        fact['expectedResumeDate'] = resume
    return fact
