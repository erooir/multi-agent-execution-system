import type { Page } from "./types";

export type WorkdeskTab =
  "overview" | "tasks" | "activity" | "learning" | "resources";
export type HubKind = "expert" | "skill" | "connector";
export type LibraryTab = "knowledge" | "data";

export type Route = {
  page: Page;
  project: string;
  tab?: string;
  task?: string;
  taskCase?: string;
  asset?: string;
  connector?: string;
};

export const pageNames = {
  intake: "任务",
  workdesk: "工作台",
  hub: "智能体与技能",
  library: "知识库",
  casework: "场景分析",
  tools: "工具箱",
  capabilities: "扩展管理",
  improvements: "效果评测",
  operations: "设置",
} satisfies Record<Page, string>;

const tabs: Partial<Record<Page, string[]>> = {
  workdesk: ["overview", "tasks", "activity", "learning", "resources"],
  hub: ["expert", "skill", "connector"],
  library: ["data", "knowledge"],
};

const aliases: Record<string, [Page, string]> = {
  tasks: ["workdesk", "tasks"],
  overview: ["workdesk", "overview"],
  workflows: ["workdesk", "learning"],
  agents: ["hub", "expert"],
  knowledge: ["library", "knowledge"],
  data: ["library", "data"],
};

export function readRoute(
  address: string,
  requester = false,
  preferredProject = "",
): Route {
  const { pathname, searchParams: q } = new URL(address, "http://localhost");
  const project = q.get("project") || preferredProject;
  const raw =
    q.get("view") ||
    (pathname.replace(/\/$/, "") === "/manage" ? "workdesk" : "intake");
  const alias = Object.hasOwn(aliases, raw) ? aliases[raw] : undefined;
  const page: Page =
    requester || q.has("task_case")
      ? "intake"
      : (alias?.[0] ??
        (Object.hasOwn(pageNames, raw) ? (raw as Page) : "intake"));
  const tab = alias?.[1] ?? q.get("tab") ?? "";
  const route: Route = { page, project };
  if (tabs[page]) route.tab = tabs[page].includes(tab) ? tab : tabs[page][0];
  if (page === "intake" && q.get("task_case"))
    route.taskCase = q.get("task_case")!;
  if (page === "workdesk" && q.get("task")) {
    route.tab = "tasks";
    route.task = q.get("task")!;
  }
  if (page === "library" && q.get("asset")) route.asset = q.get("asset")!;
  if (page === "hub" && q.get("connector"))
    route.connector = q.get("connector")!;
  return route;
}

export function addressFor(route: Route) {
  const params = new URLSearchParams();
  if (route.page !== "intake") params.set("view", route.page);
  if (
    route.tab &&
    tabs[route.page]?.includes(route.tab) &&
    route.tab !== tabs[route.page]?.[0]
  )
    params.set("tab", route.tab);
  if (route.project) params.set("project", route.project);
  if (route.taskCase && route.page === "intake")
    params.set("task_case", route.taskCase);
  if (route.task && route.page === "workdesk") params.set("task", route.task);
  if (route.asset && route.page === "library") params.set("asset", route.asset);
  if (route.connector && route.page === "hub")
    params.set("connector", route.connector);
  return (
    (route.page === "intake" ? "/" : "/manage") +
    (params.size ? "?" + params : "")
  );
}
