# 家庭照护负担调查的可比估计与再访设计

咨询组管理的两轮授权、照护关系与问卷抽样记录。 所有人员、服务机构和业务凭证均为合成资料。

caregiver 为匿名照护人代号，resident 为匿名老人代号，household 为联系单元。联系人可以承担多个老人的照护任务。日期采用 UTC+08:00。probability 记录设计给出的此次获抽概率。个人条目按照护者统计，服务条目从对应老人照护关系统计。

## 资料查阅

需要 Python 3.11.2，查看资料与运行资料检查只用标准库。CSV 使用 UTF-8，首行为字段名。空字段表示该项未填写或不适用，具体含义按各表约定。

```sh
python3 catalog.py
python3 -m unittest discover -s tests -v
```

例如，`python3 catalog.py --table survey_rounds` 可读取该表原始记录。资料检查核对结构、唯一键及部分业务引用。

## 可比估计与再访工程

`analysis/` 在不改动原始台账的前提下，按项目口径重建统计对象并产出可复核报告：

- `data.py`：交换表的类型化读取。
- `policy.py`：发放时有效的照护关系（左闭右开）、同意撤回适用范围、双站中心同次抽签的入样概率、照护者多关系概率合并、条目可比性与共同刻度、重复回收并查集。
- `build.py`：逐轮构建关系单位（服务条目）与照护者单位（个人条目），挂接处置、答卷与合规标记；撤回材料不进入估计。
- `estimate.py`：参加机会与实际答题覆盖、设计权重（1/π）、加权均值与有效样本量 ESS；组内无人回答只标注不替补。多组照护者按关系份额分配，组间可加总回照护者总数。
- `trend.py`：共同队列配对（更换照护者不并入同一对象）、样本构成/人员更换/真实变化分解、公开敏感性范围内的翻转诊断与缺证块定位。
- `followup.py`：按仍可联系且可披露的对象生成家庭级再访候选，五项等权评分、沟通方式与每家庭联系上限约束、槽位分配；拒答不递补，未入选对象保留回查原因。
- `report.py` / `cli.py`：汇总 JSON 与 Markdown 报告。

```sh
# 隔离模式运行（不读取 PYTHONPATH 等环境变量）
python3 -I run_analysis.py
python3 -I run_analysis.py --json-only
# 全部规则与集成测试
python3 -m unittest discover -s tests -v
```

输出写入 `reports/report.json` 与 `reports/report.md`（该目录不入库，可随时重建）。
新收回的答卷按原抽签登记的设计概率纳入估计，无需调整既有对象权重。

## 交换表

- `survey_rounds.csv`。抽样框日期及招募结束日。 主键由 `round` 确定。
- `item_crosswalk.csv`。两版量表的条目、单位和可比模式。仅在 direction 和 mode 相同且 comparable=1 时按 scale 到共同刻度。 主键由 `instrument`、`item` 确定。
- `care_links.csv`。家庭、照护人与照护对象的有效关系。 主键由 `link` 确定。
- `consent.csv`。授权适用范围为联系、对外分析或两者。撤回从登记日期适用。 主键由 `caregiver`、`effective`、`scope` 确定。
- `draws.csv`。抽样登记。双站同一关系的名单由中心同次抽签。不同照护关系分别独立抽取。 主键由 `sample` 确定。
- `contacts.csv`。已实施的联系和最终或待决处置。 主键由 `sample`、`day` 确定。
- `answers.csv`。原始答题及作答身份。无行表示该题无答复。 主键由 `sample`、`item` 确定。
- `duplicate_proofs.csv`。已核实两份回收对应同一答题来源。 主键由 `left`、`right` 确定。
- `sensitivity.csv`。共同刻度上的可接受缺答范围。 主键由 `dimension`、`group` 确定。
- `followup_resources.csv`。再访可用工作量及一次家庭联系的模式约束。 主键由 `round`、`mode` 确定。
- `communication.csv`。有特殊沟通安排或已有联系约定的家庭。 主键由 `household` 确定。
