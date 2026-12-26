# 模型运行说明

## 自动选择模型

新建任务默认在线处理。模型由后端统一选择，请先确认任务涉及的资料允许发往相应服务。

| 启动设置 | 实际行为 |
| --- | --- |
| `-ModelRoute auto`（默认） | 只配置一种服务时使用该服务。两种齐全时优先查询千问模型列表，服务不支持列表时检查健康端点。不可用时走 DeepSeek。20 秒后重新判断 |
| `-DeepSeek` 或 `-ModelRoute deepseek` | 只走 DeepSeek Flash，不接触千问服务器 |
| `-ModelRoute intranet` | 限定使用内网服务。配置不完整时给出错误，不切到外网 |
| `-Offline` | 关闭模型外发和探测，本机工具仍可执行 |

环境变量 `HANGZHI_MODEL_ROUTE` 与参数同名取值。选择结果在同一次模型请求及其工具调用期间保持不变。已发送的请求失败时保留计量状态，下一次调用重新判断通道。两个服务必须使用独立密钥。双通道共用并发限额和计量库，千问只记用量。DeepSeek 首次使用没有账本时自动创建，已有账本继续累计。

## DeepSeek V4.1 Flash

API 和 Worker 共用模型网关。模型标识为 `deepseek-flash`，服务端凭据为 `DEEPSEEK_API_KEY_ZX`。在项目根目录使用 `.env.example` 的默认配置，密钥通过服务端环境提供。已有站点沿用原来的业务库和历史预算账本。只有经授权的公开资料可以发往云端。

DeepSeek 在生成流程、修订、草稿、复杂复核及独立审核时启用高强度思考。只读助手默认使用低强度思考，主规划器可为复杂咨询选择高强度。DeepSeek 请求不再固定温度为零。普通执行和工具调用继续按原用途处理，内网服务沿用自身配置。

高强度思考请求默认给推理和最终回答合计 16,000 个词元的空间。若已设置较低的单次输出额度，按配置收紧。思考请求的网络超时为 240 秒，任务剩余时间和费用限制仍然生效。账本按本次请求实际采用的输出上限预留最坏费用。

Windows 开发机切换时，在任务结束后执行以下命令。已完成前端构建时可加 `-SkipBuild`。

```powershell
./scripts/stop.ps1
./scripts/start.ps1 -DeepSeek
```

`-DeepSeek` 为本次启动选择 `deepseek-flash`，忽略 `HANGZHI_UPSTREAM_*` 和旧版千问模板在 `.env` 中设置的 32768 上下文限制。需要保留该限制时，可在启动前设置进程环境变量 `HANGZHI_CONTEXT_TOKENS`。若未设置专用凭据，开关允许使用已有的 `DEEPSEEK_API_KEY`。离线策略、公开资料授权与累计预算照常执行。

使用 `scripts/compose.yaml` 时，在启动环境中提供 `DEEPSEEK_API_KEY_ZX`，并将 `HANGZHI_LOCAL_DIR` 指向运行目录。迁移时请保留历史账本。需要通过内网反向代理访问时，将 `HANGZHI_ALLOWED_ORIGINS` 设置为浏览器实际访问的完整来源，包含协议、主机和非默认端口。检查平台的模型配置和最近调用记录，确认提供方为 `deepseek`。

## 可选的自部署千问模型

以下是已有 A100 环境的部署示例。只配置 DeepSeek 的机器可跳过本节。

### 1. 服务器启动模型

服务器已配置好权重、镜像和鉴权。登录 A100 后执行：

```bash
cd /home/lxy/projects/multi_agents/multi-agent-execution-system
bash scripts/model_api/manage.sh start
```

模型会持续后台运行，加载需要一些时间。查看状态或日志，将末尾 `start` 换成 `status` 或 `logs`；停止用 `stop`，重启用 `restart`。
服务器配置在 `scripts/model_api/.env`；在其他服务器部署时从同目录 `compose.env.example` 复制填写。现有部署无需重填。

### 2. 本地开启 SSH 隧道

在本地电脑另开终端，使用平时登录 A100 的 SSH 地址或 Host 别名，并保持窗口运行：

```bash
ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:8001:127.0.0.1:8001 -p 5032 lxy@8.130.9.90
```

本地模型地址固定为 `http://127.0.0.1:8001/v1`，模型名为 `hangzhi-qwen38`。

### 3. 本地填写 `.env` 并启动项目

在本地项目 Git 根目录复制配置模板。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

已有 `.env` 时保留原数据库等配置，加入以下各项并替换密钥占位符。使用这套配置启动时省略 `-DeepSeek`。

```dotenv
HANGZHI_UPSTREAM_MODEL_URL=http://127.0.0.1:8001/v1
HANGZHI_UPSTREAM_MODEL_ID=hangzhi-qwen38
HANGZHI_UPSTREAM_API_KEY=粘贴一枚服务器密钥的完整内容
HANGZHI_UPSTREAM_BILLING=internal_zero
HANGZHI_CONTEXT_TOKENS=32768
HANGZHI_MODEL_SLOTS=2
HANGZHI_OFFLINE=false
```

密钥在服务器以下文件中，任选一枚打开复制；填入的是文件内容，不是路径：

```text
/home/lxy/projects/multi_agents/deployment-state/api-keys/client-01.txt
/home/lxy/projects/multi_agents/deployment-state/api-keys/client-02.txt
/home/lxy/projects/multi_agents/deployment-state/api-keys/client-03.txt
```

保存 `.env` 后，在本地项目目录按原方式启动：

```powershell
./scripts/stop.ps1
./scripts/start.ps1 -SkipBuild
```

以后修改 `.env` 后同样先停止再启动。API 和 Worker 自动读取同一配置，无需手动设置环境变量或运行密钥脚本。沿用现有数据库和依赖环境；原来使用 `-DmUrlFile` 的继续带上该参数。

`.env` 已被 Git 忽略。`internal_zero` 表示自部署模型仅计量 tokens；`HANGZHI_OFFLINE=false` 允许应用调用内网 HTTP，模型服务器本身仍禁止外网。普通任务权限和模型输出质量限制继续适用。
