import {
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type FormEvent,
} from "react";
import { X, LoaderCircle, Inbox, ArrowUpRight, CircleHelp } from "lucide-react";
import { statusNames, statusTone } from "./domain";
import type { Item } from "./types";

export function WorkspaceFiles({
  assets,
  cloud,
  selected,
  exclude = [],
  onChange,
}: {
  assets: Item[];
  cloud: boolean;
  selected: string[];
  exclude?: string[];
  onChange: (ids: string[]) => void;
}) {
  const [filter, setFilter] = useState("");
  const choices = assets.filter(
    (a) =>
      a.status === "active" &&
      !a.task_case_id &&
      !a.is_file_index &&
      (!cloud || a.classification === "public") &&
      !exclude.includes(a.id) &&
      Date.parse(a.expires_at) > Date.now(),
  );
  const missing = selected.filter((id) => !choices.some((a) => a.id === id));
  const shown = choices.filter((a) =>
    a.name.toLowerCase().includes(filter.trim().toLowerCase()),
  );
  if (!choices.length && !missing.length) return null;
  return (
    <>
      {!!missing.length && (
        <p className="warning">
          有 {missing.length} 份已选资料不在当前可用范围内。
          <button
            type="button"
            onClick={() =>
              onChange(selected.filter((id) => !missing.includes(id)))
            }
          >
            移除不可用资料
          </button>
        </p>
      )}
      {choices.length > 0 && (
        <details>
          <summary>
            从工作空间选择
            {selected.length ? "（已选 " + selected.length + " 份）" : ""}
          </summary>
          <div className="task-material-options">
            {(choices.length > 6 || filter) && (
              <input
                type="search"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="查找资料"
                aria-label="查找工作空间资料"
              />
            )}
            {shown.map((a) => (
              <label key={a.id} className="taskcase-check">
                <input
                  type="checkbox"
                  checked={selected.includes(a.id)}
                  onChange={(e) =>
                    onChange(
                      e.target.checked
                        ? [...selected, a.id]
                        : selected.filter((id) => id !== a.id),
                    )
                  }
                />
                <span>
                  {a.name} · {a.source_version}
                </span>
              </label>
            ))}
            {!shown.length && <span role="status">没有匹配的资料</span>}
          </div>
        </details>
      )}
    </>
  );
}

export function Badge({
  status,
  children,
}: {
  status: string;
  children?: ReactNode;
}) {
  return (
    <span className={`badge ${statusTone(status)}`}>
      <i />
      {children || statusNames[status] || status || "未知"}
    </span>
  );
}
export function Empty({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <Inbox size={32} />
      <h3>{title}</h3>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}
export function Field({
  label,
  hint,
  children,
  className = "",
}: {
  label: string;
  hint?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`field ${className}`}>
      <label className="field-label">
        <span>{label}</span>
        {children}
      </label>
      {hint && (
        <details className="field-help">
          <summary title="填写提示">
            <CircleHelp size={14} />
            <span className="sr-only">填写提示</span>
          </summary>
          <small>{hint}</small>
        </details>
      )}
    </div>
  );
}
export function JsonView({
  value,
  label = "查看完整记录",
}: {
  value: unknown;
  label?: string;
}) {
  return (
    <details className="json">
      <summary>{label}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}
export function HelpNote({
  children,
  label = "处理说明",
}: {
  children: ReactNode;
  label?: string;
}) {
  return (
    <details className="help-note">
      <summary>
        <CircleHelp size={14} />
        {label}
      </summary>
      <div>{children}</div>
    </details>
  );
}
export function ErrorLine({ children }: { children: ReactNode }) {
  return (
    <div className="error-line" role="alert">
      {children}
    </div>
  );
}
export function SectionTitle({
  eyebrow,
  title,
  description,
  actions,
  descriptionVisible = false,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  descriptionVisible?: boolean;
}) {
  return (
    <div className="section-title" data-section={eyebrow}>
      <div>
        <h1>{title}</h1>
        {description &&
          (descriptionVisible ? (
            <p>{description}</p>
          ) : (
            <details className="page-help">
              <summary>
                <CircleHelp size={14} />
                使用说明
              </summary>
              <p>{description}</p>
            </details>
          ))}
      </div>
      <div className="actions">{actions}</div>
    </div>
  );
}
export function Panel({
  title,
  children,
  actions,
  className = "",
}: {
  title?: string;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {title && (
        <div className="panel-title">
          <h2>{title}</h2>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}
export function LinkButton({
  children,
  onClick,
}: {
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button className="link-button" onClick={onClick}>
      {children}
      <ArrowUpRight size={15} />
    </button>
  );
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null),
    closeRef = useRef(onClose);
  closeRef.current = onClose;
  useLayoutEffect(() => {
    const el = ref.current;
    const previous = document.activeElement as HTMLElement;
    el?.showModal();
    const cancel = (e: Event) => {
      e.preventDefault();
      closeRef.current();
    };
    el?.addEventListener("cancel", cancel);
    return () => {
      el?.removeEventListener("cancel", cancel);
      el?.close();
      previous?.focus();
    };
  }, []);
  return (
    <dialog
      aria-label={title}
      ref={ref}
      className={`modal ${wide ? "wide" : ""}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          const r = e.currentTarget.getBoundingClientRect();
          if (
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom
          )
            onClose();
        }
      }}
    >
      <div className="modal-head">
        <h2>{title}</h2>
        <button
          className="icon-button"
          aria-label="关闭对话框"
          onClick={onClose}
        >
          <X size={21} />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function FormModal({
  title,
  children,
  onClose,
  onSubmit,
  submit = "保存",
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  onSubmit: (form: HTMLFormElement) => Promise<any>;
  submit?: string;
  wide?: boolean;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await onSubmit(e.currentTarget as HTMLFormElement);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={title}
      onClose={() => {
        if (!busy) onClose();
      }}
      wide={wide}
    >
      <form onSubmit={save}>
        <fieldset disabled={busy}>
          <div className="modal-body">
            {children}
            {error && <ErrorLine>{error}</ErrorLine>}
          </div>
          <div className="modal-foot">
            <button type="button" onClick={onClose}>
              取消
            </button>
            <button className="primary" type="submit">
              {busy && <LoaderCircle size={16} className="spin" />}
              {busy ? "正在提交…" : submit}
            </button>
          </div>
        </fieldset>
      </form>
    </Modal>
  );
}
export function Confirm({
  title,
  description,
  onClose,
  onConfirm,
  danger = false,
  confirm = "确认",
}: {
  title: string;
  description: string;
  onClose: () => void;
  onConfirm: () => Promise<any>;
  danger?: boolean;
  confirm?: string;
}) {
  return (
    <FormModal
      title={title}
      onClose={onClose}
      onSubmit={onConfirm}
      submit={confirm}
    >
      <p className={danger ? "danger-text" : ""}>{description}</p>
    </FormModal>
  );
}
export function Tabs({
  items,
  value,
  onChange,
}: {
  items: { id: string; label: string }[];
  value: string;
  onChange: (id: string) => void;
}) {
  return (
    <div className="tabs">
      {items.map((item) => (
        <button
          key={item.id}
          className={item.id === value ? "selected" : ""}
          aria-pressed={item.id === value}
          onClick={() => onChange(item.id)}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
