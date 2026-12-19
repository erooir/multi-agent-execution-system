import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  CalendarClock,
  Download,
  Plus,
  Search,
  Square,
  Trash2,
} from "lucide-react";
import { api, ApiError, idPath, post } from "./api";
import {
  reasonNames,
  taskTypes,
  terminal,
  time,
  intervalLabel,
} from "./domain";
import type { Item, Mutation, Notify } from "./types";
import { NodeExecutionFacts, ToolCallDialog, ToolCalls } from "./TaskToolTrace";
import { roundNodes } from "./taskTraceModel";
import {
  Badge,
  Empty,
  ErrorLine,
  JsonView,
  Modal,
  Panel,
  SectionTitle,
  Tabs,
} from "./ui";
import {
  runRow,
  TaskMenu,
  type RowTask,
  type TaskAction,
} from "./WorkspaceActions";
import { scenarioStatus } from "./taskCases";
import { TaskForm, editionDraft } from "./Forms";
import Graph from "./Graph";
import { modeName } from "./domain";
import {
  ArtifactContent,
  CasePackageDownload,
  QualityView,
} from "./ResultViews";
import { durationLabel, elapsedSeconds, taskTokenUsage } from "./resultModel";
import TaskSummary from "./TaskSummary";
import AgentCollaboration from "./AgentCollaboration";
type Props = {
  projectId: string;
  offline: boolean;
  assets: Item[];
  tasks: RowTask[];
  onRow: (row: RowTask) => void;
  onAction: (action: TaskAction) => void;
  agents: Item[];
  workflows: Item[];
  schedules: Item[];
  canEdit: boolean;
  mutate: Mutation;
  notify: Notify;
  onNewTask: () => void;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onAgent: (id: string) => void;
  onTaskUpdated: (task: Item) => void;
};
export default function TasksPage({
  projectId,
  offline,
  assets,
  tasks,
  onRow,
  onAction,
  agents,
  workflows,
  schedules,
  canEdit,
  mutate,
  notify,
  selectedId,
  onNewTask,
  onSelect,
  onAgent,
  onTaskUpdated,
}: Props) {
  const [create, setCreate] = useState<"task" | "schedule" | null>(null),
    [copy, setCopy] = useState<Item | undefined>(),
    [tab, setTab] = useState("tasks"),
    [search, setSearch] = useState(""),
    [status, setStatus] = useState("all");
  const list = tasks.filter(
    (t) =>
      (status === "all" ||
        (status === "active"
          ? t.active
          : status === "waiting"
            ? !t.active && !terminal.has(t.status)
            : t.status === status)) &&
      `${t.title} ${t.id}`.toLowerCase().includes(search.toLowerCase()),
  );
  if (selectedId)
    return (
      <TaskDetail
        key={selectedId}
        id={selectedId}
        agents={agents}
        canEdit={canEdit}
        onAction={onAction}
        notify={notify}
        onBack={() => onSelect(null)}
        onAgent={onAgent}
        onTaskUpdated={onTaskUpdated}
        onCopy={(request) => {
          setCopy(request);
          setCreate("task");
          onSelect(null);
        }}
      />
    );
  return (
    <>
      <SectionTitle
        eyebrow="TASK OPERATIONS"
        title="任务中心"
        description="查看当前工作空间的任务和定时计划。"
        actions={
          <>
            {canEdit && (
              <>
                <button
                  onClick={() => {
                    setCopy(undefined);
                    setCreate("task");
                  }}
                >
                  按已有流程执行
                </button>
                <button onClick={() => setCreate("schedule")}>
                  <CalendarClock size={18} />
                  创建计划
                </button>
                <button className="primary" onClick={onNewTask}>
                  <Plus size={18} />
                  新建任务
                </button>
              </>
            )}
          </>
        }
      />
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { id: "tasks", label: `全部任务 · ${tasks.length}` },
          { id: "schedules", label: `定时计划 · ${schedules.length}` },
        ]}
      />
      {tab === "tasks" ? (
        <>
          <div className="toolbar">
            <div className="search">
              <Search size={17} />
              <input
                aria-label="搜索任务"
                placeholder="搜索任务名称或编号"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              aria-label="任务状态筛选"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              <option value="all">全部状态</option>
              <option value="active">进行中</option>
              <option value="waiting">等待补充资料或确认</option>
              <option value="succeeded">成功</option>
              <option value="partial">部分交付</option>
              <option value="failed">失败</option>
              <option value="cancelled">已取消</option>
            </select>
          </div>
          <Panel>
            {list.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>任务</th>
                      <th>处理方式</th>
                      <th>状态</th>
                      <th>创建时间</th>
                      <th>修订次数</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((t) => (
                      <tr key={t.kind + "/" + t.id}>
                        <td>
                          <button
                            className="text-button"
                            title={t.id}
                            onClick={() => onRow(t)}
                          >
                            {t.title}
                          </button>
                        </td>
                        <td>
                          {t.kind === "case"
                            ? "自动分析"
                            : taskTypes[t.type || ""] || "任务"}
                          <small>{modeName(t.mode || "")}</small>
                        </td>
                        <td>
                          <Badge status={t.status}>{t.statusLabel}</Badge>
                          {t.reason && reasonNames[t.reason] && (
                            <small className="reason">
                              {reasonNames[t.reason]}
                            </small>
                          )}
                        </td>
                        <td>{time(t.createdAt)}</td>
                        <td>{t.revision ?? "—"}</td>
                        <td>
                          <TaskMenu
                            task={t}
                            canEdit={canEdit}
                            onAction={onAction}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty
                title="暂无符合条件的任务"
                description="新建任务后，在这里查看执行情况。"
              />
            )}
          </Panel>
        </>
      ) : (
        <Panel>
          {schedules.length ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>计划名称</th>
                    <th>执行间隔</th>
                    <th>下次执行</th>
                    <th>状态</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {schedules.map((s) => (
                    <tr key={s.id}>
                      <td>
                        {s.name}
                        <small>
                          {taskTypes[s.task_template?.task_type] || "—"}
                        </small>
                      </td>
                      <td>
                        {intervalLabel(s.interval_seconds)}
                        {s.last_task_id && (
                          <button
                            className="link"
                            onClick={() => onSelect(s.last_task_id)}
                          >
                            最近的任务
                          </button>
                        )}
                      </td>
                      <td>
                        {s.status === "disabled"
                          ? "已暂停"
                          : time(
                              s.retry_after
                                ? s.retry_after * 1000
                                : s.next_run_at,
                            )}
                        {s.status !== "disabled" && !!s.retry_after && (
                          <small>稍后自动重试</small>
                        )}
                      </td>
                      <td>
                        <Badge status={s.status} />
                        {s.last_error && (
                          <small className="error-line">
                            {reasonNames[s.last_error] ||
                              "请检查计划设置和资料访问权限。"}
                          </small>
                        )}
                      </td>
                      <td>
                        {canEdit && (
                          <button
                            onClick={() =>
                              void mutate(
                                () =>
                                  post(
                                    idPath("schedules", s.id) +
                                      (s.status === "disabled"
                                        ? "/enable"
                                        : "/disable"),
                                  ),
                                "计划状态已更新",
                              ).catch(() => {})
                            }
                          >
                            {s.status === "disabled" ? "启用" : "停用"}
                          </button>
                        )}
                        <JsonView value={s} label="计划配置" />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty
              title="暂无定时计划"
              description="需要定期整理资料时，点击上方的创建计划。关闭页面后计划仍会执行。"
            />
          )}
        </Panel>
      )}
      {create && (
        <TaskForm
          projectId={projectId}
          offline={offline}
          assets={assets}
          workflows={workflows}
          mutate={mutate}
          schedule={create === "schedule"}
          onClose={() => setCreate(null)}
          afterCreate={(item) => {
            if (create === "task") onSelect(item.id);
            else setTab("schedules");
          }}
          initial={create === "task" ? copy : undefined}
        />
      )}
    </>
  );
}
function CopyTaskButton({
  task,
  onCopy,
  notify,
}: {
  task: Item;
  onCopy: (request: Item) => void;
  notify: Notify;
}) {
  const [choices, setChoices] = useState<Item[] | null>(null);
  const [selection, setSelection] = useState("");
  const [loading, setLoading] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  async function copy() {
    const request = task.request;
    if (request.task_type === "case_analysis") {
      const controller = new AbortController();
      pending.current = controller;
      setLoading(true);
      try {
        const catalog = await api<Item[]>(
          "/v2/casework/catalog?project_id=" +
            encodeURIComponent(task.project_id),
          { signal: controller.signal },
        );
        if (controller.signal.aborted) return;
        const published = catalog.filter((row) => row.edition);
        if (published.length) {
          const current = published.find((row) => row.id === request.case_id);
          const original = new Set(request.input_refs || []);
          const inputs: string[] = current?.case_request?.input_refs || [];
          const stillCurrent =
            current &&
            !scenarioStatus(current) &&
            current.edition === task.snapshot?.case_profile?.edition &&
            inputs.length === original.size &&
            inputs.every((id) => original.has(id));
          if (!stillCurrent) {
            setChoices(published);
            setSelection("");
            return;
          }
        }
      } catch (error) {
        if (!controller.signal.aborted) notify((error as Error).message, true);
        return;
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    onCopy({ ...request, name: `${task.name || request.name}（重试）` });
  }
  const selected = choices?.find(
    (row) => row.id === selection && !scenarioStatus(row),
  );
  return (
    <>
      <button disabled={loading} onClick={copy}>
        {loading ? "正在核对案例版本…" : "复制为新任务"}
      </button>
      {choices && (
        <Modal title="选择新版案例" onClose={() => setChoices(null)}>
          <div className="modal-body">
            <p>
              此历史任务的案例或输入资料已归档。请选择系统场景以载入对应目标和原件。
            </p>
            <label>
              新版案例
              <select
                value={selection}
                onChange={(e) => setSelection(e.target.value)}
              >
                <option value="">请选择案例</option>
                {choices.map((row) => (
                  <option
                    key={row.id}
                    value={row.id}
                    disabled={!!scenarioStatus(row)}
                  >
                    {row.id} · {row.title}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="modal-footer">
            <button onClick={() => setChoices(null)}>取消</button>
            <button
              className="primary"
              disabled={!selected}
              onClick={() => selected && onCopy(editionDraft(selected))}
            >
              使用此案例新建
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}

function TaskDetail({
  id,
  agents,
  canEdit,
  onAction,
  notify,
  onBack,
  onAgent,
  onCopy,
  onTaskUpdated,
}: {
  id: string;
  agents: Item[];
  canEdit: boolean;
  onAction: (action: TaskAction) => void;
  notify: Notify;
  onBack: () => void;
  onAgent: (id: string) => void;
  onCopy: (request: Item) => void;
  onTaskUpdated: (task: Item) => void;
}) {
  const [task, setTask] = useState<Item | null>(null),
    [error, setError] = useState(""),
    [updated, setUpdated] = useState<string>(""),
    [tab, setTab] = useState("details"),
    [round, setRound] = useState<number | null>(null),
    [callId, setCallId] = useState<string | null>(null),
    [inspect, setInspect] = useState<Item | null>(null),
    [artifact, setArtifact] = useState<Item | null>(null);
  useEffect(() => {
    let active = true;
    let refreshing = false;
    const controller = new AbortController();
    setTask(null);
    setError("");
    async function refresh() {
      if (refreshing) return;
      refreshing = true;
      try {
        const data = await api(idPath("tasks", id), {
          signal: controller.signal,
        });
        if (active) {
          setTask(data);
          onTaskUpdated(data);
          setError("");
          setUpdated(new Date().toISOString());
        }
      } catch (e) {
        if (active && (e as Error).name !== "AbortError") {
          setError((e as Error).message);
          if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
            setTask(null);
            setArtifact(null);
            setInspect(null);
            setCallId(null);
          }
        }
      } finally {
        refreshing = false;
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 4000);
    return () => {
      active = false;
      controller.abort();
      window.clearInterval(timer);
    };
  }, [id, onTaskUpdated]);
  useEffect(() => {
    if (
      task?.content_withheld ||
      task?.result?.content_withheld ||
      task?.artifacts?.some((item: Item) => item.content_withheld)
    ) {
      setArtifact(null);
      setInspect(null);
      setCallId(null);
    }
  }, [task]);
  const graphNodes = useMemo(() => {
    if (!task) return [];
    const frozen =
      task.snapshot?.workflow?.nodes ||
      task.snapshot?.nodes ||
      task.snapshot?.workflow_snapshot?.nodes ||
      [];
    return roundNodes(task, round ?? task.revision ?? 0).map((n: Item) => ({
      ...n,
      depends_on:
        n.depends_on ||
        frozen.find((f: Item) => f.id === n.node_id)?.depends_on ||
        [],
    }));
  }, [task, round]);
  async function showArtifact(item: Item) {
    try {
      setArtifact(await api(idPath("artifacts", item.id)));
    } catch (e) {
      notify((e as Error).message, true);
    }
  }
  if (!task)
    return (
      <>
        <button className="back-button" onClick={onBack}>
          <ArrowLeft size={17} />
          返回任务列表
        </button>
        {error ? (
          <ErrorLine>{error}</ErrorLine>
        ) : (
          <div className="loading">正在读取持久任务记录…</div>
        )}
      </>
    );
  const result = task.result || {};
  const tokenUsage = taskTokenUsage(task);
  const quality = result.quality_verdict || task.quality_verdict;
  const activeRound = round ?? task.revision ?? 0;
  const selectedCall = (task.tool_calls || []).find(
    (c: Item) => c.id === callId,
  );
  const reviewEvents = (task.events || []).filter(
    (e: Item) => e.type === "quality.checked",
  );
  function showRound(revision: number) {
    setRound(revision);
    setTab("graph");
  }
  function showNode(record: Item) {
    const node = task?.nodes?.find(
      (item: Item) => item.instance_id === record.id,
    );
    setInspect(node ? { ...record, ...node } : record);
  }
  return (
    <>
      <button className="back-button" onClick={onBack}>
        <ArrowLeft size={17} />
        返回任务列表
      </button>
      <SectionTitle
        eyebrow="TASK TRACE"
        title={task.name || task.request?.name || "任务详情"}
        description={task.request?.goal}
        descriptionVisible
        actions={
          canEdit && (
            <>
              {(task.request?.task_type || task.task_type) ===
              "autonomous_analysis" ? (
                <a
                  className="button"
                  href={`/?project=${encodeURIComponent(task.project_id)}`}
                >
                  前往任务工作台新建
                </a>
              ) : (
                <CopyTaskButton task={task} onCopy={onCopy} notify={notify} />
              )}
              {!terminal.has(task.status) && (
                <button
                  className="danger"
                  disabled={task.cancel_requested}
                  onClick={() =>
                    onAction({ kind: "cancel", task: runRow(task) })
                  }
                >
                  <Square size={16} />
                  {task.cancel_requested ? "取消请求已登记" : "请求取消"}
                </button>
              )}
              {terminal.has(task.status) && (
                <button
                  className="danger"
                  onClick={() =>
                    onAction({ kind: "delete", task: runRow(task) })
                  }
                >
                  <Trash2 size={16} />
                  删除任务
                </button>
              )}
            </>
          )
        }
      />
      <div className="task-strip">
        <Badge status={task.status} />
        <span>{modeName(task.request?.mode || task.mode)}</span>
        <span>
          {task.request?.service_class === "interactive"
            ? "交互任务"
            : "批量任务"}
        </span>
        <span>
          修订 / 恢复 {task.revision ?? 0} /{" "}
          {task.request?.max_revisions ?? "—"}
        </span>
        <span className="mono">{task.id}</span>
        <small>最近同步 {time(updated)}</small>
      </div>
      <div className="task-outcome-grid">
        <div>
          <small>执行进度</small>
          <strong>
            {graphNodes.filter((n: Item) => n.status === "succeeded").length} /{" "}
            {graphNodes.length} 节点
          </strong>
          <span>第 {activeRound + 1} 轮 · 含实际复用节点</span>
        </div>
        <div>
          <small>端到端耗时</small>
          <strong>
            {task.finished_at
              ? durationLabel(elapsedSeconds(task.created_at, task.finished_at))
              : "尚未结束"}
          </strong>
          <span>包含排队 · 时限 {task.request?.deadline_seconds} 秒</span>
        </div>
        <div>
          <small>可交付产物</small>
          <strong>{task.artifacts?.length || 0} 份</strong>
          <button className="text-button" onClick={() => setTab("artifacts")}>
            查看结果与质量依据
          </button>
        </div>
        <div>
          <small>本任务 Token 用量</small>
          <strong>{tokenUsage.value}</strong>
          <span>{tokenUsage.detail}</span>
        </div>
      </div>
      {error && (
        <ErrorLine>连接异常：{error}。当前显示最后一次同步的状态。</ErrorLine>
      )}
      {task.request?.mode === "rehearsal" && (
        <p className="warning">
          本任务为配置演练。任何产物均不代表真实模型推理或业务质量。
        </p>
      )}
      {task.reason_code && (
        <p className="warning">
          终止 / 降级原因：{reasonNames[task.reason_code] || task.reason_code}
        </p>
      )}
      {task.cancel_requested && !terminal.has(task.status) && (
        <p className="note">已申请取消，系统正在等待当前步骤结束。</p>
      )}
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { id: "details", label: "任务详情" },
          { id: "graph", label: "执行图与实例" },
          { id: "review", label: "审核与迭代" },
          {
            id: "artifacts",
            label: `结果与产物 · ${task.artifacts?.length || 0}`,
          },
          { id: "events", label: `事件轨迹 · ${task.events?.length || 0}` },
          {
            id: "calls",
            label: `工具与技能（Skill） · ${task.tool_calls?.length || 0}`,
          },
          { id: "snapshot", label: "输入与冻结快照" },
        ]}
      />
      {tab === "details" && (
        <TaskSummary
          task={task}
          onNode={showNode}
          onArtifact={(item) => void showArtifact(item)}
        />
      )}
      {tab === "graph" && (
        <>
          <Panel>
            <div className="trace-round-picker">
              <div>
                <strong>节点执行记录</strong>
                <p>按轮次查看执行与复用的步骤。</p>
              </div>
              <label className="field">
                <span>执行轮次</span>
                <select
                  value={round === null ? "latest" : round}
                  onChange={(e) =>
                    setRound(
                      e.target.value === "latest"
                        ? null
                        : Number(e.target.value),
                    )
                  }
                >
                  <option value="latest">
                    跟随最新轮次（第 {(task.revision || 0) + 1} 轮）
                  </option>
                  {Array.from(
                    { length: (task.revision || 0) + 1 },
                    (_, rev) => (
                      <option key={rev} value={rev}>
                        第 {rev + 1} 轮
                      </option>
                    ),
                  )}
                </select>
              </label>
            </div>
            <Graph nodes={graphNodes} agents={agents} onNode={showNode} />
            <JsonView
              value={task.nodes}
              label="全部修订 / 恢复轮次的节点记录"
            />
          </Panel>
          {!!task.repair_history?.length && !task.content_withheld && (
            <RepairHistory history={task.repair_history} />
          )}
          <AgentCollaboration
            task={task}
            nodes={roundNodes(task, round ?? task.revision ?? 0)}
          />
          <Panel title="运行实例">
            <div className="table-scroll">
              {task.instances?.length ? (
                <table>
                  <thead>
                    <tr>
                      <th>智能体 / 版本</th>
                      <th>实例状态</th>
                      <th>隔离上下文</th>
                      <th>实例 ID</th>
                    </tr>
                  </thead>
                  <tbody>
                    {task.instances.map((i: Item) => (
                      <tr key={i.id}>
                        <td>
                          <button
                            className="text-button"
                            onClick={() => onAgent(i.agent_id)}
                          >
                            {agents.find((a) => a.id === i.agent_id)?.name ||
                              i.agent_id}
                          </button>
                          <small>v{i.agent_version}</small>
                        </td>
                        <td>
                          <Badge status={i.status} />
                        </td>
                        <td className="mono small">{i.context_id}</td>
                        <td>
                          <button
                            className="text-button mono small"
                            onClick={() => showNode(i)}
                          >
                            {i.id}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <Empty
                  title="尚无运行实例"
                  description="工作进程实际执行时创建实例，并绑定冻结版本。"
                />
              )}
            </div>
          </Panel>
        </>
      )}
      {tab === "review" && (
        <>
          <Panel title="最近一次自动审核">
            {!task.content_withheld && Number.isInteger(quality?.revision) && (
              <p className="muted">
                本次判定来自第 {quality.revision + 1} 轮。
                {quality.revision < task.revision &&
                  "当前轮次尚未产生新的审核判定。"}
              </p>
            )}
            <QualityView quality={quality} withheld={task.content_withheld} />
          </Panel>
          {!task.content_withheld && (
            <>
              <Panel title="审核轨迹">
                {reviewEvents.length ? (
                  reviewEvents.map((event: Item) => (
                    <div className="trace-review-row" key={event.id}>
                      <strong>
                        {event.payload?.revision != null
                          ? "第 " + (event.payload.revision + 1) + " 轮"
                          : "自动审核"}
                      </strong>
                      <Badge
                        status={
                          event.payload?.passed === true
                            ? "passed"
                            : event.payload?.passed === false
                              ? "rejected"
                              : "unknown"
                        }
                      />
                      <small>{time(event.created_at || event.time)}</small>
                      {event.payload?.revision != null && (
                        <button
                          onClick={() => showRound(event.payload.revision)}
                        >
                          查看本轮执行图
                        </button>
                      )}
                    </div>
                  ))
                ) : (
                  <Empty title="暂无已记录的审核事件" />
                )}
              </Panel>
              {task.repair_history?.length ? (
                <RepairHistory
                  history={task.repair_history}
                  onRound={showRound}
                />
              ) : (
                <p className="muted">当前没有已记录的定向流程调整。</p>
              )}
            </>
          )}
        </>
      )}
      {tab === "artifacts" && (
        <>
          <Panel title="结果判定">
            {task.result ? (
              <>
                <div className="row-between">
                  <Badge status={result.status || task.status} />
                  <span>
                    {result.reason_code
                      ? reasonNames[result.reason_code] || result.reason_code
                      : "已记录结果包"}
                  </span>
                </div>
                {result.warnings?.map((w: any, i: number) => (
                  <p className="warning" key={i}>
                    {typeof w === "string" ? w : JSON.stringify(w)}
                  </p>
                ))}
                <QualityView
                  quality={result.quality_verdict}
                  withheld={result.content_withheld}
                />
                {task.scientific_review_note?.issues?.length > 0 && (
                  <div className="warning" role="note">
                    <strong>确定性复核补记 · 术语复核部分通过</strong>
                    {task.scientific_review_note.issues.map(
                      (
                        issue: {
                          message: string;
                          source_id: string;
                          start: number;
                        },
                        i: number,
                      ) => (
                        <p key={i}>
                          {issue.message} 来源 {issue.source_id}，字符位置{" "}
                          {issue.start}。
                        </p>
                      ),
                    )}
                  </div>
                )}
                {task.semantic_evidence &&
                  task.status === "succeeded" &&
                  !result.content_withheld && (
                    <a
                      className="button"
                      download
                      href={`/api/v2/tasks/${encodeURIComponent(task.id)}/semantic-evidence/report`}
                    >
                      下载中文取证报告
                    </a>
                  )}
                <JsonView value={result.usage} label="实际资源使用" />
                <JsonView value={result.lineage} label="来源血缘" />
                <JsonView value={result} label="完整结果包" />
              </>
            ) : (
              <p className="muted">任务尚未产生结果包。状态由服务端决定。</p>
            )}
          </Panel>
          <Panel title="交付产物">
            {task.artifacts?.length ? (
              task.artifacts.map((a: Item) => (
                <div className="artifact-row" key={a.id}>
                  <div>
                    <strong>{a.name || a.type || a.id}</strong>
                    <small>
                      {a.media_type} · {a.checksum?.slice(0, 16)}
                    </small>
                  </div>
                  <Badge status={a.quality_status || "unknown"} />
                  <button
                    disabled={a.content_withheld || task.content_withheld}
                    onClick={() => void showArtifact(a)}
                  >
                    查看内容
                  </button>
                  {a.content_withheld || task.content_withheld ? (
                    <small>来源不可用，产物已屏蔽</small>
                  ) : (
                    <>
                      <CasePackageDownload artifact={a} />
                      <a
                        className="button"
                        href={`/api/v2/artifacts/${encodeURIComponent(a.id)}/download`}
                        download
                      >
                        <Download size={16} /> 下载原始文件
                      </a>
                    </>
                  )}
                </div>
              ))
            ) : (
              <Empty
                title="尚无可交付产物"
                description="只有执行器实际保存的产物才会出现在这里。"
              />
            )}
          </Panel>
        </>
      )}
      {tab === "events" && (
        <Panel title="持久事件时间线">
          {task.events?.length ? (
            <ol className="timeline">
              {task.events.map((event: Item) => (
                <li key={event.id || event.sequence}>
                  <span className="timeline-dot" />
                  <div className="row-between">
                    <strong>{eventLabel(event.type)}</strong>
                    <small>{time(event.time || event.created_at)}</small>
                  </div>
                  <div className="tags">
                    <span>#{event.sequence}</span>
                    {event.node_id && <span>{event.node_id}</span>}
                    {event.trace_id && (
                      <span className="mono">{event.trace_id}</span>
                    )}
                  </div>
                  <JsonView value={event.payload} label="事件详情" />
                </li>
              ))}
            </ol>
          ) : (
            <Empty title="尚无事件" />
          )}
        </Panel>
      )}
      {tab === "calls" && (
        <Panel title="真实工具、MCP 与技能（Skill）调用">
          <ToolCalls
            task={task}
            calls={task.tool_calls || []}
            onSelect={setCallId}
            taskOverview
          />
        </Panel>
      )}
      {tab === "snapshot" && (
        <Panel title="请求与执行快照">
          <JsonView value={task.request} label="原始任务请求" />
          <JsonView value={task.snapshot} label="不可变配置快照" />
          <JsonView
            value={{
              lease_owner: task.lease_owner,
              lease_token: task.lease_token,
              lease_until: task.lease_until,
              attempt: task.attempt,
              created_at: task.created_at,
              updated_at: task.updated_at,
            }}
            label="租约与执行元数据"
          />
        </Panel>
      )}
      {inspect && !task.content_withheld && (
        <Modal
          wide
          title={inspect.label || "运行记录"}
          onClose={() => setInspect(null)}
        >
          <div className="modal-body">
            <Badge status={inspect.status || "unknown"} />
            <dl className="trace-facts">
              <dt>智能体</dt>
              <dd>
                {agents.find((a) => a.id === inspect.agent_id)?.name ||
                  inspect.agent_id ||
                  "未记录"}{" "}
                · v{inspect.agent_version ?? "—"}
              </dd>
              <dt>步骤 / 实例</dt>
              <dd>
                {inspect.node_id || "—"} ·{" "}
                <span className="mono">
                  {inspect.instance_id || inspect.id}
                </span>
              </dd>
              <dt>执行轮次</dt>
              <dd>第 {inspect.attempt ?? "未记录"} 轮</dd>
              <dt>开始时间</dt>
              <dd>{time(inspect.started_at)}</dd>
              <dt>结束时间</dt>
              <dd>{time(inspect.finished_at)}</dd>
              <dt>执行耗时</dt>
              <dd>
                {durationLabel(
                  elapsedSeconds(inspect.started_at, inspect.finished_at),
                )}
              </dd>
              <dt>任务输入资料</dt>
              <dd>
                {task.snapshot?.inputs
                  ?.map((a: Item) => a.name || a.id)
                  .join("、") || "未记录"}
              </dd>
            </dl>
            {inspect.error && (
              <p className="warning">
                {typeof inspect.error === "string"
                  ? reasonNames[inspect.error] || inspect.error
                  : inspect.error.message || JSON.stringify(inspect.error)}
              </p>
            )}
            <NodeExecutionFacts node={inspect} />
            {inspect.output && (
              <>
                <h3>步骤输出</h3>
                <ArtifactContent
                  artifact={{
                    type: inspect.output.type,
                    content: inspect.output.content ?? inspect.output,
                  }}
                  calls={task.tool_calls || []}
                  onCall={setCallId}
                />
              </>
            )}
            <JsonView value={inspect} label="完整运行记录 JSON" />
            <h3>本节点实际工具记录</h3>
            <ToolCalls
              task={task}
              onSelect={setCallId}
              calls={(task.tool_calls || []).filter(
                (call: Item) =>
                  call.instance_id === inspect.instance_id ||
                  call.instance_id === inspect.id,
              )}
            />
          </div>
        </Modal>
      )}
      {artifact && !task.content_withheld && (
        <Modal
          wide
          title={artifact.name || artifact.type || "产物内容"}
          onClose={() => setArtifact(null)}
        >
          <div className="modal-body">
            <div className="actions">
              <Badge status={artifact.quality_status || "unknown"} />
              <CasePackageDownload artifact={artifact} />
            </div>
            <ArtifactContent
              artifact={artifact}
              calls={task.tool_calls || []}
              onCall={setCallId}
            />
            <JsonView value={artifact.source_refs} label="来源引用" />
          </div>
        </Modal>
      )}
      {selectedCall && !task.content_withheld && (
        <ToolCallDialog
          key={selectedCall.id}
          task={task}
          call={selectedCall}
          onClose={() => setCallId(null)}
        />
      )}
    </>
  );
}
const stageLabels: Record<string, string> = {
  prepare: "资料解析",
  analyze: "专业分析",
  review: "独立核查",
};

function RepairHistory({
  history,
  onRound,
}: {
  history: Item[];
  onRound?: (revision: number) => void;
}) {
  const stages = (values: string[] = []) =>
    values.map((key) => stageLabels[key] || key).join("、");
  return (
    <Panel title="技术恢复与业务修复记录">
      {history.map((plan, i) => (
        <div className="case-repair" key={i}>
          <h4>
            {plan.decision === "revise"
              ? `第 ${plan.revision + 1} 轮 · ${plan.entry_kind === "technical_recovery" ? "技术错误恢复" : plan.label}`
              : "停止自动修订"}
          </h4>
          <p>{plan.reason}</p>
          <dl>
            <dt>
              {plan.entry_kind === "technical_recovery"
                ? "技术错误"
                : "上轮未通过"}
            </dt>
            <dd>
              {plan.entry_kind === "technical_recovery"
                ? plan.reason_code || plan.error_category || "—"
                : plan.failed_checks?.join("、") || "—"}
            </dd>
            {!!plan.targets?.length && (
              <>
                <dt>
                  {plan.entry_kind === "technical_recovery"
                    ? "关联业务对象"
                    : "修复对象"}
                </dt>
                <dd>{plan.targets.join("、")}</dd>
              </>
            )}
            {plan.decision === "revise" && (
              <>
                <dt>执行步骤</dt>
                <dd>{stages(plan.rerun_stages)}</dd>
                <dt>复用步骤</dt>
                <dd>{stages(plan.reused_stages) || "无"}</dd>
                <dt>
                  {plan.entry_kind === "technical_recovery"
                    ? "恢复结果"
                    : "复核结果"}
                </dt>
                <dd>
                  {plan.entry_kind === "technical_recovery"
                    ? plan.recovery_outcome
                      ? plan.recovery_outcome.passed
                        ? "恢复完成，业务复核通过"
                        : "恢复完成，业务复核仍有未通过项"
                      : "待恢复"
                    : plan.outcome
                      ? plan.outcome.passed
                        ? "通过"
                        : "仍有未通过项"
                      : "待复核"}
                </dd>
              </>
            )}
            {!!plan.outcome?.resolved_checks?.length && (
              <>
                <dt>已解决</dt>
                <dd>{plan.outcome.resolved_checks.join("、")}</dd>
              </>
            )}
            {plan.before_counts && plan.outcome?.after_counts && (
              <>
                <dt>核查变化</dt>
                <dd>
                  未通过检查 {plan.before_counts.failed_checks} →{" "}
                  {plan.outcome.after_counts.failed_checks} 项；可定位证据{" "}
                  {plan.before_counts.evidence} →{" "}
                  {plan.outcome.after_counts.evidence} 条
                </dd>
              </>
            )}
            {!!plan.outcome?.remaining_checks?.length && (
              <>
                <dt>仍未通过</dt>
                <dd>{plan.outcome.remaining_checks.join("、")}</dd>
              </>
            )}
            {!!plan.outcome?.new_checks?.length && (
              <>
                <dt>新增问题</dt>
                <dd>{plan.outcome.new_checks.join("、")}</dd>
              </>
            )}
          </dl>
          {onRound && (
            <div className="toolbar">
              {Number.isInteger(plan.source_revision) && (
                <button onClick={() => onRound(plan.source_revision)}>
                  查看问题发生轮次
                </button>
              )}
              {plan.decision === "revise" &&
                Number.isInteger(plan.revision) && (
                  <button onClick={() => onRound(plan.revision)}>
                    查看调整后的执行图
                  </button>
                )}
            </div>
          )}
        </div>
      ))}
    </Panel>
  );
}

function eventLabel(type: string) {
  return (
    (
      {
        "task.accepted": "任务已受理",
        "task.planning": "开始规划",
        "model.dispatched": "已请求模型处理",
        "model.completed": "已收到模型答复",
        "planning.scheduled": "准备生成流程",
        "planning.computed": "已完成一次流程计算",
        "planning.checked": "已检查流程和能力",
        "planning.consulted": "已记录规划建议",
        "planning.observed": "已记录本轮规划结果",
        "planning.submitted": "已选定可执行方案",
        "plan.generated": "已生成流程",
        "plan.reused": "使用已发布流程",
        "plan.revised": "已调整流程",
        "plan.validated": "流程可以执行",
        "plan.rejected": "方案未通过检查",
        "plan.requires_data": "流程所需资料不完整",
        "plan.data_gap_review_started": "正在复核缺少的资料",
        "requirements.analysis_queued": "正在等待资料分析",
        "requirements.analyzed": "已分析资料需求",
        "requirements.rejected": "资料需求说明不完整",
        "task.running": "开始执行",
        "task.completed": "任务完成",
        "task.failed": "任务失败",
        "task.cancel_requested": "请求取消",
        "task.cancelled": "任务已取消",
        "node.started": "节点开始",
        "node.completed": "节点完成",
        "node.failed": "节点本次尝试失败",
        "node.reused": "复用成功节点结果",
        "model.recoverable": "模型错误已确认可安全恢复",
        "review.retrying": "正在重新获取审核结果",
        "review.completed": "自动评审完成",
        "task.revising": "正在调整任务",
        "task.repair_planned": "已选择修复路径",
        "task.repair_stopped": "停止自动修订",
        "task.repair_reviewed": "修复路径复核完成",
        "task.succeeded": "任务成功",
        "task.partial": "部分交付",
      } as Record<string, string>
    )[type] || type
  );
}
