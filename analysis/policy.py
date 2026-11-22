"""项目规则层：发放时有效的照护关系、同意范围、入样概率与条目可比性。

所有日期按 UTC+08:00 的日期字符串比较；关系区间采用左闭右开
（valid_from <= 基准日 < valid_to）。
"""
from __future__ import annotations

from . import data as tables


# ---------------------------------------------------------------- 照护关系
def active_links(links: dict[str, tables.CareLink], frame_date: str) -> list[tables.CareLink]:
    """返回抽样框日期当天有效的照护关系。"""
    return [row for row in links.values()
            if row.valid_from <= frame_date < row.valid_to]


# ---------------------------------------------------------------- 同意范围
def consent_state(consents: list[tables.ConsentRecord],
                  caregiver: str, on_date: str) -> tuple[bool, bool]:
    """登记日当天的同意状态，返回 (可否对外分析, 可否联系)。

    撤回自登记日期起适用：scope=all 同时关闭对外分析与联系；
    scope=publication 仅关闭对外分析；scope=contact 仅关闭联系。
    登记日之前的已收集材料按当时状态处理，不受后续撤回追溯影响。
    """
    publication_ok = True
    contact_ok = True
    for row in consents:
        if row.caregiver != caregiver or row.status != "withdrawn":
            continue
        if row.effective > on_date:
            continue
        if row.scope in ("all", "publication"):
            publication_ok = False
        if row.scope in ("all", "contact"):
            contact_ok = False
    return publication_ok, contact_ok


def publication_allowed(consents, caregiver: str, on_date: str) -> bool:
    return consent_state(consents, caregiver, on_date)[0]


def contact_allowed(consents, caregiver: str, on_date: str) -> bool:
    return consent_state(consents, caregiver, on_date)[1]


# ---------------------------------------------------------------- 抽样概率
def link_draw_rows(draws: list[tables.Draw], round_id: str, link: str) -> list[tables.Draw]:
    return [d for d in draws if d.round_id == round_id and d.link == link]


def link_inclusion_probability(draws: list[tables.Draw], round_id: str, link: str) -> float:
    """关系单位在该轮的入样概率。

    双站同一关系的名单由中心同次抽签：同一关系的多条站点记录是同一次
    抽签在两个站点的登记，不是两次独立伯努利试验，因此入样概率取该次
    中心抽签的概率（数据中各站点记录的概率一致）。不同照护关系之间才
    是独立抽取，在照护者层级合并时使用。
    """
    rows = link_draw_rows(draws, round_id, link)
    if not rows:
        raise KeyError(f"{round_id} 的抽签登记中缺少关系 {link}")
    probabilities = {row.probability for row in rows}
    if len(probabilities) != 1:
        raise ValueError(f"关系 {link} 在 {round_id} 的双站登记概率不一致: {probabilities}")
    return probabilities.pop()


def link_selected(draws: list[tables.Draw], round_id: str, link: str) -> bool:
    rows = link_draw_rows(draws, round_id, link)
    drawn_flags = {row.drawn for row in rows}
    if len(drawn_flags) != 1:
        raise ValueError(f"关系 {link} 在 {round_id} 的双站抽签结果不一致")
    return drawn_flags.pop()


def caregiver_inclusion_probability(draws, active: list[tables.CareLink],
                                    round_id: str, caregiver: str) -> float:
    """照护者单位的入样概率：其名下任一有效关系被抽中即入样。

    不同关系独立抽取，故 π = 1 - Π(1 - π_link)。单关系照护者退化为
    该关系自身的概率。
    """
    links = [row.link for row in active if row.caregiver == caregiver]
    miss = 1.0
    for link in links:
        miss *= 1.0 - link_inclusion_probability(draws, round_id, link)
    return 1.0 - miss


def caregiver_selected(draws, active: list[tables.CareLink],
                       round_id: str, caregiver: str) -> bool:
    return any(link_selected(draws, round_id, row.link)
               for row in active if row.caregiver == caregiver)


# ---------------------------------------------------------------- 条目可比
def comparable_answer(crosswalk: dict[tuple[str, str], tables.CrosswalkItem],
                      instrument: str, item: str, unit: str):
    """返回可进入共同刻度比较的条目行；不可比或不属于该统计单位时返回 None。"""
    row = crosswalk.get((instrument, item))
    if row is None or not row.comparable or row.unit != unit:
        return None
    return row


def common_scale_value(row: tables.CrosswalkItem, raw_value: float) -> float:
    """按 scale 映射到共同刻度；direction 一致（均为 up），无需反向。"""
    return raw_value * row.scale


# ---------------------------------------------------------------- 重复回收
class DuplicateGroups:
    """已核实重复回收的并查集：同一来源的多份回收只计一次。"""

    def __init__(self, proofs: list[tables.DuplicateProof]):
        parent: dict[str, str] = {}

        def find(x: str) -> str:
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: str, b: str) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for proof in proofs:
            union(proof.left, proof.right)
        self._find = find

    def canonical(self, sample: str) -> str:
        return self._find(sample)
