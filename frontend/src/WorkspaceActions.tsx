import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Copy,
  Link2,
  Pencil,
  Square,
  Trash2,
  Ellipsis,
  type LucideIcon,
} from "lucide-react";
import { idPath, post, put, remove } from "./api";
import { Confirm, Field, FormModal } from "./ui";
import { roles, statusNames, terminal } from "./domain";
import type { Item, User } from "./types";

export type Workspace = {
  id: string;
  name: string;
  running_tasks?: boolean;
  members?: string[];
  owner_id?: string;
};
export type RowTask = {
  id: string;
  kind: "case" | "run";
  title: string;
  createdAt: string;
  status: string;
  active: boolean;
  statusLabel: string;
  canCopy?: boolean;
  mode?: string;
  type?: string;
  reason?: string;
  revision?: number;
  cancelRequested?: boolean;
};
export type WorkspaceAction =
  | { kind: "create" }
  | { kind: "rename" | "delete" | "members"; project: Workspace };
export type TaskAction = {
  kind: "cancel" | "delete" | "rename" | "duplicate" | "link";
  task: RowTask;
};
type Choice = {
  label: string;
  icon: LucideIcon;
  onClick: () => void;
  danger?: boolean;
  disabled?: boolean;
};

export function RowMenu({
  name,
  choices,
}: {
  name: string;
  choices: (Choice | false | undefined)[];
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{
    left: number;
    top: number;
  } | null>(null);
  const visible = choices.filter((c): c is Choice => !!c);
  useEffect(() => {
    if (!position) return;
    panel.current
      ?.querySelector<HTMLButtonElement>("button:not(:disabled)")
      ?.focus({ preventScroll: true });
    function outside(e: Event) {
      if (
        !panel.current?.contains(e.target as Node) &&
        !button.current?.contains(e.target as Node)
      )
        setPosition(null);
    }
    function dismiss() {
      setPosition(null);
    }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    window.addEventListener("resize", dismiss);
    document.addEventListener("scroll", outside, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("resize", dismiss);
      document.removeEventListener("scroll", outside, true);
    };
  }, [position]);
  if (!visible.length) return null;
  return (
    <>
      <button
        type="button"
        className="wb-row-more"
        ref={button}
        aria-label={name + "的更多操作"}
        title="更多操作"
        aria-haspopup="menu"
        aria-expanded={!!position}
        aria-controls={position ? id : undefined}
        onClick={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const height = visible.length * 38 + 14;
          setPosition(
            position
              ? null
              : {
                  left: Math.max(
                    8,
                    Math.min(window.innerWidth - 192, rect.right - 18),
                  ),
                  top: Math.max(
                    8,
                    rect.bottom + height + 8 < window.innerHeight
                      ? rect.bottom + 3
                      : rect.top - height - 3,
                  ),
                },
          );
        }}
      >
        <Ellipsis size={17} />
      </button>
      {position &&
        createPortal(
          <div
            role="menu"
            ref={panel}
            className="wb-actions-popover"
            id={id}
            style={position}
            aria-label={name}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                setPosition(null);
                button.current?.focus();
                return;
              }
              const items = Array.from(
                panel.current?.querySelectorAll<HTMLButtonElement>(
                  "button:not(:disabled)",
                ) || [],
              );
              if (
                !items.length ||
                !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)
              )
                return;
              e.preventDefault();
              const step = e.key === "ArrowDown" ? 1 : -1;
              const index =
                e.key === "Home"
                  ? 0
                  : e.key === "End"
                    ? items.length - 1
                    : (items.indexOf(
                        document.activeElement as HTMLButtonElement,
                      ) +
                        step +
                        items.length) %
                      items.length;
              items[index].focus();
            }}
          >
            {visible.map(({ icon: Icon, label, disabled, danger, onClick }) => (
              <button
                key={label}
                type="button"
                role="menuitem"
                disabled={disabled}
                className={danger ? "danger" : ""}
                onClick={() => {
                  setPosition(null);
                  button.current?.focus();
                  onClick();
                }}
              >
                <Icon size={15} />
                {label}
              </button>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}

export function runRow(t: Item): RowTask {
  return {
    id: t.id,
    kind: "run",
    title: t.name || t.request?.name || "任务记录",
    status: t.status,
    createdAt: t.created_at,
    active: !terminal.has(t.status),
    statusLabel: statusNames[t.status] || "处理中",
    mode: t.request?.mode || t.mode,
    type: t.request?.task_type || t.task_type,
    reason: t.reason_code,
    revision: t.revision || 0,
    cancelRequested: t.cancel_requested,
  };
}
export function TaskMenu({
  task: t,
  canEdit,
  onAction,
}: {
  task: RowTask;
  canEdit: boolean;
  onAction: (action: TaskAction) => void;
}) {
  const act = (kind: TaskAction["kind"]) => () => onAction({ kind, task: t });
  return (
    <RowMenu
      name={t.title}
      choices={[
        { label: "复制任务链接", icon: Link2, onClick: act("link") },
        canEdit &&
          t.canCopy && {
            label: "使用相同目标新建",
            icon: Copy,
            onClick: act("duplicate"),
          },
        canEdit &&
          t.kind === "case" && {
            label: "重命名任务",
            icon: Pencil,
            onClick: act("rename"),
          },
        canEdit &&
          t.active && {
            label: t.cancelRequested ? "取消请求已登记" : "取消任务",
            icon: Square,
            disabled: t.cancelRequested,
            onClick: act("cancel"),
          },
        canEdit && {
          label: t.active ? "停止后可删除" : "删除任务",
          icon: Trash2,
          disabled: t.active,
          danger: true,
          onClick: act("delete"),
        },
      ]}
    />
  );
}

export function AccountFields({
  mode,
  account,
}: {
  mode: "login" | "register" | "manage";
  account?: Item;
}) {
  const existing = mode === "login";
  return (
    <>
      {!account && (
        <Field label="用户名">
          <input
            required
            name="username"
            autoComplete="username"
            minLength={3}
            maxLength={32}
            pattern="[A-Za-z0-9_]{3,32}"
            title="请输入 3 到 32 位英文字母、数字或下划线"
            placeholder={
              existing ? "请输入用户名" : "3 至 32 位英文字母、数字或下划线"
            }
          />
        </Field>
      )}
      {!existing && (
        <Field label="显示名">
          <input
            name="name"
            autoComplete="nickname"
            required={!!account}
            maxLength={40}
            defaultValue={account?.name}
            placeholder="不填时使用用户名"
          />
        </Field>
      )}
      <Field label={account ? "重设密码（选填）" : "密码"}>
        <input
          name="password"
          required={!account}
          type="password"
          autoComplete={existing ? "current-password" : "new-password"}
          minLength={existing ? 1 : 8}
          maxLength={128}
          placeholder={
            existing
              ? "请输入密码"
              : account
                ? "留空则保留原密码"
                : "至少 8 个字符"
          }
        />
      </Field>
    </>
  );
}

export function WorkspaceDialog({
  action,
  users,
  onClose,
  onSaved,
}: {
  action: WorkspaceAction;
  users: Item[];
  onClose: () => void;
  onSaved: (message: string, id?: string) => void;
}) {
  const project = action.kind === "create" ? undefined : action.project;
  const [name, setName] = useState(project?.name || "");
  const [description, setDescription] = useState("");
  const [members, setMembers] = useState(project?.members || []);
  if (action.kind === "delete")
    return (
      <Confirm
        title={"删除「" + action.project.name + "」"}
        danger
        confirm="永久删除"
        description="这个工作空间里的任务、资料和成员关系将永久删除。系统智能体、场景、技能、工具和公共流程会保留。"
        onClose={onClose}
        onConfirm={async () => {
          await remove(idPath("projects", action.project.id));
          onSaved("工作空间已删除");
        }}
      />
    );
  if (action.kind === "members")
    return (
      <FormModal
        title={"管理「" + action.project.name + "」成员"}
        onClose={onClose}
        onSubmit={async () => {
          await put(idPath("projects", action.project.id) + "/members", {
            members,
          });
          onSaved("成员已更新");
        }}
      >
        <p>
          勾选需要访问该空间的成员。管理员可以访问所有空间，创建人保留访问权。
        </p>
        {users.map((user) => (
          <label className="workspace-member" key={user.id}>
            <input
              type="checkbox"
              checked={user.role === "admin" || members.includes(user.id)}
              disabled={
                user.id === action.project.owner_id ||
                user.role === "admin" ||
                (user.enabled === false && !members.includes(user.id))
              }
              onChange={(e) =>
                setMembers(
                  e.target.checked
                    ? [...members, user.id]
                    : members.filter((id) => id !== user.id),
                )
              }
            />
            <span>
              {user.name || user.username}{" "}
              <small>
                @{user.username} · {roles[user.role as User["role"]]}
                {user.enabled === false ? " · 已停用" : ""}
                {user.id === action.project.owner_id ? " · 创建人" : ""}
              </small>
            </span>
          </label>
        ))}
      </FormModal>
    );
  return (
    <FormModal
      title={project ? "重命名工作空间" : "新建工作空间"}
      submit={project ? "保存" : "创建"}
      onClose={onClose}
      onSubmit={async () => {
        if (!name.trim()) throw new Error("请填写工作空间名称");
        if (project) {
          await put(idPath("projects", project.id) + "/name", {
            name: name.trim(),
          });
          onSaved("工作空间已重命名");
        } else {
          const created = await post("/v2/projects", {
            name: name.trim(),
            description: description.trim(),
          });
          onSaved("工作空间已创建", created.id);
        }
      }}
    >
      <Field label="工作空间名称">
        <input
          autoFocus
          required
          maxLength={100}
          value={name}
          placeholder="例如 项目周报"
          onChange={(e) => setName(e.target.value)}
        />
      </Field>
      {!project && (
        <Field
          label="说明（可选）"
          hint="每个工作空间单独保存任务和资料，智能体和工具在系统中共用。"
        >
          <textarea
            maxLength={2000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
      )}
    </FormModal>
  );
}

export function TaskActionDialog({
  action: { task, kind },
  onClose,
  onSaved,
}: {
  action: TaskAction;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [title, setTitle] = useState(task.title.slice(0, 100));
  const path = idPath(task.kind === "case" ? "task-cases" : "tasks", task.id);
  if (kind === "rename")
    return (
      <FormModal
        title="重命名任务"
        onClose={onClose}
        onSubmit={async () => {
          if (!title.trim()) throw new Error("请填写任务名称");
          await put(path + "/title", { title: title.trim() });
          onSaved("任务已重命名");
        }}
      >
        <Field
          label="任务名称"
          hint="只修改名称，已提交的任务目标和执行记录不会变化。"
        >
          <input
            autoFocus
            required
            maxLength={100}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </Field>
      </FormModal>
    );
  const cancel = kind === "cancel";
  return (
    <Confirm
      title={cancel ? "取消这项任务" : "删除这项任务记录"}
      danger={!cancel}
      confirm={cancel ? "取消任务" : "删除记录"}
      onClose={onClose}
      description={
        "「" +
        task.title.slice(0, 70) +
        "」" +
        (cancel
          ? "将停止后续执行。已经发生的费用和执行记录会保留。"
          : "将从任务记录中移除。" +
            (task.kind === "case" ? "它的资料提交入口会失效。" : "") +
            "执行、审核和费用记录仍会保留。")
      }
      onConfirm={async () => {
        if (cancel) await post(path + "/cancel");
        else await remove(path);
        onSaved(cancel ? "已提交取消请求" : "任务记录已删除");
      }}
    />
  );
}
