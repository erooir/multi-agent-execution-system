# 航智下游接口字段手册 V1.1.0

[联调步骤与错误处理](DOWNSTREAM_V1.md) · [OpenAPI 3.1](contracts/downstream-v1.openapi.json) · [离线样例清单](examples/downstream-v1/manifest.json)

所有编号均为字符串。文中的名称、编号、耗时和结果均为合成示例。请换成现场项目与目录中的实际值。表中“必返”表示必须存在该键，类型含 null 时可传空值。严格校验 JSON 类型和未知字段。

## E1　区域或事件综述

`POST /v1/events/summary`

区域与事件综述都返回非空 areas。pending 可为空数组。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `topic` | string | 是 | 综述对象或研究主题。最少字符 1。最多字符 200 |
| `period` | string / null | 否 | 资料时段，省略按资料实际范围。每项为 YYYY-MM-DD/YYYY-MM-DD。默认 `null` |
| `focus` | array(string) / null | 否 | 按关注顺序列出需要覆盖的方面。最少项 1。最多项 16。最少字符 1。最多字符 200。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-E1",
  "topic": "南园图书馆开放服务",
  "period": "2026-03-01/2026-03-28",
  "focus": [
    "分区开放情况"
  ]
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-E1",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Summary`

`GET /v1/runs/run-E1/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `overview` | string | 是 | 总体综述。最少字符 1。最多字符 12000 |
| `areas` | array(object) | 是 | 区域综述与事件综述都必须给出分区数组。最少项 1 |
| `areas[].area` | string | 是 | 分区名。最少字符 1。最多字符 12000 |
| `areas[].summary` | string | 是 | 该分区的摘要。最少字符 1。最多字符 12000 |
| `pending` | array(string) | 是 | 待核实事项，无则空数组。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "overview": "三月前 28 天两个阅览区均开放。",
  "areas": [
    {
      "area": "东区",
      "summary": "持续开放。"
    },
    {
      "area": "西区",
      "summary": "本月开放。"
    }
  ],
  "pending": [
    "月末其余日期暂无记录。"
  ]
}
```

## E2　多阶段变化分析

`POST /v1/events/change`

按起始日升序提交 2 至 32 期，允许三期及以上。区间须有效且不重复。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `topic` | string | 是 | 比较对象。最少字符 1。最多字符 200 |
| `periods` | array(string) | 是 | 至少两个比较时段，允许多期。最少项 2。最多项 32。每项为 YYYY-MM-DD/YYYY-MM-DD |
| `question` | string / null | 否 | 具体比较问题或补充说明。最少字符 1。最多字符 2000。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-E2",
  "topic": "南园图书馆开放服务",
  "periods": [
    "2026-01-01/2026-01-28",
    "2026-02-01/2026-02-28",
    "2026-03-01/2026-03-28"
  ],
  "question": "哪些分区开放情况发生变化？"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-E2",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Changes`

`GET /v1/runs/run-E2/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `changes` | array(string) | 是 | 按阶段列出的变化事项。最少字符 1。最多字符 12000 |
| `continuing` | array(string) | 是 | 持续存在的现象。最少字符 1。最多字符 12000 |
| `judgment` | string | 是 | 总体判断和修订说明。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "changes": [
    "一月仅东区开放。",
    "二月与一月相同。",
    "三月西区开放。"
  ],
  "continuing": [
    "东区各期均开放。"
  ],
  "judgment": "第三期新增西区开放，比较仅覆盖各月前 28 天。"
}
```

## E3　多源交叉核验

`POST /v1/events/verify`

可提交包含多项陈述的问题。智能体根据证据决定拆分方式，并区分同源转述和独立印证。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `question` | string | 是 | 待核对的陈述，允许多项，由智能体根据证据拆分。最少字符 1。最多字符 2000 |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-E3",
  "question": "三月两个阅览区是否都开放，公告与登记表是否一致？"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-E3",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Verification`

`GET /v1/runs/run-E3/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `finding` | string | 是 | 核验结论。最少字符 1。最多字符 12000 |
| `sources` | array(string) | 是 | 所据资料说明，标注同源关系。最少项 1。最少字符 1。最多字符 12000 |
| `confirmed` | array(string) | 是 | 已核实事项。最少字符 1。最多字符 12000 |
| `conflicts` | array(string) | 是 | 相互矛盾或仍有争议的事项。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "finding": "在记录范围内一致。",
  "sources": [
    "同一份材料中对公告与登记表的转述，非独立原件。"
  ],
  "confirmed": [
    "三月前 28 天两区均开放。"
  ],
  "conflicts": []
}
```

## R1　前沿技术发现

`POST /v1/research/discover`

tracking 给出跟踪对象，recommendations 给出下一步建议。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `topic` | string | 是 | 综述对象或研究主题。最少字符 1。最多字符 200 |
| `period` | string / null | 否 | 资料时段，省略按资料实际范围。每项为 YYYY-MM-DD/YYYY-MM-DD。默认 `null` |
| `focus` | array(string) / null | 否 | 按关注顺序列出需要覆盖的方面。最少项 1。最多项 16。最少字符 1。最多字符 200。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-R1",
  "topic": "图书标签识别",
  "focus": [
    "方法",
    "后续验证"
  ]
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-R1",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Discovery`

`GET /v1/runs/run-R1/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `direction` | string | 是 | 研究方向。最少字符 1。最多字符 12000 |
| `problem` | string | 是 | 研究问题。最少字符 1。最多字符 12000 |
| `methods` | array(string) | 是 | 代表性方法。最少字符 1。最多字符 12000 |
| `progress` | string | 是 | 进展和代表性成果。最少字符 1。最多字符 12000 |
| `tracking` | array(string) | 是 | 后续需跟踪的对象或指标。最少字符 1。最多字符 12000 |
| `recommendations` | array(string) | 是 | 建议采取的研究或核查动作。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "direction": "纸质标签识别",
  "problem": "兼顾识别率和耗时。",
  "methods": [
    "模板匹配",
    "轮廓匹配"
  ],
  "progress": "同条件下乙的识别率较高，耗时较长。",
  "tracking": [
    "识别率",
    "耗时"
  ],
  "recommendations": [
    "补充重复试验。"
  ]
}
```

## R2　技术进展跟踪

`POST /v1/research/track`

首次必须传 topic。无基线时 previous、change、revision 可为 null。首次无复测时 replication 也为 null。更新可以继承原主题与时段。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `topic` | string / null | 否 | 研究方向，首次必填，更新时可继承。最少字符 1。最多字符 200。默认 `null` |
| `periods` | array(string) / null | 否 | 一个或多个跟踪期。最少项 1。最多项 32。每项为 YYYY-MM-DD/YYYY-MM-DD。默认 `null` |
| `question` | string / null | 否 | 需解释的变化或复测问题。最少字符 1。最多字符 2000。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-R2",
  "topic": "图书标签识别",
  "periods": [
    "2026-03-01/2026-03-28"
  ],
  "question": "首次梳理现有结果。"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-R2",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Tracking`

`GET /v1/runs/run-R2/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `previous` | string / null | 是 | 此前情况，缺少前期依据时为 null。最少字符 1。最多字符 12000 |
| `change` | string / null | 是 | 本期变化，无法比较时为 null。最少字符 1。最多字符 12000 |
| `progress` | string | 是 | 当前路线、研究团队、结果与分歧。最少字符 1。最多字符 12000 |
| `replication` | string / null | 是 | 复测或复现结果，未提供时为 null。最少字符 1。最多字符 12000 |
| `revision` | string / null | 是 | 对原结论的修订，首次无原结论时为 null。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "previous": null,
  "change": null,
  "progress": "两种方法已有同条件测试，尚无复测。",
  "replication": null,
  "revision": null
}
```

## R3　文献与图表问答

`POST /v1/research/qa`

纯文本保留 records 空数组。若有统计结果，记录形如 `{"scheme":"甲","total":10,"matched":8,"rate":"80%"}`。核对比例与计数，禁止零分母。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `question` | string | 是 | 本次问题，追问时只写新问题。最少字符 1。最多字符 2000 |
| `reference` | string / null | 否 | 指定页、图、表或附录，如第 2 页表 1。最少字符 1。最多字符 200。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-R3",
  "question": "南园图书馆设有哪两个阅览区？",
  "reference": "南园开放记录的分区说明"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-R3",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Answer`

`GET /v1/runs/run-R3/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `answer` | string | 是 | 本轮答复。最少字符 1。最多字符 12000 |
| `method_source` | string / null | 是 | 方法、条款或附录出处，无此项时为 null。最少字符 1。最多字符 12000 |
| `data_source` | string / null | 是 | 数据出处或页码、图表位置，无此项时为 null。最少字符 1。最多字符 12000 |
| `records` | array(object) | 是 | 可复算记录，纯文本问答仍返回空数组 [] |
| `records[].scheme` | string | 是 | 方案或分组名称。最少字符 1。最多字符 12000 |
| `records[].total` | integer | 是 | 样本总数。大于 0 |
| `records[].matched` | integer | 是 | 符合条件的记录数。最小值 0 |
| `records[].rate` | string | 是 | matched / total 的百分比字符串，最多四位小数 |

完整业务结果

```json
{
  "answer": "东区和西区。",
  "method_source": null,
  "data_source": "南园开放记录的分区说明",
  "records": []
}
```

## R4　技术方案比较

`POST /v1/research/compare`

至少两个方案，每个方案与指标组合恰好一条，总数不超过 64。百分比 80% 的 value 为 80。非百分比 rate 为 null。缺测时 value、rate、meets_target 均为 null。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `schemes` | array(string) | 是 | 待比较方案名称，至少两个。最少项 2。最多项 16。最少字符 1。最多字符 200 |
| `metrics` | array(string) | 是 | 按优先级从高到低给出指标名称。最少项 1。最多项 16。最少字符 1。最多字符 200 |
| `question` | string / null | 否 | 评价要求，可注明目标值、单位和比较条件。最少字符 1。最多字符 2000。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-R4",
  "schemes": [
    "甲",
    "乙"
  ],
  "metrics": [
    "识别率",
    "耗时"
  ],
  "question": "要求识别率至少 85%，耗时不超过 3 秒。"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-R4",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=Comparison`

`GET /v1/runs/run-R4/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `comparison` | array(object) | 是 | 每个方案与指标组合恰好一条。最少项 2。最多项 64 |
| `comparison[].scheme` | string | 是 | 与请求一致的方案名称。最少字符 1。最多字符 200 |
| `comparison[].metric` | string | 是 | 与请求一致的指标名称。最少字符 1。最多字符 200 |
| `comparison[].value` | number / null | 是 | 原单位下的数值，百分数 78% 填 78，未知为 null |
| `comparison[].unit` | string | 是 | 计量单位，如 %、秒、件。最少字符 1。最多字符 200 |
| `comparison[].rate` | string / null | 是 | 百分比字符串，非百分比或未知为 null |
| `comparison[].meets_target` | boolean / null | 是 | 是否达标，无依据或未设目标时为 null |
| `difference` | string | 是 | 差异、适用条件和可比性。最少字符 1。最多字符 12000 |
| `recommendation` | string | 是 | 综合评价建议及依据。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "comparison": [
    {
      "scheme": "甲",
      "metric": "识别率",
      "value": 80,
      "unit": "%",
      "rate": "80%",
      "meets_target": false
    },
    {
      "scheme": "甲",
      "metric": "耗时",
      "value": 2,
      "unit": "秒",
      "rate": null,
      "meets_target": true
    },
    {
      "scheme": "乙",
      "metric": "识别率",
      "value": 90,
      "unit": "%",
      "rate": "90%",
      "meets_target": true
    },
    {
      "scheme": "乙",
      "metric": "耗时",
      "value": 3,
      "unit": "秒",
      "rate": null,
      "meets_target": true
    }
  ],
  "difference": "在相同照明与样本条件下乙较准确，甲较快。",
  "recommendation": "乙满足两项要求，建议复测。"
}
```

## G1　空间要素分析

`POST /v1/geo/overview`

首次必须传 topic 和 period。question 和 report 必须且只能选一个。追问可继承主题和时段。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `topic` | string / null | 否 | 研究区域或对象，首次必填。最少字符 1。最多字符 200。默认 `null` |
| `question` | string / null | 否 | 问答时必填，与 report 二选一。最少字符 1。最多字符 2000。默认 `null` |
| `report` | object / null | 否 | 需要报告时传入，与 question 二选一。默认 `null` |
| `report.topic` | string | 是 | 报告标题。最少字符 1。最多字符 200 |
| `report.sections` | array(string) | 是 | 章节名，按交付顺序填写。最少项 1。最多项 16。最少字符 1。最多字符 200 |
| `report.length` | integer | 是 | 期望正文篇幅，按中文字符数计，为写作目标。最小值 1。最大值 4000 |
| `period` | string / null | 否 | 统一资料时段，首次必填，追问可继承。每项为 YYYY-MM-DD/YYYY-MM-DD。默认 `null` |
| `reference` | string / null | 否 | 可选的资料图号、图斑编号或文字描述。最少字符 1。最多字符 200。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求 · 问答

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-G1",
  "topic": "南园图书馆开放服务",
  "period": "2026-03-01/2026-03-28",
  "question": "本期西区是否开放？",
  "reference": "南园开放记录"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-G1",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=GeoAnswer`

`GET /v1/runs/run-G1/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `profile` | string | 是 | 研究对象概况。最少字符 1。最多字符 12000 |
| `feature` | string | 是 | 所关注的要素。最少字符 1。最多字符 12000 |
| `location` | string | 是 | 资料中的位置说明。最少字符 1。最多字符 12000 |
| `answer` | string | 是 | 问题答复。最少字符 1。最多字符 12000 |
| `sources` | array(string) | 是 | 所依据的来源说明。最少项 1。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "profile": "南园图书馆分两个阅览区。",
  "feature": "开放情况",
  "location": "南园图书馆西区",
  "answer": "三月前 28 天西区开放。",
  "sources": [
    "南园开放记录"
  ]
}
```

### 完整请求 · 报告

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-G1-2",
  "topic": "南园图书馆开放服务",
  "period": "2026-01-01/2026-03-28",
  "report": {
    "topic": "南园分区开放情况",
    "sections": [
      "东区",
      "西区"
    ],
    "length": 100
  }
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-G1-2",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=GeoReport`

`GET /v1/runs/run-G1-2/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `title` | string | 是 | 报告标题。最少字符 1。最多字符 12000 |
| `summary` | string | 是 | 报告摘要。最少字符 1。最多字符 12000 |
| `sections` | array(object) | 是 | 按指定章节顺序组织的正文。最少项 1 |
| `sections[].name` | string | 是 | 章节名。最少字符 1。最多字符 12000 |
| `sections[].text` | string | 是 | 章节正文。最少字符 1。最多字符 12000 |
| `sources` | array(string) | 是 | 所依据的来源说明。最少项 1。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "title": "南园分区开放情况",
  "summary": "东区持续开放，西区三月开放。",
  "sections": [
    {
      "name": "东区",
      "text": "记录覆盖一至三月各月前 28 天，东区均开放。"
    },
    {
      "name": "西区",
      "text": "前两期未开放，第三期开放。登记表和公告一致。"
    }
  ],
  "sources": [
    "南园开放记录"
  ]
}
```

## G2　地理环境变化研判

`POST /v1/geo/change`

首次必须传 topic 和至少两期 periods。问答与 G1 同格式。报告按 report.topic 和 report.sections 的原始顺序交付。

### 请求字段

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 已授权项目编号。最少字符 1。最多字符 100 |
| `idempotency_key` | string | 是 | 本项目和账号内唯一的提交键，同内容重试沿用。最少字符 1。最多字符 140 |
| `source_ids` | array(string) | 否 | 预先登记的项目来源键，非路径。追问时只需给新增来源。最多项 32。最少字符 1。最多字符 200 |
| `public_egress_authorized` | boolean | 是 | 每次必须显式为 true 才能提交模型任务，未授权拒绝外发 |
| `parent_run_id` | string / null | 否 | 同项目、同账号、同业务的已完成运行编号。追问或补充时提供。最少字符 1。最多字符 100。默认 `null` |
| `workflow_id` | string / null | 否 | 已保存的技能流程编号，省略时由平台规划。最少字符 1。最多字符 100。默认 `null` |
| `workflow_version` | integer / null | 否 | 显式引用流程时必须指定的不可变版本。最小值 1。默认 `null` |
| `service_class` | batch / interactive / null | 否 | 默认问答走 interactive，其他走 batch。默认 `null` |
| `topic` | string / null | 否 | 研究区域或对象，首次必填。最少字符 1。最多字符 200。默认 `null` |
| `question` | string / null | 否 | 问答时必填，与 report 二选一。最少字符 1。最多字符 2000。默认 `null` |
| `report` | object / null | 否 | 需要报告时传入，与 question 二选一。默认 `null` |
| `report.topic` | string | 是 | 报告标题。最少字符 1。最多字符 200 |
| `report.sections` | array(string) | 是 | 章节名，按交付顺序填写。最少项 1。最多项 16。最少字符 1。最多字符 200 |
| `report.length` | integer | 是 | 期望正文篇幅，按中文字符数计，为写作目标。最小值 1。最大值 4000 |
| `periods` | array(string) / null | 否 | 首次至少两期，后续省略则继承原时段。最少项 2。最多项 32。每项为 YYYY-MM-DD/YYYY-MM-DD。默认 `null` |

### 受理响应字段 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

### 完整请求 · 报告

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-G2",
  "topic": "南园图书馆开放服务",
  "periods": [
    "2026-01-01/2026-01-28",
    "2026-02-01/2026-02-28",
    "2026-03-01/2026-03-28"
  ],
  "report": {
    "topic": "南园分区开放情况",
    "sections": [
      "东区",
      "西区"
    ],
    "length": 100
  }
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-G2",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=GeoReport`

`GET /v1/runs/run-G2/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `title` | string | 是 | 报告标题。最少字符 1。最多字符 12000 |
| `summary` | string | 是 | 报告摘要。最少字符 1。最多字符 12000 |
| `sections` | array(object) | 是 | 按指定章节顺序组织的正文。最少项 1 |
| `sections[].name` | string | 是 | 章节名。最少字符 1。最多字符 12000 |
| `sections[].text` | string | 是 | 章节正文。最少字符 1。最多字符 12000 |
| `sources` | array(string) | 是 | 所依据的来源说明。最少项 1。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "title": "南园分区开放情况",
  "summary": "东区持续开放，西区三月开放。",
  "sections": [
    {
      "name": "东区",
      "text": "记录覆盖一至三月各月前 28 天，东区均开放。"
    },
    {
      "name": "西区",
      "text": "前两期未开放，第三期开放。登记表和公告一致。"
    }
  ],
  "sources": [
    "南园开放记录"
  ]
}
```

### 完整请求 · 问答

```json
{
  "project_id": "demo-project",
  "source_ids": [
    "demo-library"
  ],
  "public_egress_authorized": true,
  "idempotency_key": "sample-G2-2",
  "topic": "南园图书馆开放服务",
  "periods": [
    "2026-01-01/2026-01-28",
    "2026-02-01/2026-02-28",
    "2026-03-01/2026-03-28"
  ],
  "question": "西区何时开放？"
}
```

提交成功 · HTTP 202

```json
{
  "run_id": "run-G2-2",
  "status": "accepted"
}
```

### 结果字段 · HTTP 200 · `result_type=GeoAnswer`

`GET /v1/runs/run-G2-2/result`

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `profile` | string | 是 | 研究对象概况。最少字符 1。最多字符 12000 |
| `feature` | string | 是 | 所关注的要素。最少字符 1。最多字符 12000 |
| `location` | string | 是 | 资料中的位置说明。最少字符 1。最多字符 12000 |
| `answer` | string | 是 | 问题答复。最少字符 1。最多字符 12000 |
| `sources` | array(string) | 是 | 所依据的来源说明。最少项 1。最少字符 1。最多字符 12000 |

完整业务结果

```json
{
  "profile": "南园图书馆分两个阅览区。",
  "feature": "开放情况",
  "location": "南园图书馆西区",
  "answer": "西区仅三月开放。",
  "sources": [
    "南园开放记录"
  ]
}
```

## 查询进度、步骤和依据

`GET /v1/runs/{run_id}`

用 operation 区分业务，用 parent_run_id 关联追问，用 result_type 选择结果结构。终态为 succeeded、partial、failed、cancelled。只有 succeeded 可取结果。不传 detail 也能读到任务关联字段和 missing。

### 请求参数

| 参数 | 位置 | 类型 | 必传 | 含义 |
|---|---|---|---|---|
| `run_id` | path | string | 是 | 业务提交返回的运行编号。仅提交者或有权限的管理员可读。 |
| `detail` | query | boolean | 否 | 默认 false。传 true 取真实步骤和成功结果的引用。 |



完整请求　`GET /v1/runs/run-R3?detail=true`

无请求体。查询参数放在 URL 中，中文按 UTF-8 编码。

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |
| `operation` | string | 是 | 提交时的业务路径，去掉 /v1/ 前缀，如 research/qa |
| `parent_run_id` | string / null | 是 | 追问关联的上一次运行编号，首次提交为 null |
| `result_type` | string | 是 | 本次 /result 成功响应的结构名，地理问答为 GeoAnswer，报告为 GeoReport |
| `step` | string / null | 是 | 当前或最近一步，尚未启动时为 null |
| `reason_code` | string / null | 是 | 异常原因码，正常为空 |
| `missing` | array(string) | 是 | 任务已知的资料缺口，成功后合并审核通过的最终结果中的缺失信息并去重 |
| `steps` | array(object) | 是 | detail=true 时按执行时间返回含修订在内的实际步骤 |
| `steps[].name` | string | 是 | 步骤名称 |
| `steps[].status` | string | 是 | 步骤真实状态 |
| `steps[].elapsed_ms` | integer / null | 是 | 耗时毫秒，未开始为 null |
| `steps[].revision` | integer | 是 | 从 0 开始的修订轮次 |
| `citations` | array(object) | 是 | detail=true 且审核通过时可见的出处 |
| `citations[].source_id` | string | 是 | 项目登记来源键 |
| `citations[].version` | string | 是 | 实际采用的冻结来源版本 |
| `citations[].location` | string | 是 | 页码、字符区间或计算依据 |
| `citations[].excerpt` | string | 是 | 引用片段，最多 450 字符，计算类为定位提示 |
| `citations[].source_url` | string | 是 | 同源且需登录的资料下载路径 |

完整响应

```json
{
  "run_id": "run-R3",
  "status": "succeeded",
  "operation": "research/qa",
  "parent_run_id": null,
  "result_type": "Answer",
  "step": "证据分析",
  "reason_code": null,
  "missing": [],
  "steps": [
    {
      "name": "证据分析",
      "status": "succeeded",
      "elapsed_ms": 850,
      "revision": 0
    }
  ],
  "citations": [
    {
      "source_id": "demo-library",
      "version": "1",
      "location": "字符 7–25",
      "excerpt": "南园图书馆设有东区和西区两个阅览区。",
      "source_url": "/api/v2/task-cases/run-R3/sources/asset-1/download"
    }
  ]
}
```

## 查询审核通过的业务结果

`GET /v1/runs/{run_id}/result`

以下为 R3 示例。200 直接返回本次业务对象，所有其他格式见各业务小节。尚在执行返回 202。失败、部分交付、取消、资料失效或产物校验异常返回 409。

### 请求参数

| 参数 | 位置 | 类型 | 必传 | 含义 |
|---|---|---|---|---|
| `run_id` | path | string | 是 | 业务提交返回的运行编号。仅提交者或有权限的管理员可读。 |



完整请求　`GET /v1/runs/run-R3/result`

无请求体。查询参数放在 URL 中，中文按 UTF-8 编码。

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `answer` | string | 是 | 本轮答复。最少字符 1。最多字符 12000 |
| `method_source` | string / null | 是 | 方法、条款或附录出处，无此项时为 null。最少字符 1。最多字符 12000 |
| `data_source` | string / null | 是 | 数据出处或页码、图表位置，无此项时为 null。最少字符 1。最多字符 12000 |
| `records` | array(object) | 是 | 可复算记录，纯文本问答仍返回空数组 [] |
| `records[].scheme` | string | 是 | 方案或分组名称。最少字符 1。最多字符 12000 |
| `records[].total` | integer | 是 | 样本总数。大于 0 |
| `records[].matched` | integer | 是 | 符合条件的记录数。最小值 0 |
| `records[].rate` | string | 是 | matched / total 的百分比字符串，最多四位小数 |

完整响应

```json
{
  "answer": "东区和西区。",
  "method_source": null,
  "data_source": "南园开放记录的分区说明",
  "records": []
}
```

尚在运行 · HTTP 202

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `run_id` | string | 是 | 本次运行的任务编号，查询及追问均使用此值 |
| `status` | string | 是 | 当前平台状态，同键重放返回最新状态 |

```json
{
  "run_id": "run-R3",
  "status": "running"
}
```

## 查询共享任务并发配额

`GET /v1/runtime`

管理员读取实际任务槽位。初始 revision 为字符串 0，两个上限为 null，沿用共享调度。

### 请求参数

| 参数 | 位置 | 类型 | 必传 | 含义 |
|---|---|---|---|---|
| `pool` | query | shared | 否 | 固定 shared，默认 shared。仅管理员。 |



完整请求　`GET /v1/runtime?pool=shared`

无请求体。查询参数放在 URL 中，中文按 UTF-8 编码。

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `capacity` | integer | 是 | 服务端允许的总任务槽位数 |
| `batch` | integer / null | 是 | 批量上限，首次配置前为 null |
| `interactive` | integer / null | 是 | 交互上限，首次配置前为 null |
| `revision` | string | 是 | 当前版本，未配置为 0 |

完整响应

```json
{
  "capacity": 4,
  "batch": 3,
  "interactive": 1,
  "revision": "1"
}
```

## 按版本更新并发配额

`PUT /v1/runtime`

管理员全量修改。上限之和不超过 capacity。0 暂停该类新领取。在途任务继续运行。过期版本返回 409。

### 请求参数

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `pool` | shared | 是 | 资源池，当前仅支持 shared |
| `revision` | string | 是 | 上次查询获得的版本字符串 |
| `batch` | integer | 是 | 批量任务最多同时运行数，0 表示暂停新领取。最小值 0 |
| `interactive` | integer | 是 | 交互任务最多同时运行数，0 表示暂停新领取。最小值 0 |

完整请求　`PUT /v1/runtime`

```json
{
  "pool": "shared",
  "revision": "1",
  "batch": 2,
  "interactive": 2
}
```

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `capacity` | integer | 是 | 服务端允许的总任务槽位数 |
| `batch` | integer / null | 是 | 批量上限，首次配置前为 null |
| `interactive` | integer / null | 是 | 交互上限，首次配置前为 null |
| `revision` | string | 是 | 当前版本，未配置为 0 |

完整响应

```json
{
  "capacity": 4,
  "batch": 2,
  "interactive": 2,
  "revision": "2"
}
```

## 按智能体与技能查询系统目录

`GET /v1/skills`

返回对象数组，未命中返回 []。只列可用于此编排的已发布、授权且依赖有效的系统技能。

### 请求参数

| 参数 | 位置 | 类型 | 必传 | 含义 |
|---|---|---|---|---|
| `project_id` | query | string | 是 | 本人获授权的项目编号，用于校验访问权限。各项目共用同一技能目录。 |
| `agent_name` | query | string / null | 否 | 智能体名称，精确匹配。省略查询全部可编排智能体。 |
| `skill_name` | query | string / null | 否 | 技能名称或技能 ID，精确匹配。省略查询全部。 |



完整请求　`GET /v1/skills?project_id=demo-project&agent_name=文本分析&skill_name=evidence-analysis`

无请求体。查询参数放在 URL 中，中文按 UTF-8 编码。

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `[].agent_id` | string | 是 | 发布智能体编号 |
| `[].agent_name` | string | 是 | 智能体名称 |
| `[].agent_version` | integer | 是 | 不可变智能体版本 |
| `[].skill_id` | string | 是 | 技能编号 |
| `[].name` | string | 是 | 技能名称 |
| `[].version` | string | 是 | 技能包版本 |
| `[].description` | string | 是 | 用途 |
| `[].input_types` | array(string) | 是 | 允许的来源模态 |
| `[].output_type` | string | 是 | 交接结果类型 |
| `[].tools` | array(string) | 是 | 该技能依赖的工具编号 |

完整响应

```json
[
  {
    "agent_id": "demo-text_analysis",
    "agent_name": "文本分析",
    "agent_version": 1,
    "skill_id": "evidence-analysis",
    "name": "证据分析",
    "version": "1.1.0",
    "description": "根据项目资料回答问题、提取事实和撰写摘要，逐项定位证据并标明信息缺口。",
    "input_types": [
      "text",
      "structured"
    ],
    "output_type": "analysis",
    "tools": [
      "data.list_sources",
      "data.search_sources",
      "data.read_source",
      "data.locate_evidence"
    ]
  }
]
```

## 按描述生成可编辑草稿，不保存也不执行

`POST /v1/workflows/draft`

管理员或项目操作员生成可编辑草稿。草稿返回请求中的 project_id。默认按技能名和关键词本地匹配。传 public_egress_authorized=true 时由模型设计，在随系统安装的本机内存环境中生成并检查流程。默认最多请求一次，一次生成时提供可选技能。将 max_planning_requests 设为 2 至 8 时可按需查看技能详情、咨询和修订，须在总次数内确认方案。整次草稿限 1 元，失败返回错误。两种方式都只返回图，不建任务、不执行、不发布。

### 请求参数

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 生成草稿的项目编号。最少字符 1。最多字符 100 |
| `description` | string | 是 | 自然语言任务描述，支持技能名、先后和并行提示。最少字符 2。最多字符 1200 |
| `agent_id` | string / null | 否 | 限定智能体，不填优先已发布文本分析智能体。最少字符 1。最多字符 100。默认 `null` |
| `public_egress_authorized` | boolean | 否 | true 允许模型根据公开描述和可用技能在隔离环境中生成流程，省略或 false 时只生成本地骨架。默认 `false` |
| `max_planning_requests` | integer | 否 | 模型请求总上限。默认 1 次直接生成，2 至 8 次可按需查阅技能、咨询和修订，须在上限内确认。整次草稿限 1 元。最小值 1。最大值 8。默认 `1` |

完整请求　`POST /v1/workflows/draft`

```json
{
  "project_id": "demo-project",
  "description": "核对原文证据并回答问题"
}
```

授权模型规划时的完整请求

```json
{
  "project_id": "demo-project",
  "description": "核对原文证据并回答问题",
  "public_egress_authorized": true
}
```

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号。最少字符 1。最多字符 100 |
| `name` | string | 是 | 流程名称。最少字符 1。最多字符 100 |
| `nodes` | array(object) | 是 | 技能节点。最少项 1。最多项 16 |
| `nodes[].id` | string | 是 | 图内唯一键，input 为保留字 |
| `nodes[].label` | string | 是 | 节点名称。最少字符 1。最多字符 100 |
| `nodes[].agent_id` | string | 是 | 系统中已发布的智能体编号。最少字符 1。最多字符 100 |
| `nodes[].agent_version` | integer | 是 | 目录中的智能体版本。最小值 1 |
| `nodes[].skill_id` | string | 是 | 该智能体已获授权的技能编号。最少字符 1。最多字符 200 |
| `nodes[].skill_version` | string | 是 | 目录中的技能版本。最少字符 1。最多字符 100 |
| `nodes[].instructions` | string | 是 | 节点处理要求，不改变工具权限。最少字符 1。最多字符 1200 |
| `nodes[].when` | always / has_text / has_table / has_image / has_pdf / has_audio / has_video | 否 | 按冻结输入的模态或文件类型选择分支。默认 `"always"` |
| `nodes[].min_citations` | integer | 否 | 本步需验证的最少不同引用数。最小值 1。最大值 100。默认 `1` |
| `nodes[].review` | string | 否 | 附加复核标准；独立审核仍由系统强制执行。最少字符 1。最多字符 300。默认 `"结论可由资料支持"` |
| `links` | array(object) | 是 | 资料与上一步分析结果的连线。最少项 1。最多项 128 |
| `links[].from` | string | 是 | 上游节点 ID 或 input（冻结的项目资料）。最少字符 1。最多字符 100 |
| `links[].to` | string | 是 | 接收节点 ID。最少字符 1。最多字符 100 |
| `links[].data_type` | sources / analysis | 是 | input 传 sources，节点之间传 analysis |
| `delivery_node` | string | 是 | 唯一交付节点，须汇合全部处理分支并总是执行。最少字符 1。最多字符 100 |

完整响应

```json
{
  "project_id": "demo-project",
  "name": "核对原文证据并回答问题",
  "nodes": [
    {
      "id": "n1",
      "label": "证据分析",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "核对原文证据并回答问题",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    }
  ],
  "links": [
    {
      "from": "input",
      "to": "n1",
      "data_type": "sources"
    }
  ],
  "delivery_node": "n1"
}
```

## 校验并保存首版技能流程

`POST /v1/workflows`

管理员或项目操作员保存首版。流程可跨工作空间复用，返回的 project_id 为首次保存时登记的项目编号。在项目 B 执行项目 A 登记的流程时，业务请求的 project_id 填 B，workflow_id 填返回的 id，workflow_version 填返回的 version。input 代表同一批冻结来源。连线传递前驱结果。执行时保留指定版本智能体的指令，追加本节点要求，按绑定的技能和授权工具运行。

### 请求参数

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号。最少字符 1。最多字符 100 |
| `name` | string | 是 | 流程名称。最少字符 1。最多字符 100 |
| `nodes` | array(object) | 是 | 技能节点。最少项 1。最多项 16 |
| `nodes[].id` | string | 是 | 图内唯一键，input 为保留字 |
| `nodes[].label` | string | 是 | 节点名称。最少字符 1。最多字符 100 |
| `nodes[].agent_id` | string | 是 | 系统中已发布的智能体编号。最少字符 1。最多字符 100 |
| `nodes[].agent_version` | integer | 是 | 目录中的智能体版本。最小值 1 |
| `nodes[].skill_id` | string | 是 | 该智能体已获授权的技能编号。最少字符 1。最多字符 200 |
| `nodes[].skill_version` | string | 是 | 目录中的技能版本。最少字符 1。最多字符 100 |
| `nodes[].instructions` | string | 是 | 节点处理要求，不改变工具权限。最少字符 1。最多字符 1200 |
| `nodes[].when` | always / has_text / has_table / has_image / has_pdf / has_audio / has_video | 否 | 按冻结输入的模态或文件类型选择分支。默认 `"always"` |
| `nodes[].min_citations` | integer | 否 | 本步需验证的最少不同引用数。最小值 1。最大值 100。默认 `1` |
| `nodes[].review` | string | 否 | 附加复核标准；独立审核仍由系统强制执行。最少字符 1。最多字符 300。默认 `"结论可由资料支持"` |
| `links` | array(object) | 是 | 资料与上一步分析结果的连线。最少项 1。最多项 128 |
| `links[].from` | string | 是 | 上游节点 ID 或 input（冻结的项目资料）。最少字符 1。最多字符 100 |
| `links[].to` | string | 是 | 接收节点 ID。最少字符 1。最多字符 100 |
| `links[].data_type` | sources / analysis | 是 | input 传 sources，节点之间传 analysis |
| `delivery_node` | string | 是 | 唯一交付节点，须汇合全部处理分支并总是执行。最少字符 1。最多字符 100 |

完整请求　`POST /v1/workflows`

```json
{
  "project_id": "demo-project",
  "name": "核对原文证据并回答问题",
  "nodes": [
    {
      "id": "n1",
      "label": "证据分析",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "核对原文证据并回答问题",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    }
  ],
  "links": [
    {
      "from": "input",
      "to": "n1",
      "data_type": "sources"
    }
  ],
  "delivery_node": "n1"
}
```

### 返回字段 · HTTP 201

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号。最少字符 1。最多字符 100 |
| `name` | string | 是 | 流程名称。最少字符 1。最多字符 100 |
| `nodes` | array(object) | 是 | 技能节点。最少项 1。最多项 16 |
| `nodes[].id` | string | 是 | 图内唯一键，input 为保留字 |
| `nodes[].label` | string | 是 | 节点名称。最少字符 1。最多字符 100 |
| `nodes[].agent_id` | string | 是 | 系统中已发布的智能体编号。最少字符 1。最多字符 100 |
| `nodes[].agent_version` | integer | 是 | 目录中的智能体版本。最小值 1 |
| `nodes[].skill_id` | string | 是 | 该智能体已获授权的技能编号。最少字符 1。最多字符 200 |
| `nodes[].skill_version` | string | 是 | 目录中的技能版本。最少字符 1。最多字符 100 |
| `nodes[].instructions` | string | 是 | 节点处理要求，不改变工具权限。最少字符 1。最多字符 1200 |
| `nodes[].when` | always / has_text / has_table / has_image / has_pdf / has_audio / has_video | 否 | 按冻结输入的模态或文件类型选择分支。默认 `"always"` |
| `nodes[].min_citations` | integer | 否 | 本步需验证的最少不同引用数。最小值 1。最大值 100。默认 `1` |
| `nodes[].review` | string | 否 | 附加复核标准；独立审核仍由系统强制执行。最少字符 1。最多字符 300。默认 `"结论可由资料支持"` |
| `links` | array(object) | 是 | 资料与上一步分析结果的连线。最少项 1。最多项 128 |
| `links[].from` | string | 是 | 上游节点 ID 或 input（冻结的项目资料）。最少字符 1。最多字符 100 |
| `links[].to` | string | 是 | 接收节点 ID。最少字符 1。最多字符 100 |
| `links[].data_type` | sources / analysis | 是 | input 传 sources，节点之间传 analysis |
| `delivery_node` | string | 是 | 唯一交付节点，须汇合全部处理分支并总是执行。最少字符 1。最多字符 100 |
| `version` | integer | 是 | 编辑基准版本，须与当前最新版本相符。最小值 1 |
| `id` | string | 是 | 流程编号 |
| `saved` | boolean | 是 | 已保存为不可变版本 |
| `skills` | array(string) / null | 否 | include=skills 时返回当前可选技能名称，版本和编号见技能目录。默认 `null` |

完整响应

```json
{
  "project_id": "demo-project",
  "name": "核对原文证据并回答问题",
  "nodes": [
    {
      "id": "n1",
      "label": "证据分析",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "核对原文证据并回答问题",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    }
  ],
  "links": [
    {
      "from": "input",
      "to": "n1",
      "data_type": "sources"
    }
  ],
  "delivery_node": "n1",
  "id": "17",
  "version": 1,
  "saved": true,
  "skills": null
}
```

## 读取指定流程及可选技能

`GET /v1/workflows/{workflow_id}`

按版本读取流程，返回原登记项目编号。未登记项目或原项目已删除时，读取会返回 409 workflow_project_required。请加上 project_id 查询参数重试。创建流程的操作员或管理员可通过 PUT 提交新版补登记。修改前保留 version，提交时剔除只读的 id、saved、skills。

### 请求参数

| 参数 | 位置 | 类型 | 必传 | 含义 |
|---|---|---|---|---|
| `workflow_id` | path | string | 是 | POST /v1/workflows 返回的流程编号。 |
| `version` | query | integer / null | 否 | 整数，最小为 1。省略取最新已发布版本。 |
| `include` | query | skills / null | 否 | 可传 skills，以名称数组列出当前可选技能。省略时 skills 为 null。 |
| `project_id` | query | string / null | 否 | 仅当流程缺少有效登记项目时，传入本人获授权的项目编号供本次读取使用，不修改登记信息。 |



完整请求　`GET /v1/workflows/17?version=1&include=skills`

无请求体。查询参数放在 URL 中，中文按 UTF-8 编码。

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号。最少字符 1。最多字符 100 |
| `name` | string | 是 | 流程名称。最少字符 1。最多字符 100 |
| `nodes` | array(object) | 是 | 技能节点。最少项 1。最多项 16 |
| `nodes[].id` | string | 是 | 图内唯一键，input 为保留字 |
| `nodes[].label` | string | 是 | 节点名称。最少字符 1。最多字符 100 |
| `nodes[].agent_id` | string | 是 | 系统中已发布的智能体编号。最少字符 1。最多字符 100 |
| `nodes[].agent_version` | integer | 是 | 目录中的智能体版本。最小值 1 |
| `nodes[].skill_id` | string | 是 | 该智能体已获授权的技能编号。最少字符 1。最多字符 200 |
| `nodes[].skill_version` | string | 是 | 目录中的技能版本。最少字符 1。最多字符 100 |
| `nodes[].instructions` | string | 是 | 节点处理要求，不改变工具权限。最少字符 1。最多字符 1200 |
| `nodes[].when` | always / has_text / has_table / has_image / has_pdf / has_audio / has_video | 否 | 按冻结输入的模态或文件类型选择分支。默认 `"always"` |
| `nodes[].min_citations` | integer | 否 | 本步需验证的最少不同引用数。最小值 1。最大值 100。默认 `1` |
| `nodes[].review` | string | 否 | 附加复核标准；独立审核仍由系统强制执行。最少字符 1。最多字符 300。默认 `"结论可由资料支持"` |
| `links` | array(object) | 是 | 资料与上一步分析结果的连线。最少项 1。最多项 128 |
| `links[].from` | string | 是 | 上游节点 ID 或 input（冻结的项目资料）。最少字符 1。最多字符 100 |
| `links[].to` | string | 是 | 接收节点 ID。最少字符 1。最多字符 100 |
| `links[].data_type` | sources / analysis | 是 | input 传 sources，节点之间传 analysis |
| `delivery_node` | string | 是 | 唯一交付节点，须汇合全部处理分支并总是执行。最少字符 1。最多字符 100 |
| `version` | integer | 是 | 编辑基准版本，须与当前最新版本相符。最小值 1 |
| `id` | string | 是 | 流程编号 |
| `saved` | boolean | 是 | 已保存为不可变版本 |
| `skills` | array(string) / null | 否 | include=skills 时返回当前可选技能名称，版本和编号见技能目录。默认 `null` |

完整响应

```json
{
  "project_id": "demo-project",
  "name": "核对原文证据并回答问题",
  "nodes": [
    {
      "id": "n1",
      "label": "证据分析",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "核对原文证据并回答问题",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    }
  ],
  "links": [
    {
      "from": "input",
      "to": "n1",
      "data_type": "sources"
    }
  ],
  "delivery_node": "n1",
  "id": "17",
  "version": 1,
  "saved": true,
  "skills": [
    "表格分析",
    "证据分析"
  ]
}
```

## 按当前版本号保存下一版流程

`PUT /v1/workflows/{workflow_id}`

创建流程的操作员或管理员提交完整图与当前版本。已有有效登记项目时须沿用原 project_id，改填其他项目返回 403。旧流程未记录创建人时，原登记项目的操作员或管理员可修改。若也没有有效登记项目，仅管理员可重新登记。版本冲突先重读后合并。旧版仍可指定使用。节点和连线错误见 detail.message。

### 请求参数

| 参数 | 位置 | 类型 | 必传 | 含义 |
|---|---|---|---|---|
| `workflow_id` | path | string | 是 | POST /v1/workflows 返回的流程编号。 |



| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号。最少字符 1。最多字符 100 |
| `name` | string | 是 | 流程名称。最少字符 1。最多字符 100 |
| `nodes` | array(object) | 是 | 技能节点。最少项 1。最多项 16 |
| `nodes[].id` | string | 是 | 图内唯一键，input 为保留字 |
| `nodes[].label` | string | 是 | 节点名称。最少字符 1。最多字符 100 |
| `nodes[].agent_id` | string | 是 | 系统中已发布的智能体编号。最少字符 1。最多字符 100 |
| `nodes[].agent_version` | integer | 是 | 目录中的智能体版本。最小值 1 |
| `nodes[].skill_id` | string | 是 | 该智能体已获授权的技能编号。最少字符 1。最多字符 200 |
| `nodes[].skill_version` | string | 是 | 目录中的技能版本。最少字符 1。最多字符 100 |
| `nodes[].instructions` | string | 是 | 节点处理要求，不改变工具权限。最少字符 1。最多字符 1200 |
| `nodes[].when` | always / has_text / has_table / has_image / has_pdf / has_audio / has_video | 否 | 按冻结输入的模态或文件类型选择分支。默认 `"always"` |
| `nodes[].min_citations` | integer | 否 | 本步需验证的最少不同引用数。最小值 1。最大值 100。默认 `1` |
| `nodes[].review` | string | 否 | 附加复核标准；独立审核仍由系统强制执行。最少字符 1。最多字符 300。默认 `"结论可由资料支持"` |
| `links` | array(object) | 是 | 资料与上一步分析结果的连线。最少项 1。最多项 128 |
| `links[].from` | string | 是 | 上游节点 ID 或 input（冻结的项目资料）。最少字符 1。最多字符 100 |
| `links[].to` | string | 是 | 接收节点 ID。最少字符 1。最多字符 100 |
| `links[].data_type` | sources / analysis | 是 | input 传 sources，节点之间传 analysis |
| `delivery_node` | string | 是 | 唯一交付节点，须汇合全部处理分支并总是执行。最少字符 1。最多字符 100 |
| `version` | integer | 是 | 编辑基准版本，须与当前最新版本相符。最小值 1 |

完整请求　`PUT /v1/workflows/17`

```json
{
  "project_id": "demo-project",
  "name": "核对原文证据并回答问题",
  "nodes": [
    {
      "id": "n1",
      "label": "证据分析",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "核对原文证据并回答问题",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    },
    {
      "id": "n2",
      "label": "汇总",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "根据前一步引用汇总。",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    }
  ],
  "links": [
    {
      "from": "input",
      "to": "n1",
      "data_type": "sources"
    },
    {
      "from": "n1",
      "to": "n2",
      "data_type": "analysis"
    }
  ],
  "delivery_node": "n2",
  "version": 1
}
```

### 返回字段 · HTTP 200

| 字段 | 类型或可选值 | 必传或必返 | 含义与限制 |
|---|---|---|---|
| `project_id` | string | 是 | 流程登记项目编号。跨项目执行时，业务请求填写实际运行项目编号。最少字符 1。最多字符 100 |
| `name` | string | 是 | 流程名称。最少字符 1。最多字符 100 |
| `nodes` | array(object) | 是 | 技能节点。最少项 1。最多项 16 |
| `nodes[].id` | string | 是 | 图内唯一键，input 为保留字 |
| `nodes[].label` | string | 是 | 节点名称。最少字符 1。最多字符 100 |
| `nodes[].agent_id` | string | 是 | 系统中已发布的智能体编号。最少字符 1。最多字符 100 |
| `nodes[].agent_version` | integer | 是 | 目录中的智能体版本。最小值 1 |
| `nodes[].skill_id` | string | 是 | 该智能体已获授权的技能编号。最少字符 1。最多字符 200 |
| `nodes[].skill_version` | string | 是 | 目录中的技能版本。最少字符 1。最多字符 100 |
| `nodes[].instructions` | string | 是 | 节点处理要求，不改变工具权限。最少字符 1。最多字符 1200 |
| `nodes[].when` | always / has_text / has_table / has_image / has_pdf / has_audio / has_video | 否 | 按冻结输入的模态或文件类型选择分支。默认 `"always"` |
| `nodes[].min_citations` | integer | 否 | 本步需验证的最少不同引用数。最小值 1。最大值 100。默认 `1` |
| `nodes[].review` | string | 否 | 附加复核标准；独立审核仍由系统强制执行。最少字符 1。最多字符 300。默认 `"结论可由资料支持"` |
| `links` | array(object) | 是 | 资料与上一步分析结果的连线。最少项 1。最多项 128 |
| `links[].from` | string | 是 | 上游节点 ID 或 input（冻结的项目资料）。最少字符 1。最多字符 100 |
| `links[].to` | string | 是 | 接收节点 ID。最少字符 1。最多字符 100 |
| `links[].data_type` | sources / analysis | 是 | input 传 sources，节点之间传 analysis |
| `delivery_node` | string | 是 | 唯一交付节点，须汇合全部处理分支并总是执行。最少字符 1。最多字符 100 |
| `version` | integer | 是 | 编辑基准版本，须与当前最新版本相符。最小值 1 |
| `id` | string | 是 | 流程编号 |
| `saved` | boolean | 是 | 已保存为不可变版本 |
| `skills` | array(string) / null | 否 | include=skills 时返回当前可选技能名称，版本和编号见技能目录。默认 `null` |

完整响应

```json
{
  "project_id": "demo-project",
  "name": "核对原文证据并回答问题",
  "nodes": [
    {
      "id": "n1",
      "label": "证据分析",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "核对原文证据并回答问题",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    },
    {
      "id": "n2",
      "label": "汇总",
      "agent_id": "demo-text_analysis",
      "agent_version": 1,
      "skill_id": "evidence-analysis",
      "skill_version": "1.1.0",
      "instructions": "根据前一步引用汇总。",
      "when": "always",
      "min_citations": 1,
      "review": "结论可由资料支持"
    }
  ],
  "links": [
    {
      "from": "input",
      "to": "n1",
      "data_type": "sources"
    },
    {
      "from": "n1",
      "to": "n2",
      "data_type": "analysis"
    }
  ],
  "delivery_node": "n2",
  "id": "17",
  "version": 2,
  "saved": true,
  "skills": null
}
```
