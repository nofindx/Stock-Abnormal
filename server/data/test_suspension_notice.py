from unittest import TestCase
from server.data.suspension_notice import suspension_notice_fact

class SuspensionNoticeTests(TestCase):
    def test_explicit_issuer_cause_and_optional_resume(self):
        row={'stockCode':'605255','title':'关于筹划重大资产重组停牌的公告','date':'2026-12-02','url':'https://static.cninfo.com.cn/a.pdf'}
        body='证券代码：605255。公司正在筹划发行股份购买资产事项，预计构成重大资产重组。公司股票自2026年12月2日开市起停牌，预计2026年12月9日开市起复牌。'
        fact=suspension_notice_fact(row,body)
        self.assertEqual(fact['suspensionStartDate'],'20261202')
        self.assertEqual(fact['expectedResumeDate'],'20261209')
        self.assertIn('发行股份购买资产',fact['suspensionReason'])
        self.assertNotIn('expectedResumeDate',suspension_notice_fact(row,body.split('，预计2026')[0]))

    def test_title_or_risk_notice_cannot_invent_cause_or_start(self):
        row={'stockCode':'605255','title':'股票交易风险提示公告','date':'2026-12-02','url':'a.pdf'}
        body='605255公司提醒投资者股票存在停牌风险，具体安排以公告为准。'
        self.assertIsNone(suspension_notice_fact(row,body))
        self.assertIsNone(suspension_notice_fact({**row,'title':'关于停牌的公告'},body))
        self.assertIsNone(suspension_notice_fact({**row,'title':'关于停牌的公告'},'000001筹划重大事项，自2026年12月2日起停牌。'))

    def test_invalid_calendar_or_unspecified_dates_are_not_guessed(self):
        row={'stockCode':'605255','title':'关于停牌核查的公告','date':'2026-12-02','url':'a.pdf'}
        self.assertIsNone(suspension_notice_fact(row,'605255因股价波动申请停牌核查，自2026年13月40日起停牌。'))
        fact=suspension_notice_fact(row,'605255公司正在筹划重大事项，自12月2日起停牌，复牌时间另行公告。')
        self.assertEqual(fact['suspensionStartDate'],'20261202')
        self.assertNotIn('expectedResumeDate',fact)

    def test_quanzhu_negative_planning_list_does_not_override_actual_inspection(self):
        row={'stockCode':'603030','title':'关于股票停牌核查的公告','date':'2026-12-01','url':'https://static.cninfo.com.cn/finalpage/2026-12-01/1225698171.PDF'}
        body='证券代码603030。为维护投资者利益，公司将就股票交易波动情况进行停牌核查。公司股票将于2026年12月1日（星期二）开市起停牌，自披露核查公告后复牌。不存在其他处于筹划阶段的重大事项，包括但不限于重大资产重组、股份发行。'
        fact=suspension_notice_fact(row,body)
        self.assertEqual(fact['suspensionReason'],'公司将就股票交易波动情况进行停牌核查')
        self.assertEqual(fact['suspensionStartDate'],'20261201')
        self.assertNotIn('expectedResumeDate',fact)
