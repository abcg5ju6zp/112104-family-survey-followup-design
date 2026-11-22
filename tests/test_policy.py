"""规则层单元测试：有效关系、同意范围、入样概率与重复回收。"""
import unittest

from analysis import data as tables
from analysis import policy


class PolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.links = tables.load_links()
        cls.consents = tables.load_consents()
        cls.draws = tables.load_draws()
        cls.crosswalk = tables.load_crosswalk()
        cls.dup = policy.DuplicateGroups(tables.load_duplicates())

    def test_active_links_uses_frame_date_and_half_open_interval(self):
        s1 = {r.link for r in policy.active_links(self.links, "2026-04-01")}
        s2 = {r.link for r in policy.active_links(self.links, "2026-07-01")}
        self.assertIn("R15", s1)
        self.assertNotIn("R15N", s1)          # 新关系 6 月才生效
        self.assertNotIn("R15", s2)
        self.assertIn("R15N", s2)
        # 边界日：valid_to 当天关系已失效
        boundary = {r.link for r in policy.active_links(self.links, "2026-06-01")}
        self.assertNotIn("R15", boundary)

    def test_consent_withdrawal_scopes(self):
        # C07 全部撤回：对外分析与联系都关闭
        self.assertEqual(policy.consent_state(self.consents, "C07", "2026-07-08"),
                         (False, False))
        # C03 仅联系撤回：仍可对外分析，不可联系
        self.assertEqual(policy.consent_state(self.consents, "C03", "2026-07-10"),
                         (True, False))
        # C24 仅对外分析撤回：可联系但不可披露
        self.assertEqual(policy.consent_state(self.consents, "C24", "2026-07-12"),
                         (False, True))
        # 撤回登记日之前不受追溯影响
        self.assertEqual(policy.consent_state(self.consents, "C07", "2026-07-07"),
                         (True, True))
        # 无撤回记录者保持授权
        self.assertEqual(policy.consent_state(self.consents, "C01", "2026-09-30"),
                         (True, True))

    def test_dual_station_same_draw_is_one_probability(self):
        # R07 双站登记是同次中心抽签，概率 0.5 而不是 1-(1-0.5)^2
        self.assertEqual(policy.link_inclusion_probability(self.draws, "S1", "R07"), 0.5)
        self.assertTrue(policy.link_selected(self.draws, "S1", "R07"))

    def test_caregiver_probability_combines_independent_links(self):
        # C05 名下 R05(0.5) 与 R06(0.25) 独立抽取
        self.assertAlmostEqual(
            policy.caregiver_inclusion_probability(
                self.draws, policy.active_links(self.links, "2026-04-01"), "S1", "C05"),
            1 - 0.5 * 0.75)
        # 单关系照护者退化为关系概率
        self.assertEqual(
            policy.caregiver_inclusion_probability(
                self.draws, policy.active_links(self.links, "2026-04-01"), "S1", "C03"),
            0.25)

    def test_comparable_filter_mode_proxy_and_scale(self):
        # V2 Q4 网络模式与 Q9 代答不可比；电话版 Q4/Q8 可比
        self.assertIsNone(policy.comparable_answer(self.crosswalk, "V2", "Q4W", "caregiver"))
        self.assertIsNone(policy.comparable_answer(self.crosswalk, "V2", "Q9", "relationship"))
        row = policy.comparable_answer(self.crosswalk, "V2", "Q4", "caregiver")
        self.assertIsNotNone(row)
        self.assertEqual(policy.common_scale_value(row, 3.0), 6.0)
        # 单位不匹配也不可用
        self.assertIsNone(policy.comparable_answer(self.crosswalk, "V1", "Q2", "relationship"))

    def test_duplicate_proofs_collapse_to_one_source(self):
        self.assertEqual(self.dup.canonical("S1-07-0"), self.dup.canonical("S1-07-1"))
        self.assertEqual(self.dup.canonical("S2-07-0"), self.dup.canonical("S2-07-1"))
        # 未核实的回收不被归并
        self.assertNotEqual(self.dup.canonical("S1-05-0"), self.dup.canonical("S1-05-1"))


if __name__ == "__main__":
    unittest.main()
