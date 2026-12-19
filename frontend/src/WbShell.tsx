import { useEffect, useId, useState, type ReactNode } from "react";
import {
  BookOpen,
  Boxes,
  ChevronRight,
  FilePlus2,
  FlaskConical,
  Folder,
  FolderPlus,
  Gauge,
  LogOut,
  Menu,
  Network,
  Pencil,
  Plus,
  RefreshCw,
  Settings2,
  Trash2,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { money, roles } from "./domain";
import { projectLabel } from "./projects";
import type { Item, Page, User } from "./types";
import {
  RowMenu,
  TaskMenu,
  type RowTask,
  type TaskAction,
  type Workspace,
  type WorkspaceAction,
} from "./WorkspaceActions";

const navigation = [
  { page: "workdesk", icon: Gauge, label: "工作台·任务中心" },
  { page: "casework", icon: Boxes, label: "场景分析" },
  { page: "hub", icon: Network, label: "智能体·技能·连接器" },
  { page: "library", icon: BookOpen, label: "知识库" },
  { page: "improvements", icon: FlaskConical, label: "效果评测" },
] as const;

function relativeTime(value: string) {
  const stamp = Date.parse(value);
  if (!Number.isFinite(stamp)) return "";
  const minutes = Math.floor((Date.now() - stamp) / 60000);
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return minutes + " 分钟";
  if (minutes < 1440) return Math.floor(minutes / 60) + " 小时";
  if (minutes < 10080) return Math.floor(minutes / 1440) + " 天";
  const d = new Date(stamp);
  return d.getMonth() + 1 + "/" + d.getDate();
}

type Props = {
  user: User;
  projects: Workspace[];
  projectId: string;
  onProjectChange: (id: string, compose?: boolean) => void;
  onWorkspaceAction: (action: WorkspaceAction) => void;
  onTaskAction: (action: TaskAction) => void;
  title: string;
  tasks: RowTask[];
  selectedTaskId: string;
  onSelectTask: (task: RowTask) => void;
  onNewTask?: () => void;
  onRefreshTasks: () => void;
  tasksLoading: boolean;
  tasksError: string;
  onNavigate: (page: Page) => void;
  activeNav: Page;
  topbarContent?: ReactNode;
  budget?: Item;
  onLogout: () => void;
  headerRight?: ReactNode;
  children: ReactNode;
};

export default function WbShell({
  user,
  projects,
  projectId,
  onProjectChange,
  onWorkspaceAction,
  onTaskAction,
  title,
  tasks,
  selectedTaskId,
  onSelectTask,
  onNewTask,
  onRefreshTasks,
  tasksLoading,
  tasksError,
  onNavigate,
  activeNav,
  topbarContent,
  budget,
  onLogout,
  headerRight,
  children,
}: Props) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState("");
  const recentId = useId();
  const current = projects.find((p) => p.id === projectId);
  const name = user.name || user.username || "用户";
  const edit = user.role !== "reviewer",
    manage = edit && user.role !== "requester",
    admin = user.role === "admin";
  const matches = tasks.filter(
    (t) => !query || t.title.toLowerCase().includes(query.toLowerCase().trim()),
  );
  const recent = expanded || query ? matches : matches.slice(0, 8);
  const go = (page: Page) => {
    setMobileOpen(false);
    setMenuOpen(false);
    onNavigate(page);
  };
  useEffect(() => {
    setQuery("");
    setExpanded(false);
    setMobileOpen(false);
  }, [projectId]);
  useEffect(() => {
    if (!mobileOpen && !menuOpen) return;
    const dismiss = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpen(false);
        setMobileOpen(false);
      }
    };
    document.addEventListener("keydown", dismiss);
    return () => document.removeEventListener("keydown", dismiss);
  }, [mobileOpen, menuOpen]);
  return (
    <div className="wb-app">
      <a href="#main-content" className="skip-link">
        跳到主要内容
      </a>
      {mobileOpen && (
        <button
          className="wb-sidebar-backdrop"
          aria-label="关闭导航"
          onClick={() => setMobileOpen(false)}
        />
      )}
      {menuOpen && (
        <div
          className="wb-popover-backdrop"
          onClick={() => setMenuOpen(false)}
        />
      )}
      <aside className={"wb-sidebar" + (mobileOpen ? " is-mobile-open" : "")}>
        <div className="wb-sidebar-head">
          <div className="wb-logo">
            <span className="wb-brand-icon">
              <Network size={19} />
            </span>
            航智
          </div>
          {mobileOpen && (
            <button
              className="icon-button"
              aria-label="收起导航"
              onClick={() => setMobileOpen(false)}
            >
              <X size={18} />
            </button>
          )}
        </div>
        <div className="wb-sidebar-fixed">
          <nav className="wb-quick-nav" aria-label="主导航">
            {edit && (
              <button
                className="wb-nav-row wb-new-task"
                disabled={!onNewTask}
                onClick={() => {
                  setMobileOpen(false);
                  onNewTask?.();
                }}
              >
                <span className="wb-nav-icon">
                  <Plus size={18} />
                </span>
                新建任务
              </button>
            )}
            {user.role !== "requester" &&
              navigation.map(({ page, icon: Icon, label }) => (
                <button
                  key={page}
                  className={
                    "wb-nav-row" + (activeNav === page ? " is-active" : "")
                  }
                  onClick={() => go(page)}
                  aria-current={activeNav === page ? "page" : undefined}
                >
                  <span className="wb-nav-icon">
                    <Icon size={18} />
                  </span>
                  {label}
                </button>
              ))}
          </nav>
        </div>
        <div className="wb-sidebar-scroll" aria-label="最近任务与工作空间">
          <div className="wb-side-section">
            <div className="wb-section-line">
              <button
                className="wb-side-toggle"
                aria-expanded={!collapsed}
                aria-controls={recentId}
                onClick={() => setCollapsed(!collapsed)}
              >
                <span>最近任务</span>
                <ChevronRight size={14} aria-hidden="true" />
              </button>
              <button
                className="wb-row-more"
                title="刷新任务记录"
                aria-label="刷新任务记录"
                onClick={onRefreshTasks}
              >
                <RefreshCw size={14} />
              </button>
            </div>
            <div id={recentId} hidden={collapsed}>
              {tasksError && (
                <p className="wb-task-error">
                  {tasksError}
                  <button onClick={onRefreshTasks}>重试</button>
                </p>
              )}
              {(tasks.length > 8 || query) && (
                <input
                  type="search"
                  value={query}
                  className="wb-history-search"
                  aria-label="搜索当前工作空间任务"
                  placeholder="查找任务"
                  onChange={(e) => setQuery(e.target.value)}
                />
              )}
              {tasksLoading && !tasks.length ? (
                <p className="wb-task-empty" role="status">
                  正在读取任务记录…
                </p>
              ) : recent.length ? (
                <div className="wb-task-rows">
                  {recent.map((t) => (
                    <div
                      className={
                        "wb-action-row" +
                        (t.id === selectedTaskId ? " is-selected" : "")
                      }
                      key={t.kind + "/" + t.id}
                    >
                      <button
                        className={
                          "wb-task-row" +
                          (t.id === selectedTaskId ? " is-selected" : "")
                        }
                        aria-current={
                          t.id === selectedTaskId ? "page" : undefined
                        }
                        title={t.title + " · " + t.statusLabel}
                        onClick={() => {
                          setMobileOpen(false);
                          onSelectTask(t);
                        }}
                      >
                        <span
                          className={"wb-run-state is-" + t.status}
                          aria-label={t.statusLabel}
                        />
                        <span className="wb-task-row-title">{t.title}</span>
                        <span className="wb-task-row-time">
                          {t.active ? t.statusLabel : relativeTime(t.createdAt)}
                        </span>
                      </button>
                      <TaskMenu
                        task={t}
                        canEdit={edit}
                        onAction={(action) => {
                          if (action.kind === "duplicate") setMobileOpen(false);
                          onTaskAction(action);
                        }}
                      />
                    </div>
                  ))}
                </div>
              ) : (
                !tasksError && (
                  <p className="wb-task-empty">
                    {query ? "没有找到匹配的任务" : "还没有任务记录"}
                  </p>
                )
              )}
              {!query && tasks.length > 8 && (
                <button
                  className="wb-more-history"
                  onClick={() => setExpanded(!expanded)}
                >
                  {expanded ? "收起记录" : "查看全部 " + tasks.length + " 项"}
                </button>
              )}
            </div>
          </div>
          <div className="wb-side-section">
            <div className="wb-section-line">
              <div className="wb-side-label">工作空间</div>
              {manage && (
                <button
                  className="wb-row-more"
                  aria-label="新建工作空间"
                  title="新建工作空间"
                  onClick={() => onWorkspaceAction({ kind: "create" })}
                >
                  <FolderPlus size={16} />
                </button>
              )}
            </div>
            {[...projects]
              .sort(
                (a, b) =>
                  Number(b.id === projectId) - Number(a.id === projectId),
              )
              .map((p) => {
                const label = projectLabel(p, projects),
                  selected = p.id === projectId;
                return (
                  <div
                    className={
                      "wb-group-block wb-action-row" +
                      (selected ? " is-selected" : "")
                    }
                    key={p.id}
                  >
                    <button
                      className={
                        "wb-group-row" + (selected ? " is-current" : "")
                      }
                      title={label}
                      data-project-id={p.id}
                      aria-current={selected ? "true" : undefined}
                      onClick={() => {
                        setMobileOpen(false);
                        onProjectChange(p.id);
                      }}
                    >
                      <Folder size={17} />
                      <span>{label}</span>
                      {selected && (
                        <small className="wb-current-project">当前</small>
                      )}
                    </button>
                    <RowMenu
                      name={label}
                      choices={[
                        edit && {
                          label: "在这里新建任务",
                          icon: FilePlus2,
                          onClick: () => {
                            setMobileOpen(false);
                            onProjectChange(p.id, true);
                          },
                        },
                        manage && {
                          label: "重命名",
                          icon: Pencil,
                          onClick: () =>
                            onWorkspaceAction({ kind: "rename", project: p }),
                        },
                        admin && {
                          label: "管理成员",
                          icon: Users,
                          onClick: () =>
                            onWorkspaceAction({ kind: "members", project: p }),
                        },
                        admin && {
                          label: p.running_tasks
                            ? "任务运行中，暂不能删除"
                            : "删除工作空间",
                          icon: Trash2,
                          danger: true,
                          disabled: p.running_tasks,
                          onClick: () =>
                            onWorkspaceAction({ kind: "delete", project: p }),
                        },
                      ]}
                    />
                  </div>
                );
              })}
            {!projects.length && !tasksLoading && (
              <p className="wb-task-empty">暂无工作空间</p>
            )}
          </div>
        </div>
        <div className="wb-sidebar-bottom">
          <button
            className={"wb-user-chip" + (menuOpen ? " is-open" : "")}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(!menuOpen)}
          >
            <span className="wb-avatar">{name.slice(0, 1)}</span>
            <span className="wb-user-text">
              <strong>{name}</strong>
              <small>
                {name === roles[user.role]
                  ? "@" + user.username
                  : roles[user.role]}
              </small>
            </span>
            <ChevronRight size={16} />
          </button>
        </div>
      </aside>
      {menuOpen && (
        <div className="wb-menu" role="menu">
          <div className="wb-menu-head">
            <span className="wb-avatar">{name.slice(0, 1)}</span>
            <div>
              <strong>{name}</strong>
              <small>
                @{user.username} · {roles[user.role]}
              </small>
            </div>
          </div>
          {user.role !== "requester" && (
            <>
              <button className="wb-menu-row" onClick={() => go("operations")}>
                <Settings2 size={16} />
                设置
              </button>
              {budget && (
                <button
                  className="wb-menu-row"
                  onClick={() => go("operations")}
                >
                  <Wallet size={16} />
                  {budget.provider === "intranet"
                    ? "内网模型用量"
                    : budget.remaining_cny == null
                      ? "费用记录暂不可用"
                      : "可用预算 ¥ " + money(budget.remaining_cny)}
                </button>
              )}
            </>
          )}
          <div className="wb-menu-sep" />
          <button
            className="wb-menu-row is-danger"
            onClick={() => {
              setMenuOpen(false);
              onLogout();
            }}
          >
            <LogOut size={16} />
            退出登录
          </button>
        </div>
      )}
      <div className="wb-main">
        <header className="wb-topbar">
          <div className="wb-topbar-left">
            <button
              className="wb-mobile-toggle"
              aria-label="打开导航"
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={20} />
            </button>
            {topbarContent || <strong>{title}</strong>}
          </div>
          <div className="wb-top-actions">
            {current && (
              <span
                className="wb-workspace-label"
                title={projectLabel(current, projects)}
              >
                <Folder size={15} />
                <span>{projectLabel(current, projects)}</span>
              </span>
            )}
            {headerRight}
          </div>
        </header>
        <main id="main-content" className="wb-main-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
