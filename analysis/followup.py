"""再访抽取计划。

约束：
- 仅仍可联系（联系授权有效）且仍可对外分析的对象进入抽取；
- 同一家庭无论涉及几条关系、几个站点，一次再访只安排一次联系；
- 沟通方式取 communication 表约定，缺省为普通电话；已有预约次数计入
  每家庭最多联系次数；
- 已抽中对象拒答后不递补、不改用他人概率，空槽如实报告；
- 每个候选（含未入选）都保留可回查的评分与原因，新答卷可按原设计概率
  纳入可比较估计。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .build import RoundFrame
from . import data as tables
from . import estimate


@dataclass
class PendingUnit:
    round_id: str
    unit_kind: str
    unit_id: str
    household: str
    group: str
    reason: str                  # unclosed/no_contact/item_missing/no_answer
    dimension: str
    probability: float
    in_common_cohort: bool       # 与前一轮构成共同队列对象
    support_gap: bool            # 所属组该维度答题支撑不足


@dataclass
class HouseholdCandidate:
    household: str
    mode: str
    existing_appointments: int
    max_tries: int
    pending: list[PendingUnit] = field(default_factory=list)
    score_parts: dict[str, float] = field(default_factory=dict)
    score: float = 0.0
    selected: bool = False
    plan_modes: dict[str, str] = field(default_factory=dict)   # round -> mode
    decision_note: str = ""


# 可再访的处置：窗口未闭合、未联系上、已回应但条目缺失/不可比。
# 拒答与无资格不进入再访（拒答后不递补；无资格不再有参加机会）。
RECONTACTABLE_STATUSES = {"unclosed", "no_contact", "responded"}


def _pending_for_round(frame: RoundFrame, previous: RoundFrame | None,
                       dimensions: tuple[str, ...]) -> list[PendingUnit]:
    out: list[PendingUnit] = []
    # 共同队列标识：关系按老人、照护者按照护者，在前一轮有可比答题
    prev_residents = set()
    prev_caregivers = set()
    if previous is not None:
        for unit in previous.link_units.values():
            if any(dim in unit.answers and unit.publication_ok for dim in dimensions):
                prev_residents.add(unit.resident)
        for unit in previous.caregiver_units.values():
            if any(dim in unit.answers and unit.publication_ok for dim in dimensions):
                prev_caregivers.add(unit.caregiver)
    # 组级支撑缺口：该轮该组是否无有效可比答题
    weak_relationship = _weak_groups(frame, "relationship", dimensions)
    weak_caregiver = _weak_groups(frame, "caregiver", dimensions)

    for unit in frame.link_units.values():
        # 仅仍可联系且仍可对外分析的抽中对象可进入再访
        if not unit.selected or not unit.publication_ok or not unit.contact_permitted:
            continue
        if unit.contact_status not in RECONTACTABLE_STATUSES:
            continue
        missing_dims = [dim for dim in dimensions if dim not in unit.answers]
        if not missing_dims:
            continue
        reason = _reason(unit.contact_status)
        out.append(PendingUnit(
            frame.round_id, "relationship", unit.link, unit.household, unit.group,
            reason, ",".join(missing_dims), unit.probability,
            unit.resident in prev_residents, unit.group in weak_relationship))
    for unit in frame.caregiver_units.values():
        if not unit.selected or not unit.publication_ok or not unit.contact_permitted:
            continue
        if unit.contact_status not in RECONTACTABLE_STATUSES:
            continue
        missing_dims = [dim for dim in dimensions if dim not in unit.answers]
        if not missing_dims:
            continue
        reason = _reason(unit.contact_status)
        for group in unit.groups:
            out.append(PendingUnit(
                frame.round_id, "caregiver", unit.caregiver, unit.households[0],
                group, reason, ",".join(missing_dims), unit.probability,
                unit.caregiver in prev_caregivers, group in weak_caregiver))
    return out


def _reason(contact_status: str | None) -> str:
    if contact_status == "unclosed":
        return "unclosed"
    if contact_status == "no_contact":
        return "no_contact"
    if contact_status == "responded":
        return "item_missing"
    return "no_answer"


def _weak_groups(frame: RoundFrame, unit_kind: str, dimensions) -> set[str]:
    weak = set()
    if unit_kind == "relationship":
        groups = {u.group for u in frame.link_units.values()}
    else:
        groups = {g for u in frame.caregiver_units.values() for g in u.groups}
    for group in groups:
        for dim in dimensions:
            answered = estimate._units_with_answer(frame, unit_kind, dim)
            if not [1 for g, _, _ in answered if g == group]:
                weak.add(group)
    return weak


def build_candidates(frames: dict[str, RoundFrame],
                     communication: dict[str, tables.Communication],
                     resources: dict[tuple[str, str], tables.FollowupResource],
                     dimensions: tuple[str, ...]) -> dict[str, HouseholdCandidate]:
    """汇总各轮待办，按家庭合并；评分规则与排序对负责人完全可回查。"""
    candidates: dict[str, HouseholdCandidate] = {}
    ordered_rounds = sorted(frames)
    for idx, rid in enumerate(ordered_rounds):
        previous = frames[ordered_rounds[idx - 1]] if idx else None
        for pending in _pending_for_round(frames[rid], previous, dimensions):
            hh = pending.household
            comm = communication.get(hh)
            if hh not in candidates:
                candidates[hh] = HouseholdCandidate(
                    household=hh,
                    mode=comm.mode if comm else "phone",
                    existing_appointments=comm.existing_appointments if comm else 0,
                    max_tries=_max_tries(resources, rid,
                                         comm.mode if comm else "phone"),
                )
            candidates[hh].pending.append(pending)
    for candidate in candidates.values():
        candidate.score_parts = _score(candidate)
        candidate.score = round(sum(candidate.score_parts.values()), 4)
    return candidates


def _max_tries(resources, round_id, mode):
    row = resources.get((round_id, mode)) or resources.get((round_id, "phone"))
    # 该轮没有登记再访资源（如 S1）：不安排再访，家庭上限仅作记录
    return row.max_tries_per_household if row else 2


def _score(candidate: HouseholdCandidate) -> dict[str, float]:
    """五项各 0/1 的可解释评分，等权；同分按家庭编号确定排序。"""
    pending = candidate.pending
    rounds_affected = len({p.round_id for p in pending})
    return {
        "影响轮数(跨轮=1)": 1.0 if rounds_affected > 1 else 0.0,
        "共同队列可补趋势(=1)": 1.0 if any(p.in_common_cohort for p in pending) else 0.0,
        "填补无答题组(=1)": 1.0 if any(p.support_gap for p in pending) else 0.0,
        "高设计权重(中位数以上=1)": 1.0 if any(
            p.probability <= 0.25 for p in pending) else 0.0,
        "无沟通障碍可补(=1)": 1.0 if candidate.mode == "phone" else 0.0,
    }


def allocate(frames: dict[str, RoundFrame],
             candidates: dict[str, HouseholdCandidate],
             resources: dict[tuple[str, str], tables.FollowupResource]) -> dict:
    """逐轮按模式槽位与家庭联系上限分配；不做拒答递补。"""
    plan: dict[str, dict] = {}
    remaining_capacity: dict[str, int] = {}   # household -> 剩余可联系次数
    for rid in sorted(frames):
        slots = {mode: row.slots for (r, mode), row in resources.items() if r == rid}
        if not slots:
            # 该轮没有再访资源：待办保留在候选台账中供回查，但不产生抽取
            no_resource_hh = sorted({p.household for c in candidates.values()
                                     for p in c.pending if p.round_id == rid})
            plan[rid] = {
                "slots": {}, "used": {}, "selected_households": [],
                "unselected": [{"household": hh,
                                "reason": f"{rid} 无再访资源登记，缺证仅作结论限制"}
                               for hh in no_resource_hh],
                "no_substitution_rule": "拒答或无法联系产生的空槽不递补，保留原设计概率",
            }
            continue
        used = {mode: 0 for mode in slots}
        round_households = sorted(
            {p.household for c in candidates.values() for p in c.pending
             if p.round_id == rid})
        ranked = sorted(
            (candidates[hh] for hh in round_households),
            key=lambda c: (-c.score, c.household),
        )
        selected_hh, unselected = [], []
        # 先排无障碍电话、再排需沟通支持电话，保证高成本槽位不被普通占用
        for prefer_mode in ("phone", "accessible_phone"):
            for candidate in ranked:
                if candidate.household in selected_hh or candidate.mode != prefer_mode:
                    continue
                hh = candidate.household
                cap = remaining_capacity.get(
                    hh, candidate.max_tries - candidate.existing_appointments)
                if cap <= 0:
                    unselected.append({"household": hh,
                                       "reason": "家庭联系次数已达上限"})
                    continue
                if used[candidate.mode] >= slots[candidate.mode]:
                    unselected.append({"household": hh,
                                       "reason": f"{rid} {candidate.mode} 槽位不足"})
                    continue
                used[candidate.mode] += 1
                remaining_capacity[hh] = cap - 1
                candidate.selected = True
                candidate.plan_modes[rid] = candidate.mode
                selected_hh.append(hh)
        plan[rid] = {
            "slots": slots,
            "used": used,
            "selected_households": selected_hh,
            "unselected": unselected,
            "no_substitution_rule": "拒答或无法联系产生的空槽不递补，保留原设计概率",
        }
    return plan


def blocked_households(frames: dict[str, RoundFrame]) -> list[dict]:
    """因同意撤回而无法取得证据的家庭：只报告结论限制，不进入抽取。"""
    out = {}
    for frame in frames.values():
        for unit in frame.link_units.values():
            if unit.selected and (not unit.publication_ok or not unit.contact_permitted):
                rec = out.setdefault(unit.household, {
                    "household": unit.household, "rounds": set(),
                    "publication_blocked": False, "contact_blocked": False,
                    "links": set()})
                rec["rounds"].add(frame.round_id)
                rec["publication_blocked"] |= not unit.publication_ok
                rec["contact_blocked"] |= not unit.contact_permitted
                rec["links"].add(unit.link)
    return [{"household": k, "rounds": sorted(v["rounds"]),
             "publication_blocked": v["publication_blocked"],
             "contact_blocked": v["contact_blocked"],
             "links": sorted(v["links"]),
             "limitation": "该范围无法取得新证据，结论限制按登记适用范围说明"}
            for k, v in sorted(out.items())]


def as_audit_rows(candidates: dict[str, HouseholdCandidate]) -> list[dict]:
    rows = []
    for candidate in sorted(candidates.values(), key=lambda c: (-c.score, c.household)):
        rows.append({
            "household": candidate.household,
            "mode": candidate.mode,
            "existing_appointments": candidate.existing_appointments,
            "max_tries": candidate.max_tries,
            "score": candidate.score,
            "score_parts": candidate.score_parts,
            "selected": candidate.selected,
            "plan_modes": candidate.plan_modes,
            "pending": [p.__dict__ for p in candidate.pending],
        })
    return rows
