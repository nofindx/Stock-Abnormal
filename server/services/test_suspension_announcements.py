from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from server.services.suspension_announcements import collect_suspension_facts

class SuspensionCollectionTests(TestCase):
    def test_current_suspensions_are_enriched_in_background_with_hard_limits(self):
        rows=[{'ts_code':f'{600000+i}.SH','suspend_type':'S'} for i in range(20)]
        client=SimpleNamespace(suspend_d=lambda *_:rows)
        def query(code,*_):
            return {'available':True,'items':[{'stockCode':code,'title':'关于停牌核查的公告','date':'2026-12-02','url':code+'.pdf'}]}
        a=SimpleNamespace(query_suspension_notices=Mock(side_effect=query),extract_pdf_body=Mock(side_effect=lambda url:{'text':url[:6]+'公司正在筹划重大事项，自2026年12月2日起停牌。'}))
        facts,health=collect_suspension_facts(client,a,[],datetime(2026,12,2,10))
        self.assertEqual(len(facts),12)
        self.assertEqual(health['searched'],12)
        self.assertEqual(a.extract_pdf_body.call_count,12)
        self.assertTrue(all(fact['riskTone']=='suspension' for fact in facts))
        collect_suspension_facts(SimpleNamespace(suspend_d=lambda *_:rows[:12]),a,facts,datetime(2026,12,2,11))
        self.assertEqual(a.query_suspension_notices.call_count,12,'same episode/bucket reuses facts')
        collect_suspension_facts(SimpleNamespace(suspend_d=lambda *_:rows[:12]),a,facts,datetime(2026,12,2,16))
        self.assertEqual(a.query_suspension_notices.call_count,24,'after-close notices may revise the arrangement')

    def test_source_failure_preserves_previous_evidence_and_isolated_quality(self):
        old=[{'sourceId':'a','symbol':'600000','suspensionReason':'已确认原因'}]
        client=SimpleNamespace(suspend_d=Mock(side_effect=RuntimeError('unavailable')))
        facts,health=collect_suspension_facts(client,object(),old,datetime(2026,12,2))
        self.assertEqual(facts,old)
        self.assertEqual(health['status'],'unavailable')

    def test_one_bad_pdf_does_not_abort_other_securities(self):
        rows = [{"ts_code": "600000.SH", "suspend_type": "S"}, {"ts_code": "600001.SH", "suspend_type": "S"}]
        def body(url):
            if url == "600000.pdf": raise RuntimeError("unavailable")
            return {"text": "600001公司正在筹划重大事项，自2026年12月2日起停牌。"}
        a = SimpleNamespace(query_suspension_notices=lambda code, *_: {"available": True, "items": [
            {"stockCode": code, "title": "停牌公告", "date": "2026-12-02", "url": code+".pdf"}]},
            extract_pdf_body=body)
        facts, health = collect_suspension_facts(SimpleNamespace(suspend_d=lambda *_: rows), a, [], datetime(2026,12,2,10))
        self.assertEqual([item["symbol"] for item in facts], ["600001"])
        self.assertEqual(health["status"], "partial")
        self.assertEqual(health["unverifiedSecurities"], 1)

    def test_prior_day_suspension_stays_eligible_until_explicit_resumption(self):
        rows = [
            {"ts_code": "603030.SH", "trade_date": "20261202", "suspend_type": "S"},
            {"ts_code": "600000.SH", "trade_date": "20261201", "suspend_type": "S"},
            {"ts_code": "600000.SH", "trade_date": "20261202", "suspend_type": "R"},
            {"ts_code": "600001.SH", "trade_date": "20261201", "suspend_type": "S", "suspend_timing": "10:00-10:30"},
        ]
        client = SimpleNamespace(suspend_d=Mock(return_value=rows))
        a = SimpleNamespace(query_suspension_notices=Mock(return_value={"available": True, "items": [
            {"stockCode": "603030", "title": "停牌核查公告", "date": "2026-12-01", "url": "q.pdf"}]}),
            extract_pdf_body=lambda *_: {"text": "603030公司将就股票交易波动情况进行停牌核查，自2026年12月1日起停牌。"})
        facts, quality = collect_suspension_facts(client, a, [], datetime(2026,12,3,7))
        self.assertEqual(quality["suspendedSecurities"], 1)
        self.assertEqual(facts[0]["symbol"], "603030")
        self.assertEqual(facts[0]["suspensionStartDate"], "20261201")
        a.query_suspension_notices.assert_called_once()
        self.assertLess(client.suspend_d.call_args.args[0], "20261202")
