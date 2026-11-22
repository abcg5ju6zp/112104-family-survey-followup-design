"""跨轮趋势：共同队列、变化来源分解与敏感性诊断。

只有项目给定条目对应（comparable=1）、作答模式（mode/direction）一致、
采样范围一致的答卷才进入共同队列；新加入对象、更换照护者的关系以及
量表已不构成对照的人不进入共同队列，只在分解中单列。
"""
from __future__ import annotations

from dataclasses import dataclass

from .build import RoundFrame
from . import estimate


@dataclass
class Pair:
    key: str                 # 关系单位为 resident，照护者单位为 caregiver
    group: str
    weight: float            # 以前一轮组内设计权重为共同权重
    earlier_value: float
    later_value: float


def _key_map(frame: RoundFrame, unit_kind: str, dimension: str):
    """可比且可披露答题单位的映射。

    关系单位按老人逐条返回；照护者单位返回 组 -> (单位, 值, 组内入样概率)，
    多组照护者在其承担关系的每个组各占一份额。
    """
    if unit_kind == "relationship":
        out = {}
        for unit in frame.link_units.values():
            if dimension in unit.answers and unit.publication_ok:
                out[unit.resident] = (unit, unit.answers[dimension], unit.group,
                                       unit.probability)
        return out
    out = {}
    for group, unit, share, group_probability in estimate.caregiver_group_rows(frame):
        if dimension in unit.answers and unit.publication_ok:
            out[(unit.caregiver, group)] = (unit, unit.answers[dimension], group,
                                            group_probability, share)
    return out


def common_cohort_pairs(earlier: RoundFrame, later: RoundFrame,
                        unit_kind: str, dimension: str) -> list[Pair]:
    """两轮共同队列的配对变化，权重取前一轮组内设计权重。

    关系单位要求同一老人且照护者未更换；照护者单位要求同一照护者。
    """
    before = _key_map(earlier, unit_kind, dimension)
    after = _key_map(later, unit_kind, dimension)
    pairs: list[Pair] = []
    for key in sorted(set(before) & set(after)):
        if unit_kind == "relationship":
            unit_before, value_before, group, probability = before[key]
            unit_after, value_after, _, _ = after[key]
            if unit_before.caregiver != unit_after.caregiver:
                continue  # 更换照护者：不是同一统计对象的真实变化
            weight = 1.0 / probability
            pair_key = unit_before.resident
        else:
            unit_before, value_before, group, group_probability, share = before[key]
            _, value_after, _, _, _ = after[key]
            weight = share / group_probability
            pair_key = unit_before.caregiver
        pairs.append(Pair(pair_key, group, weight, value_before, value_after))
    return pairs


def weighted_mean(pairs: list[Pair], attr: str) -> float | None:
    if not pairs:
        return None
    sw = sum(p.weight for p in pairs)
    return sum(p.weight * getattr(p, attr) for p in pairs) / sw


def paired_change(pairs: list[Pair]) -> dict:
    """共同队列内部的真实变化（同一统计对象两轮都有可比答题）。"""
    before = weighted_mean(pairs, "earlier_value")
    after = weighted_mean(pairs, "later_value")
    change = None if before is None or after is None else after - before
    sw = sum(p.weight for p in pairs)
    ess = (sw * sw / sum(p.weight ** 2 for p in pairs)) if pairs else None
    return {"n_pairs": len(pairs), "effective_n": round(ess, 3) if ess else None,
            "earlier_mean": round(before, 4) if before is not None else None,
            "later_mean": round(after, 4) if after is not None else None,
            "change": round(change, 4) if change is not None else None,
            "direction": _direction(change)}


def _direction(change: float | None) -> str:
    if change is None:
        return "不可判定"
    if change > 0:
        return "上升"
    if change < 0:
        return "下降"
    return "持平"


def cohort_composition(earlier: RoundFrame, later: RoundFrame,
                       unit_kind: str, dimension: str) -> dict:
    """把两轮对象拆成共同队列、仅前一轮、仅后一轮、更换照护者四类。"""
    before = _key_map(earlier, unit_kind, dimension)
    after = _key_map(later, unit_kind, dimension)

    def label(key):
        # 照护者键为 (caregiver, group)，关系键为 resident
        return list(key) if isinstance(key, tuple) else key

    raw_common = sorted(set(before) & set(after))
    # 更换照护者：同一老人两轮照护者不同（仅关系单位可判定）
    turnover = []
    common_keys = []
    if unit_kind == "relationship":
        before_by_resident = {u.resident: u for u in earlier.link_units.values()}
        after_by_resident = {u.resident: u for u in later.link_units.values()}
        for resident in sorted(set(before_by_resident) & set(after_by_resident)):
            if before_by_resident[resident].caregiver != after_by_resident[resident].caregiver:
                turnover.append({
                    "resident": resident,
                    "household": after_by_resident[resident].household,
                    "earlier_caregiver": before_by_resident[resident].caregiver,
                    "later_caregiver": after_by_resident[resident].caregiver,
                })
        common_keys = [k for k in raw_common
                       if before[k][0].caregiver == after[k][0].caregiver]
    else:
        common_keys = raw_common
    only_before = [label(k) for k in sorted(set(before) - set(after))]
    only_after = [label(k) for k in sorted(set(after) - set(before))]
    return {
        "common_cohort": [label(k) for k in common_keys],
        "only_in_earlier": only_before,
        "only_in_later": only_after,
        "caregiver_turnover": turnover,
        "note": "仅后一轮对象为新加入或新照护者，不并入共同队列；"
                "仅前一轮对象为流失，其影响在敏感性缺证块中单列",
    }


def sensitivity_bounds(earlier: RoundFrame, later: RoundFrame,
                       unit_kind: str, dimension: str,
                       bounds_table: dict[tuple[str, str], object],
                       group: str) -> dict:
    """在已公开的可接受缺答范围内检验趋势方向是否翻转。

    对共同队列之外、仍可联系且对外分析授权有效的缺答单位，用该组
    共同刻度上的 low/high 做两端情形；撤回联系或对外分析的单位属于
    结构性缺证，不参与赋值，只在 missing_blocks 中列示。
    """
    bound = bounds_table.get((dimension, group))
    pairs = [p for p in common_cohort_pairs(earlier, later, unit_kind, dimension)
             if p.group == group]
    if bound is None:
        return {"group": group, "verdict": "缺少公开敏感性范围，无法判断"}

    def scenario(fill_value: float):
        base = paired_change(pairs)
        if not pairs:
            return {"change": None, "direction": "不可判定"}
        sw = sum(p.weight for p in pairs)
        filled = [(u, w) for u, w in _eligible_missing(
            earlier, later, unit_kind, dimension, group)]
        sw2 = sw + sum(w for _, w in filled)
        earlier_mean = (sum(p.weight * p.earlier_value for p in pairs)
                        + sum(w * fill_value for _, w in filled)) / sw2
        later_mean = (sum(p.weight * p.later_value for p in pairs)
                      + sum(w * fill_value for _, w in filled)) / sw2
        change = later_mean - earlier_mean
        return {"change": round(change, 4), "direction": _direction(change)}

    low_case = scenario(bound.low)
    high_case = scenario(bound.high)
    if not pairs:
        verdict = ("共同队列在该比较中零配对，趋势无法判定；"
                   f"可补证缺口 {len(_eligible_missing(earlier, later, unit_kind, dimension, group))} 处")
    elif low_case["direction"] == high_case["direction"]:
        verdict = "敏感性范围内方向不翻转，趋势成立"
    else:
        verdict = "总体方向随缺答情形翻转，结论不成立（见缺证块）"
    return {
        "group": group,
        "paired": paired_change(pairs),
        "fillable_missing_units": [u for u, _ in
                                   _eligible_missing(earlier, later, unit_kind,
                                                     dimension, group)],
        "low_scenario": low_case,
        "high_scenario": high_case,
        "verdict": verdict,
    }


def _eligible_missing(earlier: RoundFrame, later: RoundFrame,
                      unit_kind: str, dimension: str, group: str):
    """共同队列之外、仍可补证的缺答单位及其组内设计权重。"""
    answered_now = set(_key_map(later, unit_kind, dimension))
    answered_before = set(_key_map(earlier, unit_kind, dimension))
    out = []
    if unit_kind == "relationship":
        for unit in later.link_units.values():
            if unit.group != group or unit.resident in answered_now:
                continue
            if unit.resident not in answered_before:
                continue  # 新加入对象，不进入共同队列比较
            if not unit.selected or not unit.publication_ok or not unit.contact_permitted:
                continue
            out.append((f"{unit.resident}/{unit.link}", 1.0 / unit.probability))
    else:
        for g, unit, share, group_probability in estimate.caregiver_group_rows(later):
            if g != group or (unit.caregiver, group) in answered_now:
                continue
            if not any(unit.caregiver == cg for (cg, g2) in answered_before if g2 == group):
                continue
            if not unit.selected or not unit.publication_ok or not unit.contact_permitted:
                continue
            out.append((f"{unit.caregiver}@{group}", share / group_probability))
    return out


def missing_evidence_blocks(frame: RoundFrame, unit_kind: str,
                            dimension: str, groups: list[str]) -> list[dict]:
    """按组与处置类型定位缺证块，区分可补证与结构性限制。"""
    blocks = []
    for group in groups:
        bucket = {"round": frame.round_id, "unit": unit_kind,
                  "dimension": dimension, "group": group}
        counts: dict[str, list[str]] = {}
        if unit_kind == "relationship":
            units = [u for u in frame.link_units.values() if u.group == group]
            label = lambda u: u.link
        else:
            units = [u for g, u, _, _ in estimate.caregiver_group_rows(frame)
                     if g == group]
            label = lambda u: u.caregiver
        for unit in units:
            if dimension in unit.answers and unit.publication_ok:
                continue
            if not unit.selected:
                reason = "not_drawn"
            elif not unit.publication_ok:
                reason = "consent_publication_blocked"
            elif not unit.contact_permitted:
                reason = "consent_contact_blocked"
            elif unit.contact_status == "unclosed":
                reason = "window_unclosed"
            elif unit.contact_status == "no_contact":
                reason = "no_contact"
            elif unit.contact_status == "refused":
                reason = "refused"
            elif unit.contact_status == "ineligible":
                reason = "ineligible"
            else:
                reason = "item_missing_or_noncomparable"
            name = label(unit)
            if name not in counts.setdefault(reason, []):
                counts[reason].append(name)
        bucket["blocks"] = {k: sorted(v) for k, v in sorted(counts.items())}
        bucket["structural_limits"] = sorted(
            counts.get("consent_publication_blocked", [])
            + counts.get("consent_contact_blocked", []))
        blocks.append(bucket)
    return blocks
