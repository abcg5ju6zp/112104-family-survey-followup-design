"""逐轮构建统计单位：关系单位（服务条目）与照护者单位（个人条目）。

每轮先用该轮抽样框日期有效的照护关系与当天同意状态确立统计对象，
再挂接抽签、联系处置、答卷与重复回收信息。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import data as tables
from . import policy


@dataclass
class LinkUnit:
    """一条照护关系在一轮中的状态（服务条目的统计单位）。"""
    round_id: str
    link: str
    caregiver: str
    household: str
    resident: str
    group: str
    station: str                      # 单站点；双站关系以中心抽签的首站登记表示
    stations: tuple[str, ...]
    probability: float
    selected: bool
    samples: tuple[str, ...]          # 该关系在本轮的全部抽签登记（双站为两条）
    contact_status: str | None        # 未抽中为 None
    contact_day: str | None
    publication_ok: bool              # 联系处置当天的对外分析授权
    contact_permitted: bool           # 联系处置当天的联系授权
    contacted_after_withdrawal: bool  # 合规标记：撤回后仍发生的联系
    answers: dict[str, float] = field(default_factory=dict)   # item -> 共同刻度值
    raw_answers: dict[str, float] = field(default_factory=dict)
    answer_samples: dict[str, str] = field(default_factory=dict)  # item -> 来源 sample
    excluded_items: list[str] = field(default_factory=list)      # 不可比/代答/网络条目
    duplicates_merged: list[str] = field(default_factory=list)


@dataclass
class CaregiverUnit:
    """一位照护者在一轮中的状态（个人条目的统计单位）。"""
    round_id: str
    caregiver: str
    households: tuple[str, ...]
    groups: tuple[str, ...]
    links: tuple[str, ...]
    probability: float
    selected: bool
    contact_status: str | None
    publication_ok: bool
    contact_permitted: bool
    contacted_after_withdrawal: bool
    answers: dict[str, float] = field(default_factory=dict)   # dimension -> 共同刻度值
    raw_answers: dict[str, float] = field(default_factory=dict)
    answer_items: dict[str, str] = field(default_factory=dict)
    excluded_items: list[str] = field(default_factory=list)
    source_samples: list[str] = field(default_factory=list)


@dataclass
class RoundFrame:
    round_id: str
    instrument: str
    frame_date: str
    contact_until: str
    link_units: dict[str, LinkUnit]
    caregiver_units: dict[str, CaregiverUnit]


def _sample_maps(draws, contacts, answers, dup):
    contact_by_sample = {c.sample: c for c in contacts}
    answers_by_sample: dict[str, list[tables.Answer]] = {}
    for ans in answers:
        answers_by_sample.setdefault(ans.sample, []).append(ans)
    # 重复回收归并：非规范登记上的记录并入规范登记，保留一份
    merged_answers: dict[str, list[tables.Answer]] = {}
    merged_contacts: dict[str, tables.Contact] = {}
    for sample in {d.sample for d in draws}:
        canon = dup.canonical(sample)
        merged_answers.setdefault(canon, [])
        if sample in contact_by_sample:
            merged_contacts.setdefault(canon, contact_by_sample[sample])
    for sample, rows in answers_by_sample.items():
        merged_answers.setdefault(dup.canonical(sample), []).extend(rows)
    return merged_contacts, merged_answers


def build_round(round_row: tables.Round,
                links: dict[str, tables.CareLink],
                consents: list[tables.ConsentRecord],
                draws: list[tables.Draw],
                contacts: list[tables.Contact],
                answers: list[tables.Answer],
                crosswalk: dict[tuple[str, str], tables.CrosswalkItem],
                dup: policy.DuplicateGroups) -> RoundFrame:
    active = policy.active_links(links, round_row.frame_date)
    merged_contacts, merged_answers = _sample_maps(draws, contacts, answers, dup)
    round_draws = [d for d in draws if d.round_id == round_row.round_id]

    link_units: dict[str, LinkUnit] = {}
    for link_row in active:
        rows = policy.link_draw_rows(draws, round_row.round_id, link_row.link)
        probability = policy.link_inclusion_probability(draws, round_row.round_id, link_row.link)
        selected = policy.link_selected(draws, round_row.round_id, link_row.link)
        samples = tuple(sorted(d.sample for d in rows))
        stations = tuple(sorted({d.station for d in rows}))
        canon = dup.canonical(samples[0])
        contact = merged_contacts.get(canon) if selected else None
        contact_day = contact.day if contact else None
        publication_ok, contact_permitted = policy.consent_state(
            consents, link_row.caregiver, contact_day or round_row.contact_until)
        merged_dups = sorted({s for s in samples if dup.canonical(s) == canon and s != canon})

        unit = LinkUnit(
            round_id=round_row.round_id, link=link_row.link,
            caregiver=link_row.caregiver, household=link_row.household,
            resident=link_row.resident, group=link_row.group,
            station=stations[0], stations=stations, probability=probability,
            selected=selected, samples=samples,
            contact_status=contact.status if contact else None,
            contact_day=contact_day, publication_ok=publication_ok,
            contact_permitted=contact_permitted,
            contacted_after_withdrawal=bool(contact) and not contact_permitted,
            duplicates_merged=merged_dups,
        )
        if selected and contact is not None:
            for ans in merged_answers.get(canon, []):
                # 不属于关系单位的条目（照护者个人条目）由照护者单位处理
                if (round_row.instrument, ans.item) not in crosswalk or \
                        crosswalk[(round_row.instrument, ans.item)].unit != "relationship":
                    continue
                xrow = policy.comparable_answer(
                    crosswalk, round_row.instrument, ans.item, "relationship")
                if xrow is None:
                    unit.excluded_items.append(ans.item)
                    continue
                unit.answers[xrow.dimension] = policy.common_scale_value(xrow, ans.value)
                unit.raw_answers[xrow.dimension] = ans.value
                unit.answer_samples[xrow.dimension] = ans.sample
        if not unit.publication_ok:
            # 对外分析授权失效：可比答卷不进入估计，但保留排除痕迹与处置标记
            unit.answers, unit.raw_answers, unit.answer_samples = {}, {}, {}
        link_units[link_row.link] = unit

    caregiver_units: dict[str, CaregiverUnit] = {}
    for caregiver in sorted({row.caregiver for row in active}):
        owned = [row for row in active if row.caregiver == caregiver]
        probability = policy.caregiver_inclusion_probability(
            draws, active, round_row.round_id, caregiver)
        selected = policy.caregiver_selected(draws, active, round_row.round_id, caregiver)
        contact_status = None
        contact_day = None
        source_samples: list[str] = []
        for row in owned:
            unit = link_units[row.link]
            if unit.selected and unit.contact_status is not None:
                contact_status = unit.contact_status
                contact_day = unit.contact_day
                canon = dup.canonical(unit.samples[0])
                source_samples.append(canon)
        publication_ok, contact_permitted = policy.consent_state(
            consents, caregiver, contact_day or round_row.contact_until)
        cu = CaregiverUnit(
            round_id=round_row.round_id, caregiver=caregiver,
            households=tuple(sorted({row.household for row in owned})),
            groups=tuple(sorted({row.group for row in owned})),
            links=tuple(row.link for row in owned),
            probability=probability, selected=selected,
            contact_status=contact_status, publication_ok=publication_ok,
            contact_permitted=contact_permitted,
            contacted_after_withdrawal=bool(contact_day) and not contact_permitted,
            source_samples=sorted(set(source_samples)),
        )
        # 个人条目按照护者统计：同一照护者多关系只计一次（已通过规范登记去重）
        seen_dimensions: set[str] = set()
        for sample in cu.source_samples:
            for ans in merged_answers.get(sample, []):
                cross = crosswalk.get((round_row.instrument, ans.item))
                if cross is None or cross.unit != "caregiver":
                    continue
                xrow = policy.comparable_answer(
                    crosswalk, round_row.instrument, ans.item, "caregiver")
                if xrow is None:
                    cu.excluded_items.append(ans.item)
                    continue
                if xrow.dimension in seen_dimensions:
                    continue
                seen_dimensions.add(xrow.dimension)
                cu.answers[xrow.dimension] = policy.common_scale_value(xrow, ans.value)
                cu.raw_answers[xrow.dimension] = ans.value
                cu.answer_items[xrow.dimension] = ans.item
        if not publication_ok:
            # 可比答卷不进入估计；不可比条目痕迹保留在 excluded_items
            cu.answers, cu.raw_answers, cu.answer_items = {}, {}, {}
        caregiver_units[caregiver] = cu

    return RoundFrame(
        round_id=round_row.round_id, instrument=round_row.instrument,
        frame_date=round_row.frame_date, contact_until=round_row.contact_until,
        link_units=link_units, caregiver_units=caregiver_units,
    )


def build_all() -> dict[str, RoundFrame]:
    rounds = tables.load_rounds()
    links = tables.load_links()
    consents = tables.load_consents()
    draws = tables.load_draws()
    contacts = tables.load_contacts()
    answers = tables.load_answers()
    crosswalk = tables.load_crosswalk()
    dup = policy.DuplicateGroups(tables.load_duplicates())
    return {
        rid: build_round(row, links, consents, draws, contacts, answers, crosswalk, dup)
        for rid, row in sorted(rounds.items())
    }
