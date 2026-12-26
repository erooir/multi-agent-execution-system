import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Circle,
  ClipboardList,
  Download,
  FileText,
  FolderOpen,
  LoaderCircle,
  Paperclip,
  X,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api, ApiError, post, taskFailure } from "./api";
import {
  projectSnapshot,
  selectProject,
  type ProjectSelection,
} from "./projectFiles";
import {
  modeName,
  randomId,
  time,
  statusNames,
  uploadAccept,
  uploadIssue,
} from "./domain";
import { Empty, ErrorLine, WorkspaceFiles } from "./ui";
import { QuestionProducts } from "./QuestionProducts";
import MonthlyResultChart from "./MonthlyResultChart";
import ScriptExecution from "./ScriptExecution";
import { lazy } from "react";
const ExecutionPlanHistory = lazy(() => import("./ExecutionPlanHistory"));
import CitationBoundaryRepair from "./CitationBoundaryRepair";
import {
  bytesLabel,
  citationSourceUrl,
  taskCheckLabels,
  repairLabel,
  repairMeasurements,
  stageLabels,
  taskCaseActive,
  taskCaseCanStart,
  taskCaseEditable,
  taskCaseHeading,
  taskCaseResumable,
  taskCaseStatus,
  taskCaseTerminal,
  textValue,
  type TaskCase,
  type TaskCitation,
} from "./taskCases";
import type { Notify, Item } from "./types";
import "./task-cases.css";

const base = "/v2/task-cases";
const path = (id: string) => `${base}/${encodeURIComponent(id)}`;

function State({ status }: { status: string }) {
  return (
    <span className={`taskcase-status is-${status}`}>
      {taskCaseActive.has(status) ? (
        <LoaderCircle size={13} className="taskcase-spin" />
      ) : status === "succeeded" ? (
        <CheckCircle2 size={13} />
      ) : (
        <Circle size={11} />
      )}
      {taskCaseStatus[status] || status}
    </span>
  );
}

export type TaskDraft = {
  goal: string;
  output: string;
  budget: string;
  submission?: { key: string; authorized: boolean; files: boolean };
  scenario?: { id: string; title: string; useOriginals: boolean };
};
export const blankDraft = (): TaskDraft => ({
  goal: "",
  output: "",
  budget: "2",
});

type DeskProps = {
  projectId: string;
  assets: Item[];
  selected: string;
  canSubmit: boolean;
  draft: TaskDraft;
  onDraft: (draft: TaskDraft) => void;
  onChange: (task: TaskCase) => void;
  onCreated: (task: TaskCase, key: string, active: boolean) => void;
  onAction: (kind: "cancel" | "delete", task: TaskCase) => void;
  notify: Notify;
  refreshKey: number;
};

export default function TaskCaseDesk(props: DeskProps) {
  const {
    projectId,
    selected,
    canSubmit,
    draft,
    onDraft,
    onChange,
    onAction,
    notify,
    refreshKey,
  } = props;
  const [detail, setDetail] = useState<TaskCase | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    setError("");
    let loading = false;
    async function read() {
      if (loading || controller.signal.aborted) return;
      loading = true;
      let delay = 12000;
      try {
        const current = await api<TaskCase>(path(selected), {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        if (current.project_id !== projectId)
          throw new ApiError("当前工作空间没有这项任务", 404);
        setDetail(current);
        setError("");
        onChange(current);
        if (taskCaseActive.has(current.status)) delay = 1800;
      } catch (e) {
        if (controller.signal.aborted) return;
        setError((e as Error).message);
        if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
          setDetail(null);
          return;
        }
      } finally {
        loading = false;
      }
      if (!controller.signal.aborted && !document.hidden)
        timer = setTimeout(read, delay);
    }
    function visible() {
      clearTimeout(timer);
      if (!document.hidden) void read();
    }
    document.addEventListener("visibilitychange", visible);
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [selected, projectId, revision, refreshKey, onChange]);
  function saved(task: TaskCase) {
    setError("");
    setDetail(task);
    onChange(task);
    setRevision((n) => n + 1);
  }
  return (
    <div className="taskcase-desk">
      <div className="taskcase-content">
        {!selected ? (
          canSubmit ? (
            <CreateTask
              assets={props.assets}
              projectId={projectId}
              draft={draft}
              onDraft={onDraft}
              onCreated={props.onCreated}
              notify={notify}
            />
          ) : (
            <Empty
              title="选择一项任务查看"
              description="当前账号可以查看已授权的任务记录。"
            />
          )
        ) : (
          <>
            {error && (
              <ErrorLine>
                {error}{" "}
                <button onClick={() => setRevision((n) => n + 1)}>重试</button>
              </ErrorLine>
            )}
            {detail?.id === selected ? (
              <TaskDetail
                assets={props.assets}
                key={detail.id}
                task={detail}
                canSubmit={canSubmit}
                onChange={saved}
                onAction={onAction}
              />
            ) : (
              !error && (
                <p className="taskcase-card" role="status">
                  正在读取任务详情…
                </p>
              )
            )}
          </>
        )}
      </div>
    </div>
  );
}

type Materials = {
  files: File[];
  project?: ProjectSelection;
  refs: string[];
  confirmed: boolean;
  requirement: string;
  key: string;
};
const emptyMaterials = (): Materials => ({
  files: [],
  refs: [],
  confirmed: false,
  requirement: "",
  key: randomId(),
});
const materialCount = (m: Materials) =>
  m.files.length + m.refs.length + Number(!!m.project);

async function prepareMaterials(m: Materials): Promise<Materials> {
  if (!m.project) return m;
  const files = [...m.files, await projectSnapshot(m.project)];
  const error = uploadIssue(files, m.refs.length);
  if (error) throw new Error(error);
  return { ...m, project: undefined, files };
}

async function submitMaterials(id: string, m: Materials) {
  const body = new FormData();
  body.set("idempotency_key", m.key);
  body.set("public_confirmed", String(m.confirmed));
  if (m.requirement) body.set("requirement_id", m.requirement);
  for (const f of m.files) body.append("files", f);
  for (const ref of m.refs) body.append("input_refs", ref);
  return api<TaskCase>(path(id) + "/materials", { method: "POST", body });
}

function MaterialsPicker({
  assets,
  value: m,
  onChange,
  task,
  disabled,
}: {
  assets: Item[];
  value: Materials;
  onChange: (value: Materials) => void;
  task?: TaskCase;
  disabled: boolean;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const [issue, setIssue] = useState("");
  const cloud = !task || task.mode === "cloud";
  const requirements = task?.requirements || [];
  function update(patch: Partial<Materials>) {
    const next = { ...m, ...patch };
    const problem = uploadIssue(
      next.files,
      next.refs.length + Number(!!next.project),
    );
    setIssue(problem);
    if (!problem) onChange({ ...next, key: randomId() });
  }
  return (
    <fieldset disabled={disabled} className="task-materials">
      <legend className="sr-only">选择任务资料</legend>
      <div className="task-material-buttons">
        <input
          ref={fileInput}
          type="file"
          multiple
          aria-label="选择任务文件"
          hidden
          accept={uploadAccept}
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            if (files.length)
              update({ files: [...m.files, ...files], confirmed: false });
            e.target.value = "";
          }}
        />
        <button type="button" onClick={() => fileInput.current?.click()}>
          <Paperclip size={16} />
          添加文件
        </button>
        <input
          ref={folderInput}
          type="file"
          {...{ webkitdirectory: "" }}
          multiple
          hidden
          aria-label="选择项目文件夹"
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            e.target.value = "";
            if (!files.length) return;
            try {
              update({ project: selectProject(files), confirmed: false });
            } catch (err) {
              setIssue((err as Error).message);
            }
          }}
        />
        <button type="button" onClick={() => folderInput.current?.click()}>
          <FolderOpen size={16} />
          {m.project ? "更换项目文件夹" : "添加项目文件夹"}
        </button>
        <WorkspaceFiles
          assets={assets}
          selected={m.refs}
          cloud={cloud}
          exclude={task?.input_refs}
          onChange={(refs) => update({ refs })}
        />
      </div>
      {issue && <ErrorLine>{issue} 本次选择未加入。</ErrorLine>}
      {m.project && (
        <div className="taskcase-project">
          <div className="taskcase-row">
            <strong>
              {m.project.name} · {m.project.entries.length} 个文件 ·{" "}
              {bytesLabel(
                m.project.entries.reduce((n, e) => n + e.file.size, 0),
              )}
            </strong>
            <button
              type="button"
              onClick={() => update({ project: undefined, confirmed: false })}
            >
              移除文件夹
            </button>
          </div>
          <p className="muted">
            只提交下方清单里的源码和文本，保留相对路径，合计最多 10 MB。已跳过{" "}
            {m.project.skipped}{" "}
            个文件，包括隐藏文件、依赖目录和不支持的格式。请核对清单并移除敏感内容。
          </p>
          <details>
            <summary>核对文件清单</summary>
            <ul className="task-material-files">
              {m.project.entries.map((entry) => (
                <li key={entry.path}>
                  <span>
                    {entry.path} · {bytesLabel(entry.file.size)}
                  </span>
                  <button
                    type="button"
                    aria-label={"移除 " + entry.path}
                    onClick={() => {
                      const project = m.project!;
                      const entries = project.entries.filter(
                        (e) => e !== entry,
                      );
                      update({
                        project: entries.length
                          ? { ...project, entries }
                          : undefined,
                        confirmed: false,
                      });
                    }}
                  >
                    <X size={14} />
                  </button>
                </li>
              ))}
            </ul>
          </details>
        </div>
      )}
      {(!!m.files.length || m.project) && (
        <>
          <ul className="task-material-files">
            {m.files.map((file) => (
              <li key={file.name}>
                <span>
                  {file.name} · {bytesLabel(file.size)}
                </span>
                <button
                  type="button"
                  aria-label={"移除 " + file.name}
                  onClick={() =>
                    update({
                      files: m.files.filter((f) => f !== file),
                      confirmed: false,
                    })
                  }
                >
                  <X size={14} />
                </button>
              </li>
            ))}
          </ul>
          <p className="muted">
            文件仅供这项任务使用。每次最多 50 份资料，普通文件每份最多 10
            MB，音视频及一次上传总计最多 128 MB。
          </p>
          {cloud && (
            <label className="taskcase-check">
              <input
                type="checkbox"
                required
                checked={m.confirmed}
                onChange={(e) => update({ confirmed: e.target.checked })}
              />
              <span>我确认所选文件是获准使用的公开资料。</span>
            </label>
          )}
        </>
      )}
      {!!materialCount(m) && requirements.length > 1 && (
        <label>
          用于哪项需求
          <select
            value={m.requirement}
            onChange={(e) => update({ requirement: e.target.value })}
          >
            <option value="">自动匹配</option>
            {requirements.map((r) => (
              <option key={r.id} value={r.id}>
                {r.title}
              </option>
            ))}
          </select>
        </label>
      )}
    </fieldset>
  );
}

function CreateTask({
  projectId,
  draft,
  onDraft,
  onCreated,
  notify,
  assets,
}: {
  assets: Item[];
  projectId: string;
  draft: TaskDraft;
  onDraft: (value: TaskDraft) => void;
  onCreated: (task: TaskCase, key: string, active: boolean) => void;
  notify: Notify;
}) {
  const { goal, output, budget } = draft;
  const [materials, setMaterials] = useState(emptyMaterials);
  const [consent, setConsent] = useState(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (goal.trim().length < 3) {
      setError("请用至少 3 个字说明任务目标。");
      return;
    }
    if (!(Number(budget) > 0 && Number(budget) <= 10)) {
      setError("费用上限应大于 0 元，最多 10 元。");
      return;
    }
    setBusy(true);
    setError("");
    const attaching = materialCount(materials) > 0;
    const body = {
      project_id: projectId,
      scenario_id: draft.scenario?.useOriginals
        ? draft.scenario.id
        : attaching || draft.scenario
          ? "custom"
          : undefined,
      title: draft.scenario?.useOriginals ? draft.scenario.title : "",
      goal: goal.trim(),
      output_requirements: output.trim(),
      mode: "cloud",
      max_cost_cny: Number(budget),
      public_egress_authorized: consent && !attaching,
    };
    let submission = draft.submission;
    if (
      !submission ||
      submission.files !== attaching ||
      submission.authorized !== body.public_egress_authorized
    ) {
      submission = {
        key: randomId(),
        files: attaching,
        authorized: body.public_egress_authorized,
      };
      onDraft({ ...draft, submission });
    }
    try {
      const prepared = await prepareMaterials(materials);
      let task: TaskCase = await post(base, {
        ...body,
        idempotency_key: submission.key,
      });
      if (attaching) {
        try {
          task = await submitMaterials(task.id, prepared);
          if (consent) task = await post(path(task.id) + "/authorize-cloud");
        } catch (e) {
          notify(
            "任务已保存，" + (e as Error).message + " 请在任务页继续。",
            true,
          );
        }
      } else if (taskCaseCanStart(task)) {
        try {
          task = await post(path(task.id) + "/start");
        } catch (e) {
          notify("任务已保存，暂未开始。" + (e as Error).message, true);
        }
      }
      onCreated(task, submission.key, mounted.current);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="taskcase-card taskcase-create" onSubmit={submit}>
      <div className="taskcase-card-heading">
        <span className="taskcase-symbol">
          <Sparkles size={22} />
        </span>
        <div>
          <h1>你希望完成什么工作？</h1>
          <p>
            描述目标和预期结果。系统会规划步骤，缺少资料时会告诉你需要补充什么。
          </p>
        </div>
      </div>
      {draft.scenario && (
        <p className="notice">
          {draft.scenario.useOriginals
            ? "使用配套原件 · "
            : "使用自己的资料 · "}
          {draft.scenario.title}
        </p>
      )}
      <label>
        任务目标
        <textarea
          required
          minLength={3}
          maxLength={7000}
          rows={5}
          disabled={busy}
          value={goal}
          onChange={(e) =>
            onDraft({ ...draft, submission: undefined, goal: e.target.value })
          }
          placeholder="例如，核对这份月报的分项和总数，标出差异，并附上对应的原文页码。"
        />
      </label>
      {!draft.scenario?.useOriginals && (
        <MaterialsPicker
          assets={assets}
          value={materials}
          onChange={setMaterials}
          disabled={busy}
        />
      )}
      <label>
        交付要求（可选）
        <textarea
          maxLength={1000}
          rows={2}
          disabled={busy}
          value={output}
          onChange={(e) =>
            onDraft({ ...draft, submission: undefined, output: e.target.value })
          }
          placeholder="例如，先给出结论，再用一张表列出差异和出处。"
        />
      </label>
      <details className="taskcase-settings">
        <summary>费用上限 · 每项任务 ¥{budget || "—"}</summary>
        <label>
          本任务累计费用上限（元）
          <input
            type="number"
            disabled={busy}
            min="0.1"
            max="10"
            step="0.1"
            required
            value={budget}
            onInvalid={(e) => {
              const panel = e.currentTarget.closest("details");
              if (panel) panel.open = true;
            }}
            onChange={(e) =>
              onDraft({
                ...draft,
                submission: undefined,
                budget: e.target.value,
              })
            }
          />
        </label>
      </details>
      <label className="taskcase-check taskcase-consent">
        <input
          type="checkbox"
          checked={consent}
          disabled={busy}
          onChange={(e) => setConsent(e.target.checked)}
        />
        <span>
          允许模型处理任务说明和已授权的公开资料。未勾选时只保存任务，稍后可在任务中授权。
        </span>
      </label>
      {error && <ErrorLine>{error}</ErrorLine>}
      <div className="taskcase-form-footer">
        <button className="primary" disabled={busy || goal.trim().length < 3}>
          {busy ? (
            <LoaderCircle size={17} className="taskcase-spin" />
          ) : (
            <ArrowRight size={17} />
          )}
          {busy ? "正在提交…" : consent ? "创建并开始分析" : "创建任务"}
        </button>
      </div>
    </form>
  );
}

function TaskDetail({
  task,
  assets,
  canSubmit,
  onChange,
  onAction,
}: {
  task: TaskCase;
  assets: Item[];
  canSubmit: boolean;
  onChange: (task: TaskCase) => void;
  onAction: (kind: "cancel" | "delete", task: TaskCase) => void;
}) {
  const withheld = task.content_withheld || task.result?.content_withheld;
  const editable = canSubmit && taskCaseEditable.has(task.status);
  const resumable = taskCaseResumable.has(task.status);
  const resultFirst = task.status === "succeeded" && !!task.result;
  const heading = taskCaseHeading(task);
  const deletable =
    taskCaseEditable.has(task.status) || taskCaseTerminal.has(task.status);
  const inputRecord = (
    <>
      {task.requirements_analysis?.summary && (
        <section className="taskcase-card">
          <h2>平台对任务的理解</h2>
          <p>{task.requirements_analysis.summary}</p>
          {!!task.requirements_analysis.assumptions?.length && (
            <details>
              <summary>分析时采用的假设</summary>
              <ul>
                {task.requirements_analysis.assumptions.map((assumption, i) => (
                  <li key={i}>{assumption}</li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}
      {(editable ||
        !!task.requirements?.length ||
        !!task.profiles?.length ||
        !!task.submissions?.length) && (
        <Requirements
          task={task}
          assets={assets}
          editable={editable}
          onChange={onChange}
        />
      )}
      {resultFirst &&
        !editable &&
        !task.requirements_analysis?.summary &&
        !task.requirements?.length &&
        !task.profiles?.length &&
        !task.submissions?.length && (
          <p className="taskcase-muted">
            本任务没有需展示的资料需求或输入记录。
          </p>
        )}
    </>
  );
  return (
    <>
      <section className="taskcase-card taskcase-overview">
        <div className="taskcase-row">
          <State status={task.status} />
          <small>
            {task.mode && `${modeName(task.mode)} · `}
            创建于 {time(task.created_at)}
          </small>
        </div>
        <h2 className="taskcase-goal">{heading}</h2>
        {heading !== task.goal && <p className="taskcase-goal">{task.goal}</p>}
        {task.output_requirements && (
          <p className="taskcase-muted">交付要求：{task.output_requirements}</p>
        )}
        <ol className="taskcase-progress" aria-label="任务进度">
          {(task.progress || []).map((step) => (
            <li
              key={step.key}
              className={"is-" + step.status}
              aria-current={step.status === "active" ? "step" : undefined}
            >
              <span>
                {step.status === "completed" ? (
                  <Check size={15} />
                ) : step.status === "active" ? (
                  <LoaderCircle size={15} className="taskcase-spin" />
                ) : (
                  <Circle size={12} />
                )}
              </span>
              {step.label}
            </li>
          ))}
        </ol>
        {taskCaseActive.has(task.status) && (
          <p className="taskcase-notice" role="status">
            {task.status === "analyzing_requirements"
              ? "正在判断需要哪些资料。如果现有信息足够，会自动继续。"
              : task.planning
                ? (task.planning.correcting
                    ? "上次方案没有通过检查，正在调整。"
                    : task.planning.consulting
                      ? "正在请规划助手核对方案。"
                      : task.planning.reviewing
                        ? "正在核对所选能力能否完成这些步骤。"
                        : "正在安排分工，检查各步所需的资料和前后顺序。") +
                  `本轮已请求模型 ${task.planning.calls} 次，计算流程 ${task.planning.runs} 次。`
                : task.status === "planning"
                  ? "正在确定处理步骤和参与的智能体。"
                  : task.status === "evaluating"
                    ? "正在核对结果和你的交付要求。"
                    : task.status === "revising"
                      ? "正在根据审核意见调整处理步骤。"
                      : task.status === "running"
                        ? "智能体正在处理任务。"
                        : "任务已提交，正在等待处理。"}
            关闭页面后任务仍会继续。
          </p>
        )}
        {canSubmit && (
          <div className="taskcase-actions">
            {!taskCaseTerminal.has(task.status) && (
              <button
                className="text-button taskcase-cancel"
                onClick={() => onAction("cancel", task)}
              >
                取消任务
              </button>
            )}
            <button
              className="text-button taskcase-delete"
              disabled={!deletable}
              title={
                deletable
                  ? undefined
                  : "请先取消任务，等待执行停止后再删除记录。"
              }
              onClick={() => onAction("delete", task)}
            >
              <Trash2 size={16} />
              删除任务记录
            </button>
          </div>
        )}
        {canSubmit && resumable && !withheld && (
          <p className="taskcase-notice">
            已保留执行记录和费用。
            {task.can_retry
              ? "重试会使用现有资料，沿用本任务的剩余额度。"
              : task.can_add_materials
                ? "补充资料后可以继续。"
                : ""}
          </p>
        )}
      </section>
      {withheld ? (
        <div className="taskcase-card">
          <ErrorLine>
            资料授权已失效，派生结果已隐藏。请核对资料的访问范围或有效期。
          </ErrorLine>
        </div>
      ) : (
        <>
          {resultFirst ? (
            <>
              <Result task={task} />
              <details className="taskcase-card taskcase-input-record">
                <summary>资料需求与输入记录</summary>
                <div className="taskcase-input-record-body">{inputRecord}</div>
              </details>
            </>
          ) : (
            <>
              {inputRecord}
              {task.result && <Result task={task} />}
            </>
          )}
          {taskCaseTerminal.has(task.status) && !task.result && (
            <div className="taskcase-card">
              <h3>任务已结束</h3>
              <p>
                {task.status === "cancelled"
                  ? "任务已取消，历史执行与已发生费用仍然保留。"
                  : "未生成可交付结果。下方记录保留了实际执行情况。"}
              </p>
              {task.reason_code && <p>{taskFailure(task.reason_code)}</p>}
              {!!task.missing?.length && (
                <ul>
                  {task.missing.map((m, i) => (
                    <li key={i}>{m}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <Execution task={task} />
        </>
      )}
    </>
  );
}

function Requirements({
  task,
  assets,
  editable,
  onChange,
}: {
  task: TaskCase;
  assets: Item[];
  editable: boolean;
  onChange: (task: TaskCase) => void;
}) {
  const requirements = task.requirements || [];
  const [consenting, setConsenting] = useState(false);
  const [materials, setMaterials] = useState(emptyMaterials);
  const [saving, setSaving] = useState(false);
  const extraMissing = (task.missing || []).filter(
    (m) => !requirements.some((r) => r.description === m),
  );
  const [error, setError] = useState("");
  return (
    <section className="taskcase-card">
      <div className="taskcase-card-heading">
        <span className="taskcase-symbol">
          <FileText size={21} />
        </span>
        <div>
          <h2>任务资料</h2>
          <p>
            {requirements.length
              ? "系统会查找可用的资料。你也可以添加文件或由对接系统提供。"
              : "任务可按需求分析结果直接执行。"}
          </p>
        </div>
      </div>
      {!!requirements.length && (
        <ul className="taskcase-requirements">
          {requirements.map((r) => (
            <li key={r.id}>
              <div className="taskcase-row">
                <strong>{r.title}</strong>
                <span className={"taskcase-requirement-status is-" + r.status}>
                  {r.status === "satisfied"
                    ? "已满足"
                    : r.status === "provided"
                      ? "资料已读取"
                      : r.status === "available"
                        ? "已发现候选来源"
                        : r.required
                          ? "待补充"
                          : "可选"}
                </span>
              </div>
              <p>{r.description}</p>
              {(r.time_scope || r.spatial_scope || r.unit_scope) && (
                <p className="taskcase-muted">
                  {[
                    r.time_scope && `时间范围：${r.time_scope}`,
                    r.spatial_scope && `空间范围：${r.spatial_scope}`,
                    r.unit_scope && `单位与口径：${r.unit_scope}`,
                  ]
                    .filter(Boolean)
                    .join("；")}
                </p>
              )}
              {!!r.fields?.length && (
                <p>
                  <span className="taskcase-muted">需要包含：</span>
                  {r.fields.join("、")}
                </p>
              )}
              {!!r.formats?.length && (
                <div className="taskcase-tags">
                  {r.formats.map((f) => (
                    <span key={f}>{f}</span>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {!!extraMissing.length && (
        <div className="taskcase-notice">
          <strong>尚需补充</strong>
          <ul>
            {extraMissing.map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ul>
        </div>
      )}
      {!!task.profiles?.length && (
        <details className="taskcase-data-profiles">
          <summary>已读取资料的结构 · {task.profiles.length} 项</summary>
          <p className="taskcase-muted">
            这里只确认文件可读与结构信息，内容是否足以完成任务由后续分析和审核判断。
          </p>
          <ul>
            {task.profiles.map((profile) => (
              <li key={profile.asset_id}>
                <strong>{profile.name}</strong>
                <span>
                  {profile.readable === false
                    ? "无法读取"
                    : profile.status === "ready" || profile.readable === true
                      ? "已读取"
                      : "状态待核验"}
                  {profile.record_count != null
                    ? ` · ${profile.record_count} 条记录`
                    : ""}
                  {profile.page_count != null
                    ? ` · ${profile.page_count} 页`
                    : ""}
                  {profile.file_count != null &&
                    ` · 项目文件 ${profile.file_count} 个`}
                </span>
                {!!profile.fields?.length && (
                  <small>包含内容：{profile.fields.join("、")}</small>
                )}
                {!!profile.issues?.length && <p>{profile.issues.join("；")}</p>}
              </li>
            ))}
          </ul>
        </details>
      )}
      {task.intake?.checked_at && (
        <p>
          上次检索 {time(task.intake.checked_at)} · 已关联{" "}
          {task.intake.bound_asset_count || 0} 项 · 已检查{" "}
          {task.intake.connector_ids?.length || 0} 个上游接口
          {task.intake.errors?.length
            ? " · 部分来源未获准使用或响应未通过校验"
            : ""}
        </p>
      )}
      {editable && (
        <>
          {!!task.available_assets?.length && (
            <ul className="task-material-files">
              {task.available_assets.map((a) => (
                <li key={a.id}>
                  {a.name} ·{" "}
                  {a.classification === "public" ? "可供分析" : "仅本机使用"}
                </li>
              ))}
            </ul>
          )}
          {task.can_add_materials && (
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setSaving(true);
                setError("");
                try {
                  onChange(
                    await submitMaterials(
                      task.id,
                      await prepareMaterials(materials),
                    ),
                  );
                  setMaterials(emptyMaterials());
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setSaving(false);
                }
              }}
            >
              <MaterialsPicker
                assets={assets}
                task={task}
                value={materials}
                onChange={setMaterials}
                disabled={saving || consenting}
              />
              {materialCount(materials) > 0 && (
                <button className="primary" disabled={saving || consenting}>
                  {saving
                    ? "正在保存…"
                    : task.public_egress_authorized
                      ? "提交资料并继续"
                      : "提交资料"}
                </button>
              )}
            </form>
          )}
          {task.can_retry && task.task_id && !materialCount(materials) && (
            <button
              className="primary"
              disabled={saving || consenting}
              onClick={async () => {
                setSaving(true);
                setError("");
                try {
                  onChange(
                    await post(
                      path(task.id) +
                        "/start?retry_of=" +
                        encodeURIComponent(task.task_id!),
                    ),
                  );
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setSaving(false);
                }
              }}
            >
              {saving ? "正在提交…" : "用现有资料重试"}
            </button>
          )}
          {task.mode === "cloud" &&
            !task.public_egress_authorized &&
            !materialCount(materials) && (
              <button
                className="primary"
                disabled={consenting || saving}
                onClick={async () => {
                  setConsenting(true);
                  try {
                    onChange(await post(path(task.id) + "/authorize-cloud"));
                  } catch (e) {
                    setError((e as Error).message);
                  } finally {
                    setConsenting(false);
                  }
                }}
              >
                允许模型处理任务和公开资料，开始分析
              </button>
            )}
          {error && <ErrorLine>{error}</ErrorLine>}
          <DataApi task={task} />
        </>
      )}
      {!editable && !!task.submissions?.length && (
        <p className="taskcase-muted">
          已保存 {task.submissions.length} 次资料提交，执行记录保留当时的版本。
        </p>
      )}
    </section>
  );
}

function DataApi({ task }: { task: TaskCase }) {
  const [credential, setCredential] = useState<{
    id: string;
    token: string;
    expires_at: string;
    endpoint: string;
  } | null>(null);
  const [hours, setHours] = useState("24");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  async function generate() {
    setBusy(true);
    setError("");
    try {
      setCredential(
        await post(path(task.id) + "/ingest-tokens", {
          expires_hours: Number(hours),
        }),
      );
      setCopied(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function revoke() {
    if (!credential) return;
    setBusy(true);
    setError("");
    try {
      await api(
        path(task.id) + "/ingest-tokens/" + encodeURIComponent(credential.id),
        { method: "DELETE" },
      );
      setCredential(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className="taskcase-api-help">
      <summary>通过接口提交资料（供对接人员使用）</summary>
      <p>
        接入凭据仅能向本任务提交资料，不能读取任务结果或其他项目内容。资料仍须经过同一套权限、来源和格式校验。
      </p>
      <p>文本或 JSON 接口：</p>
      <code>POST /api/v2/task-cases/{task.id}/ingest</code>
      <p>文件接口（multipart）：</p>
      <code>POST /api/v2/task-cases/{task.id}/ingest/upload</code>
      <p>
        请求头：<code>Authorization: Bearer &lt;接入凭据&gt;</code>
      </p>
      {!credential ? (
        <div className="taskcase-api-actions">
          <label>
            凭据有效期（小时）
            <input
              type="number"
              min="1"
              max="168"
              step="1"
              value={hours}
              onChange={(e) => setHours(e.target.value)}
            />
          </label>
          <button
            disabled={
              busy ||
              !Number.isInteger(Number(hours)) ||
              Number(hours) < 1 ||
              Number(hours) > 168
            }
            onClick={() => void generate()}
          >
            生成本任务接入凭据
          </button>
        </div>
      ) : (
        <div className="taskcase-api-credential">
          <label>
            接入凭据
            <input
              type="password"
              readOnly
              value={credential.token}
              autoComplete="off"
            />
          </label>
          <p>
            有效至 {time(credential.expires_at)}
            。凭据仅在本次页面中可见，请私下交给接入系统，勿放入任务说明或资料内容。
          </p>
          <div className="taskcase-api-actions">
            <button
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(credential.token);
                  setCopied(true);
                } catch {
                  setError("浏览器未允许复制，请选中凭据手动复制。");
                }
              }}
            >
              {copied ? "已复制" : "复制凭据"}
            </button>
            <button disabled={busy} onClick={() => void revoke()}>
              撤销此凭据
            </button>
          </div>
        </div>
      )}
      {error && <ErrorLine>{error}</ErrorLine>}
      <details>
        <summary>查看 JSON 提交示例</summary>
        <pre>
          {JSON.stringify(
            {
              name: "月度统计.csv",
              media_type: "text/csv",
              content: "month,value\n2023-01,10",
              classification: "public",
              source_id: "customer-monthly-statistics",
              source_version: "1",
              provenance: "甲方提供的公开样例",
              idempotency_key: "replace-with-unique-submission-key",
            },
            null,
            2,
          )}
        </pre>
      </details>
    </details>
  );
}

function Citations({ items }: { items?: TaskCitation[] }) {
  if (!items?.length) return null;
  return (
    <details className="taskcase-citations">
      <summary>查看原文证据 · {items.length} 条</summary>
      <ol>
        {items.map((c, i) => (
          <li key={c.id || i}>
            <strong>
              {c.id ? `[${c.id}] ` : ""}
              {c.source}
            </strong>
            <small>{c.location}</small>
            {citationSourceUrl(c) && (
              <a
                className="taskcase-source-link"
                href={citationSourceUrl(c)!}
                target="_blank"
                rel="noopener noreferrer"
              >
                查看原件{c.page ? ` · 第 ${c.page} 页` : ""}
              </a>
            )}
            <blockquote>{c.excerpt}</blockquote>
            {c.quote_truncated && (
              <p className="taskcase-muted">摘录已截断，请查看原件上下文。</p>
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}

function Result({ task }: { task: TaskCase }) {
  const result = task.result!;
  const shown = new Set(result.deliveries?.flatMap((item) => item.missing));
  const remaining = result.missing?.filter((gap) => !shown.has(gap));
  // Legacy API projections include every successful sandbox exit as an artifact.
  // Only generated_files identifies outputs actually referenced by this delivery.
  const reportArtifacts = (result.artifacts || []).filter(
    (artifact) =>
      artifact.type !== "script_output" &&
      artifact.quality_status !== "execution_output",
  );
  return (
    <section className="taskcase-card taskcase-result">
      <div className="taskcase-row">
        <h2>交付结果</h2>
        <a
          className="taskcase-download"
          href={`/api${path(task.id)}/result/download`}
        >
          <Download size={16} />
          下载结果记录
        </a>
      </div>
      {task.status === "partial" && (
        <p className="taskcase-notice">
          这是一份部分交付，以下缺口尚未解决。请结合证据和适用范围使用。
        </p>
      )}
      {result.deliveries?.length
        ? result.deliveries.map((item) => (
            <article
              key={item.artifact_id}
              className="taskcase-delivery-result"
            >
              <h3>{item.name}</h3>
              <div className="taskcase-answer">{item.answer}</div>
              <Citations items={item.citations} />
              {!!item.missing.length && (
                <p className="taskcase-notice">
                  待补充　{item.missing.join("、")}
                </p>
              )}
            </article>
          ))
        : !!result.answer && (
            <div className="taskcase-answer">{result.answer}</div>
          )}
      {!!result.generated_files?.length && (
        <div className="taskcase-generated-files">
          <h3>{task.status === "partial" ? "部分交付文件" : "交付文件"}</h3>
          <p className="taskcase-muted">
            这些文件由本轮最终结果引用。文件生成完成与逐项内容审核分别记录，请结合任务审核和结果限制使用。
          </p>
          <ul>
            {result.generated_files.map((file, index) => (
              <li key={`${file.checksum || file.name}:${index}`}>
                <div>
                  <strong>{file.name}</strong>
                  <small>
                    {[bytesLabel(file.bytes), file.media_type]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                  <small>
                    {file.quality_status === "referenced_output"
                      ? "最终结果引用的脚本产物"
                      : file.quality_status === "execution_output"
                        ? "执行产物，尚未确认内容质量"
                        : file.quality_status
                          ? `产物状态：${file.quality_status}`
                          : "逐文件审核状态未单列"}
                    {task.status === "partial" ? " · 部分交付" : ""}
                  </small>
                  {file.checksum && (
                    <details>
                      <summary>文件校验值</summary>
                      <code>{file.checksum}</code>
                    </details>
                  )}
                </div>
                {file.download_url?.startsWith(`/api${path(task.id)}/`) &&
                !/[\r\n\\]/.test(file.download_url) ? (
                  <a
                    className="taskcase-download"
                    href={file.download_url}
                    download={file.name}
                  >
                    <Download size={16} />
                    下载 {file.name}
                  </a>
                ) : (
                  <span className="taskcase-muted">下载暂不可用</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <MonthlyResultChart tables={result.tables} />
      <QuestionProducts tables={result.tables} maps={result.maps} />
      {!!result.warnings?.length && (
        <div className="taskcase-notice">
          <strong>结果限制</strong>
          <ul>
            {result.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {!!remaining?.length && (
        <div className="taskcase-notice">
          <strong>未解决的缺口</strong>
          <ul>
            {remaining.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}
      {!result.deliveries?.length && <Citations items={result.citations} />}
      {!!reportArtifacts.length && (
        <div className="taskcase-artifacts">
          {reportArtifacts.map((a, i) =>
            a.download_url ? (
              <a key={a.id || i} href={a.download_url}>
                <Download size={15} />
                {a.name ||
                  (
                    {
                      case_report: "完整分析报告",
                      script_output: "脚本执行产物",
                      text: "分析文本",
                    } as Record<string, string>
                  )[a.type] ||
                  a.type ||
                  "产物"}
              </a>
            ) : null,
          )}
        </div>
      )}
    </section>
  );
}

function Execution({ task }: { task: TaskCase }) {
  const trace = task.trace || {};
  const plans = (task.plans || []).filter((p) => p.phase !== "requirements");
  const processing = (task.runs || []).filter(
    (r) =>
      r.phase !== "requirements" &&
      r.id !== task.requirements_analysis?.task_id,
  );
  const agents: Record<string, any>[] = trace.agents || [];
  const models: Record<string, any>[] = trace.models || [];
  const tools: Record<string, any>[] = trace.tools || [];
  const capabilities = new Map<string, string>(
    Object.entries(trace.capability_names ?? {}),
  );
  const revisions: Record<string, any>[] = trace.revisions || [];
  const assessmentReviews: Record<string, any>[] =
    trace.assessment_reviews || [];
  const review = task.review;
  const checks: Record<string, any>[] = review?.checks || [];
  const issues: Record<string, any>[] = review?.issues || [];
  return (
    <section className="taskcase-card taskcase-execution">
      <details open={taskCaseActive.has(task.status) || undefined}>
        <summary>
          <ClipboardList size={19} />
          <span>规划、执行与审核记录</span>
        </summary>
        <p className="taskcase-muted">
          这里可以查看处理步骤、每步的分工和最后的审核结果。
        </p>
        {!plans.length &&
          !agents.length &&
          !review &&
          !processing.some((run) => run.planning) && (
            <p>资料就绪后会生成流程，开始执行后可以在这里查看进度。</p>
          )}
        {!!task.runs?.length && (
          <div className="taskcase-execution-section">
            <h3>实际执行阶段</h3>
            <ol className="taskcase-run-list">
              {task.runs.map((run) => (
                <li key={run.id}>
                  <div className="taskcase-row">
                    <strong>
                      {run.phase === "requirements" ||
                      run.id === task.requirements_analysis?.task_id
                        ? "资料需求分析"
                        : `任务处理 ${processing.indexOf(run) + 1}`}
                    </strong>
                    <State status={run.status} />
                  </div>
                  <small>
                    开始：{time(run.created_at)}
                    {run.finished_at ? ` · 结束：${time(run.finished_at)}` : ""}
                  </small>
                  {run.reason_code && <p>{taskFailure(run.reason_code)}</p>}
                </li>
              ))}
            </ol>
          </div>
        )}
        <ExecutionPlanHistory
          plans={plans}
          runs={processing}
          capabilities={capabilities}
        />
        {!!agents.length && (
          <div className="taskcase-execution-section">
            <h3>实际参与的智能体</h3>
            <div className="taskcase-agent-grid">
              {agents.map((a, i) => (
                <div
                  key={`${a.task_id || ""}:${a.id || i}:${a.version || ""}:${i}`}
                >
                  <strong>{a.name || a.id}</strong>
                  <p>
                    版本 {a.version || "—"} ·{" "}
                    {a.scope === "task"
                      ? "本任务创建"
                      : a.scope === "project" || a.scope === "reusable"
                        ? "复用资产"
                        : textValue(a.scope)}
                  </p>
                  <small>
                    {a.instances != null
                      ? `执行实例：${Array.isArray(a.instances) ? a.instances.length : a.instances}`
                      : ""}
                    {a.status
                      ? ` · ${statusNames[a.status] || textValue(a.status)}`
                      : ""}
                  </small>
                </div>
              ))}
            </div>
          </div>
        )}
        {!!models.length && (
          <div className="taskcase-execution-section">
            <h3>实际模型与费用</h3>
            <div className="taskcase-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>模型</th>
                    <th>请求次数</th>
                    <th>已记录费用（元）</th>
                  </tr>
                </thead>
                <tbody>
                  {models.map((m, i) => (
                    <tr key={m.model || i}>
                      <td>{m.model}</td>
                      <td>{m.requests ?? "—"}</td>
                      <td>
                        {typeof m.cost_cny === "number"
                          ? m.cost_cny.toFixed(6)
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="taskcase-muted">
              审核与修订共享本任务 ¥{task.max_cost_cny.toFixed(2)}{" "}
              上限。费用以网关账本为准。
            </p>
            {task.usage &&
              (task.usage.accounting_complete === false ||
                (task.usage.reserved_cny || 0) > 0) && (
                <p className="taskcase-notice">
                  费用尚未全部确认。当前保留预算 ¥
                  {typeof task.usage.reserved_cny === "number"
                    ? task.usage.reserved_cny.toFixed(6)
                    : "待核验"}
                  ；未决请求 {task.usage.uncertain_count ?? "待核验"} 次。
                </p>
              )}
          </div>
        )}
        {!!tools.length && (
          <div className="taskcase-execution-section">
            <h3>实际工具调用 · {tools.length} 次</h3>
            <div className="taskcase-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>工具</th>
                    <th>轮次</th>
                    <th>状态</th>
                    <th>耗时</th>
                  </tr>
                </thead>
                <tbody>
                  {tools.map((t, i) => (
                    <tr key={t.id || i}>
                      <td>
                        <span title={t.capability_id}>
                          {capabilities.get(t.capability_id) || t.capability_id}
                        </span>
                      </td>
                      <td>{(t.revision || 0) + 1}</td>
                      <td>
                        {t.status === "completed"
                          ? "执行完成"
                          : t.status === "failed"
                            ? "执行失败"
                            : t.status}
                      </td>
                      <td>
                        {t.duration_ms == null ? "—" : `${t.duration_ms} ms`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        <ScriptExecution scripts={trace.scripts} runs={trace.sandbox_runs} />
        {!!revisions.length && (
          <div className="taskcase-execution-section">
            <h3>审核不通过后的针对性调整</h3>
            {revisions.map((r, i) =>
              r.action === "citation_span_realign" ||
              r.outcome?.scope === "source_span_only" ? (
                <CitationBoundaryRepair repair={r} key={r.id || i} />
              ) : (
                <article className="taskcase-repair" key={r.id || i}>
                  <h4>
                    第 {r.revision ?? i + 1} 次修订 · {repairLabel(r)}
                  </h4>
                  {r.reason && <p>{textValue(r.reason)}</p>}
                  {!!r.failed_checks?.length && (
                    <p>
                      <strong>发现的问题：</strong>
                      {r.failed_checks
                        .map((name: string) => taskCheckLabels[name] || name)
                        .join("、")}
                    </p>
                  )}
                  {(r.targets || r.target_source_ids) && (
                    <p>
                      <strong>修复对象：</strong>
                      {Array.isArray(r.targets || r.target_source_ids)
                        ? (r.targets || r.target_source_ids)
                            .map(
                              (id: string) =>
                                task.available_assets?.find(
                                  (asset) => asset.id === id,
                                )?.name ||
                                task.result?.citations?.find(
                                  (citation) => citation.source_id === id,
                                )?.source ||
                                id,
                            )
                            .join("、")
                        : textValue(r.targets || r.target_source_ids)}
                    </p>
                  )}
                  {(r.rerun_stages || r.rerun_nodes) && (
                    <p>
                      <strong>重新执行：</strong>
                      {stageLabels(r.rerun_stages || r.rerun_nodes)}
                    </p>
                  )}
                  {(r.reused_nodes || r.reused_stages) && (
                    <p>
                      <strong>复用已验证步骤：</strong>
                      {stageLabels(r.reused_nodes || r.reused_stages)}
                    </p>
                  )}
                  {!!repairMeasurements(r).length && (
                    <div className="taskcase-table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>核查项</th>
                            <th>修订前</th>
                            <th>修订后</th>
                          </tr>
                        </thead>
                        <tbody>
                          {repairMeasurements(r).map((metric) => (
                            <tr key={metric.key}>
                              <td>{metric.label}</td>
                              <td>{metric.before ?? "—"}</td>
                              <td>{metric.after ?? "等待复核"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {(r.before || r.after || r.outcome) && (
                    <details>
                      <summary>查看修订前后核查记录</summary>
                      <pre>
                        {JSON.stringify(
                          {
                            before: r.before,
                            after: r.after,
                            outcome: r.outcome,
                          },
                          null,
                          2,
                        )}
                      </pre>
                    </details>
                  )}
                </article>
              ),
            )}
          </div>
        )}
        {review && (
          <div className="taskcase-execution-section">
            <h3>
              <ShieldCheck size={18} /> 自动审核
            </h3>
            <p
              className={
                review.passed ? "taskcase-review-pass" : "taskcase-review-fail"
              }
            >
              {review.passed === true
                ? "结果通过自动审核"
                : review.passed === false
                  ? "结果尚未通过审核"
                  : "审核记录"}
              {review.verdict &&
                !["passed", "failed"].includes(review.verdict) &&
                ` · ${statusNames[review.verdict] || textValue(review.verdict)}`}
            </p>
            {!!checks.length && (
              <ul className="taskcase-checks">
                {checks.map((c, i) => (
                  <li key={i}>
                    <span className={c.passed ? "pass" : "fail"}>
                      {c.passed ? "通过" : "未通过"}
                    </span>
                    {c.label ||
                      taskCheckLabels[c.name || c.code] ||
                      c.name ||
                      c.code}
                    {c.message && `：${c.message}`}
                  </li>
                ))}
              </ul>
            )}
            {!!issues.length && (
              <ul>
                {issues.map((issue, i) => (
                  <li key={i}>{issue.message || issue.code}</li>
                ))}
              </ul>
            )}
            {review.model_review && (
              <details>
                <summary>模型独立复核说明</summary>
                <p>
                  模型复核与规则校验分别记录；模型意见本身不替代来源与数值检查。
                </p>
                <pre>
                  {typeof review.model_review === "string"
                    ? review.model_review
                    : JSON.stringify(review.model_review, null, 2)}
                </pre>
              </details>
            )}
          </div>
        )}
        {!!assessmentReviews.length && (
          <div className="taskcase-execution-section">
            <h3>文字与月度数据一致性核验</h3>
            <p className="taskcase-muted">
              此项检查针对表述中明确写出的月份数量。它不代表对所有文字含义的完整审核。
            </p>
            {assessmentReviews.map((r, i) => (
              <details
                className="taskcase-assessment"
                key={`${r.task_id || ""}:${r.node_id || ""}:${r.revision || 0}:${i}`}
                open={r.status === "corrected"}
              >
                <summary>
                  {r.agent_name || r.agent_id || "智能体"} · 第{" "}
                  {(r.revision || 0) + 1} 轮 ·{" "}
                  {r.status === "corrected"
                    ? "发现矛盾并修正"
                    : r.checks?.length
                      ? "已核对显式月份表述"
                      : "未发现可核验的显式月份表述"}
                </summary>
                {r.facts && (
                  <dl className="taskcase-month-facts">
                    {Object.entries({
                      monthly_records: "月度记录",
                      unique_months: "覆盖月份",
                      complete_months: "完整月",
                      partial_months: "部分月",
                      unclassified_months: "未分类记录",
                    }).map(([key, label]) =>
                      r.facts[key] != null ? (
                        <div key={key}>
                          <dt>{label}</dt>
                          <dd>{r.facts[key]}</dd>
                        </div>
                      ) : null,
                    )}
                  </dl>
                )}
                {r.status === "corrected" && (
                  <>
                    <h4>原始表述（未采用）</h4>
                    <blockquote className="taskcase-rejected-prose">
                      {r.original_assessment}
                    </blockquote>
                    <h4>核验后的表述</h4>
                    <p>{r.assessment}</p>
                  </>
                )}
                {r.status !== "corrected" && r.assessment && (
                  <p>{r.assessment}</p>
                )}
                {!!r.checks?.length && (
                  <ul className="taskcase-checks">
                    {r.checks.map((check: Record<string, any>, j: number) => (
                      <li key={j}>
                        <span className={check.passed ? "pass" : "fail"}>
                          {check.passed ? "一致" : "矛盾"}
                        </span>
                        <span>
                          {check.claim || check.name}：原表述{" "}
                          {textValue(check.observed)}，工具核验值{" "}
                          {textValue(check.expected)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {r.status === "corrected" && !!r.post_checks?.length && (
                  <p
                    className={
                      r.post_checks.every(
                        (check: Record<string, any>) => check.passed === true,
                      )
                        ? "taskcase-review-pass"
                        : "taskcase-review-fail"
                    }
                  >
                    {r.post_checks.every(
                      (check: Record<string, any>) => check.passed === true,
                    )
                      ? "修正后的显式月份表述复核通过。"
                      : "修正后的表述仍存在未通过的检查。"}
                  </p>
                )}
              </details>
            ))}
          </div>
        )}
        <p className="taskcase-id">
          任务标识：{task.id}
          {task.task_id ? ` · 执行标识：${task.task_id}` : ""}
        </p>
      </details>
    </section>
  );
}
