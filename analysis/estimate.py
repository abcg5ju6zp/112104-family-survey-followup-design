"""覆盖与加权估计。

每个约定指标都能查到参加机会（抽样框与入样概率）与实际答题覆盖；
组内无人回答不使用其他组均值替补，只报告支撑不足。

照护者可能同时照护不同组的多位老人。照护者单位在组间按关系份额分配：
一位照护者在某组承担 k/m 条关系，则该组摊到 k/m 个单位、入样概率按
该组名下关系计算，保证各组份额可加总回照护者总数，不重复计数。
"""
from __future__ import annotations

from collections import OrderedDict

from .build import RoundFrame, LinkUnit, CaregiverUnit
from . import policy
from . import data as tables

# 有效样本量低于该值即判为该人群加权估计支撑不足（项目固定阈值，随报告披露）
MIN_ESS = 5.0

FINAL_DISPOSITIONS = ("responded", "no_contact", "refused", "ineligible", "unclosed")


def caregiver_group_rows(frame: RoundFrame) -> list[tuple[str, CaregiverUnit, float, float]]:
    """照护者单位在各组的 (组, 单位, 份额, 该组入样概率)。"""
    rows = []
    active = [u for u in frame.link_units.values()]
    for unit in frame.caregiver_units.values():
        owned = [u for u in active if u.caregiver == unit.caregiver]
        total = len(owned)
        for group in unit.groups:
            share = sum(1 for u in owned if u.group == group) / total
            group_links = [u.link for u in owned if u.group == group]
            miss = 1.0
            for link in group_links:
                miss *= 1.0 - frame.link_units[link].probability
            rows.append((group, unit, share, 1.0 - miss))
    return rows


def _weight(unit) -> float:
    return 1.0 / unit.probability


class CoverageRow:
    def __init__(self, round_id: str, unit_kind: str, group: str):
        self.round_id = round_id
        self.unit_kind = unit_kind          # relationship / caregiver
        self.group = group
        self.frame_units = 0.0              # 有抽样机会的统计对象（组间份额可为小数）
        self.selected_units = 0.0
        self.responded_units = 0.0
        self.answered_units: dict[str, float] = {}   # dimension -> 可比且可披露的答题份额
        self.dispositions = OrderedDict((k, 0.0) for k in FINAL_DISPOSITIONS)
        self.publication_blocked = 0.0
        self.contact_blocked = 0.0
        self.weighted_sum = 0.0             # 入样对象的设计权重合计
        self.weighted_responded = 0.0

    def as_dict(self) -> dict:
        def clean(value):
            return round(value, 3) if isinstance(value, float) else value
        return {
            "round": self.round_id, "unit": self.unit_kind, "group": self.group,
            "frame_units": clean(self.frame_units),
            "selected_units": clean(self.selected_units),
            "responded_units": clean(self.responded_units),
            "dispositions": {k: clean(v) for k, v in self.dispositions.items()},
            "answered_by_dimension": {k: clean(v)
                                      for k, v in self.answered_units.items()},
            "publication_blocked_units": clean(self.publication_blocked),
            "contact_blocked_units": clean(self.contact_blocked),
            "weighted_coverage": (
                round(self.weighted_responded / self.weighted_sum, 4)
                if self.weighted_sum else None),
        }


def _iter_groups(frame: RoundFrame, unit_kind: str):
    """关系单位逐条返回；照护者单位返回 (组, 单位, 份额, 组内入样概率)。"""
    if unit_kind == "relationship":
        for unit in frame.link_units.values():
            yield unit.group, unit
    else:
        yield from caregiver_group_rows(frame)


def coverage_table(frames: dict[str, RoundFrame], unit_kind: str) -> list[CoverageRow]:
    """逐轮逐组的参加机会与实际答题覆盖。"""
    rows: dict[tuple[str, str], CoverageRow] = {}
    for frame in frames.values():
        for group, unit, *rest in _iter_groups(frame, unit_kind):
            key = (frame.round_id, group)
            row = rows.setdefault(key, CoverageRow(frame.round_id, unit_kind, group))
            if unit_kind == "relationship":
                share, group_probability = 1.0, unit.probability
            else:
                share, group_probability = rest
            row.frame_units += share
            if not unit.selected:
                continue
            row.selected_units += share
            weight = share / group_probability
            row.weighted_sum += weight
            if unit.contact_status in row.dispositions:
                row.dispositions[unit.contact_status] += share
            if unit.contact_status == "responded":
                row.responded_units += share
                if unit.publication_ok:
                    row.weighted_responded += weight
            if not unit.publication_ok:
                row.publication_blocked += share
            if not unit.contact_permitted:
                row.contact_blocked += share
            for dimension in unit.answers:
                if unit.publication_ok:
                    row.answered_units[dimension] = \
                        row.answered_units.get(dimension, 0.0) + share
    return list(rows.values())


class Estimate:
    def __init__(self, dimension, group, n, ess, mean, note):
        self.dimension = dimension
        self.group = group
        self.n = n
        self.ess = ess
        self.mean = mean
        self.note = note

    def as_dict(self) -> dict:
        return {"dimension": self.dimension, "group": self.group, "n": self.n,
                "effective_n": None if self.ess is None else round(self.ess, 3),
                "weighted_mean": None if self.mean is None else round(self.mean, 4),
                "support_note": self.note}


def _units_with_answer(frame: RoundFrame, unit_kind: str, dimension: str):
    """返回 (组, 单位, 组内权重)；关系单位权重为 1/π，照护者按组份额加权。"""
    out = []
    if unit_kind == "relationship":
        for unit in frame.link_units.values():
            if dimension in unit.answers and unit.publication_ok:
                out.append((unit.group, unit, 1.0 / unit.probability))
    else:
        for group, unit, share, group_probability in caregiver_group_rows(frame):
            if dimension in unit.answers and unit.publication_ok:
                out.append((group, unit, share / group_probability))
    return out


def weighted_estimates(frames: dict[str, RoundFrame], unit_kind: str,
                       dimension: str, groups: list[str]) -> list[Estimate]:
    """逐轮逐组加权均值；组内无人回答只标注，不以另一组均值替补。"""
    estimates: list[Estimate] = []
    for frame in frames.values():
        answered = _units_with_answer(frame, unit_kind, dimension)
        for group in groups:
            group_rows = [(unit, w) for g, unit, w in answered if g == group]
            if not group_rows:
                # 区分：整组无机会/未抽中、有机会但无人作答
                opportunity = [u for g, u, *_ in _iter_groups(frame, unit_kind)
                               if g == group and u.selected]
                note = ("组内无可比答题，不做均值替补" if opportunity
                        else "该轮无参加机会")
                estimates.append(Estimate(dimension, group, 0, None, None, note))
                continue
            sw = sum(w for _, w in group_rows)
            mean = sum(w * unit.answers[dimension] for unit, w in group_rows) / sw
            ess = sw * sw / sum(w * w for _, w in group_rows)
            note = "加权估计支撑不足（有效样本量低于阈值）" if ess < MIN_ESS else "可支撑加权估计"
            estimates.append(Estimate(dimension, group, len(group_rows), ess, mean, note))
    return estimates
