import { useEffect, useState } from "react";
import { CatalogRange } from "./CatalogRange";
import { OriginalDownload } from "./OriginalDownload";
import { ProjectFileUpload } from "./ProjectFileUpload";
import {
  Database,
  FlaskConical,
  Plus,
  Search,
  Server,
  ShieldCheck,
} from "lucide-react";
import { api, idPath, post, put } from "./api";
import { AccountFields, type WorkspaceAction } from "./WorkspaceActions";
import CandidateEvidence from "./CandidateEvidence";
import TaskAgentCandidates from "./TaskAgentCandidates";
import {
  roles,
  modeName,
  money,
  parseObject,
  splitList,
  taskTypes,
  time,
  reasonNames,
} from "./domain";
import type { Bootstrap, Item, Mutation, Notify, User } from "./types";
import {
  Badge,
  Confirm,
  Empty,
  Field,
  FormModal,
  JsonView,
  Modal,
  Panel,
  SectionTitle,
  Tabs,
} from "./ui";
type Common = {
  projectId: string;
  canEdit: boolean;
  mutate: Mutation;
  notify: Notify;
};
export function KnowledgePage({
  projectId,
  onConnectors,
  memories,
  assets,
  canEdit,
  mutate,
  notify,
}: Common & { onConnectors: () => void; memories: Item[]; assets: Item[] }) {
  const [tab, setTab] = useState("search"),
    [query, setQuery] = useState(""),
    [includeSupplementary, setIncludeSupplementary] = useState(false),
    [results, setResults] = useState<any>(null),
    [busy, setBusy] = useState(false),
    [create, setCreate] = useState<"memory" | null>(null);
  const [memory, setMemory] = useState({
    content: "",
    source_refs: [] as string[],
    retention_days: 7,
  });
  async function search(include = includeSupplementary) {
    if (!query.trim()) return;
    setBusy(true);
    try {
      setResults(
        await post("/v2/knowledge/search", {
          project_id: projectId,
          query,
          limit: 20,
          include_supplementary: include,
        }),
      );
    } catch (e) {
      notify((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  }
  const hits = Array.isArray(results)
    ? results
    : results?.results || results?.items || [];
  return (
    <>
      <SectionTitle
        eyebrow="KNOWLEDGE & MEMORY"
        title="检索与记忆"
        description="检索当前工作空间的资料和已接入数据服务。"
        actions={
          canEdit && (
            <>
              <ProjectFileUpload
                projectId={projectId}
                mutate={mutate}
                onUploaded={() => {
                  if (tab === "search" && results !== null) void search();
                }}
              />
              <button onClick={() => setCreate("memory")}>保存核心记忆</button>
              <button onClick={onConnectors}>连接器管理</button>
            </>
          )
        }
      />
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { id: "search", label: "授权检索" },
          { id: "memories", label: `核心记忆 · ${memories.length}` },
        ]}
      />
      {tab === "search" && (
        <>
          <form
            className="search-bar"
            onSubmit={(e) => {
              e.preventDefault();
              void search();
            }}
          >
            <Search size={20} />
            <input
              required
              aria-label="知识检索内容"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="在工作空间的授权资料中检索"
            />
            <CatalogRange
              assets={assets}
              includeSupplementary={includeSupplementary}
              disabled={busy}
              onChange={(include) => {
                setIncludeSupplementary(include);
                setResults(null);
                if (results !== null) void search(include);
              }}
            />
            <button className="primary" disabled={busy}>
              {busy ? "正在检索…" : "检索来源"}
            </button>
          </form>
          <Panel title="检索结果">
            {results === null ? (
              <Empty
                title="从有依据的来源开始"
                description="检索先应用项目权限、有效期与撤回策略。连接器未实际对接时会明确报告。"
              />
            ) : hits.length ? (
              hits.map((hit: Item, i: number) => (
                <article className="record" key={hit.id || i}>
                  <div className="row-between">
                    <h3>
                      {hit.name || hit.source_id || hit.type || "来源片段"}
                    </h3>
                    <span className="mono small">{hit.id}</span>
                  </div>
                  <p className="prose">
                    {hit.location?.field === "metadata" && (
                      <small>匹配资料信息 · </small>
                    )}
                    {typeof (hit.snippet || hit.content || hit.text) ===
                    "string"
                      ? hit.snippet || hit.content || hit.text
                      : JSON.stringify(hit.snippet || hit.content || hit.text)}
                  </p>
                  {!hit.connector_id && (
                    <OriginalDownload
                      asset={assets.find((a) => a.id === hit.id)}
                    />
                  )}
                  <JsonView value={hit} label="来源、版本与权限元数据" />
                </article>
              ))
            ) : (
              <Empty
                title="没有匹配的有效来源"
                description="请检查查询词、数据范围与来源有效性。"
              />
            )}
            {results && !Array.isArray(results) && (
              <JsonView value={results} label="完整检索响应" />
            )}
          </Panel>
        </>
      )}
      {tab === "memories" && (
        <Panel>
          {memories.length ? (
            memories.map((m) => (
              <article className="record" key={m.id}>
                <div className="row-between">
                  <Badge status={m.status} />
                  <small>有效期至 {time(m.expires_at)}</small>
                </div>
                <p className="prose">{m.content}</p>
                <JsonView value={m} label="来源引用与保留策略" />
              </article>
            ))
          ) : (
            <Empty
              title="尚无核心记忆"
              description="只保存获准保留、能够回溯到有效来源的信息。"
            />
          )}
        </Panel>
      )}
      {create === "memory" && (
        <FormModal
          title="保存有来源的核心记忆"
          onClose={() => setCreate(null)}
          onSubmit={() =>
            mutate(
              () => post("/v2/memories", { ...memory, project_id: projectId }),
              "核心记忆已保存",
            )
          }
        >
          <Field label="事实 / 经验内容">
            <textarea
              required
              rows={5}
              value={memory.content}
              onChange={(e) =>
                setMemory({ ...memory, content: e.target.value })
              }
            />
          </Field>
          <div className="field">
            <span>来源引用</span>
            <div className="selection-list">
              {assets
                .filter((a) => a.status === "active")
                .map((a) => (
                  <label className="check" key={a.id}>
                    <input
                      type="checkbox"
                      checked={memory.source_refs.includes(a.id)}
                      onChange={() =>
                        setMemory({
                          ...memory,
                          source_refs: memory.source_refs.includes(a.id)
                            ? memory.source_refs.filter((id) => id !== a.id)
                            : [...memory.source_refs, a.id],
                        })
                      }
                    />
                    {a.name}
                  </label>
                ))}
            </div>
          </div>
          <Field label="保留天数">
            <input
              type="number"
              min={1}
              max={365}
              value={memory.retention_days}
              onChange={(e) =>
                setMemory({ ...memory, retention_days: Number(e.target.value) })
              }
            />
          </Field>
          <p className="note">
            撤回来源会使派生记忆失效；模型猜测不能作为权威事实保存。
          </p>
        </FormModal>
      )}
    </>
  );
}
export function ImprovementsPage({
  projectId,
  improvements,
  evaluations,
  workers,
  agents,
  tasks,
  onTask,
  canEdit,
  isAdmin,
  mutate,
}: Common & {
  improvements: Item[];
  evaluations: Item[];
  workers: Item[];
  agents: Item[];
  tasks: Item[];
  onTask: (id: string) => void;
  isAdmin: boolean;
}) {
  const [create, setCreate] = useState(false),
    [form, setForm] = useState({
      name: "",
      agent_id: "",
      instructions: "",
      tool_ids: "",
      sample_task_ids: [] as string[],
    }),
    [selected, setSelected] = useState<Item | null>(null),
    [action, setAction] = useState<{ item: Item; type: string } | null>(null);
  const [parameters, setParameters] = useState("{}");
  const online = workers.filter((worker) => worker.health === "online");
  const fresh = improvements.find((i) => i.id === selected?.id);
  const labels: Record<string, string> = {
    evaluate: "运行冻结评测",
    promote: "晋升候选",
    rollback: "回滚发布",
  };
  return (
    <>
      <SectionTitle
        eyebrow="CONTINUOUS IMPROVEMENT"
        title="效果评测"
        description="把跨任务改进与任务内修订分开。用冻结样本、基线对比和回归门槛管理版本。"
        actions={
          canEdit && (
            <button className="primary" onClick={() => setCreate(true)}>
              <Plus size={18} />
              创建改进候选
            </button>
          )
        }
      />
      <div className="notice">
        <FlaskConical size={20} />
        <div>
          <strong>每一次晋升都需要可追溯的评测证据</strong>
          <p>
            {online.length
              ? `在线 Worker 中 ${online.filter((w) => w.auto_improve === true).length}/${online.length} 个已报告开启跨任务自动维护。`
              : "当前没有在线 Worker。"}
            候选从实际失败中选择操作，经独立留出资料复验后方可发布。
          </p>
        </div>
      </div>
      {canEdit && (
        <TaskAgentCandidates
          projectId={projectId}
          canEdit={canEdit}
          isAdmin={isAdmin}
          onTask={onTask}
        />
      )}
      <Panel title="既有配置改进候选">
        {improvements.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>候选</th>
                  <th>智能体 / 基线</th>
                  <th>状态</th>
                  <th>评测证据</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {improvements.map((i) => (
                  <tr key={i.id}>
                    <td>
                      <button
                        className="text-button"
                        onClick={() => setSelected(i)}
                      >
                        {i.name}
                      </button>
                      <small>{time(i.created_at)}</small>
                    </td>
                    <td>
                      {agents.find((a) => a.id === i.agent_id)?.name ||
                        i.agent_id}
                      <small>基线 v{i.baseline_version || "—"}</small>
                    </td>
                    <td>
                      <Badge status={i.status} />
                    </td>
                    <td>
                      {i.evaluation_id ? (
                        <button
                          className="text-button"
                          onClick={() => setSelected(i)}
                        >
                          查看评测记录
                        </button>
                      ) : (
                        <span className="muted">尚未评测</span>
                      )}
                    </td>
                    <td>
                      {canEdit && (
                        <div className="actions wrap">
                          {[
                            "candidate",
                            "draft",
                            "rejected",
                            "evaluated",
                          ].includes(i.status) && (
                            <button
                              onClick={() =>
                                setAction({ item: i, type: "evaluate" })
                              }
                            >
                              评测
                            </button>
                          )}
                          {isAdmin && i.status === "evaluated" && (
                            <button
                              onClick={() =>
                                setAction({ item: i, type: "promote" })
                              }
                            >
                              晋升
                            </button>
                          )}
                          {isAdmin && i.status === "promoted" && (
                            <button
                              onClick={() =>
                                setAction({ item: i, type: "rollback" })
                              }
                            >
                              回滚
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            title="还没有改进候选"
            description="先积累真实任务与质量结果，再针对明确问题提出配置候选。"
            action={
              canEdit && (
                <button onClick={() => setCreate(true)}>创建候选</button>
              )
            }
          />
        )}
      </Panel>
      <Panel title={`评测记录 · ${evaluations.length}`}>
        {evaluations.length ? (
          evaluations.map((e) => (
            <JsonView
              key={e.id}
              value={e}
              label={`${e.name || e.id} · ${time(e.created_at)}`}
            />
          ))
        ) : (
          <p className="muted">尚无已执行的评测，不展示预置分数或提升率。</p>
        )}
      </Panel>
      {create && (
        <FormModal
          wide
          title="创建改进候选"
          submit="保存候选"
          onClose={() => setCreate(false)}
          onSubmit={() =>
            mutate(
              () =>
                post("/v2/improvements", {
                  ...form,
                  project_id: projectId,
                  tool_ids: splitList(form.tool_ids),
                  parameters: parseObject(parameters, "候选工具参数"),
                }),
              "改进候选已保存",
            )
          }
        >
          <div className="form-grid">
            <Field label="候选名称">
              <input
                required
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </Field>
            <Field label="基线智能体">
              <select
                required
                value={form.agent_id}
                onChange={(e) => {
                  const agent = agents.find((a) => a.id === e.target.value);
                  setParameters(
                    JSON.stringify(agent?.parameters || {}, null, 2),
                  );
                  setForm({
                    ...form,
                    agent_id: e.target.value,
                    instructions: agent?.instructions || "",
                    tool_ids: (agent?.tool_ids || []).join(", "),
                  });
                }}
              >
                <option value="">选择已发布智能体</option>
                {agents
                  .filter((a) => a.status === "published")
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} · v{a.current_version}
                    </option>
                  ))}
              </select>
            </Field>
          </div>
          <Field label="候选执行指令">
            <textarea
              rows={6}
              value={form.instructions}
              maxLength={8000}
              onChange={(e) =>
                setForm({ ...form, instructions: e.target.value })
              }
            />
          </Field>
          <Field label="候选工具 ID（逗号分隔）">
            <input
              value={form.tool_ids}
              onChange={(e) => setForm({ ...form, tool_ids: e.target.value })}
            />
          </Field>
          <Field
            label="候选工具参数 JSON"
            hint="在允许范围内设置 max_chars、sort_by 等参数；用于与固定基线真实对比。"
          >
            <textarea
              className="mono"
              rows={4}
              value={parameters}
              onChange={(e) => setParameters(e.target.value)}
            />
          </Field>
          <div className="field">
            <span>冻结评测样本 · 至少两个真实任务</span>
            <div className="selection-list">
              {tasks
                .filter(
                  (t) =>
                    ["succeeded", "partial", "failed"].includes(t.status) &&
                    t.request?.mode !== "rehearsal",
                )
                .map((t) => (
                  <label className="check" key={t.id}>
                    <input
                      type="checkbox"
                      checked={form.sample_task_ids.includes(t.id)}
                      onChange={() =>
                        setForm({
                          ...form,
                          sample_task_ids: form.sample_task_ids.includes(t.id)
                            ? form.sample_task_ids.filter((id) => id !== t.id)
                            : [...form.sample_task_ids, t.id],
                        })
                      }
                    />
                    <span>{t.name || t.request?.name || t.id}</span>
                    <Badge status={t.status} />
                  </label>
                ))}
            </div>
          </div>
          <p className="note">
            服务端冻结样本与版本，并在相同约束下执行基线和候选。评测使用真实输出，不以候选自评分证明改进。
          </p>
        </FormModal>
      )}
      {fresh && (
        <Modal wide title={fresh.name} onClose={() => setSelected(null)}>
          <div className="modal-body">
            <CandidateEvidence
              candidate={fresh}
              evaluations={evaluations}
              tasks={tasks}
              onTask={onTask}
            />
          </div>
        </Modal>
      )}
      {action && (
        <Confirm
          title={`${labels[action.type]}「${action.item.name}」`}
          description={
            action.type === "evaluate"
              ? "执行冻结样本的基线和候选对比，保留逐样本结果、耗时和资源证据。涉及模型时由统一网关计费。"
              : action.type === "promote"
                ? "服务端检查评测门槛与回归结果，通过后发布新版本供后续任务使用。"
                : "将后续任务的发布指向回滚到已记录的稳定版本；已经运行的任务保持快照。"
          }
          onClose={() => setAction(null)}
          onConfirm={() =>
            mutate(
              () =>
                post(
                  idPath("improvements", action.item.id) + "/" + action.type,
                ),
              `${labels[action.type]}已执行`,
            )
          }
        />
      )}
    </>
  );
}
const routeLabels: Record<string, string> = {
  fixed: "使用指定的模型服务",
  cloud_only: "当前仅选择 DeepSeek",
  invalid_intranet: "千问地址设置有误",
  invalid_mode: "模型选择方式无效",
  missing_intranet: "未找到指定的内网模型",
  missing_intranet_key: "请给千问配置独立的访问密钥",
  intranet_only: "当前仅使用内网千问",
  intranet_ready: "内网千问可用，优先使用千问",
  intranet_unavailable: "内网千问暂时不可用，已选用 DeepSeek",
  invalid_intranet_key: "千问需要单独配置密钥，已选用 DeepSeek",
  offline: "已关闭在线处理",
};
const assetTypes: Record<string, string> = {
  skill: "文档技能",
  agno_toolkit: "计算工具",
  agent: "智能体",
  workflow: "流程",
  skill_workflow: "技能流程",
};
type LibraryPackage = {
  format: string;
  entries: { kind: string; key: string; spec: Item; version: number }[];
  skipped: string[];
};

function MigrationSummary({ data }: { data: LibraryPackage }) {
  const counts = new Map<string, number>();
  for (const item of data.entries)
    counts.set(item.kind, (counts.get(item.kind) || 0) + 1);
  return (
    <div>
      <p>
        {data.entries.length
          ? Array.from(
              counts,
              ([kind, count]) => assetTypes[kind] + " " + count + " 项",
            ).join(" · ")
          : "没有需要迁移的自定义资产。"}
      </p>
      {!!data.skipped.length && (
        <details>
          <summary>有 {data.skipped.length} 项需要另行配置</summary>
          <p>请在目标系统登记对应的外部服务、权限或依赖版本。</p>
          <ul>
            {data.skipped.map((name, i) => (
              <li key={i}>{name}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function LibraryTransfer({ mutate }: { mutate: Mutation }) {
  const [bundle, setBundle] = useState<LibraryPackage>();
  const [exported, setExported] = useState<LibraryPackage>();
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  async function download() {
    setBusy(true);
    setError("");
    try {
      const data = await api<LibraryPackage>("/v2/system-assets/export");
      setExported(data);
      if (!data.entries.length) return;
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data)], { type: "application/json" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download =
        "航智系统资产-" + new Date().toISOString().slice(0, 10) + ".json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function choose(next?: File) {
    setBundle(undefined);
    setFile(next);
    setResult("");
    setError("");
    if (!next) return;
    if (next.size > 128_000_000) {
      setError("资产包最多 128 MB，请检查所选文件。");
      return;
    }
    setBusy(true);
    try {
      const data = JSON.parse(await next.text());
      if (
        data?.format !== "hangzhi.library/1" ||
        !Array.isArray(data.entries) ||
        data.entries.some(
          (item: Item) =>
            !item ||
            !Object.hasOwn(assetTypes, item.kind) ||
            typeof item.key !== "string",
        ) ||
        !Array.isArray(data.skipped) ||
        data.skipped.some((item: unknown) => typeof item !== "string")
      )
        throw new Error();
      setBundle(data);
    } catch {
      setError("无法识别这个文件。请使用从航智系统导出的资产包。");
    } finally {
      setBusy(false);
    }
  }
  async function load() {
    if (!bundle || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await mutate(() =>
        post("/v2/system-assets/import", bundle),
      );
      setResult(
        "导入完成。新增 " +
          response.created +
          " 项，已有 " +
          response.reused +
          " 项。所有工作空间都可以使用。",
      );
      setBundle(undefined);
      setFile(undefined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Panel title="迁移系统资产">
        <p>
          智能体、流程和技能在整个系统共用。更换电脑后，连接原业务库即可继续使用。只有部署到独立的新库时才需要迁移。
        </p>
        <p>
          内置智能体和 30
          个场景随系统提供。导出仅包含已发布的自定义定义和技能文档，请妥善保管。任务、附件、草稿和服务密钥不随包迁移。
        </p>
        <button disabled={busy} onClick={download}>
          导出系统资产
        </button>
        {exported && <MigrationSummary data={exported} />}
      </Panel>
      <Panel title="导入其他部署的资产">
        <p>
          请选择可信来源的资产包。确认导入后系统会校验引用关系，复用相同内容，保留现有定义。整批校验通过后才会发布。
        </p>
        <label>
          资产包文件{" "}
          <input
            type="file"
            accept=".json,application/json"
            disabled={busy}
            onChange={(e) => {
              void choose(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
        {bundle && (
          <>
            <strong>{file?.name}</strong>
            <MigrationSummary data={bundle} />
            <button
              className="primary"
              disabled={busy || !bundle.entries.length}
              onClick={load}
            >
              确认导入 {bundle.entries.length} 项
            </button>
          </>
        )}
        {result && <p role="status">{result}</p>}
      </Panel>
      {error && (
        <p role="alert" className="error-line">
          {error}
        </p>
      )}
    </>
  );
}

function Accounts({ users, mutate }: { users: Item[]; mutate: Mutation }) {
  const [editing, open] = useState<Item | null>();
  const [query, setQuery] = useState("");
  const matches = users.filter((u) =>
    (u.name + " " + u.username)
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <Panel
      title="系统账号"
      actions={
        <button onClick={() => open(null)}>
          <Plus size={16} />
          新建账号
        </button>
      }
    >
      <p>账号决定可以做什么。在上方的“管理成员”中选择能访问哪些工作空间。</p>
      <input
        type="search"
        aria-label="查找账号"
        placeholder="搜索显示名或用户名"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>显示名</th>
              <th>用户名</th>
              <th>角色</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {matches.map((u) => (
              <tr key={u.id}>
                <td>{u.name}</td>
                <td>{u.username}</td>
                <td>{roles[u.role as User["role"]]}</td>
                <td>{u.enabled === false ? "已停用" : "正常"}</td>
                <td>
                  <button onClick={() => open(u)}>修改账号</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!matches.length && <p>没有找到匹配的账号。</p>}
      {editing !== undefined && (
        <FormModal
          title={editing ? "修改账号 · " + editing.username : "新建账号"}
          onClose={() => open(undefined)}
          onSubmit={async (form) => {
            const body: Record<string, unknown> = Object.fromEntries(
              new FormData(form),
            );
            if (!editing) {
              await mutate(
                () => post("/users", body),
                "已创建账号。请在工作空间中添加这位成员。",
              );
              return;
            }
            if (!body.password) delete body.password;
            if (body.role === editing.role) delete body.role;
            if (editing.role !== "admin") body.enabled = body.enabled === "on";
            await mutate(
              () => put("/users/" + encodeURIComponent(editing.id), body),
              "账号已更新",
            );
          }}
        >
          <AccountFields mode="manage" account={editing || undefined} />
          {editing?.role !== "admin" && (
            <>
              <Field label="角色">
                <select name="role" defaultValue={editing?.role || "requester"}>
                  <option value="requester">
                    任务用户 · 提交任务和查看自己的结果
                  </option>
                  <option value="operator">
                    空间成员 · 处理资料、维护系统资产和运行任务
                  </option>
                  <option value="reviewer">
                    只读用户 · 查看工作台和执行记录
                  </option>
                </select>
              </Field>
              {editing && (
                <label className="workspace-member">
                  <input
                    name="enabled"
                    type="checkbox"
                    defaultChecked={editing.enabled !== false}
                  />
                  允许登录
                </label>
              )}
            </>
          )}
          {editing && <p>重设密码、更换角色或停用账号会让该用户退出登录。</p>}
        </FormModal>
      )}
    </Panel>
  );
}

export function OperationsPage({
  data,
  user,
  projectId,
  mutate,
  notify,
  onProject,
  onWorkspaceAction,
}: {
  data: Bootstrap;
  user: User;
  projectId: string;
  mutate: Mutation;
  notify: Notify;
  onProject: (id: string) => void;
  onWorkspaceAction: (action: WorkspaceAction) => void;
}) {
  const [tab, setTab] = useState("services"),
    [audits, setAudits] = useState<Item[]>([]);
  const [connection, setConnection] = useState<Item | null>(null);
  const [checkingConnection, setCheckingConnection] = useState(false);
  useEffect(() => {
    if (tab !== "audit") return;
    let active = true;
    api("/v2/audits")
      .then((x) => active && setAudits(x))
      .catch((e) => notify(e.message, true));
    return () => {
      active = false;
    };
  }, [tab]);
  const budget = data.budget || {},
    system = data.system || {},
    capabilities = Array.isArray(data.capabilities) ? data.capabilities : [];
  return (
    <>
      <SectionTitle
        eyebrow="PLATFORM OPERATIONS"
        title="设置"
        description="查看模型和后台服务、管理费用与工作空间成员。"
      />
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { id: "services", label: "服务与能力" },
          { id: "budget", label: "累计预算" },
          { id: "projects", label: "空间与成员" },
          ...(user.role === "admin"
            ? [
                { id: "assets", label: "系统资产" },
                { id: "audit", label: "操作记录" },
              ]
            : []),
        ]}
      />
      {tab === "assets" && user.role === "admin" && (
        <LibraryTransfer mutate={mutate} />
      )}
      {tab === "services" && (
        <>
          <Panel title="模型服务">
            <p>
              <strong>
                {system.offline
                  ? "当前离线"
                  : system.routing === "auto"
                    ? "自动选择"
                    : "指定服务"}{" "}
                · {system.model || "未选择"}
              </strong>{" "}
              {routeLabels[system.route_reason]}
            </p>
            <p>
              {system.key_configured
                ? "已配置访问凭据"
                : "服务端尚未配置有效凭据"}
              。
              {system.last_successful_call_at
                ? `最近一次成功调用时间为 ${time(system.last_successful_call_at)}。`
                : "还没有成功调用记录。"}
            </p>
            <p className="note">
              检测只读取服务提供的模型列表，不发送任务资料，不产生推理费用。
            </p>
            {user.role !== "reviewer" && (
              <button
                disabled={checkingConnection}
                onClick={async () => {
                  setCheckingConnection(true);
                  try {
                    setConnection(await post("/v2/model/connectivity"));
                  } catch (error) {
                    notify((error as Error).message, true);
                  } finally {
                    setCheckingConnection(false);
                  }
                }}
              >
                {checkingConnection ? "正在检查…" : "检查模型服务"}
              </button>
            )}
            {connection && (
              <p role="status">
                {connection.model} ·{" "}
                {connection.key_verified
                  ? "已成功读取模型列表"
                  : reasonNames[connection.reason_code] ||
                    (connection.reachable === false
                      ? "服务没有响应，请检查配置。"
                      : "当前无法检测，请检查模型设置。")}
                {" · "}
                {time(connection.checked_at)}
              </p>
            )}
          </Panel>
          <div className="metric-grid">
            <div className="metric">
              <Server size={20} />
              <span>执行引擎</span>
              <strong>{system.runtime || "—"}</strong>
              <small>
                {system.agno_version
                  ? `Agno ${system.agno_version}`
                  : "版本未返回"}
              </small>
            </div>
            <div className="metric">
              <Database size={20} />
              <span>业务数据库</span>
              <strong>{system.database || "—"}</strong>
              <small>持久任务、版本与事件</small>
            </div>
            <div className="metric">
              <ShieldCheck size={20} />
              <span>独立 Worker</span>
              <strong>
                {system.worker_online === true
                  ? "有在线进程"
                  : system.worker_online === false
                    ? "无在线进程"
                    : "状态未知"}
              </strong>
              <small>以服务端心跳判断</small>
            </div>
          </div>
          <Panel title="后台任务服务">
            {data.workers?.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>进程标识</th>
                      <th>状态</th>
                      <th>最近心跳</th>
                      <th>详情</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.workers.map((w) => (
                      <tr key={w.id}>
                        <td className="mono">{w.id}</td>
                        <td>
                          <Badge status={w.health || "unknown"} />
                        </td>
                        <td>
                          {time(
                            w.heartbeat_at || w.last_heartbeat || w.updated_at,
                          )}
                        </td>
                        <td>
                          <JsonView value={w} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty
                title="尚无工作进程记录"
                description="提交的任务会保留在队列中。请重新运行启动脚本或联系管理员启动后台服务。"
              />
            )}
          </Panel>
          <Panel title="实际能力目录">
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>能力</th>
                    <th>验证状态</th>
                    <th>支持模式</th>
                    <th>工具 / 说明</th>
                  </tr>
                </thead>
                <tbody>
                  {capabilities.map((c) => (
                    <tr key={c.id}>
                      <td>
                        {c.name || taskTypes[c.id] || c.id}
                        <small>{c.modalities?.join(" / ")}</small>
                      </td>
                      <td>
                        <Badge status={c.available ? "ready" : "unsupported"}>
                          {c.available ? "已提供" : "尚未支持"}
                        </Badge>
                      </td>
                      <td>{c.modes?.map(modeName).join(" / ") || "—"}</td>
                      <td>
                        <code>{c.tool_id}</code>
                        <small>{c.description}</small>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
          <Panel title="部署配置">
            <div className="detail-grid">
              <span>平台版本</span>
              <strong>{system.version || "—"}</strong>
              <span>离线模式</span>
              <strong>
                {system.offline === true
                  ? "已启用"
                  : system.offline === false
                    ? "未启用"
                    : "未知"}
              </strong>
              <span>模型标识</span>
              <strong>{system.model || "未配置"}</strong>
              <span>网关密钥</span>
              <strong>
                {system.key_configured ? "服务端已配置" : "未配置"}
              </strong>
            </div>
            <JsonView value={system} />
          </Panel>
        </>
      )}
      {tab === "budget" && (
        <>
          {budget.available === false && (
            <p className="error-line" role="alert">
              系统会在首次运行时自动创建费用记录。目前无法读写记录，请检查磁盘和目录权限后重试。
            </p>
          )}
          <div className="notice">
            <ShieldCheck size={22} />
            <div>
              <strong>
                系统累计上限为人民币 {budget.project_cap_cny ?? "—"} 元 ·
                本机可用上限 {budget.limit_cny ?? "—"} 元
              </strong>
              <p>
                系统在每次调用前预留费用，收到用量后按实际金额结算。尚未确认的费用将继续保留。
              </p>
            </div>
          </div>
          <div className="metric-grid four">
            <div className="metric">
              <span>历史已计费用</span>
              <strong>¥ {money(budget.spent_cny)}</strong>
            </div>
            <div className="metric">
              <span>未结算预留</span>
              <strong>¥ {money(budget.reserved_cny)}</strong>
            </div>
            <div className="metric">
              <span>可用预算</span>
              <strong>¥ {money(budget.remaining_cny)}</strong>
            </div>
            <div className="metric">
              <span>请求 / 不确定调用</span>
              <strong>
                {budget.request_count ?? "—"} / {budget.uncertain_count ?? "—"}
              </strong>
            </div>
          </div>
          <Panel title="账本与价格依据">
            <p>{budget.pricing_note || "服务端未返回价格说明"}</p>
            <JsonView value={budget} label="原始账本汇总" />
          </Panel>
        </>
      )}
      {tab === "projects" && (
        <>
          <Panel
            title="可访问的工作空间"
            actions={
              user.role !== "reviewer" && (
                <button onClick={() => onWorkspaceAction({ kind: "create" })}>
                  <Plus size={16} />
                  新建工作空间
                </button>
              )
            }
          >
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>工作空间</th>
                    <th>描述</th>
                    <th>成员</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {data.projects.map((p) => (
                    <tr key={p.id}>
                      <td>
                        {p.name}
                        <small className="mono">{p.id}</small>
                      </td>
                      <td>{p.description || "—"}</td>
                      <td>
                        {((p.members as string[]) || [])
                          .map(
                            (id) =>
                              data.users?.find((user) => user.id === id)
                                ?.name || (id === user.id ? "我" : "成员"),
                          )
                          .join("、") || "—"}
                      </td>
                      <td>
                        <div className="actions">
                          <button
                            disabled={p.id === projectId}
                            onClick={() => onProject(p.id)}
                          >
                            {p.id === projectId ? "当前空间" : "切换"}
                          </button>
                          {user.role !== "reviewer" && (
                            <button
                              onClick={() =>
                                onWorkspaceAction({
                                  kind: "rename",
                                  project: p,
                                })
                              }
                            >
                              改名
                            </button>
                          )}
                          {user.role === "admin" && (
                            <>
                              <button
                                onClick={() =>
                                  onWorkspaceAction({
                                    kind: "members",
                                    project: p,
                                  })
                                }
                              >
                                管理成员
                              </button>
                              <button
                                disabled={p.running_tasks}
                                className="danger"
                                title={
                                  p.running_tasks
                                    ? "有任务正在运行"
                                    : "永久删除工作空间"
                                }
                                onClick={() =>
                                  onWorkspaceAction({
                                    kind: "delete",
                                    project: p,
                                  })
                                }
                              >
                                {p.running_tasks ? "运行中，无法删除" : "删除"}
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
          {user.role === "admin" && (
            <Accounts users={data.users || []} mutate={mutate} />
          )}
        </>
      )}
      {tab === "audit" && (
        <Panel title="服务端操作审计">
          {audits.length ? (
            audits.map((a) => (
              <article className="record" key={a.id}>
                <div className="row-between">
                  <strong>{a.action || a.type}</strong>
                  <small>{time(a.created_at || a.time)}</small>
                </div>
                <p>
                  {a.user || a.actor || a.actor_id} · {a.entity || a.entity_id}
                </p>
                <JsonView value={a} />
              </article>
            ))
          ) : (
            <Empty title="暂无可见审计记录" />
          )}
        </Panel>
      )}
    </>
  );
}
