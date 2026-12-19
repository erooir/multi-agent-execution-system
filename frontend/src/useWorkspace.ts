import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import type { Bootstrap, Item, User } from "./types";
import type { Workspace } from "./WorkspaceActions";
import type { TaskCase } from "./taskCases";

type Snapshot = Bootstrap & { current_project_id: string | null };
type Library = Pick<Bootstrap, "agents" | "workflows">;

async function snapshot(
  project: string,
  signal: AbortSignal,
  library?: Library,
) {
  const query = new URLSearchParams({ scope: "current" });
  if (project) query.set("project_id", project);
  if (library) query.set("include_library", "false");
  const data = await api<Snapshot>("/v2/bootstrap?" + query, { signal });
  return { ...data, ...library };
}

// Each poll waits for its predecessor. Changing projects invalidates in-flight reads.
function usePolling<T>(
  key: string | null,
  read: (signal: AbortSignal, manual: boolean) => Promise<T>,
  interval: number,
) {
  const [record, setRecord] = useState<{
    key: string | null;
    value?: T;
    error?: string;
  }>({ key: null });
  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const refresh = useCallback(() => refreshRef.current(), []);
  useEffect(() => {
    if (key === null) return;
    let current: AbortController | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const sync = async (manual = false) => {
      if (stopped) return;
      clearTimeout(timer);
      current?.abort();
      const controller = (current = new AbortController());
      try {
        const value = await read(controller.signal, manual);
        if (!controller.signal.aborted) setRecord({ key, value });
      } catch (e) {
        if (controller.signal.aborted) return;
        const forbidden =
          e instanceof ApiError && [401, 403, 404].includes(e.status);
        setRecord((old) => ({
          key,
          value: !forbidden && old.key === key ? old.value : undefined,
          error: (e as Error).message,
        }));
      } finally {
        if (!controller.signal.aborted && !document.hidden)
          timer = setTimeout(sync, interval);
      }
    };
    const visibility = () => {
      if (document.hidden) clearTimeout(timer);
      else if (!stopped) void sync();
    };
    document.addEventListener("visibilitychange", visibility);
    refreshRef.current = () => sync(true);
    void sync();
    return () => {
      stopped = true;
      current?.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [key, read, interval]);
  const update = useCallback(
    (change: (value: T) => T) => {
      setRecord((old) =>
        old.key === key && old.value
          ? { ...old, value: change(old.value) }
          : old,
      );
    },
    [key],
  );
  const same = key !== null && record.key === key;
  return {
    previous: record.value,
    value: same ? record.value : undefined,
    error: same ? record.error : "",
    refresh,
    update,
  };
}

export function useWorkspace(user: User, desired: string) {
  const library = useRef<{ data: Library; until: number } | null>(null);
  const load = useCallback(
    async (signal: AbortSignal, manual: boolean) => {
      let data: Snapshot | undefined,
        projects: Workspace[],
        project: string,
        limited = "";
      if (user.role === "requester") {
        projects = await api<Workspace[]>("/v2/question-projects", { signal });
        project =
          projects.find((p) => p.id === desired)?.id || projects[0]?.id || "";
      } else {
        const cache = library.current;
        const reuse =
          !manual && cache && cache.until > Date.now() ? cache.data : undefined;
        try {
          try {
            data = await snapshot(desired, signal, reuse);
          } catch (e) {
            if (
              !desired ||
              !(e instanceof ApiError) ||
              ![403, 404].includes(e.status)
            )
              throw e;
            data = await snapshot("", signal, reuse);
          }
          if (!reuse && !signal.aborted)
            library.current = {
              data: { agents: data.agents, workflows: data.workflows },
              until: Date.now() + 60000,
            };
          projects = data.projects;
          project = data.current_project_id || projects[0]?.id || "";
        } catch (e) {
          if (signal.aborted || !(e instanceof ApiError) || e.status < 500)
            throw e;
          projects = await api<Workspace[]>("/v2/projects", { signal });
          project =
            projects.find((p) => p.id === desired)?.id || projects[0]?.id || "";
          limited =
            "工作台的部分数据暂时无法读取。你仍可查看任务或提交新任务。";
        }
      }
      return { project, projects, data, limited };
    },
    [desired, user.role],
  );
  const state = usePolling(desired, load, 15000);
  const projectId = state.value?.project ?? desired;
  const loadCases = useCallback(
    (signal: AbortSignal) =>
      api<TaskCase[]>(
        "/v2/task-cases?project_id=" +
          encodeURIComponent(projectId) +
          "&summary=true",
        { signal },
      ),
    [projectId],
  );
  const history = usePolling(
    projectId && user.role !== "reviewer" ? projectId : null,
    loadCases,
    12000,
  );
  const accept = useCallback(
    (task: TaskCase) => {
      if (task.project_id !== projectId) return;
      history.update((rows) => [
        task,
        ...rows.filter((row) => row.id !== task.id),
      ]);
    },
    [history.update, projectId],
  );
  const taskUpdated = useCallback(
    (task: Item) => {
      state.update((old) =>
        old.data
          ? {
              ...old,
              data: {
                ...old.data,
                tasks: old.data.tasks.map((t) =>
                  t.id === task.id
                    ? {
                        ...t,
                        status: task.status,
                        revision: task.revision,
                        reason_code: task.reason_code,
                        finished_at: task.finished_at,
                        updated_at: task.updated_at,
                        cancel_requested: task.cancel_requested,
                      }
                    : t,
                ),
              },
            }
          : old,
      );
    },
    [state.update],
  );
  return {
    data: state.value?.data,
    projects: state.previous?.projects || [],
    projectId,
    ready: !!state.value,
    error: state.error || state.value?.limited,
    refresh: state.refresh,
    cases: history.value || [],
    casesError: history.error,
    casesLoading:
      !!projectId &&
      !history.value &&
      !history.error &&
      user.role !== "reviewer",
    refreshCases: history.refresh,
    accept,
    taskUpdated,
  };
}
