# 航智智能体管理平台

下游三类场景通过 `/v1` 提交业务任务、查询进度和结果、配置共享并发并编排系统技能。参见[联调指南](docs/DOWNSTREAM_V1.md)与[字段及 JSON 示例](docs/DOWNSTREAM_REFERENCE.md)。

本平台为上游应用执行任务，为管理员提供资产管理与运行监测。上游通过 `POST /api/v2/task-cases` 提交目标，按需指定来源。平台检索项目已授权数据、接收上游回传或直接执行无需资料的任务。上游从 `GET /api/v2/task-cases/{id}/outcome` 读取交付、证据和缺口。机器接入示例见[自主任务接口](docs/AUTONOMOUS_TASKS.md)。

打开[航智](http://127.0.0.1:8000)后直接描述任务。工作台的“新建任务”和首页使用同一个地址。侧栏的空间和任务右侧都有操作菜单。工作空间保存任务、对话、资料及运行记录，所有空间共用一套智能体、场景、工具、技能和可复用流程。管理员可在“设置 → 空间与成员”管理账号和访问权限。

## 本机启动

Windows x64 上安装 Python 3.12 或 3.13（含 pip）或 uv，下载完整仓库后双击 `start-hangzhi.bat`，也可以在项目根目录执行以下命令。首次联网启动会按锁文件准备 Python 依赖并构建前端。缺少 uv、Node.js 或 npm 时，启动器会在项目内准备所需工具。以后复用已有环境，启动 API 和独立 Worker。已配置本机 DM8 开发实例时会识别或启动该实例。新机器没有配置数据库时先使用本机 SQLite。指定了达梦连接的部署只连接原库。

```powershell
./scripts/start.ps1 -BuildIfNeeded
```

在线任务默认自动选择可用模型。只用 DeepSeek 时在服务端设置 `DEEPSEEK_API_KEY_ZX` 即可。若同时配置了自部署千问，自动模式优先使用可用的千问服务，故障时切到 DeepSeek。只允许内网处理的环境请指定 `-ModelRoute intranet`。本次只用 Flash 可指定 `-DeepSeek`。详见[模型运行说明](docs/MODEL_API.md)。

首次启动后打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)。新库可以通过 `HANGZHI_ADMIN_PASSWORD` 设置初始密码。未指定时，初始登录信息保存在私有文件 `.local/bootstrap-admin.json`。仓库不含个人账号、历史任务、资料、模型密钥和费用记录。搬迁已有数据请参阅[运行与恢复](docs/OPERATIONS.md)。

智能体、场景、技能和规划器随仓库提供。规划器在[本机内存隔离环境](docs/SCRIPT_SANDBOX.md)中计算流程，无需 Docker、Podman 或指定镜像。生成新流程仍需要可用模型。任务完成后，打开任务详情的“规划、执行与审核记录 → 任务流程 → 查看规划过程”，可以回看每次计算和检查结果。 自主任务可以分别交付多份成果。需要分析项目时，用“添加项目文件夹”选择可公开处理的源码和文档。详见[任务规划与资料使用](docs/AUTONOMOUS_TASKS.md#自然语言生成流程)。

后续隔离部署执行 `./scripts/start.ps1 -SkipBuild -Offline`，也可由部署环境指定 `HANGZHI_OFFLINE=true`。切换时先停 API 和 Worker，再按目标策略启动。已在环境中设置离线时，可显式用 `-Offline:$false` 启动受控云模式。“设置”显示当前模型、选择原因和服务状态。

用例审核未通过时，详情页的“流程调整记录”展示具体失败原因、采用的操作和复核结果。跨任务自动维护可在 Windows 启动时加 `-AutoImprove`；“评测与改进”显示在线 Worker 的实际开关。独立留出资料的重放达到晋升门槛后，后续任务才使用新版本。

手动准备正式部署时，可在联网准备机上使用 Python 3.12、uv 和 Node.js 22 或 24 执行以下命令。正式部署另需授权的达梦实例和连接凭据。目标机器从内网或介质安装经核对的依赖，使用专用达梦应用 schema。初始化、连接检查和迁移步骤见[达梦运行手册](docs/DAMENG.md)。

```powershell
uv sync --frozen --all-extras --python 3.12
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
./scripts/start.ps1 -DmUrlFile <本机私有连接文件> -SkipBuild
```

已有账号沿用原角色。新注册的提问用户为 requester，需要管理员为其分配项目。停服使用 `./scripts/stop.ps1`。

## 已实现能力

- 资产定义、元/复合分类、版本发布、停用/启用/退役、引用保护和任务上下文隔离。
- 项目权限、项目目录检索与任务级上游资料推送、来源版本、有效期、撤回、精确来源片段记忆与知识检索。
- 任务幂等、冻结执行图、租约与心跳、接管隔离、检查点、取消、截止时间和事件续传。
- 真实 JSON/CSV 整理、精确文本片段、Pillow 图片文件检查；云文本分析经过统一预算网关和独立自动评审。
- 使用 Agno 原生 Toolkit、MCPTools 与 LocalSkills/Skills 接入外部能力，支持纯文档 Skill 导入、只读 HTTP JSON Tool、stdio 与 Streamable HTTP MCP、不可变版本和明确的工具授权。
- 本地 RapidOCR/ONNX 图片文字识别，输出区域和真实置信度；`deepseek-flash` 云视觉理解及独立视觉评审。
- 能力接入管理页、显式工具授权、图片预览、OCR/视觉产物和原生调用追溯。
- 有界修订、明确失败和部分交付；日历间隔计划持久运行。
- 冻结本地评测、候选拒绝/晋升/回滚；管理员可在部署前启用范围受限的自动改进。
- 中文管理台，智能体与任务互相跳转，产物、事件、模型用量和 Worker 状态均来自后端。
- 历史账本保护、SQLite一致性备份恢复、带哈希的公开源码/静态资源封装和 Linux/Podman 部署输入。

内置目录包含 30 项工具和 12 个文档技能包。管理台按能力版本展示获准使用它的系统智能体，以及近七天实际执行工具或读取技能的记录。扩展能力和适用条件见[工具与技能说明](docs/SCRIPT_SANDBOX.md)。

## 能力边界

内置 30 个场景，共用资料核对和独立审核两个岗位，另配 30 个分析专员。加上 7 个通用智能体，空库共有 39 个智能体、37 个流程。在“场景分析”中选择一个场景即可带入任务要求。没有登记配套原件时仍能使用自己的资料。详见[场景操作手册](docs/CASEWORK.md)。

换电脑继续使用同一个服务即可看到原来的系统资产。若部署一套独立的新库，可用“设置 → 系统资产”迁移已发布的自定义资产。任务记录、原始文件和密钥另行迁移。详见[改进记录](docs/PRODUCT_CHANGES.md)和[运行与恢复](docs/OPERATIONS.md)。

通用任务另支持本地 RapidOCR 和云视觉理解。外部能力优先使用 Agno 原生 Toolkit、MCPTools、LocalSkills/Skills 与 Function；Skill 仅开放文档与参考资料，外部 Tool/MCP 仅开放管理员授权的只读、无未知按次费用服务，不提供任意代码执行、外部写操作或运行时下载。新依赖下的完整离线镜像、目标硬件、容量与时限验收需要实际部署环境。

所有付费模型流量只经过 `backend/app/model_gateway.py`。累计预算 300 元。有历史账本时沿用原记录，新环境首次自动创建。损坏的账本保留原件，暂停计费请求，其他功能仍可用。模型密钥只从服务端环境读取。私有方案、交接材料、Office、数据与报告不进入 Git。

## 验证与文档

```powershell
uv run pytest -q
uv run ruff check backend scripts
uv run ruff format --check backend scripts
cd frontend
npm.cmd test
npm.cmd run build
```

- [架构与共享接口](docs/ARCHITECTURE.md)
- [11 月 2 日研发汇报](docs/PROGRESS_20261102.md)
- [实施和验收记录](docs/IMPLEMENTATION_PLAN.md)
- [使用手册](docs/USER_GUIDE.md)
- [运维与离线交付](docs/OPERATIONS.md)
- [验证结果](docs/VALIDATION.md)
- [上游下游接口](docs/INTEGRATION.md)

旧版归档：archive/v1-main-20261017、archive/v1-agent-lifecycle-20261017。保留历史，不强制推送。
