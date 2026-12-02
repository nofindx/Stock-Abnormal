from unittest import TestCase
from server.data.trading_state import suspension_display_info
from server.domain.contracts import TradeState


class SuspensionDisplayTests(TestCase):
    def test_existing_events_show_current_episode_without_extra_fetch(self):
        evidence = {"events": [("20261120", "S", ""), ("20261125", "R", ""), ("20261130", "S", ""), ("20261201", "S", "")]}
        info = suspension_display_info(TradeState.SUSPENDED, evidence)
        self.assertEqual(info["startDate"], "20261130")
        self.assertEqual(info["reason"], "")
        self.assertIsNone(suspension_display_info(TradeState.NORMAL, evidence))

    def test_cause_requires_same_episode_official_structured_fact(self):
        evidence = {"events": [("20261201", "S", "09:30-11:30")]}
        fact = {"riskTone": "suspension", "sourceType": "issuer-disclosure", "suspensionStartDate": "20261201", "suspensionReason": "筹划重大事项", "sourceUrl": "https://example.test/notice.pdf"}
        info = suspension_display_info(TradeState.SUSPENDED, evidence, [fact])
        self.assertEqual(info["reason"], "筹划重大事项")
        for change in ({"suspensionStartDate": "20261120"}, {"sourceType": "broker-risk-alert"}, {"riskTone": "ordinary"}):
            self.assertEqual(suspension_display_info(TradeState.SUSPENDED, evidence, [{**fact, **change}])["reason"], "")

    def test_no_evidence_does_not_invent_date_or_reason(self):
        info = suspension_display_info(TradeState.SUSPENDED, {})
        self.assertEqual(info["startDate"], "")
        self.assertEqual(info["reason"], "")

    def test_explicit_official_estimate_is_optional_not_generic_three_days(self):
        evidence = {"events": [("20261201", "S", "")]}
        fact = {"riskTone": "suspension", "sourceType": "issuer-disclosure", "suspensionStartDate": "20261201",
                "suspensionReason": "核查事项", "expectedResumeDate": "2026-12-04", "expectedTradingDays": 3}
        info = suspension_display_info(TradeState.SUSPENDED, evidence, [fact])
        self.assertEqual(info["expectedResumeDate"], "20261204")
        self.assertEqual(info["expectedTradingDays"], 3)
        self.assertNotIn("expectedTradingDays", suspension_display_info(TradeState.SUSPENDED, evidence))
        for change in ({"sourceType": "broker-risk-alert"}, {"suspensionStartDate": "20261120"}):
            self.assertNotIn("expectedResumeDate", suspension_display_info(TradeState.SUSPENDED, evidence, [{**fact, **change}]))

    def test_bad_estimates_do_not_change_confirmed_suspension(self):
        evidence = {"events": [("20261201", "S", "")]}
        fact = {"riskTone": "suspension", "sourceType": "issuer-disclosure", "suspensionStartDate": "20261201",
                "expectedResumeDate": "20261340", "expectedTradingDays": True}
        info = suspension_display_info(TradeState.SUSPENDED, evidence, [fact])
        self.assertEqual(info["startDate"], "20261201")
        self.assertNotIn("expectedResumeDate", info)
        self.assertNotIn("expectedTradingDays", info)

    def test_fresh_official_notice_recovers_start_missing_from_daily_feed(self):
        evidence = {"events": [("20261202", "S", "")]}
        fact = {"riskTone": "suspension", "sourceType": "issuer-disclosure",
                "suspensionStartDate": "20261201", "suspensionVerifiedOn": "20261202",
                "suspensionReason": "公司将就股票交易波动情况进行停牌核查"}
        info = suspension_display_info(TradeState.SUSPENDED, evidence, [fact])
        self.assertEqual(info["startDate"], "20261201")
        self.assertEqual(info["reason"], fact["suspensionReason"])
        resumed = {"events": [("20261201", "R", ""), ("20261202", "S", "")]}
        self.assertEqual(suspension_display_info(TradeState.SUSPENDED, resumed, [fact])["reason"], "",
                         "a known resumption separates suspension episodes")
