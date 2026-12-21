# 航智平台 · 下游联调指南

**接口版本 1.1.0　｜　2026-12-16　｜　联调版**

本轮由航智在本机运行，下游拿文件在自己的系统里试用，不需要访问航智机器。先用 R3 文献问答核对任务编号、状态、结果和原文位置，再按页面需要扩展到其他业务。以下字段是供双方确认的第一版约定。

- [18 个操作的字段手册与完整 JSON 示例](DOWNSTREAM_REFERENCE.md)
- [离线样例清单](examples/downstream-v1/manifest.json)列出 14 组请求和响应、各文件对应的 HTTP 状态及资料原文。均为合成示例，未调用模型。
- [可导入 Apifox 或 Postman 的 OpenAPI 3.1 文件](contracts/downstream-v1.openapi.json)
- [联调客户端](../scripts/smoke_downstream.py)和[合成资料与示例](../scripts/v1_examples.py)。两个文件放在同一目录，使用 Python 3.10 及以上版本，无需安装第三方包。

## 一、双方先交换什么

| 负责方 | 联调前提供 | 联调时确认 |
|---|---|---|
| 航智平台 | 接口版本、字段手册、合成样例和来源对照表 | 按反馈在本机复现，注明用例、新旧运行编号、改动和复测范围，区分示例与实跑结果 |
| 下游 | 页面或原型、业务编号、需要展示的字段和一份请求或期望结果 | 试读文件，回传用例号、字段路径、期望值、实际显示和截图，换包后复测 |
| 资料提供方 | 获准用于联调及模型处理的资料、来源键、版本与出处 | 确认项目、来源版本和本轮使用范围。首轮只用随附合成数据 |

### 下游拿到文件后怎么试

1. 打开 `docs/examples/downstream-v1/R3/`。按 `request.json`、`accepted.json`、`running.json`、`succeeded.json`、`result.json` 的顺序，核对提问、受理、处理中、完成和回答。只做展示时先读最后两份。引用按 `source_id + version` 在清单的 `sources` 中找原文，无需打开 `source_url`。
2. 例如下游一条业务 `D-42` 可以有多次运行。首次提问记为 `run-R3`，原样重发仍是这个编号。追问看 `R3-follow`，新建一条 `run-R3-follow`，用 `parent_run_id=run-R3` 连回上一条。下游业务号保存在自己的对照表里。航智演示页普通任务的编号不能用来查 V1 结果。
3. 用 `R3-failed` 检查缺资料时的提示，用 `R3-conflict` 检查改问题却沿用提交键时的报错。按用例回传不符的字段和截图。航智在本机复现并发回修订包，下游替换文件后复测原问题和一条已通过用例。双方交换的文件中不放账号凭据、Cookie、密钥或未授权原文。

## 二、航智在本机验证接口的步骤

本节供装有平台的一方使用。脚本只负责请求，不能启动平台。先确认本机 API 和 Worker 使用同版代码和同一份业务数据。仅试用样例的下游可直接看第三节。

### 1. 平台方登记合成资料

在单独的联调项目中，由有写权限的项目操作员运行一次。下列命令在解压后的 `scripts` 目录中执行。将示例地址、项目 ID 和用户名替换成平台提供的实际值。每条命令运行时会提示输入密码。

```bash
python smoke_downstream.py --base http://127.0.0.1:8000 --user project_operator --project demo-project --register-sample
```

登记使用 `POST /api/v2/data-assets`，预期 HTTP 201。仅写入一条合成公开文本，不提交模型任务。该资料同时覆盖开放时间、分区变化、标签识别试验和来源核验。已有同名来源时，先由平台确认版本或另指定 `--source`。不要反复登记。

```json
{
  "project_id": "demo-project",
  "name": "南园开放记录",
  "source_id": "demo-library",
  "source_version": "1",
  "modality": "text",
  "media_type": "text/plain",
  "classification": "public",
  "provenance": "合成联调资料",
  "content": "合成联调资料。南园图书馆设有东区和西区两个阅览区。2026 年 1 至 3 月各月前 28 天，东区每月均开放，西区仅三月开放。公告与开放登记表均记载西区三月开放。馆内试验关注纸质标签识别。相同样本和照明条件下，甲方案使用模板匹配，识别率 80%，耗时 2 秒。乙方案使用轮廓匹配，识别率 90%，耗时 3 秒。尚未复测。"
}
```

业务请求里的 `source_ids` 使用上面的 `source_id`，例如 `["demo-library"]`。不要填资料表内部 ID、本机文件路径或网址。联调脚本会把该键对应的实际内容提交给模型，所以请先确认使用的确为这份合成资料。

### 2. 用本机测试账号先跑一条 R3

```bash
python smoke_downstream.py --base http://127.0.0.1:8000 --user downstream_test --project demo-project --example R3 --key joint-r3-001 --authorize-public
```

脚本依次登录、提交、以原键重试、每 3 秒查进度、读取结果及引用，最后注销。`--authorize-public` 明确授权本轮公开资料交给平台配置的模型，可能产生模型费用。脚本不会更改配额或发布流程。相同内容和键应指向同一个运行编号。

双方核对以下结果。

1. 提交返回 HTTP 202 和非空 `run_id`。重复请求返回同一编号，后台只应存在一个任务。
2. 进度最终为 `succeeded`。查询结果返回 HTTP 200，回答包含东区、西区，纯文本问题的 `records` 为 `[]`。不按措辞、耗时或步骤数逐字比对。
3. 进度详情中 `citations` 指向 `demo-library` 和本次冻结版本，位置能在原文中核实。访问 `source_url` 要带同一项目账号的有效会话。

默认等待 300 秒。等待超时不会取消后台任务。使用本次真实编号继续查，不要换键重复提交。

```bash
python smoke_downstream.py --base http://127.0.0.1:8000 --user downstream_test --run-id run-R3 --timeout 600
```

### 3. 手工调用

导入 OpenAPI 文件后设置本机根地址。业务提交使用 `Content-Type: application/json` 和 UTF-8。登录为现有公共入口，单独调用 `POST /api/auth/login`。请求的 username 和 password 均为本机测试账号的字符串。以下均为示意值。

```json
{
  "username": "downstream_test",
  "password": "<现场输入>"
}
```

成功响应为 HTTP 200。保存响应头 Set-Cookie 建立的 `workbench_session`，后续请求在同一会话发送。返回的 user 包含账号 ID、登录名、显示名和角色。

```json
{
  "user": {
    "id": "member-01",
    "username": "downstream_test",
    "name": "联调账号",
    "role": "requester"
  }
}
```

| 顺序 | 请求 | 处理方式 |
|---|---|---|
| 1 | `POST /v1/research/qa` | 使用字段手册 R3 完整请求。将本地业务 ID、请求内容、提交键、接口路径及返回的 run_id 一并保存 |
| 2 | `GET /v1/runs/{run_id}?detail=true` | 使用真实编号替换占位符。间隔 2 至 5 秒轮询，长任务可逐步增加间隔 |
| 3 | `GET /v1/runs/{run_id}/result` | 成功后读取对应业务 JSON。尚未结束返回 202，继续查询原编号 |
| 4 | `POST /api/auth/logout` | 调用结束后按客户端会话生命周期注销。空对象请求，成功返回 `{"ok":true}` |

**进度与结果**　1.1.0 的进度新增 `operation`（如 `research/qa`）、`parent_run_id`（首轮为 null）和 `result_type`（如 `Answer`）。按结果类型选择字段手册中的对应结构，同一路径的地理问答为 `GeoAnswer`，报告为 `GeoReport`。成功后 `missing` 也包含最终审核通过的结果中注明的资料缺口，见 R2。以上字段不依赖 `detail=true`。受理响应和 `/result` 结构不变，脚本为方便核对会把结果、引用及运行信息一并打印。

**权限分工**　requester、operator、admin 可发起模型任务。运行查询限任务所有者和获准管理员。项目成员可查技能目录。operator 和 admin 可创建流程及登记资料。修改流程的权限见下文。共享算力读写限 admin。

**资料与追问**　每轮显式提交 `public_egress_authorized=true`。首次推荐给出完整来源键列表。省略或传空数组时平台按项目公开来源名称和主题匹配，匹配不唯一时可能同时使用多份资料。指定键选择最近收到的可用版本。冻结后不跟随最新版本漂移。单次合计 1 至 32 份。相同版本的内容有冲突时需先核对。业务参数序列化后连同目标标题最多 7000 字符。

追问使用同项目、同账号、同业务且已成功的 `parent_run_id`，换用新提交键。继承原始冻结资料并携带上一轮问题及结果摘录，摘录最多 1600 字符，随目标剩余长度缩短。只列新增来源。同键来源仍固定在上次版本，如需替换该来源的版本应重新发起首轮任务。原任务不改变。以下请求提交至 `POST /v1/research/qa`。

```json
{
  "project_id": "demo-project",
  "idempotency_key": "joint-r3-002",
  "parent_run_id": "run-R3",
  "source_ids": [],
  "public_egress_authorized": true,
  "question": "刚才提到的西区在哪一期开放？"
}
```

## 三、双方逐项签收

下游用随包 JSON 验证解析和展示，航智按双方选定的用例在本机运行并回传结果。脚本使用 `--example` 选择下表编号，首次提交每一项都换新键。示例只用于协议测试，实际结论以审核后的真实产物为准。

| 编号 | 接口 | 双方重点核对 |
|---|---|---|
| E1 | `POST /v1/events/summary` | 两类综述都给出 areas，包含东西两区 |
| E2 | `POST /v1/events/change` | 一次传三期，区分新增变化和持续情况 |
| E3 | `POST /v1/events/verify` | 由智能体拆分陈述，区分转述和独立资料 |
| R1 | `POST /v1/research/discover` | tracking 与 recommendations 均为数组 |
| R2 | `POST /v1/research/track` | 首次无基线允许空值，后续提交可引用父任务 |
| R3 | `POST /v1/research/qa` | 纯文本 records 为 []。有计数时核对分子、分母和比例 |
| R4 | `POST /v1/research/compare` | 两种方案 × 两项指标共四条，百分比与秒分别采用相应单位 |
| G1、G1-2 | `POST /v1/geo/overview` | 分别验证问答和报告，报告标题、章节顺序与请求一致 |
| G2、G2-2 | `POST /v1/geo/change` | 分别验证多期报告和问答，复用同一套结果格式 |

### 流程编排

项目操作员先查 `GET /v1/skills?project_id=demo-project`，把示例编号换成有权访问的工作空间编号。各空间共用一套系统技能，节点上的智能体、技能编号和版本请以查询结果为准。再用 `POST /v1/workflows/draft` 生成可编辑草稿。查询技能、生成草稿、保存和修改流程都必须传 `project_id`。草稿会返回传入的项目编号，不建任务、不执行、不发布。

| 请求参数 | 服务端处理 |
| --- | --- |
| 省略 `public_egress_authorized` 或传 `false` | 在本机按技能名称和关键词生成基础连线，不请求模型。 |
| 传 `public_egress_authorized=true`，省略 `max_planning_requests` 或传 `1` | 把公开描述和允许使用的技能一次交给模型。只请求一次，在服务端的内存隔离环境中计算任务图，检查通过后返回。 |
| 传 `public_egress_authorized=true`，并设置 `max_planning_requests=2` 至 `8` | 规划器先看技能摘要，按需读取详情、咨询、检查和修订。确认方案后返回。参数是包含咨询在内的总请求上限。若希望有余量修正错误，可设为 `5`。 |

两种模型请求方式的整次草稿费用上限均为 1 元。返回图中的每个处理节点已绑定具体的智能体和技能版本。输入节点 `input` 指日后执行时提供的资料，生成草稿时无需发送原件。

模型规划失败会返回错误，不自动改用本地规则。422 的 `invalid_draft_plan` 表示模型返回的图不符合要求，`no_skill` 表示没有可用技能，`budget_exhausted` 表示预算不足。503 的 `planning_sandbox_unavailable` 表示服务端的[流程计算组件](SCRIPT_SANDBOX.md)无法启动，请由服务端检查项目依赖。调用方无需准备容器或镜像。其他 503 请检查模型配置、服务或离线策略。重复请求可能重新计费。

核对节点和连线后以 `POST /v1/workflows` 保存并发布首版，记下返回的 `id` 和 `version`。用 `GET /v1/workflows/{workflow_id}?include=skills` 读取。平台的“流程与经验”可查看下游技能流程，修改通过 V1 接口完成。

- **跨项目执行**　假设流程在项目 A 登记，保存、读取和修改时返回的 `project_id` 都是 A。在项目 B 执行该流程时，业务请求的 `project_id` 填 B，`workflow_id` 填流程的 `id`，`workflow_version` 填所选版本的 `version`。系统校验 B 的成员权限和资料授权，不会随流程带入 A 的资料。
- **修改流程**　创建流程的操作员或管理员用 `PUT /v1/workflows/{workflow_id}` 提交完整图、原登记项目编号及当前 `version`，去掉只读的 `id`、`saved`、`skills`。改填其他项目返回 403，提交过期版本号返回 409。历史版本仍可执行。未记录创建人的旧流程由原登记项目的操作员或管理员维护。
- **补登记项目**　若旧流程或导入的流程没有登记项目，或原项目已删除，读取时会返回 409 `workflow_project_required`。在查询中加上 `project_id` 后重试，例如 `GET /v1/workflows/17?project_id=demo-project`。这次读取不会修改记录。创建流程的操作员或管理员可用有效项目编号提交新版，完成登记。若也没有创建人记录，仅管理员可补登记。

- `input` 代表本轮冻结资料，节点间传递前驱产物，不能用连线授予新的数据权限。分支条件按冻结资料的文件类型或模态判断。未激活分支会跳过，同一节点有多个上游时保留已激活的前驱。
- 每个流程须有一个始终执行的最终汇总节点。多分支须汇合，禁止环路、孤立节点和未授权技能。`min_citations` 设置最少不同证据数，`review` 提供附加审核条件。
- 在任一业务请求中同时填入 `workflow_id` 和 `workflow_version` 即可按指定版执行。节点保留所选智能体版本的原指令，追加该步要求，执行前复核技能、权限和输入类型。省略两项时平台自主规划。下面是按首版模板执行的完整 R3 请求。

```json
{
  "project_id": "demo-project",
  "idempotency_key": "joint-flow-001",
  "source_ids": ["demo-library"],
  "public_egress_authorized": true,
  "workflow_id": "17",
  "workflow_version": 1,
  "question": "南园图书馆设有哪两个阅览区？"
}
```

### 共享算力

在独立联调环境由管理员读取 `GET /v1/runtime?pool=shared`。记录总容量、当前上限及字符串 revision。`PUT /v1/runtime` 使用上次读取的版本。配额控制全平台共享池的并发任务数，不分配显存或变更模型服务器。两类上限总和不能超过容量，设为 0 暂停该类新任务领取。运行中的任务继续执行，修改对后续调度生效。首次配置前两个上限为 null，采用原有共享策略，提交后为固定上限。仅在准备启用分配时写入。已有数字配置的环境可用新 revision 写回原值。

验收时分别提交 `service_class=batch` 与 `service_class=interactive`，观察排队与领取，确认在途任务未中断、旧 revision 返回 409、超总量返回 422。普通账号读写配额应返回 403。

## 四、错误、重试和留痕

| 情况 | 下游处理 |
|---|---|
| HTTP 202 | 已受理或运行未结束。用原 run_id 继续查 |
| HTTP 401 / 403 | 检查登录、项目成员、角色、浏览器来源和本轮外发授权。会话过期用同一账号重新登录 |
| HTTP 404 | 核对站点、路径、任务所属账号、项目和流程版本。HTTP 200 却返回 HTML 时检查代理路由 |
| HTTP 409 | 读取 detail.code。提交冲突核对原键及请求体，版本冲突重读，来源不可用须重新核对授权。取结果冲突先查进度 |
| HTTP 422 | 检查日期顺序、互斥字段、来源登记、节点连线与配额。参数校验错误可能返回 detail 数组，按 loc 指示定位 |
| 请求超时或 5xx | 已知编号先查进度。提交响应丢失时使用完全相同的请求体和原键有限重试，不重复建单 |
| partial / failed / cancelled | 终止轮询，保留 reason_code、missing 和步骤。解决资料或执行问题后换新键发起新任务。不得将其展示成成功 |

常见非终态包括 accepted、planning、running、evaluating、revising。终态以运行 status 为准。步骤列表可能有多轮，revision 从 0 开始。任务处于非终态且没有步骤时，先查 Worker 是否在线、是否有可用槽位。通常使用两种错误结构。

```json
{
  "detail": {
    "code": "idempotency_conflict",
    "message": "提交标识已使用，请核对请求或更换标识"
  }
}
```

```json
{
  "detail": [
    {
      "type": "missing",
      "loc": ["body", "question"],
      "msg": "Field required",
      "input": {
        "project_id": "demo-project",
        "idempotency_key": "joint-bad-001",
        "public_egress_authorized": true
      }
    }
  ]
}
```

**联调记录**　每项保留接口版本、用例号、下游业务号、来源键与版本、提交键、run_id、父编号、结果类型、HTTP 状态、任务终态及复测结论。文件试用时下游按用例反馈字段和截图。实跑异常由航智用真实 run_id 查本机记录。工单中删除凭据、Cookie、模型密钥及不必要的资料正文。
