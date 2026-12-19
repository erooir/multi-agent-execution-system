import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Plus, Sparkles, X } from "lucide-react";
import { api, post } from "./api";
import { statusNames, taskTypes } from "./domain";
import type { Item, Mutation, Notify } from "./types";
import type { HubKind } from "./navigation";
import CapabilityPages, { SkillImport } from "./CapabilityPages";
import { isRestrictedAgent, candidateStatusLabels } from "./agentScopeModel";
import { stageNames } from "./agentPreviewModel";
import { businessLabel, businessLabels, caseBusiness } from "./agentBusiness";
import { mcpConnectorId } from "./toolCatalogModel";
import ExpertInterview from "./ExpertInterview";
import ToolCatalog from "./ToolCatalog";
import { ErrorLine, Field, FormModal, Modal } from "./ui";
import { AgentForm, WorkflowForm } from "./Forms";
import HubIcon, { iconHue, type HubIconKind } from "./HubIcons";

type HubItem = {
  id: string;
  name: string;
  techId?: string;
  desc: string;
  tags: string[];
  meta: string;
  group: string;
  bucket: "primary" | "secondary";
  extra?: Item;
};
const TAB_META: Record<
  HubKind,
  { primary: string; secondary: string; bucket: string }
> = {
  expert: { primary: "智能体", secondary: "工作流", bucket: "工作流" },
  skill: { primary: "工具", secondary: "文档技能包", bucket: "技能包" },
  connector: { primary: "连接器", secondary: "", bucket: "" },
};

const FIELD_LABELS: Record<string, string> = {
  general: "通用",
  specialized: "场景专用",
  atomic: "单智能体",
  composite: "协作编排",
  tool: "工具",
  tools: "工具",
  mcp: "MCP",
  skill: "技能包",
  text: "文本",
  structured: "结构化",
  image: "图像",
  audio: "音频",
  video: "视频",
  stdio: "本地进程",
  builtin: "内置",
  http: "HTTP",
  local: "本地",
  cloud: "云端",
};
function itemIconKind(
  item: HubItem,
  kind: HubKind,
  category: string,
): HubIconKind {
  if (kind === "expert") return category === "workflow" ? "flow" : "agent";
  if (kind === "skill") return item.bucket === "secondary" ? "skill" : "tool";
  return "mcp";
}
const pretty = (value: string) =>
  taskTypes[value] || FIELD_LABELS[value] || value;
const businessGroups: readonly string[] = Object.values(businessLabels);

export default function HubCenter({
  kind,
  projectId,
  agents,
  capabilities,
  workflows = [],
  isAdmin = false,
  canEdit = false,
  mutate,
  onAgent,
  offline = false,
  query = "",
  onOpenFullPage,
  onWorkflow,
  onCreated,
  notify,
}: {
  kind: HubKind;
  projectId: string;
  agents: Item[];
  capabilities: Item[];
  workflows?: Item[];
  isAdmin?: boolean;
  canEdit?: boolean;
  mutate: Mutation;
  onAgent: (id: string, toolId?: string) => void;
  offline?: boolean;
  query?: string;
  onOpenFullPage?: (page: "tools" | "capabilities") => void;
  onWorkflow: (id: string) => void;
  onCreated?: () => void;
  notify: Notify;
}) {
  const [catalog, setCatalog] = useState<{
    tools: Item[];
    skills: Item[];
  }>({ tools: [], skills: [] });
  const [connectors, setConnectors] = useState<Item[]>([]);
  const [connectorError, setConnectorError] = useState("");
  const [category, setCategory] = useState<"all" | "secondary" | "workflow">(
    "all",
  );
  const [filterGroup, setFilterGroup] = useState("全部");
  const [groupBy, setGroupBy] = useState("business");
  const [purpose, setPurpose] = useState("all");
  const [structure, setStructure] = useState("all");
  const [status, setStatus] = useState("all");
  const [stage, setStage] = useState("all");
  const [strategy, setStrategy] = useState("all");
  const [selected, setSelected] = useState<HubItem | null>(null);
  const [managingConnector, setManagingConnector] = useState(false);
  const [connectorTool, setConnectorTool] = useState<Item | null>(null);
  const [catalogTick, setCatalogTick] = useState(0);
  const [creating, setCreating] = useState(false);
  const [interviewOpen, setInterviewOpen] = useState(false);
  const [dataServiceOpen, setDataServiceOpen] = useState(false);
  const [dataService, setDataService] = useState({
    name: "",
    base_url: "",
    description: "",
    automatic_intake: false,
    allow_public_results: false,
  });
  useEffect(() => {
    const controller = new AbortController();
    void api<Item>("/v2/capabilities", { signal: controller.signal })
      .then((value) =>
        setCatalog({
          tools: Array.isArray(value.tools) ? value.tools : [],
          skills: Array.isArray(value.skills) ? value.skills : [],
        }),
      )
      .catch((e) => {
        if (!controller.signal.aborted) notify(e.message, true);
      });
    return () => controller.abort();
  }, [catalogTick, notify]);

  useEffect(() => {
    if (kind !== "connector" || !projectId) return;
    const controller = new AbortController();
    setConnectorError("");
    api<Item[]>(
      "/v2/project-connectors?project_id=" + encodeURIComponent(projectId),
      { signal: controller.signal },
    )
      .then((rows) => {
        if (!controller.signal.aborted) setConnectors(rows);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setConnectorError(error.message);
      });
    return () => controller.abort();
  }, [kind, projectId, catalogTick]);

  function switchCategory(next: "all" | "secondary" | "workflow") {
    setSelected(null);
    setCategory(next);
    setFilterGroup("全部");
  }

  const scoped = useMemo(
    () =>
      agents.filter((a) => a.status !== "destroyed" && !isRestrictedAgent(a)),
    [agents],
  );
  const { items } = useMemo(() => {
    if (kind === "expert" && category === "workflow") {
      return {
        items: workflows.map((w): HubItem => ({
          id: String(w.id),
          name: String(w.name || w.id),
          desc: String(w.description || ""),
          tags: [
            pretty(String(w.task_type || "")),
            `${(w.nodes || []).length} 个节点`,
          ],
          meta: w.has_draft
            ? "有修改待发布"
            : statusNames[String(w.status)] || String(w.status || ""),
          group: "工作流",
          bucket: "primary" as const,
          extra: w,
        })),
      };
    }
    if (kind === "expert") {
      return {
        items: scoped.map((a): HubItem => ({
          id: String(a.id),
          name: String(a.name || a.id),
          techId: caseBusiness(a)?.caseId,
          desc: String(a.description || a.purpose || ""),
          tags: [
            a.has_draft ? "有修改待发布" : "",
            candidateStatusLabels[a.candidate_status] ||
              a.candidate_status ||
              "",
            String(a.structure || ""),
            String(a.purpose || ""),
            ...(Array.isArray(a.capabilities)
              ? a.capabilities.slice(0, 1).map(String)
              : []),
          ]
            .filter(Boolean)
            .map(pretty),
          meta: statusNames[String(a.status)] || String(a.status || ""),
          group: businessLabel(a),
          bucket: "primary" as const,
          extra: a,
        })),
      };
    }
    if (kind === "skill") {
      const tools = catalog.tools.filter((tool) => !mcpConnectorId(tool));
      return {
        items: [
          ...tools.map((t): HubItem => ({
            id: String(t.id),
            name: String(t.label || t.name || t.id),
            techId: String(t.name || t.id),
            desc: String(
              t.description || pretty(String(t.adapter || t.kind || "")),
            ),
            tags: [String(t.kind || ""), t.read_only ? "只读" : "可写"]
              .filter(Boolean)
              .map(pretty),
            meta: t.external ? "外部工具" : "本地工具",
            group: pretty(String(t.kind || "工具")),
            bucket: "primary" as const,
            extra: t,
          })),
          ...catalog.skills.map((s): HubItem => ({
            id: String(s.id),
            name: String(s.name || s.id),
            techId: String(s.id),
            desc: String(s.description || ""),
            tags: [
              "文档技能包",
              ...(Array.isArray(s.required_tools)
                ? s.required_tools.slice(0, 1).map(String).map(pretty)
                : []),
            ],
            meta: `v${s.version ?? 1}`,
            group: "文档技能包",
            bucket: "secondary" as const,
            extra: s,
          })),
        ],
      };
    }
    return {
      items: connectors.map((m): HubItem => ({
        id: String(m.id),
        name: String(m.label || m.name || m.id),
        techId: String(m.id),
        desc: String(
          m.description ||
            (m.builtin ? "对项目授权的表格执行筛选、去重和统计。" : ""),
        ),
        tags: [
          m.kind === "mcp" ? "MCP" : "上游数据",
          pretty(String(m.transport || "")),
        ].filter(Boolean),
        meta: statusNames[m.status] || m.status,
        group: "连接器",
        bucket: "primary" as const,
        extra: m,
      })),
    };
  }, [kind, scoped, workflows, catalog, connectors, category]);

  const connectorLink = useRef(
    new URLSearchParams(window.location.search).get("connector"),
  );
  useEffect(() => {
    if (kind !== "connector" || !connectorLink.current) return;
    const found = items.find((item) => item.id === connectorLink.current);
    if (found) {
      setSelected(found);
      connectorLink.current = null;
    }
  }, [kind, items]);

  const isWorkflow = kind === "expert" && category === "workflow";
  const isAgentList = kind === "expert" && !isWorkflow;
  const filterGroups = useMemo(() => {
    if (kind !== "expert") return [];
    if (isAgentList) return ["全部", ...businessGroups];
    const values = items.map((item) =>
      (item.extra?.nodes || []).length > 1 ? "多节点流程" : "单节点流程",
    );
    return ["全部", ...new Set(values)];
  }, [kind, isAgentList, items]);

  function inFilterGroup(item: HubItem) {
    if (filterGroup === "全部") return true;
    if (isWorkflow) {
      return (
        ((item.extra?.nodes || []).length > 1 ? "多节点流程" : "单节点流程") ===
        filterGroup
      );
    }
    return item.group === filterGroup;
  }

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const rows = items.filter((item) => {
      const a = item.extra || {};
      if (isAgentList) {
        const matchesAgent =
          (purpose === "all" || a.purpose === purpose) &&
          (structure === "all" || a.structure === structure) &&
          (status === "all" || a.status === status) &&
          (stage === "all" || (a.case_role || "other") === stage) &&
          (strategy === "all" ||
            (strategy === "dual"
              ? a.executor_bindings?.local && a.executor_bindings?.cloud
              : (a.execution_strategy || "fixed") === strategy));
        if (!matchesAgent) return false;
      }
      return (
        (category === "workflow" ||
          item.bucket ===
            (category === "secondary" ? "secondary" : "primary")) &&
        inFilterGroup(item) &&
        (!q ||
          [
            item.name,
            item.desc,
            item.techId || "",
            isAgentList ? item.group : "",
            ...item.tags,
          ].some((v) => v.toLowerCase().includes(q)))
      );
    });
    return rows;
  }, [
    items,
    query,
    isAgentList,
    category,
    filterGroup,
    purpose,
    structure,
    status,
    stage,
    strategy,
  ]);

  const meta = TAB_META[kind];
  const hasFilters =
    filterGroup !== "全部" ||
    [purpose, structure, status, stage, strategy].some((v) => v !== "all");
  function clearFilters() {
    setFilterGroup("全部");
    setPurpose("all");
    setStructure("all");
    setStatus("all");
    setStage("all");
    setStrategy("all");
  }
  const cardGroups = new Map<string, { item: HubItem; hue: number }[]>();
  visible.forEach((item) => {
    const agent = item.extra || {};
    const group = !isAgentList
      ? ""
      : groupBy === "business"
        ? item.group
        : pretty(agent.structure || "未分类");
    const cards = cardGroups.get(group) || [];
    cards.push({ item, hue: iconHue(item.id) });
    cardGroups.set(group, cards);
  });
  const orderedGroups = [...cardGroups];
  if (isAgentList && groupBy === "business") {
    orderedGroups.sort(
      ([a], [b]) => businessGroups.indexOf(a) - businessGroups.indexOf(b),
    );
  }
  const addLabel = isWorkflow
    ? "新建流程"
    : kind === "expert"
      ? "新建智能体"
      : kind === "skill"
        ? "导入技能包"
        : "登记 MCP 服务";
  function closeConnectorManager() {
    setManagingConnector(false);
    setCatalogTick((tick) => tick + 1);
  }
  const openDetail = (item: HubItem) => {
    if (isWorkflow) onWorkflow(item.id);
    else if (isAgentList) onAgent(item.id);
    else setSelected(item);
  };
  const refreshCatalog = () => setCatalogTick((n) => n + 1);
  const closeCreate = () => setCreating(false);
  return (
    <div className="hub-center">
      {connectorError && <ErrorLine>{connectorError}</ErrorLine>}
      <div className="hub-section-head">
        {meta.secondary ? (
          <div className="hub-section-tabs">
            <button
              className={category === "all" ? "is-active" : ""}
              onClick={() => switchCategory("all")}
            >
              {meta.primary}
            </button>
            <button
              className={
                category === "workflow" || category === "secondary"
                  ? "is-active"
                  : ""
              }
              onClick={() =>
                switchCategory(kind === "expert" ? "workflow" : "secondary")
              }
            >
              {meta.secondary}
            </button>
          </div>
        ) : (
          <div className="hub-section-tabs">
            <button className="is-active">{meta.primary}</button>
          </div>
        )}
        <div className="hub-head-actions">
          {kind === "skill" && (
            <button
              className="hub-manage"
              onClick={() => onOpenFullPage?.("tools")}
            >
              工具箱
            </button>
          )}
          {kind === "skill" && canEdit && (
            <button
              className="hub-interview"
              onClick={() => onOpenFullPage?.("capabilities")}
            >
              扩展管理
            </button>
          )}
          {isAgentList && canEdit && (
            <button
              className="hub-interview"
              onClick={() => setInterviewOpen(true)}
            >
              <Sparkles size={14} />
              对话创建
            </button>
          )}
          {kind === "connector" && isAdmin && !!projectId && (
            <button
              className="hub-add"
              onClick={() => setDataServiceOpen(true)}
            >
              接入数据服务
            </button>
          )}
          {(kind === "connector" ? isAdmin : canEdit) && (
            <button className="hub-add" onClick={() => setCreating(true)}>
              <Plus size={14} />
              {addLabel}
            </button>
          )}
        </div>
      </div>

      {kind === "expert" && filterGroups.length > 1 && (
        <div className="hub-filter-row">
          <div className="hub-filter-scroll">
            {filterGroups.map((name) => (
              <button
                key={name}
                className={filterGroup === name ? "is-active" : ""}
                aria-pressed={filterGroup === name}
                onClick={() => setFilterGroup(name)}
              >
                {name}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="hub-list-rule" />

      {isAgentList && (
        <details className="hub-agent-filters">
          <summary>
            筛选智能体 · {visible.length} / {scoped.length}
          </summary>
          <div className="toolbar registry-filters">
            <select
              value={groupBy}
              aria-label="智能体分组"
              onChange={(e) => setGroupBy(e.target.value)}
            >
              <option value="business">按业务方向</option>
              <option value="structure">按智能体类型</option>
            </select>
            <select
              aria-label="发布状态"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
            >
              <option value="all">全部状态</option>
              <option value="published">已发布</option>
              <option value="draft">草稿</option>
              <option value="disabled">已停用</option>
              <option value="retired">已退役</option>
            </select>
            <select
              aria-label="执行方式筛选"
              value={strategy}
              onChange={(e) => setStrategy(e.target.value)}
            >
              <option value="all">全部执行方式</option>
              <option value="fixed">固定流程执行</option>
              <option value="tool_agent">
                模型调用 · 工具循环（含双模式）
              </option>
              <option value="dual">本地处理 / 模型调用双模式用例</option>
            </select>
            <select
              aria-label="用例岗位分工"
              value={stage}
              onChange={(e) => setStage(e.target.value)}
            >
              <option value="all">全部用例岗位</option>
              {Object.entries(stageNames).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
            <select
              aria-label="用途分类"
              value={purpose}
              onChange={(e) => setPurpose(e.target.value)}
            >
              <option value="all">全部用途</option>
              <option value="general">通用智能体</option>
              <option value="specialized">任务专用智能体</option>
            </select>
            <select
              aria-label="结构分类"
              value={structure}
              onChange={(e) => setStructure(e.target.value)}
            >
              <option value="all">全部结构</option>
              <option value="atomic">单智能体</option>
              <option value="composite">复合智能体</option>
            </select>
            <span className="muted" aria-live="polite">
              显示 {visible.length} / {scoped.length}
            </span>
            {hasFilters && (
              <button className="text-button" onClick={clearFilters}>
                清除筛选
              </button>
            )}
          </div>
        </details>
      )}
      {cardGroups.size ? (
        orderedGroups.map(([group, cards]) => (
          <section
            key={group}
            className={isAgentList ? "expert-group" : undefined}
          >
            {isAgentList && (
              <h3>
                {group} <small>({cards.length})</small>
              </h3>
            )}
            <div className="hub-card-grid">
              {cards.map(({ item, hue }) => (
                <button
                  key={item.id}
                  className="hub-card"
                  onClick={() => openDetail(item)}
                >
                  <HubIcon
                    kind={itemIconKind(item, kind, category)}
                    hue={hue}
                    size={48}
                  />
                  <span className="hub-card-body">
                    <strong>{item.name}</strong>
                    <span className="hub-card-desc">{item.desc || "—"}</span>
                    <span className="hub-card-tags">
                      {isAgentList && (
                        <small>
                          {item.techId
                            ? `${item.techId} · ${item.group}`
                            : item.group}
                        </small>
                      )}
                      {item.tags.slice(0, isAgentList ? 2 : 3).map((tag) => (
                        <small key={tag}>{tag}</small>
                      ))}
                    </span>
                    <span className="hub-card-foot">
                      <span>{item.meta || "—"}</span>
                      <span className="hub-card-open">
                        查看 <ArrowRight size={12} />
                      </span>
                    </span>
                  </span>
                </button>
              ))}
            </div>
          </section>
        ))
      ) : kind !== "connector" || query ? (
        <div className="hub-empty">没有匹配的条目，换个关键词或分类试试。</div>
      ) : null}

      {selected && (
        <>
          {kind === "skill" && (
            <div className="hub-native-tool">
              <div
                className="hub-native-backdrop"
                onClick={() => setSelected(null)}
                role="presentation"
              />
              <button
                className="hub-native-close"
                aria-label="关闭详情"
                onClick={() => setSelected(null)}
              >
                <X size={15} />
                关闭详情
              </button>
              <ToolCatalog
                key={selected.id}
                projectId={projectId}
                agents={agents}
                canEdit={canEdit}
                onAgent={onAgent}
                initialId={selected.id}
                initialKind={
                  selected.bucket === "secondary" ? "skills" : "tools"
                }
              />
            </div>
          )}
          {kind === "connector" && (
            <ConnectorDetail
              item={items.find((item) => item.id === selected.id) || selected}
              tools={catalog.tools.filter(
                (tool) => mcpConnectorId(tool) === selected.id,
              )}
              onManage={
                isAdmin &&
                selected.extra?.kind === "mcp" &&
                !selected.extra.builtin
                  ? () => setManagingConnector(true)
                  : undefined
              }
              onTool={setConnectorTool}
              onClose={() => setSelected(null)}
            />
          )}
        </>
      )}

      {selected && connectorTool && (
        <Modal
          wide
          title={
            connectorTool.remote_name ||
            connectorTool.label ||
            connectorTool.name
          }
          onClose={() => setConnectorTool(null)}
        >
          <div className="modal-body">
            <ToolCatalog
              projectId={projectId}
              connectorId={selected.id}
              initialId={connectorTool.id}
              agents={agents}
              canEdit={canEdit}
              onAgent={onAgent}
            />
          </div>
          <div className="modal-foot">
            <button onClick={() => setConnectorTool(null)}>
              返回连接器详情
            </button>
          </div>
        </Modal>
      )}

      {selected && managingConnector && (
        <Modal
          wide
          title={`管理连接器 · ${selected.name}`}
          onClose={closeConnectorManager}
        >
          <div className="modal-body">
            <CapabilityPages
              connectorId={selected.id}
              canEdit={canEdit}
              isAdmin={isAdmin}
              mutate={mutate}
              notify={notify}
            />
          </div>
          <div className="modal-foot">
            <button onClick={closeConnectorManager}>返回连接器详情</button>
          </div>
        </Modal>
      )}

      {interviewOpen && isAgentList && canEdit && (
        <ExpertInterview
          onClose={() => setInterviewOpen(false)}
          onSaved={(agent) => {
            setInterviewOpen(false);
            onCreated?.();
            notify?.(`已创建 ${agent.name}`);
          }}
        />
      )}

      {dataServiceOpen && (
        <FormModal
          title="接入上游数据服务"
          onClose={() => setDataServiceOpen(false)}
          onSubmit={async () => {
            await post("/v2/connectors", {
              ...dataService,
              project_id: projectId,
              kind: "http_knowledge",
            });
            setCatalogTick((tick) => tick + 1);
            onCreated?.();
            notify?.("数据服务已登记");
            setDataService({
              name: "",
              base_url: "",
              description: "",
              automatic_intake: false,
              allow_public_results: false,
            });
          }}
        >
          <Field label="服务名称">
            <input
              required
              value={dataService.name}
              onChange={(e) =>
                setDataService({ ...dataService, name: e.target.value })
              }
            />
          </Field>
          <Field label="服务地址">
            <input
              required
              type="url"
              value={dataService.base_url}
              onChange={(e) =>
                setDataService({ ...dataService, base_url: e.target.value })
              }
            />
          </Field>
          <Field label="说明">
            <input
              value={dataService.description}
              onChange={(e) =>
                setDataService({ ...dataService, description: e.target.value })
              }
            />
          </Field>
          <label>
            <input
              type="checkbox"
              checked={dataService.automatic_intake}
              onChange={(e) =>
                setDataService({
                  ...dataService,
                  automatic_intake: e.target.checked,
                })
              }
            />
            允许任务自动检索
          </label>
          <label>
            <input
              type="checkbox"
              checked={dataService.allow_public_results}
              onChange={(e) =>
                setDataService({
                  ...dataService,
                  allow_public_results: e.target.checked,
                })
              }
            />
            接受服务声明的公开分类
          </label>
        </FormModal>
      )}

      {creating && isWorkflow && (
        <WorkflowForm agents={agents} mutate={mutate} onClose={closeCreate} />
      )}
      {creating && isAgentList && (
        <AgentForm
          agents={agents}
          capabilities={capabilities}
          offline={offline}
          mutate={mutate}
          onClose={closeCreate}
        />
      )}
      {creating && kind === "skill" && (
        <SkillImport
          mutate={mutate}
          onClose={closeCreate}
          reload={refreshCatalog}
        />
      )}
      {creating && kind === "connector" && isAdmin && (
        <RegisterMcp
          mutate={mutate}
          onClose={closeCreate}
          reload={refreshCatalog}
        />
      )}
    </div>
  );
}

function RegisterMcp({
  mutate,
  onClose,
  reload,
}: {
  mutate: Mutation;
  onClose: () => void;
  reload: () => void;
}) {
  const [transport, setTransport] = useState("streamable_http");
  return (
    <FormModal
      title="登记 MCP 服务"
      submit="登记服务"
      onClose={onClose}
      onSubmit={async (form) => {
        const values = Object.fromEntries(new FormData(form));
        await mutate(
          () =>
            post("/v2/capability-definitions/mcp", {
              url: "",
              launcher_id: "",
              ...values,
              transport,
              secret_ref: values.secret_ref || null,
            }),
          "服务已登记。请先检测并发布，再分配给智能体。",
        );
        reload();
      }}
    >
      <div className="form-grid">
        <Field label="名称">
          <input
            required
            name="name"
            autoFocus
            placeholder="例如，公开数据查询"
          />
        </Field>
        <Field label="说明（可选）">
          <input name="description" />
        </Field>
        <Field label="连接方式">
          <select
            value={transport}
            onChange={(e) => setTransport(e.target.value)}
          >
            <option value="streamable_http">网络服务（Streamable HTTP）</option>
            <option value="stdio">管理员已安装的本地程序（stdio）</option>
          </select>
        </Field>
        {transport === "stdio" ? (
          <Field label="已登记的程序编号">
            <input key="launcher" required name="launcher_id" />
          </Field>
        ) : (
          <Field label="服务地址">
            <input key="url" required type="url" name="url" />
          </Field>
        )}
        <Field
          label="凭据名称（可选）"
          hint="填写服务端已配置的名称，请勿粘贴密钥。"
        >
          <input name="secret_ref" />
        </Field>
      </div>
    </FormModal>
  );
}

function ConnectorDetail({
  item,
  tools,
  onClose,
  onManage,
  onTool,
}: {
  item: HubItem;
  tools: Item[];
  onClose: () => void;
  onManage?: () => void;
  onTool: (tool: Item) => void;
}) {
  const raw = item.extra || {};
  const fields = [
    ["连接器标识", item.id],
    ["状态", statusNames[raw.status] || raw.status],
    ["传输方式", raw.transport],
    ["版本", raw.current_version ? `v${raw.current_version}` : null],
    ["来源", raw.builtin ? "平台内置" : "系统接入"],
    [
      "自动接入",
      raw.kind === "http_knowledge"
        ? raw.automatic_intake
          ? "已启用"
          : "未启用"
        : null,
    ],
  ].filter(([, value]) => value);
  return (
    <Modal wide title={item.name} onClose={onClose}>
      <div className="modal-body hub-detail-body">
        {item.desc && <p className="hub-detail-lead">{item.desc}</p>}
        <div className="hub-detail-grid">
          {fields.map(([label, value]) => (
            <div key={label}>
              <span>{label}</span>
              <strong>{value}</strong>
            </div>
          ))}
        </div>
        {tools.length > 0 && (
          <section className="hub-connector-tools">
            <h3>连接器提供的工具</h3>
            {tools.map((tool) => (
              <article className="record" key={tool.id}>
                <div className="row-between">
                  <strong>{tool.remote_name || tool.label || tool.name}</strong>
                  <button className="link-button" onClick={() => onTool(tool)}>
                    查看工具详情
                  </button>
                </div>
                {tool.description && <p>{tool.description}</p>}
              </article>
            ))}
          </section>
        )}
      </div>
      <div className="modal-foot">
        <button onClick={onClose}>关闭</button>
        {onManage && (
          <button className="primary" onClick={onManage}>
            管理连接器
          </button>
        )}
      </div>
    </Modal>
  );
}
