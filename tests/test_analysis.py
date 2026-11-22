"""覆盖、加权估计、共同队列与再访约束的集成测试。"""
import unittest

from analysis.build import build_all
from analysis import estimate
from analysis import trend
from analysis import followup
from analysis import data as tables

DIMENSIONS = ("上门协调", "时间负担")
GROUPS = ["城区", "近郊", "有沟通支持需求"]


class EstimateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = build_all()

    def test_coverage_has_opportunity_and_answer_counts(self):
        rows = estimate.coverage_table(self.frames, "relationship")
        s1 = [r for r in rows if r.round_id == "S1"]
        # 每组框内关系数与 care_links 分组一致
        self.assertEqual(sum(r.frame_units for r in s1), 42)
        for row in s1:
            self.assertGreaterEqual(row.responded_units,
                                    sum(row.answered_units.values()))
            self.assertIsNotNone(
                row.weighted_responded / row.weighted_sum if row.weighted_sum else None)

    def test_caregiver_group_shares_add_back_to_total(self):
        rows = estimate.coverage_table(self.frames, "caregiver")
        for rid in ("S1", "S2", "S3"):
            total = sum(r.frame_units for r in rows if r.round_id == rid)
            self.assertAlmostEqual(total, 40)

    def test_empty_group_is_flagged_not_imputed(self):
        estimates = estimate.weighted_estimates(
            self.frames, "relationship", "上门协调", GROUPS)
        s3 = [e for e in estimates if e.n == 0]
        self.assertTrue(s3)
        for e in s3:
            self.assertIsNone(e.mean)
            self.assertIn("不做均值替补", e.note)

    def test_known_weighted_mean_recomputed(self):
        # S1->S2 上门协调共同队列：7 对（P28 更换照护者剔除）
        # 设计权重：P03/P39 概率 0.25 权重 4，其余权重 2；加权变化 -2/3
        pairs = trend.common_cohort_pairs(
            self.frames["S1"], self.frames["S2"], "relationship", "上门协调")
        self.assertEqual(len(pairs), 7)
        change = trend.paired_change(pairs)
        self.assertEqual(change["change"], round(-2 / 3, 4))
        self.assertEqual(change["direction"], "下降")

    def test_turnover_residents_excluded_from_common_cohort(self):
        comp = trend.cohort_composition(
            self.frames["S1"], self.frames["S2"], "relationship", "上门协调")
        turned = {row["resident"] for row in comp["caregiver_turnover"]}
        # P28 照护者由 C28 换为 C98；P15/P16/P40 因缺答本就不在共同队列
        self.assertEqual(turned, {"P15", "P16", "P28", "P40"})
        # 更换照护者的老人不进入同一统计对象的共同队列
        self.assertNotIn("P28", comp["common_cohort"])

    def test_new_caregivers_not_counted_in_common_cohort(self):
        comp = trend.cohort_composition(
            self.frames["S1"], self.frames["S2"], "caregiver", "时间负担")
        # C98 是替换 C28 的新照护者，只能出现在仅后一轮
        self.assertIn(["C98", "城区"], comp["only_in_later"])
        self.assertNotIn(["C98", "城区"], comp["common_cohort"])

    def test_zero_pair_comparison_is_undecidable_not_flipped(self):
        audit = trend.sensitivity_bounds(
            self.frames["S2"], self.frames["S3"], "relationship", "上门协调",
            tables.load_sensitivity(), "城区")
        self.assertIn("无法判定", audit["verdict"])
        self.assertIsNotNone(audit["fillable_missing_units"])


class FollowupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = build_all()
        cls.resources = tables.load_resources()
        cls.communication = tables.load_communication()
        cls.candidates = followup.build_candidates(
            cls.frames, cls.communication, cls.resources, DIMENSIONS)
        cls.plan = followup.allocate(cls.frames, cls.candidates, cls.resources)

    def test_withdrawn_households_never_selected(self):
        for rid in ("S2", "S3"):
            selected = set(self.plan[rid]["selected_households"])
            self.assertNotIn("H04", selected)   # C07 全部撤回
            self.assertNotIn("H24", selected)   # C24 对外分析撤回
        # H22 在 S3 联系撤回后不再入选
        self.assertNotIn("H22", self.plan["S3"]["selected_households"])

    def test_refused_and_ineligible_not_candidates(self):
        self.assertNotIn("H37", self.candidates)   # 拒答
        self.assertNotIn("H41", self.candidates)   # 无资格

    def test_slots_and_modes_respected(self):
        s2 = self.plan["S2"]
        self.assertEqual(s2["used"]["phone"], s2["slots"]["phone"])
        self.assertEqual(s2["used"]["accessible_phone"],
                         s2["slots"]["accessible_phone"])
        for hh in s2["selected_households"]:
            self.assertIn(self.candidates[hh].mode,
                          ("phone", "accessible_phone"))

    def test_household_contact_cap_includes_existing_appointments(self):
        # 家庭剩余额度 = 上限 - 已有预约；H03 预约 1 次、上限 2，只剩 1 次
        h3 = self.candidates["H03"]
        self.assertEqual(h3.max_tries - h3.existing_appointments, 1)
        # H15（无障碍电话，预约 1 次）S2 入选占用剩余额度后，S3 达上限不能再排
        self.assertIn("H15", self.plan["S2"]["selected_households"])
        reasons = {u["household"]: u["reason"]
                   for u in self.plan["S3"]["unselected"]}
        self.assertEqual(reasons.get("H15"), "家庭联系次数已达上限")
        # H03 若入选也只可能入选一轮；其回查记录完整保留
        self.assertIn("H03", self.candidates)
        selected_rounds = [rid for rid in ("S2", "S3")
                           if "H03" in self.plan[rid]["selected_households"]]
        self.assertLessEqual(len(selected_rounds),
                             h3.max_tries - h3.existing_appointments)

    def test_one_household_one_contact_per_round(self):
        for rid in ("S2", "S3"):
            selected = self.plan[rid]["selected_households"]
            self.assertEqual(len(selected), len(set(selected)))

    def test_every_candidate_has_audit_trail(self):
        rows = followup.as_audit_rows(self.candidates)
        for row in rows:
            self.assertIn("score", row)
            self.assertIn("score_parts", row)
            self.assertTrue(row["pending"])
            self.assertIn("selected", row)

    def test_structural_limits_listed_with_scope(self):
        blocked = followup.blocked_households(self.frames)
        households = {row["household"] for row in blocked}
        self.assertEqual(households, {"H02", "H04", "H22", "H24"})
        h04 = next(row for row in blocked if row["household"] == "H04")
        self.assertTrue(h04["publication_blocked"])
        self.assertTrue(h04["contact_blocked"])


if __name__ == "__main__":
    unittest.main()
