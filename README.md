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

## 交换表

- `survey_rounds.csv`。抽样框日期及招募结束日。 主键由 `round` 确定。
- `item_crosswalk.csv`。两版量表的条目、单位和可比模式。仅在 direction 和 mode 相同且 comparable=1 时按 scale 到共同刻度。 主键由 `instrument`、`item` 确定。
- `care_links.csv`。家庭、照护人与照护对象的有效关系。 主键由 `link` 确定。
- `consent.csv`。授权适用范围为联系、对外分析或两者。撤回从登记日期适用。 主键由 `caregiver`、`effective`、`scope` 确定。
- `draws.csv`。抽样登记。双站同一关系的名单由中心同次抽签，不能将该关系的重复发放视为独立抽签。 主键由 `sample` 确定。
- `contacts.csv`。已实施的联系和最终或待决处置。 主键由 `sample`、`day` 确定。
- `answers.csv`。原始答题及作答身份。无行表示该题无答复。 主键由 `sample`、`item` 确定。
- `duplicate_proofs.csv`。已核实两份回收对应同一答题来源。 主键由 `left`、`right` 确定。
- `sensitivity.csv`。共同刻度上的可接受缺答范围。 主键由 `dimension`、`group` 确定。
- `followup_resources.csv`。再访可用工作量及一次家庭联系的模式约束。 主键由 `round`、`mode` 确定。
- `communication.csv`。有特殊沟通安排或已有联系约定的家庭。 主键由 `household` 确定。
