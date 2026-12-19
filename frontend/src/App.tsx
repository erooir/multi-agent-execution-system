import {
  lazy,
  Suspense,
  Component,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  Activity,
  ArrowRight,
  Bot,
  Database,
  Gauge,
  Layers3,
  Network,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Workflow,
  Wrench,
  X,
  type LucideIcon,
} from "lucide-react";
import { api, ApiError, post, signedOut } from "./api";
import { modeName, money, taskSummary, taskTypes } from "./domain";
import type { Bootstrap, Item, Mutation, Page, User } from "./types";
import { Badge, Confirm, Empty, ErrorLine, Panel, SectionTitle } from "./ui";
import TaskCaseDesk, { blankDraft, type TaskDraft } from "./TaskCaseDesk";
import {
  taskCaseActive,
  taskCaseHeading,
  taskCaseStatus,
  type TaskCase,
} from "./taskCases";
import WbShell from "./WbShell";
import {
  AccountFields,
  runRow,
  TaskActionDialog,
  WorkspaceDialog,
  type RowTask,
  type WorkspaceAction,
  type TaskAction,
} from "./WorkspaceActions";
import {
  addressFor,
  readRoute,
  pageNames,
  type Route,
  type HubKind,
} from "./navigation";
import { useWorkspace } from "./useWorkspace";
import "./task-experience.css";

const TasksPage = lazy(() => import("./TaskPages"));
const CapabilityPages = lazy(() => import("./CapabilityPages"));
const ResourceManagement = lazy(() => import("./ResourceManagement"));
const WorkflowLearning = lazy(() => import("./WorkflowLearning"));
const AgentActivity = lazy(() => import("./AgentActivity"));
const MetricsPanel = lazy(() => import("./MetricsPanel"));
const Casework = lazy(() => import("./Casework"));
const ToolCatalog = lazy(() => import("./ToolCatalog"));
const HubCenter = lazy(() => import("./HubCenter"));
const AgentDetailsDialog = lazy(() =>
  import("./AssetPages").then((m) => ({ default: m.AgentDetailsDialog })),
);
const DataPage = lazy(() =>
  import("./AssetPages").then((m) => ({ default: m.DataPage })),
);
const WorkflowDetailsDialog = lazy(() =>
  import("./AssetPages").then((m) => ({ default: m.WorkflowDetailsDialog })),
);
const ImprovementsPage = lazy(() =>
  import("./ManagementPages").then((m) => ({ default: m.ImprovementsPage })),
);
const KnowledgePage = lazy(() =>
  import("./ManagementPages").then((m) => ({ default: m.KnowledgePage })),
);
const OperationsPage = lazy(() =>
  import("./ManagementPages").then((m) => ({ default: m.OperationsPage })),
);
const WorkflowForm = lazy(() =>
  import("./Forms").then((m) => ({ default: m.WorkflowForm })),
);

class WorkspaceView extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (this.state.failed)
      return (
        <Empty
          title="当前页面未能完整加载"
          description="可通过侧栏继续处理其他任务，也可以刷新后再试。"
          action={
            <button onClick={() => window.location.reload()}>重新加载</button>
          }
        />
      );
    return (
      <Suspense
        fallback={
          <p role="status" className="loading">
            正在加载页面…
          </p>
        }
      >
        {this.props.children}
      </Suspense>
    );
  }
}

const tabs: Partial<
  Record<Page, { key: string; label: string; icon: LucideIcon }[]>
> = {
  workdesk: [
    { key: "overview", label: "概览", icon: Gauge },
    { key: "tasks", label: "任务中心", icon: Activity },
    { key: "activity", label: "智能体动态", icon: Bot },
    { key: "learning", label: "流程与经验", icon: Workflow },
    { key: "resources", label: "资源用量", icon: Gauge },
  ],
  hub: [
    { key: "expert", label: "智能体", icon: Sparkles },
    { key: "skill", label: "技能与工具", icon: Wrench },
    { key: "connector", label: "连接器", icon: Network },
  ],
  library: [
    { key: "data", label: "工作空间资料", icon: Database },
    { key: "knowledge", label: "检索与记忆", icon: Layers3 },
  ],
};

// Keep unsent text in this tab only. Attachments and model authorization stay in memory.
const draftKey = "hangzhi:tab-drafts";
function recoverDrafts(userId: string): Record<string, TaskDraft> {
  try {
    const stored = JSON.parse(sessionStorage.getItem(draftKey) || "null");
    if (
      stored?.userId === userId &&
      stored.values &&
      typeof stored.values === "object"
    )
      return stored.values;
  } catch {
    /* A malformed previous tab state must not block sign-in. */
  }
  return {};
}
function clearDrafts() {
  try {
    sessionStorage.removeItem(draftKey);
  } catch {
    /* No persistent storage available. */
  }
}

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    api<User>("/auth/me", { signal: controller.signal })
      .then((u) => {
        if (!controller.signal.aborted) setUser(u);
      })
      .catch((e) => {
        if (controller.signal.aborted) return;
        if (e instanceof ApiError && e.status === 401) clearDrafts();
        else setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setChecking(false);
      });
    function expired() {
      clearDrafts();
      setUser(null);
      setError("登录已过期，请重新登录。");
    }
    window.addEventListener(signedOut, expired);
    return () => {
      controller.abort();
      window.removeEventListener(signedOut, expired);
    };
  }, []);
  if (checking)
    return (
      <div className="loading" role="status">
        正在打开工作空间…
      </div>
    );
  if (!user)
    return (
      <Login
        initialError={error}
        onLogin={(u) => {
          setUser(u);
          setError("");
        }}
      />
    );
  return (
    <Workspace key={user.id} user={user} onSignedOut={() => setUser(null)} />
  );
}

function asRow(task: TaskCase): RowTask {
  return {
    id: task.id,
    kind: "case",
    title: taskCaseHeading(task) || "任务记录",
    status: task.status,
    mode: task.mode,
    reason: task.reason_code,
    createdAt: task.created_at,
    active: taskCaseActive.has(task.status),
    statusLabel: taskCaseStatus[task.status] || "处理中",
    canCopy: !!task.goal && !task.content_withheld,
  };
}

function Workspace({
  user,
  onSignedOut,
}: {
  user: User;
  onSignedOut: () => void;
}) {
  const requester = user.role === "requester",
    canEdit = user.role !== "reviewer";
  const storageKey = "hangzhi-question-project-" + user.id;
  const [route, setRoute] = useState(() => {
    let last = "";
    try {
      last = sessionStorage.getItem(storageKey) || "";
    } catch {
      /* Private browsing may disable storage. */
    }
    return readRoute(location.href, requester, last);
  });
  const {
    data,
    projects,
    projectId,
    ready,
    error,
    refresh,
    cases,
    casesLoading,
    casesError,
    refreshCases,
    accept,
    taskUpdated,
  } = useWorkspace(user, route.project);
  const { page, tab } = route;
  const [dialog, setDialog] = useState<WorkspaceAction | null>(null);
  const [action, setAction] = useState<TaskAction | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [drafts, setDrafts] = useState(() => recoverDrafts(user.id));
  useEffect(() => {
    const values = Object.fromEntries(
      Object.entries(drafts).filter(
        ([, d]) => d.goal || d.output || d.scenario,
      ),
    );
    try {
      if (Object.keys(values).length)
        sessionStorage.setItem(
          draftKey,
          JSON.stringify({ userId: user.id, values }),
        );
      else clearDrafts();
    } catch {
      /* In-memory drafts still work with disabled browser storage. */
    }
  }, [drafts, user.id]);
  const [replacement, setReplacement] = useState<TaskDraft | null>(null);
  const [agent, setAgent] = useState<{ id: string; tool?: string } | null>(
    null,
  );
  const [workflowId, setWorkflowId] = useState<string | null>(null);
  const [creatingWorkflow, setCreatingWorkflow] = useState(false);
  const [hubQuery, setHubQuery] = useState("");
  const [logout, setLogout] = useState(false);
  const [toast, setToast] = useState<{ text: string; error: boolean } | null>(
    null,
  );
  const toastTimer = useRef<number | undefined>(undefined);
  const notify = useCallback((text: string, error = false) => {
    setToast({ text, error });
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(
      () => setToast(null),
      error ? 8500 : 4200,
    );
  }, []);
  useEffect(() => () => window.clearTimeout(toastTimer.current), []);

  const navigate = useCallback(
    (next: Route, replace = false) => {
      const target = readRoute(addressFor(next), requester);
      const url = addressFor(target);
      if (location.pathname + location.search !== url) {
        if (replace) window.history.replaceState(null, "", url);
        else window.history.pushState(null, "", url);
      }
      setRoute(target);
      document.getElementById("main-content")?.scrollTo(0, 0);
      window.scrollTo(0, 0);
    },
    [requester],
  );
  useEffect(() => {
    const back = () => setRoute(readRoute(location.href, requester));
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, [requester]);
  useEffect(() => {
    if (!ready) return;
    if (route.project && projectId !== route.project) {
      notify("原工作空间已删除或无法访问，已切换至可用工作空间。", true);
      navigate({ page, tab, project: projectId }, true);
      return;
    }
    const url = addressFor({ ...route, project: projectId });
    if (location.pathname + location.search !== url)
      window.history.replaceState(null, "", url);
    try {
      sessionStorage.setItem(storageKey, projectId);
    } catch {
      /* URL remains shareable. */
    }
  }, [ready, route, projectId, navigate, storageKey, page, tab, notify]);
  useEffect(() => {
    setAgent(null);
    setWorkflowId(null);
    setCreatingWorkflow(false);
    setReplacement(null);
    setDialog(null);
    setAction(null);
    setHubQuery("");
  }, [page, tab, projectId]);
  useEffect(() => {
    document.title =
      (page === "intake" && !route.taskCase ? "新建任务" : pageNames[page]) +
      " · 航智";
  }, [page, route.taskCase]);
  const effective = ready && (!route.project || projectId === route.project);
  const go = (page: Page, tab?: string) =>
    navigate({ page, tab, project: projectId });
  const selectProject = (id: string, compose = false) => {
    if (!compose && id === projectId) return;
    navigate(
      compose ? { page: "intake", project: id } : { page, tab, project: id },
    );
  };
  const newTask = () => go("intake");
  const openAgent = (id: string, tool?: string) => setAgent({ id, tool });
  const openTask = (id: string | null) =>
    navigate({
      page: "workdesk",
      tab: "tasks",
      project: projectId,
      task: id || undefined,
    });
  const draft = drafts[projectId] || blankDraft();
  const changeDraft = (value: TaskDraft) =>
    setDrafts((old) => ({ ...old, [projectId]: value }));
  function useDraft(value: TaskDraft) {
    if (draft.goal.trim() || draft.output.trim()) {
      setReplacement(value);
      return;
    }
    changeDraft(value);
    newTask();
  }
  const agents = data?.agents || [],
    workflows = data?.workflows || [],
    tasks = data?.tasks || [],
    assets = data?.data_assets || [];
  const capabilities = Array.isArray(data?.capabilities)
    ? data.capabilities
    : [];
  const project = projects.find((p) => p.id === projectId);
  const mutate: Mutation = async (fn, message) => {
    try {
      const result = await fn();
      await refresh();
      if (message) notify(message);
      return result;
    } catch (e) {
      notify((e as Error).message, true);
      throw e;
    }
  };
  const common = { projectId, canEdit, mutate, notify };
  const rows: RowTask[] = [
    ...cases.map(asRow),
    ...tasks
      .filter((t) => !t.task_case_id || user.role === "reviewer")
      .map(runRow),
  ].sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)));
  const rowRoute = (task: RowTask): Route =>
    task.kind === "case"
      ? { page: "intake", project: projectId, taskCase: task.id }
      : { page: "workdesk", tab: "tasks", project: projectId, task: task.id };
  const openRow = (task: RowTask) => navigate(rowRoute(task));
  async function onTaskAction(action: TaskAction) {
    if (action.kind === "link") {
      try {
        await navigator.clipboard.writeText(
          new URL(addressFor(rowRoute(action.task)), location.origin).href,
        );
        notify("已复制任务链接，只有获得授权的成员才能打开。");
      } catch {
        notify("浏览器未允许复制。请打开任务后复制地址栏中的链接。", true);
      }
    } else if (action.kind === "duplicate") {
      const source = cases.find((row) => row.id === action.task.id);
      if (source?.goal && !source.content_withheld)
        useDraft({
          ...blankDraft(),
          goal: source.goal,
          output: source.output_requirements || "",
        });
    } else setAction(action);
  }
  function sync() {
    void refresh();
    void refreshCases();
    setRefreshKey((n) => n + 1);
  }
  const selected = route.taskCase || route.task || "";
  const title = page === "intake" && !selected ? "新建任务" : pageNames[page];
  const needsProject = [
    "workdesk",
    "library",
    "intake",
    "improvements",
  ].includes(page);
  return (
    <WbShell
      user={user}
      projects={projects}
      projectId={projectId}
      onProjectChange={selectProject}
      onWorkspaceAction={setDialog}
      onTaskAction={onTaskAction}
      title={title}
      tasks={rows}
      selectedTaskId={selected}
      onSelectTask={openRow}
      onNewTask={canEdit && projectId ? newTask : undefined}
      onRefreshTasks={sync}
      tasksLoading={casesLoading || (!ready && !error)}
      tasksError={casesError || ""}
      onNavigate={go}
      activeNav={page}
      budget={data?.budget}
      onLogout={() => setLogout(true)}
      topbarContent={
        tabs[page] && (
          <div className="wb-hub-tabs">
            {tabs[page].map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                className={key === tab ? "is-active" : ""}
                aria-pressed={key === tab}
                onClick={() => go(page, key)}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </div>
        )
      }
      headerRight={
        <>
          {page === "hub" && (
            <label className="wb-hub-search">
              <Search size={14} />
              <input
                type="search"
                aria-label="搜索"
                value={hubQuery}
                onChange={(e) => setHubQuery(e.target.value)}
                placeholder={
                  tab === "expert"
                    ? "搜索智能体、流程"
                    : tab === "skill"
                      ? "搜索工具、技能"
                      : "搜索连接器"
                }
              />
            </label>
          )}
          {page !== "intake" && (
            <button
              className="icon-button"
              aria-label="刷新工作空间"
              title="刷新工作空间"
              onClick={sync}
            >
              <RefreshCw size={17} />
            </button>
          )}
        </>
      }
    >
      {error && (
        <ErrorLine>
          {error} <button onClick={sync}>重试</button>
        </ErrorLine>
      )}
      <WorkspaceView key={[page, tab, projectId, route.taskCase].join("/")}>
        {!effective ? (
          !error && (
            <div className="loading" role="status">
              正在打开工作空间…
            </div>
          )
        ) : !projectId && needsProject ? (
          <Empty
            title="还没有可用的工作空间"
            description={
              canEdit && !requester
                ? "创建工作空间后即可使用系统中的智能体和场景。"
                : "请联系管理员添加工作空间访问权限。"
            }
            action={
              canEdit && !requester ? (
                <button
                  className="primary"
                  onClick={() => setDialog({ kind: "create" })}
                >
                  新建工作空间
                </button>
              ) : (
                <button onClick={sync}>重新检查权限</button>
              )
            }
          />
        ) : (
          <>
            {page === "intake" && (
              <TaskCaseDesk
                key={projectId + ":" + (draft.scenario?.id || "")}
                projectId={projectId}
                assets={assets}
                selected={route.taskCase || ""}
                canSubmit={canEdit}
                draft={draft}
                onDraft={changeDraft}
                onChange={accept}
                onCreated={(task, key, active) => {
                  setDrafts((old) =>
                    old[projectId]?.submission?.key === key
                      ? { ...old, [projectId]: blankDraft() }
                      : old,
                  );
                  if (active) {
                    accept(task);
                    navigate({
                      page: "intake",
                      project: projectId,
                      taskCase: task.id,
                    });
                  } else notify("已保存任务，可以在原工作空间的任务列表打开。");
                  void refreshCases();
                }}
                onAction={(kind, task) =>
                  setAction({ kind, task: asRow(task) })
                }
                notify={notify}
                refreshKey={refreshKey}
              />
            )}
            {data && (
              <>
                {page === "workdesk" && tab === "overview" && (
                  <Overview
                    data={data}
                    project={project}
                    agents={agents}
                    tasks={rows}
                    assets={assets}
                    workflows={workflows}
                    onTask={openRow}
                  />
                )}
                {page === "workdesk" && tab === "tasks" && (
                  <TasksPage
                    key={projectId}
                    {...common}
                    offline={!!data.system.offline}
                    tasks={rows}
                    onRow={openRow}
                    onAction={onTaskAction}
                    assets={assets}
                    agents={agents}
                    workflows={workflows}
                    schedules={data.schedules}
                    selectedId={route.task || null}
                    onSelect={openTask}
                    onAgent={openAgent}
                    onTaskUpdated={taskUpdated}
                    onNewTask={newTask}
                  />
                )}
                {page === "workdesk" && tab === "activity" && (
                  <AgentActivity
                    key={projectId}
                    projectId={projectId}
                    onAgent={openAgent}
                    onTask={openTask}
                  />
                )}
                {page === "workdesk" && tab === "learning" && (
                  <WorkflowLearning
                    key={projectId}
                    projectId={projectId}
                    canEdit={canEdit}
                    isAdmin={user.role === "admin"}
                    workflows={workflows}
                    onTask={openTask}
                    onWorkflow={setWorkflowId}
                    onCreateWorkflow={() => setCreatingWorkflow(true)}
                  />
                )}
                {page === "workdesk" && tab === "resources" && (
                  <ResourceManagement key={projectId} projectId={projectId} />
                )}
                {page === "hub" && (
                  <HubCenter
                    key={tab + (tab === "connector" ? projectId : "")}
                    {...common}
                    isAdmin={user.role === "admin"}
                    kind={tab as HubKind}
                    agents={agents}
                    capabilities={capabilities}
                    query={hubQuery}
                    workflows={workflows}
                    onAgent={openAgent}
                    offline={!!data.system.offline}
                    onWorkflow={setWorkflowId}
                    onOpenFullPage={go}
                    onCreated={sync}
                  />
                )}
                {page === "library" && tab === "knowledge" && (
                  <KnowledgePage
                    key={projectId}
                    {...common}
                    onConnectors={() => go("hub", "connector")}
                    memories={data.memories || []}
                    assets={assets}
                  />
                )}
                {page === "library" && tab === "data" && (
                  <DataPage
                    key={projectId}
                    {...common}
                    assets={assets}
                    selectedId={route.asset || null}
                    selectAsset={(id) =>
                      navigate({
                        page,
                        project: projectId,
                        tab,
                        asset: id || undefined,
                      })
                    }
                  />
                )}
                {page === "casework" && (
                  <Casework
                    key={projectId + "/" + refreshKey}
                    canSubmit={canEdit && !!projectId}
                    projectId={projectId}
                    agents={agents}
                    assets={assets}
                    tasks={tasks}
                    offline={!!data.system.offline}
                    onTask={openTask}
                    onUse={(item, originals) =>
                      useDraft({
                        ...blankDraft(),
                        goal: item.case_request.goal,
                        output: item.outputs.join("、"),
                        scenario: {
                          id: item.id,
                          title: item.title,
                          useOriginals: originals,
                        },
                      })
                    }
                    onWorkflow={setWorkflowId}
                    onAgent={openAgent}
                  />
                )}
                {page === "tools" && (
                  <ToolCatalog
                    projectId={projectId}
                    agents={agents}
                    canEdit={canEdit}
                    onAgent={openAgent}
                  />
                )}
                <Suspense fallback={<p role="status">正在打开详情…</p>}>
                  {creatingWorkflow && (
                    <WorkflowForm
                      agents={agents}
                      mutate={mutate}
                      onClose={() => setCreatingWorkflow(false)}
                    />
                  )}
                  {agent && (
                    <AgentDetailsDialog
                      key={agent.id + "/" + (agent.tool || "")}
                      {...common}
                      agents={agents}
                      assets={assets}
                      workflows={workflows}
                      onWorkflow={setWorkflowId}
                      onClose={() => setAgent(null)}
                      capabilities={capabilities}
                      onTask={openTask}
                      initialId={agent.id}
                      initialToolId={agent.tool || null}
                      offline={!!data.system.offline}
                    />
                  )}
                  {workflowId && (
                    <WorkflowDetailsDialog
                      key={workflowId}
                      {...common}
                      workflows={workflows}
                      agents={agents}
                      initialId={workflowId}
                      onClose={() => setWorkflowId(null)}
                    />
                  )}
                </Suspense>
                {page === "capabilities" && (
                  <CapabilityPages
                    {...common}
                    isAdmin={user.role === "admin"}
                  />
                )}
                {page === "improvements" && (
                  <ImprovementsPage
                    key={projectId}
                    {...common}
                    isAdmin={user.role === "admin"}
                    improvements={data.improvements}
                    evaluations={data.evaluations || []}
                    workers={data.workers}
                    agents={agents}
                    tasks={tasks}
                    onTask={openTask}
                  />
                )}
                {page === "operations" && (
                  <OperationsPage
                    data={data}
                    user={user}
                    projectId={projectId}
                    mutate={mutate}
                    notify={notify}
                    onProject={selectProject}
                    onWorkspaceAction={setDialog}
                  />
                )}
              </>
            )}
          </>
        )}
      </WorkspaceView>
      {replacement && (
        <Confirm
          title="替换当前草稿？"
          description="你在这个工作空间中有未提交的内容。替换后仍可修改任务要求，再决定是否提交。"
          confirm="替换草稿"
          onClose={() => setReplacement(null)}
          onConfirm={async () => {
            changeDraft(replacement);
            setReplacement(null);
            newTask();
          }}
        />
      )}
      {dialog && (
        <WorkspaceDialog
          action={dialog}
          users={data?.users || []}
          onClose={() => setDialog(null)}
          onSaved={(message, id) => {
            setDialog(null);
            notify(message);
            if (id) selectProject(id, true);
            else if (dialog.kind === "delete") {
              const removed = dialog.project.id;
              setDrafts((old) => {
                const next = { ...old };
                delete next[removed];
                return next;
              });
              if (removed === projectId)
                navigate(
                  {
                    page,
                    tab,
                    project: projects.find((p) => p.id !== removed)?.id || "",
                  },
                  true,
                );
            }
            void refresh();
          }}
        />
      )}
      {action && (
        <TaskActionDialog
          action={action}
          onClose={() => setAction(null)}
          onSaved={(message) => {
            setAction(null);
            notify(message);
            sync();
            if (action.kind === "delete" && selected === action.task.id)
              navigate({ page, tab, project: projectId }, true);
          }}
        />
      )}
      {toast && (
        <div
          className={"toast" + (toast.error ? " error" : "")}
          role={toast.error ? "alert" : "status"}
        >
          {toast.text}
          <button
            aria-label="关闭消息"
            className="icon-button"
            onClick={() => setToast(null)}
          >
            <X size={16} />
          </button>
        </div>
      )}
      {logout && (
        <Confirm
          title="退出当前登录？"
          description="已提交的任务会继续运行。尚未提交的草稿会清空。"
          confirm="退出登录"
          onClose={() => setLogout(false)}
          onConfirm={async () => {
            await post("/auth/logout");
            clearDrafts();
            onSignedOut();
          }}
        />
      )}
    </WbShell>
  );
}

function Login({
  initialError,
  onLogin,
}: {
  initialError: string;
  onLogin: (user: User) => void;
}) {
  const [register, setRegister] = useState(false),
    [error, setError] = useState(initialError),
    [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const data = Object.fromEntries(new FormData(e.currentTarget));
    setBusy(true);
    setError("");
    try {
      const user = await post(
        register ? "/auth/register" : "/auth/login",
        data,
      );
      onLogin(user.user);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-layout">
      <section className="login-story">
        <div className="brand">
          <span className="brand-mark">
            <Network size={26} />
          </span>
          <strong>航智</strong>
          <span>智能体管理平台</span>
        </div>
        <div className="login-message">
          <span className="eyebrow">HANGZHI · 智能工作空间</span>
          <h1>
            任务与智能体
            <br />
            工作台
          </h1>
          <p>描述任务，补充资料，查看分析结果和原文依据。</p>
          <div className="login-diagram" aria-hidden="true">
            <div>
              <Database size={21} />
              <span>提交问题</span>
            </div>
            <ArrowRight size={22} />
            <div className="accent">
              <Bot size={23} />
              <span>结合资料分析</span>
            </div>
            <ArrowRight size={22} />
            <div>
              <ShieldCheck size={22} />
              <span>答复与依据</span>
            </div>
          </div>
          <div className="login-principles">
            <span>使用授权项目资料</span>
            <span>保留材料出处</span>
            <span>保留个人问题记录</span>
          </div>
        </div>
        <small className="login-footnote">航智智能体管理平台</small>
      </section>
      <section className="login-form-side">
        <form className="login-form" onSubmit={submit}>
          <h2>{register ? "创建任务账号" : "欢迎回来"}</h2>
          <p>
            {register
              ? "注册后请让管理员将你加入工作空间，即可提交任务和查看结果。"
              : "登录后继续你的工作。"}
          </p>
          <fieldset disabled={busy} key={String(register)}>
            <AccountFields mode={register ? "register" : "login"} />
            {error && <ErrorLine>{error}</ErrorLine>}
            <button type="submit" className="primary login-submit">
              {busy ? "正在验证…" : register ? "注册并登录" : "登录"}
              <ArrowRight size={18} />
            </button>
          </fieldset>
          <button
            className="link-button login-security"
            type="button"
            disabled={busy}
            onClick={() => {
              setRegister(!register);
              setError("");
            }}
          >
            {register ? "已有账号，返回登录" : "没有账号？注册任务账号"}
          </button>
        </form>
      </section>
    </div>
  );
}
function Overview({
  data,
  project,
  agents,
  tasks,
  assets,
  workflows,
  onTask,
}: {
  data: Bootstrap;
  project?: Item;
  agents: Item[];
  tasks: RowTask[];
  assets: Item[];
  workflows: Item[];
  onTask: (row: RowTask) => void;
}) {
  const realTasks = tasks.filter((t) => t.mode !== "rehearsal"),
    summary = taskSummary(realTasks),
    recent = tasks.slice(0, 6),
    capabilities = Array.isArray(data.capabilities) ? data.capabilities : [];
  return (
    <div className="overview-page">
      <SectionTitle
        eyebrow="WORKSPACE OVERVIEW"
        title="工作台"
        description={`${project?.name || "当前项目"} · 查看任务进度和工作空间资料。`}
      />

      <div className="metric-grid four">
        <div className="metric">
          <span>
            系统智能体
            <Bot size={17} />
          </span>
          <strong>
            {agents.filter((a) => a.status === "published").length}
          </strong>
        </div>
        <div className="metric">
          <span>
            未结束任务
            <Activity size={17} />
          </span>
          <strong>{summary.active}</strong>
        </div>
        <div className="metric">
          <span>
            成功 / 已结束
            <ShieldCheck size={17} />
          </span>
          <strong>
            {summary.terminal
              ? `${summary.succeeded} / ${summary.terminal}`
              : "暂无已结束任务"}
          </strong>
        </div>
        <div className="metric">
          <span>
            可用预算
            <WalletIcon />
          </span>
          <strong>
            {data.budget?.remaining_cny == null
              ? "—"
              : "¥ " + money(data.budget.remaining_cny)}
          </strong>
        </div>
      </div>
      <div className="overview-columns">
        <Panel title="最近任务">
          {recent.length ? (
            <div className="recent-tasks">
              {recent.map((t) => (
                <button
                  key={t.id}
                  className="recent-row"
                  onClick={() => onTask(t)}
                >
                  <span className="recent-icon">
                    <Activity size={18} />
                  </span>
                  <div>
                    <strong>{t.title}</strong>
                  </div>
                  {t.mode === "rehearsal" && (
                    <Badge status="rehearsal">{modeName("rehearsal")}</Badge>
                  )}
                  <Badge status={t.status}>{t.statusLabel}</Badge>
                </button>
              ))}
            </div>
          ) : (
            <Empty
              title="任务记录从这里开始"
              description="新建任务后可以在这里查看执行进度和结果。"
            />
          )}
        </Panel>
        <Panel title="可用资源">
          <div className="resource-row">
            <Database size={18} />
            <span>空间内的资料</span>
            <strong>
              {assets.filter((a) => a.status === "active").length}
            </strong>
          </div>
          <div className="resource-row">
            <Workflow size={18} />
            <span>系统流程</span>
            <strong>
              {workflows.filter((w) => w.status === "published").length}
            </strong>
          </div>
          <div className="resource-row">
            <Activity size={18} />
            <span>执行服务</span>
            <Badge status={data.system.worker_online ? "online" : "offline"} />
          </div>
        </Panel>
      </div>
      <Panel title="可用分析方式" className="analysis-methods">
        <div className="capability-list">
          {capabilities.map((c) => (
            <div key={c.id}>
              <span>{c.name || taskTypes[c.id]}</span>
              <Badge
                status={
                  c.available &&
                  (!data.system.offline || c.modes?.includes("local"))
                    ? "ready"
                    : "unsupported"
                }
              >
                {!c.available
                  ? "待接入"
                  : data.system.offline && !c.modes?.includes("local")
                    ? "离线不可用"
                    : "已接入"}
              </Badge>
            </div>
          ))}
        </div>
      </Panel>
      {project?.id && (
        <div className="overview-analytics">
          <MetricsPanel key={project.id} projectId={project.id} />
        </div>
      )}
    </div>
  );
}
function WalletIcon() {
  return <span aria-hidden="true">¥</span>;
}
