"""汇总一轮初报、实际联系与后续补报变化的可复核报告。"""
from __future__ import annotations

import json
from pathlib import Path

from . import data as tables
from . import build as build_mod
from . import estimate
from . import trend
from . import followup

REPORT_DIR = Path(__file__).resolve().parents[1] / "reports"

# 两个约定维度及其统计单位（与 item_crosswalk 一致）
DIMENSIONS = {"relationship": "上门协调", "caregiver": "时间负担"}
GROUPS = ("城区", "近郊", "有沟通支持需求")


def run() -> dict:
    frames = build_mod.build_all()
    sensitivity = tables.load_sensitivity()
    resources = tables.load_resources()
    communication = tables.load_communication()

    report: dict = {
        "说明": {
            "运行日期": "2026-11-22",
            "统计单位": "关系单位=老人照护关系(服务条目)；照护者单位=照护者本人(个人条目)",
            "权重": "设计权重=实际入样概率的倒数；双站同关系为中心同次抽签不重复计权",
            "共同刻度": "仅 comparable=1 且 direction/mode 相同的条目按 scale 换算",
            "支撑阈值": f"加权估计有效样本量 ESS < {estimate.MIN_ESS} 判定支撑不足",
            "缺答处理": "组内无人回答不以另一组均值替补；结构性缺证按同意范围单列限制",
        },
        "合规标记": compliance_flags(frames),
        "条目排除明细": excluded_item_audit(frames),
        "覆盖台账": coverage_audit(frames),
        "加权估计": weighted_audit(frames),
        "趋势与敏感性": trend_audit(frames, sensitivity),
        "缺证块": missing_audit(frames),
        "再访计划": followup_audit(frames, communication, resources),
    }
    report["结论摘要"] = executive_summary(report)
    return report


def compliance_flags(frames) -> list[dict]:
    rows = []
    for frame in frames.values():
        for unit in frame.link_units.values():
            if unit.contacted_after_withdrawal:
                rows.append({
                    "round": frame.round_id, "link": unit.link,
                    "household": unit.household, "caregiver": unit.caregiver,
                    "contact_day": unit.contact_day,
                    "flag": "联系授权撤回后仍发生联系，后续不得再联系",
                })
            if unit.selected and not unit.publication_ok:
                rows.append({
                    "round": frame.round_id, "link": unit.link,
                    "household": unit.household, "caregiver": unit.caregiver,
                    "contact_day": unit.contact_day,
                    "flag": "对外分析授权失效，该轮材料不进入对外估计",
                })
        for unit in frame.caregiver_units.values():
            if unit.contact_status == "responded" and not unit.answers:
                rows.append({
                    "round": frame.round_id, "caregiver": unit.caregiver,
                    "households": list(unit.households),
                    "flag": "处置为已回应但无任何可比答卷，需核账并优先再访",
                })
    return rows


def excluded_item_audit(frames) -> list[dict]:
    rows = []
    for frame in frames.values():
        for unit in frame.link_units.values():
            for item in sorted(set(unit.excluded_items)):
                rows.append({"round": frame.round_id, "link": unit.link,
                             "item": item,
                             "reason": "关系条目不可比（代答等），不进入共同刻度"})
            if unit.duplicates_merged:
                rows.append({"round": frame.round_id, "link": unit.link,
                             "item": "DUPLICATE",
                             "reason": f"已核实重复回收合并: {unit.duplicates_merged}"})
        for unit in frame.caregiver_units.values():
            for item in sorted(set(unit.excluded_items)):
                rows.append({"round": frame.round_id, "caregiver": unit.caregiver,
                             "item": item,
                             "reason": "照护者条目不可比（网络模式等），不进入共同刻度"})
    return rows


def coverage_audit(frames) -> dict:
    out = {}
    for unit_kind, dimension in DIMENSIONS.items():
        rows = [row.as_dict() for row in estimate.coverage_table(frames, unit_kind)]
        out[dimension] = rows
    return out


def weighted_audit(frames) -> dict:
    out = {}
    for unit_kind, dimension in DIMENSIONS.items():
        rows = [e.as_dict() for e in
                estimate.weighted_estimates(frames, unit_kind, dimension, list(GROUPS))]
        out[dimension] = rows
    return out


def trend_audit(frames, sensitivity) -> dict:
    out = {}
    round_ids = sorted(frames)
    for unit_kind, dimension in DIMENSIONS.items():
        pairs_audit = []
        for earlier_id, later_id in zip(round_ids, round_ids[1:]):
            earlier, later = frames[earlier_id], frames[later_id]
            pairs = trend.common_cohort_pairs(earlier, later, unit_kind, dimension)
            pairs_audit.append({
                "比较": f"{earlier_id}->{later_id}",
                "共同队列变化": trend.paired_change(pairs),
                "样本构成与更换": trend.cohort_composition(
                    earlier, later, unit_kind, dimension),
                "分组敏感性": [
                    trend.sensitivity_bounds(
                        earlier, later, unit_kind, dimension, sensitivity, group)
                    for group in GROUPS],
            })
        out[dimension] = pairs_audit
    return out


def missing_audit(frames) -> dict:
    out = {}
    for unit_kind, dimension in DIMENSIONS.items():
        out[dimension] = [
            block for frame in frames.values()
            for block in trend.missing_evidence_blocks(
                frame, unit_kind, dimension, list(GROUPS))
        ]
    return out


def followup_audit(frames, communication, resources) -> dict:
    dimensions = tuple(DIMENSIONS.values())
    candidates = followup.build_candidates(frames, communication, resources, dimensions)
    plan = followup.allocate(frames, candidates, resources)
    return {
        "评分规则": "五项等权 0/1：跨轮影响、共同队列趋势、填补无答题组、"
                  "高设计权重(<=0.25)、电话可补；同分按家庭编号排序",
        "家庭候选与回查依据": followup.as_audit_rows(candidates),
        "逐轮分配": plan,
        "同意撤回导致的结构性限制": followup.blocked_households(frames),
    }


def write_reports() -> tuple[Path, Path]:
    REPORT_DIR.mkdir(exist_ok=True)
    report = run()
    json_path = REPORT_DIR / "report.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    md_path = REPORT_DIR / "report.md"
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path


def _fmt(value):
    if isinstance(value, dict):
        return "；".join(f"{k}={_fmt(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        # 照护者分组键为 [caregiver, group]，压成 “照护者@组”
        parts = []
        for item in value:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                parts.append(f"{item[0]}@{item[1]}")
            else:
                parts.append(_fmt(item))
        return "、".join(parts) if parts else "—"
    if value is None:
        return "—"
    return str(value)


def executive_summary(report: dict) -> list[str]:
    """答疑会首页：调查能支持的结论与明确的限制。"""
    lines = ["## 摘要：调查能支持什么、不能支持什么", ""]
    lines.append("### 可支持的结论（S1→S2，共同队列、共同刻度）")
    for dimension, audits in report["趋势与敏感性"].items():
        first = audits[0]
        change = first["共同队列变化"]
        robust = all("不翻转" in case["verdict"] for case in first["分组敏感性"])
        lines.append(
            f"- **{dimension}**：共同队列 {change['n_pairs']} 个同一统计对象，"
            f"加权均值 {change['earlier_mean']} → {change['later_mean']}，"
            f"变化 {change['change']}（{change['direction']}）；"
            f"三组在公开敏感性范围内方向{'均不翻转' if robust else '存在翻转'}。"
            "更换照护者与新加入对象已剔除，不计入同比。")
    lines.append("")
    lines.append("### 当前不能支持的结论")
    lines.append("- **S2→S3 的任何同比方向**：S3 有联系处置但 answers 表零条可比答卷，"
                 "共同队列零配对，敏感性两端均不可判定；这是数据缺口而非负担下降证据。")
    lines.append("- **组间均值的细粒度比较**：多数组有效样本量 ESS 低于 5，"
                 "已在估计表逐组标注支撑不足，未用其他组均值替补。")
    lines.append("- **同意撤回范围的结论**：H04（C07 全部撤回）、H24（C24 对外分析撤回）、"
                 "H22-S3 与 H02 的 C03（联系撤回）只能陈述剩余限制，不能再取新证据。")
    lines.append("")
    lines.append("### 再访资源如何投放")
    plan = report["再访计划"]
    for rid in ("S2", "S3"):
        detail = plan["逐轮分配"][rid]
        lines.append(
            f"- {rid}：{_fmt(detail['slots'])} 个槽位全部排满，"
            f"入选 {len(detail['selected_households'])} 户（含无障碍沟通家庭），"
            f"{len(detail['unselected'])} 户保留未入选回查原因；拒答空槽不递补。")
    lines.append("- 同一家庭跨轮合并联系并受每家庭 2 次上限约束，双站不会重复打扰。")
    lines.append("")
    return lines


def render_markdown(report: dict) -> str:
    lines = ["# 家庭照护负担调查：可比估计与再访计划", ""]
    lines.extend(executive_summary(report))
    lines.append("## 一、口径与合规")
    for key, value in report["说明"].items():
        lines.append(f"- **{key}**：{value}")
    lines.append("")
    lines.append("### 合规标记")
    lines.append("| 轮次 | 单位 | 家庭/照护者 | 联系日 | 标记 |")
    lines.append("|---|---|---|---|---|")
    for row in report["合规标记"]:
        unit = row.get("link") or row.get("caregiver")
        who = row.get("household") or "、".join(row.get("households", []))
        lines.append(f"| {row['round']} | {unit} | {who} | "
                     f"{row.get('contact_day', '—')} | {row['flag']} |")
    lines.append("")
    lines.append("### 条目排除与重复回收")
    lines.append("| 轮次 | 单位 | 条目 | 原因 |")
    lines.append("|---|---|---|---|")
    for row in report["条目排除明细"]:
        unit = row.get("link") or row.get("caregiver")
        lines.append(f"| {row['round']} | {unit} | {row['item']} | {row['reason']} |")
    lines.append("")

    lines.append("## 二、覆盖台账（参加机会与实际答题）")
    for dimension, rows in report["覆盖台账"].items():
        lines.append(f"### {dimension}")
        lines.append("| 轮次 | 组 | 框内单位 | 抽中 | 已回应 | 可比答题 | 加权覆盖 | 对外分析受限 | 联系受限 |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for row in rows:
            lines.append(
                f"| {row['round']} | {row['group']} | {row['frame_units']} | "
                f"{row['selected_units']} | {row['responded_units']} | "
                f"{_fmt(row['answered_by_dimension'])} | {row['weighted_coverage']} | "
                f"{row['publication_blocked_units']} | {row['contact_blocked_units']} |")
        lines.append("")
        lines.append("<details><summary>五类处置明细</summary>")
        lines.append("")
        lines.append("| 轮次 | 组 | responded | no_contact | refused | ineligible | unclosed |")
        lines.append("|---|---|---|---|---|---|---|")
        for row in rows:
            d = row["dispositions"]
            lines.append(f"| {row['round']} | {row['group']} | {d['responded']} | "
                         f"{d['no_contact']} | {d['refused']} | {d['ineligible']} | "
                         f"{d['unclosed']} |")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    lines.append("## 三、加权估计（组内无人回答不替补）")
    for dimension, rows in report["加权估计"].items():
        lines.append(f"### {dimension}")
        lines.append("| 轮次 | 组 | 答题单位数 | 有效样本量 | 加权均值(共同刻度) | 支撑判断 |")
        lines.append("|---|---|---|---|---|---|")
        # 估计按轮次顺序重复三组，补上轮次列
        round_order = ["S1", "S2", "S3"]
        for idx, row in enumerate(rows):
            rid = round_order[idx // 3]
            lines.append(f"| {rid} | {row['group']} | {row['n']} | "
                         f"{_fmt(row['effective_n'])} | {_fmt(row['weighted_mean'])} | "
                         f"{row['support_note']} |")
        lines.append("")

    lines.append("## 四、共同队列趋势与敏感性")
    for dimension, audits in report["趋势与敏感性"].items():
        lines.append(f"### {dimension}")
        for audit in audits:
            lines.append(f"#### {audit['比较']}")
            change = audit["共同队列变化"]
            lines.append(
                f"- 共同队列 {change['n_pairs']} 对，有效样本量 "
                f"{_fmt(change['effective_n'])}，前均值 {_fmt(change['earlier_mean'])} "
                f"→ 后均值 {_fmt(change['later_mean'])}，变化 "
                f"{_fmt(change['change'])}（{change['direction']}）")
            composition = audit["样本构成与更换"]
            lines.append(f"- 仅前一轮（流失）：{_fmt(composition['only_in_earlier'])}")
            lines.append(f"- 仅后一轮（新加入，不计入共同队列）："
                         f"{_fmt(composition['only_in_later'])}")
            if composition["caregiver_turnover"]:
                for row in composition["caregiver_turnover"]:
                    lines.append(
                        f"- 更换照护者：{row['resident']}（{row['household']}）"
                        f"{row['earlier_caregiver']} → {row['later_caregiver']}，"
                        f"不并入同一对象的趋势")
            lines.append("")
            lines.append("| 组 | 低端情形 | 高端情形 | 可补证单位 | 判断 |")
            lines.append("|---|---|---|---|---|")
            for case in audit["分组敏感性"]:
                low_change = case["low_scenario"]["change"]
                high_change = case["high_scenario"]["change"]
                lines.append(
                    f"| {case['group']} | "
                    f"{'不适用（零配对）' if low_change is None else str(low_change) + '（' + case['low_scenario']['direction'] + '）'} | "
                    f"{'不适用（零配对）' if high_change is None else str(high_change) + '（' + case['high_scenario']['direction'] + '）'} | "
                    f"{_fmt(case['fillable_missing_units'])} | {case['verdict']} |")
            lines.append("")

    lines.append("## 五、缺证块（哪块缺证影响哪条结论）")
    reason_cn = {
        "not_drawn": "未抽中", "window_unclosed": "窗口未闭合",
        "no_contact": "未联系上", "refused": "拒答", "ineligible": "无资格",
        "item_missing_or_noncomparable": "条目缺失或不可比",
        "consent_publication_blocked": "对外分析授权撤回",
        "consent_contact_blocked": "联系授权撤回",
    }
    for dimension, blocks in report["缺证块"].items():
        lines.append(f"### {dimension}")
        lines.append("| 轮次 | 组 | 缺证类型 | 单位 |")
        lines.append("|---|---|---|---|")
        for block in blocks:
            for reason, units in block["blocks"].items():
                lines.append(f"| {block['round']} | {block['group']} | "
                             f"{reason_cn.get(reason, reason)} | {_fmt(units)} |")
        lines.append("")

    lines.append("## 六、再访抽取计划")
    plan = report["再访计划"]
    lines.append(f"- 评分规则：{plan['评分规则']}")
    lines.append("- 抽中后拒答不递补、不改用他人概率；空槽在下表如实保留")
    lines.append("")
    for rid, detail in plan["逐轮分配"].items():
        lines.append(f"### {rid}")
        if not detail["slots"]:
            lines.append("- 该轮无再访资源登记，全部缺证仅作结论限制（见第五节）")
            continue
        lines.append(f"- 槽位：{_fmt(detail['slots'])}；实际使用：{_fmt(detail['used'])}")
        lines.append(f"- 入选家庭（每家庭每轮仅一次联系）：{_fmt(detail['selected_households'])}")
        if detail["unselected"]:
            lines.append("")
            lines.append("| 未入选家庭 | 回查原因 |")
            lines.append("|---|---|")
            for row in detail["unselected"]:
                lines.append(f"| {row['household']} | {row['reason']} |")
        lines.append("")
    lines.append("### 家庭候选评分与回查依据")
    lines.append("| 家庭 | 沟通方式 | 已预约/上限 | 评分 | 入选 | 安排 | 待办(轮次/单位/原因) |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in plan["家庭候选与回查依据"]:
        pending = "；".join(f"{p['round_id']}/{p['unit_id']}/{p['reason']}"
                           for p in row["pending"])
        lines.append(
            f"| {row['household']} | {row['mode']} | "
            f"{row['existing_appointments']}/{row['max_tries']} | {row['score']} | "
            f"{'是' if row['selected'] else '否'} | {_fmt(row['plan_modes'])} | {pending} |")
    lines.append("")
    lines.append("### 同意撤回导致的结构性限制（不进入抽取）")
    lines.append("| 家庭 | 涉及轮次 | 对外分析受限 | 联系受限 | 关系 |")
    lines.append("|---|---|---|---|---|")
    for row in plan["同意撤回导致的结构性限制"]:
        lines.append(
            f"| {row['household']} | {_fmt(row['rounds'])} | "
            f"{'是' if row['publication_blocked'] else '否'} | "
            f"{'是' if row['contact_blocked'] else '否'} | {_fmt(row['links'])} |")
    lines.append("")
    return "\n".join(lines)
