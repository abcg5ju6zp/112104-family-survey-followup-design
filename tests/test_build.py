"""逐轮统计单位构建测试：处置分类、重复合并、撤回隔离与条目归属。"""
import unittest

from analysis.build import build_all


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = build_all()

    def test_frame_sizes_and_caregiver_turnover_links(self):
        for rid in ("S1", "S2", "S3"):
            frame = self.frames[rid]
            self.assertEqual(len(frame.link_units), 42 if rid == "S1" else 42)
            self.assertEqual(len(frame.caregiver_units), 40)
        # S2/S3 中 R15 已替换为 R15N
        self.assertNotIn("R15", self.frames["S2"].link_units)
        self.assertIn("R15N", self.frames["S2"].link_units)

    def test_dual_station_duplicate_counts_once(self):
        s1 = self.frames["S1"].link_units["R07"]
        self.assertEqual(s1.duplicates_merged, ["S1-07-1"])
        self.assertEqual(s1.answers, {"上门协调": 4.0})
        # 双站同关系只挂一个单位，概率不翻倍
        self.assertEqual(s1.probability, 0.5)
        self.assertEqual(len(s1.samples), 2)

    def test_withdrawn_material_excluded_from_estimation(self):
        # C07 全部撤回：S2/S3 答卷不进入估计
        for rid in ("S2", "S3"):
            self.assertFalse(self.frames[rid].link_units["R07"].publication_ok)
            self.assertEqual(self.frames[rid].link_units["R07"].answers, {})
            self.assertEqual(self.frames[rid].caregiver_units["C07"].answers, {})
        # C24 对外分析撤回但联系授权有效
        s2 = self.frames["S2"].link_units["R24"]
        self.assertFalse(s2.publication_ok)
        self.assertTrue(s2.contact_permitted)
        self.assertEqual(s2.answers, {})

    def test_noncomparable_items_kept_out_of_common_scale(self):
        s2 = self.frames["S2"]
        # Q9 代答是关系条目，只进排除明细，不进共同刻度
        self.assertIn("Q9", s2.link_units["R25"].excluded_items)
        self.assertNotIn("上门协调", s2.link_units["R25"].answers)
        # 照护者条目不再错挂到关系单位
        self.assertNotIn("Q4", s2.link_units["R25"].excluded_items)
        self.assertEqual(s2.caregiver_units["C25"].answers, {"时间负担": 2.0})
        # Q4W 网络模式是照护者条目：C24 撤回后仍保留排除痕迹，但不进入估计
        self.assertIn("Q4W", s2.caregiver_units["C24"].excluded_items)
        self.assertEqual(s2.caregiver_units["C24"].answers, {})

    def test_caregiver_unit_dedupes_multi_link_answers(self):
        # C07 两条关系来源只计一份个人条目（S1 授权有效时）
        c07 = self.frames["S1"].caregiver_units["C07"]
        self.assertEqual(c07.answers, {"时间负担": 1.0})
        self.assertEqual(len(c07.source_samples), 2)

    def test_disposition_categories_recorded_separately(self):
        frame = self.frames["S1"]
        statuses = {u.contact_status for u in frame.link_units.values() if u.selected}
        self.assertEqual(
            statuses,
            {"responded", "no_contact", "refused", "ineligible", "unclosed"})
        # 未抽中关系没有处置
        self.assertIsNone(frame.link_units["R02"].contact_status)
        self.assertFalse(frame.link_units["R02"].selected)

    def test_s3_has_contacts_but_zero_answers_flagged(self):
        s3 = self.frames["S3"]
        responded = [u for u in s3.caregiver_units.values()
                     if u.contact_status == "responded"]
        self.assertTrue(responded)
        self.assertTrue(all(not u.answers for u in responded))


if __name__ == "__main__":
    unittest.main()
