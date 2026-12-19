import { useEffect, useRef, useState } from "react";
import { api, post, put, idPath } from "./api";
import {
  modeName,
  parseObject,
  randomId,
  splitList,
  taskTypes,
} from "./domain";
import type { Item, Mutation } from "./types";
import type { components } from "./generated/api";
import { Field, FormModal, Modal, HelpNote, WorkspaceFiles } from "./ui";
import { businessKey, businessLabels, caseBusiness } from "./agentBusiness";
import { scenarioStatus } from "./taskCases";
import ToolParameters from "./ToolParameters";
import WorkflowBuilder from "./WorkflowBuilder";
import { agentGrants, maxToolRefs, maxSkillRefs } from "./toolCatalogModel";
import { workflowIssues } from "./workflowEditorModel";
const modalities: Record<string, string> = {
  text: "文本",
  structured: "表格和数据",
  image: "图像",
  audio: "音频",
  video: "视频",
};
type Common = { onClose: () => void; mutate: Mutation };
export function AgentForm({
  item,
  agents,
  capabilities,
  offline = false,
  onClose,
  mutate,
}: Common & {
  item?: Item;
  agents: Item[];
  capabilities: Item[];
  offline?: boolean;
}) {
  const [form, setForm] = useState<Item>({
    name: "",
    description: "",
    purpose: "general",
    structure: "atomic",
    capabilities: ["text_analysis"],
    modalities: ["text", "structured"],
    tool_ids: capabilities
      .filter((c) => c.id === "text_analysis" && c.tool_id)
      .map((c) => c.tool_id),
    instructions: "",
    model_policy: offline ? "local" : "cloud",
    execution_strategy: "fixed",
    tool_refs: [],
    skill_refs: [],
    members: [],
    ...item,
  });
  const [business, setBusiness] = useState<string>(() =>
    businessKey(item || {}),
  );
  const linkedBusiness = item && caseBusiness(item);
  const [reason, setReason] = useState<string>(
    item?.management_profile?.reason || "",
  );
  const [extensions, setExtensions] = useState<Item>({ tools: [], skills: [] });
  const [extensionError, setExtensionError] = useState("");
  const [reload, setReload] = useState(0);
  const [cleared, setCleared] = useState(false);
  const [toolSearch, setToolSearch] = useState("");
  const selectingModelTools =
    form.execution_strategy === "tool_agent" || form.structure === "composite";
  const choices = capabilities.filter(
    (c) =>
      c.available &&
      c.tool_id &&
      !["case_analysis", "autonomous_analysis"].includes(c.id),
  );
  const usesTools = form.execution_strategy === "tool_agent";
  const allowed = usesTools
    ? choices.filter((c) => ["source_summary", "text_analysis"].includes(c.id))
    : choices;
  const canUseCloud = allowed.some(
    (c) => form.capabilities.includes(c.id) && c.modes.includes("cloud"),
  );
  const canUseLocal = allowed.every(
    (c) => !form.capabilities.includes(c.id) || c.modes.includes("local"),
  );
  function chooseCapabilities(
    ids: string[],
    strategy = form.execution_strategy,
    structure = form.structure,
  ) {
    const selected = choices.filter((c) => ids.includes(c.id));
    const model = selected.some((c) => c.modes.includes("cloud"));
    const local = selected.every((c) => c.modes.includes("local"));
    const leaveTools =
      selectingModelTools &&
      strategy !== "tool_agent" &&
      structure === "atomic";
    if (leaveTools && (form.skill_refs.length || form.tool_refs.length))
      setCleared(true);
    if (!leaveTools) setCleared(false);
    setForm({
      ...form,
      capabilities: ids,
      execution_strategy: strategy,
      structure,
      ...(leaveTools ? { skill_refs: [], tool_refs: [] } : {}),
      tool_ids: [...new Set(selected.map((c) => c.tool_id))],
      modalities: [...new Set(selected.flatMap((c) => c.modalities))],
      model_policy:
        strategy === "tool_agent" || (model && (!offline || !local))
          ? "cloud"
          : "local",
    });
  }
  const toolsInScope = extensions.tools.filter(
    (tool: Item) =>
      selectingModelTools ||
      tool.local_preview ||
      form.tool_refs.some((ref: Item) => ref.tool_id === tool.id),
  );
  const matchingTools = toolsInScope.filter((t: Item) =>
    [t.id, t.label, t.name]
      .join(" ")
      .toLowerCase()
      .includes(toolSearch.trim().toLowerCase()),
  );
  const {
    stale,
    missing: missingTools,
    required: requiredTools,
  } = agentGrants(form, extensions);
  useEffect(() => {
    const controller = new AbortController();
    setExtensionError("");
    api("/v2/capabilities", {
      signal: controller.signal,
    })
      .then(setExtensions)
      .catch((error) => {
        if (error.name !== "AbortError") setExtensionError(error.message);
      });
    return () => controller.abort();
  }, [reload]);
  const update = (key: string, value: any) =>
    setForm({ ...form, [key]: value });
  const [parameters, setParameters] = useState(
    JSON.stringify(item?.parameters || {}, null, 2),
  );
  return (
    <FormModal
      wide
      title={item ? "编辑智能体定义" : "新建智能体"}
      onClose={onClose}
      submit="保存定义"
      onSubmit={() => {
        if (!form.capabilities.length) throw Error("请选择至少一项工作。");
        if (stale.length)
          throw Error(extensionError || "请先更新或移除不可用的工具和技能。");
        if (missingTools.length)
          throw Error("请先为选中的技能授权" + missingTools.join("、") + "。");
        if (form.structure === "composite" && !form.members.length)
          throw Error("请在下方选择至少一个协作成员。");
        if (form.execution_strategy === "tool_agent" && !form.tool_refs.length)
          throw Error("请至少选择一个模型可以使用的工具。");
        const body = {
          management_profile: {
            business,
            reason: reason.trim() || "手动配置",
            creation_method:
              item?.management_profile?.creation_method || "manual",
          },
          ...Object.fromEntries(
            [
              "name",
              "description",
              "purpose",
              "structure",
              "capabilities",
              "modalities",
              "instructions",
              "model_policy",
              "execution_strategy",
              "tool_refs",
              "skill_refs",
            ].map((k) => [k, form[k]]),
          ),
          tool_ids: form.tool_ids.filter(Boolean),
          members: form.structure === "composite" ? form.members : [],
          parameters: parseObject(parameters, "工具参数"),
        };
        return mutate(
          () =>
            item
              ? put(idPath("agents", item.id), body)
              : post("/v2/agents", body),
          "智能体定义已保存",
        );
      }}
    >
      <div className="form-grid">
        <Field label="名称">
          <input
            required
            autoFocus
            maxLength={100}
            value={form.name}
            onChange={(e) => update("name", e.target.value)}
            placeholder="例如，月报核对助手"
          />
        </Field>
        <Field label="业务方向">
          <select
            value={business}
            disabled={!!linkedBusiness}
            onChange={(e) => setBusiness(e.target.value)}
          >
            {Object.entries(businessLabels).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="职责说明">
        <textarea
          value={form.description}
          maxLength={2000}
          onChange={(e) => update("description", e.target.value)}
          placeholder="说明适用的任务，让其他人知道什么时候使用这个智能体。"
        />
      </Field>
      <div className="form-grid">
        <Field
          label="运行方式"
          hint={
            usesTools
              ? "模型会根据任务选择下方授权的工具。"
              : "按已选步骤执行，支持模型分析或本机处理。"
          }
        >
          <select
            value={form.execution_strategy}
            onChange={(e) => {
              const strategy = e.target.value;
              const ids =
                strategy === "tool_agent"
                  ? form.capabilities.filter((id: string) =>
                      ["text_analysis", "source_summary"].includes(id),
                    )
                  : form.capabilities;
              chooseCapabilities(
                ids.length ? ids : ["text_analysis"],
                strategy,
              );
            }}
          >
            <option value="fixed">按固定步骤执行</option>
            <option value="tool_agent" disabled={!extensions.tools.length}>
              由模型选择工具
            </option>
          </select>
        </Field>
        <Field label="协作方式">
          <select
            value={form.structure}
            onChange={(e) =>
              chooseCapabilities(
                form.capabilities,
                form.execution_strategy,
                e.target.value,
              )
            }
          >
            <option value="atomic">独立处理</option>
            <option value="composite">组合多个智能体</option>
          </select>
        </Field>
      </div>
      <fieldset className="capability-picker">
        <legend>可以完成哪些工作</legend>
        <div className="check-grid">
          {allowed.map((c) => (
            <label className="check" key={c.id}>
              <input
                type="checkbox"
                checked={form.capabilities.includes(c.id)}
                onChange={(e) =>
                  chooseCapabilities(
                    e.target.checked
                      ? [...form.capabilities, c.id]
                      : form.capabilities.filter((id: string) => id !== c.id),
                  )
                }
              />
              {taskTypes[c.id] || c.name}
            </label>
          ))}
        </div>
        <small>
          {form.capabilities.length
            ? "自动匹配处理工具，可接收" +
              form.modalities
                .map((id: string) => modalities[id] || id)
                .join("、") +
              "。"
            : "请至少选择一项工作。"}
        </small>
      </fieldset>
      <details className="taskcase-settings">
        <summary>使用范围与处理设置 · {modeName(form.model_policy)}</summary>
        <div className="form-grid">
          <Field label="处理方式">
            <select
              value={form.model_policy}
              disabled={usesTools}
              onChange={(e) => update("model_policy", e.target.value)}
            >
              <option value="cloud" disabled={!canUseCloud}>
                模型调用
              </option>
              <option value="local" disabled={!canUseLocal}>
                仅本机处理
              </option>
            </select>
          </Field>
          <Field label="适用范围">
            <select
              value={form.purpose}
              onChange={(e) => update("purpose", e.target.value)}
            >
              <option value="general">通用</option>
              <option value="specialized">专业用途</option>
            </select>
          </Field>
          <Field label="分类说明（可选）">
            <input
              value={reason}
              maxLength={500}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
        </div>
      </details>
      <Field label="执行指令">
        <textarea
          rows={5}
          maxLength={8000}
          value={form.instructions}
          onChange={(e) => update("instructions", e.target.value)}
          placeholder="说明职责、输出约束与来源要求"
        />
      </Field>
      {extensionError && (
        <p className="warning" role="alert">
          工具目录暂时无法读取。{extensionError}{" "}
          <button type="button" onClick={() => setReload((v) => v + 1)}>
            重新获取目录
          </button>
        </p>
      )}
      {cleared && (
        <p className="note" role="status">
          已切换为独立执行固定步骤，已清除上一种方式的工具和技能授权。可重新选择本机试用工具。
        </p>
      )}
      {!!extensions.tools.length &&
        stale.map(({ key, ref, name, replacement }) => (
          <div
            className="warning row-between"
            key={key + (ref.tool_id || ref.skill_id)}
          >
            <span>
              {name} 的原版本 {ref.version} 已不可用。
            </span>
            {replacement && (
              <button
                type="button"
                onClick={() =>
                  update(
                    key,
                    form[key].map((v: Item) => (v === ref ? replacement : v)),
                  )
                }
              >
                改用版本 {replacement.version}
              </button>
            )}
            <button
              type="button"
              onClick={() =>
                update(
                  key,
                  form[key].filter((v: Item) => v !== ref),
                )
              }
            >
              移除此项
            </button>
          </div>
        ))}
      {form.execution_strategy === "tool_agent" && offline && (
        <p className="note">
          当前部署关闭云模型。定义可保存，云端工具循环需要联网网关。
        </p>
      )}
      <details
        className="taskcase-settings"
        open={selectingModelTools || undefined}
      >
        <summary>
          扩展工具与技能 · 已选 {form.tool_refs.length} 个工具，
          {form.skill_refs.length} 个技能
        </summary>
        <fieldset className="capability-picker agent-form-tools">
          <legend>允许使用的工具</legend>
          <HelpNote>
            {selectingModelTools
              ? "仅选中的工具进入模型或复合成员的权限范围。"
              : "固定流程执行智能体可以本地试用已授权工具。实际任务依照发布的执行流程使用工具。"}
            发布时锁定版本。已选 {form.tool_refs.length} / {maxToolRefs} 项。
          </HelpNote>
          <Field label="筛选可授权工具">
            <input
              type="search"
              value={toolSearch}
              onChange={(e) => setToolSearch(e.target.value)}
              placeholder="搜索工具名称或标识"
            />
          </Field>
          {matchingTools.map((tool: Item) => (
            <label className="check" key={tool.id}>
              <input
                type="checkbox"
                checked={form.tool_refs.some(
                  (ref: Item) => ref.tool_id === tool.id,
                )}
                disabled={
                  form.tool_refs.length >= maxToolRefs &&
                  !form.tool_refs.some((r: Item) => r.tool_id === tool.id)
                }
                onChange={(event) =>
                  update(
                    "tool_refs",
                    event.target.checked
                      ? [
                          ...form.tool_refs,
                          { tool_id: tool.id, version: tool.version },
                        ]
                      : form.tool_refs.filter(
                          (ref: Item) => ref.tool_id !== tool.id,
                        ),
                  )
                }
              />
              <span>
                {tool.label} · v{tool.version}
                <small className="tool-id">{tool.id}</small>
              </span>
            </label>
          ))}
          {!!toolsInScope.length && !matchingTools.length && (
            <p className="muted">没有匹配此关键词的可授权工具。</p>
          )}
        </fieldset>
        {(selectingModelTools || form.skill_refs.length > 0) && (
          <fieldset className="capability-picker">
            <legend>授权文档技能包</legend>
            {extensions.skills.map((skill: Item) => (
              <label className="check" key={skill.id}>
                <input
                  type="checkbox"
                  disabled={
                    form.skill_refs.length >= maxSkillRefs &&
                    !form.skill_refs.some(
                      (ref: Item) => ref.skill_id === skill.id,
                    )
                  }
                  checked={form.skill_refs.some(
                    (ref: Item) => ref.skill_id === skill.id,
                  )}
                  onChange={(event) =>
                    update(
                      "skill_refs",
                      event.target.checked
                        ? [
                            ...form.skill_refs,
                            {
                              skill_id: skill.id,
                              version: String(skill.version),
                            },
                          ]
                        : form.skill_refs.filter(
                            (ref: Item) => ref.skill_id !== skill.id,
                          ),
                    )
                  }
                />
                {skill.name} · {skill.version}
                <span className="muted">{skill.description}</span>
              </label>
            ))}
            <HelpNote>
              技能包提供说明和参考资料。若需要额外工具，确认授权后才能使用。
            </HelpNote>
            {!!missingTools.length && (
              <p className="warning" role="status">
                所选技能还需要以下工具。{missingTools.join("、")}
                {!stale.length &&
                  !!requiredTools.length &&
                  requiredTools.length + form.tool_refs.length <=
                    maxToolRefs && (
                    <button
                      type="button"
                      onClick={() => {
                        const ids = new Set(
                          requiredTools.map((t: Item) => t.id),
                        );
                        update("tool_refs", [
                          ...form.tool_refs.filter(
                            (ref: Item) => !ids.has(ref.tool_id),
                          ),
                          ...requiredTools.map((t: Item) => ({
                            tool_id: t.id,
                            version: t.version,
                          })),
                        ]);
                      }}
                    >
                      允许使用所需工具
                    </button>
                  )}
              </p>
            )}
          </fieldset>
        )}
      </details>
      <ToolParameters
        value={parameters}
        onChange={setParameters}
        structured={form.capabilities.includes("structured_transform")}
        text={form.capabilities.includes("source_summary")}
      />
      {form.structure === "composite" && (
        <div className="field">
          <span>固定成员版本</span>
          <div className="selection-list">
            {agents
              .filter(
                (a) =>
                  a.id !== item?.id &&
                  a.status === "published" &&
                  (!a.explicit_workflow_only ||
                    form.members.some(
                      (member: Item) => member.agent_id === a.id,
                    )),
              )
              .map((a) => (
                <label className="check" key={a.id}>
                  <input
                    type="checkbox"
                    checked={form.members.some(
                      (m: Item) => m.agent_id === a.id,
                    )}
                    onChange={() =>
                      update(
                        "members",
                        form.members.some((m: Item) => m.agent_id === a.id)
                          ? form.members.filter(
                              (m: Item) => m.agent_id !== a.id,
                            )
                          : [
                              ...form.members,
                              { agent_id: a.id, version: a.current_version },
                            ],
                      )
                    }
                  />
                  {a.name}
                  <small>
                    v
                    {form.members.find(
                      (member: Item) => member.agent_id === a.id,
                    )?.version || a.current_version}
                    {form.members.some(
                      (member: Item) =>
                        member.agent_id === a.id &&
                        member.version !== a.current_version,
                    ) && `（目录当前 v${a.current_version}）`}
                  </small>
                </label>
              ))}
          </div>
          {form.members
            .filter(
              (member: Item) =>
                !agents.some(
                  (agent) =>
                    agent.id === member.agent_id &&
                    agent.status === "published",
                ),
            )
            .map((member: Item) => (
              <div className="warning row-between" key={member.agent_id}>
                <span>
                  {agents.find((agent) => agent.id === member.agent_id)?.name ||
                    member.agent_id}{" "}
                  · v{member.version} 当前不可用
                </span>
                <button
                  type="button"
                  onClick={() =>
                    update(
                      "members",
                      form.members.filter(
                        (item: Item) => item.agent_id !== member.agent_id,
                      ),
                    )
                  }
                >
                  移除成员
                </button>
              </div>
            ))}
          <small>
            保留已绑定版本；取消后重新勾选可绑定当前发布版。发布时检查循环、深度与成员权限。
          </small>
        </div>
      )}
      <HelpNote>
        修改先保存为草稿。发布后，其他工作空间可以使用新版本，已经启动的任务继续用原版本。
      </HelpNote>
    </FormModal>
  );
}
type TaskFormProps = Common & {
  projectId: string;
  assets: Item[];
  workflows: Item[];
  schedule?: boolean;
  afterCreate?: (item: Item) => void;
  initial?: Item;
  offline?: boolean;
};

export function editionDraft(item: Item) {
  return {
    ...item.case_request,
    case_id: item.id,
    task_type: "case_analysis",
    case_scope: "project",
    mode: "cloud",
    max_cost_cny: 2,
    deadline_seconds: 3600,
    max_revisions: 2,
    allow_partial: false,
    use_project_knowledge: false,
    workflow_id: item.workflow_id,
  };
}

export function TaskForm({
  projectId,
  assets,
  workflows,
  onClose,
  mutate,
  schedule = false,
  afterCreate,
  initial,
  offline,
}: TaskFormProps) {
  const [form, setForm] = useState<Item>({
    name: "",
    goal: "",
    task_type: offline ? "structured_transform" : "text_analysis",
    input_refs: [],
    workflow_id: "",
    mode: offline ? "local" : "cloud",
    service_class: "batch",
    deadline_seconds: 300,
    max_cost_cny: offline ? 0 : 2,
    max_revisions: 1,
    allow_partial: false,
    use_project_knowledge: false,
    ...initial,
    idempotency_key: randomId(),
  });
  const [catalog, setCatalog] = useState<Item[]>([]);
  const [catalogError, setCatalogError] = useState("");
  const [profiles, setProfiles] = useState<Item[]>([]);
  const edition =
    form.task_type === "case_analysis"
      ? profiles.find((p) => p.id === form.case_id)
      : undefined;
  const canSearchProjectKnowledge =
    form.mode === "cloud" && form.task_type !== "case_analysis";
  useEffect(() => {
    if (form.task_type !== "case_analysis") return;
    const c = new AbortController();
    api<Item[]>(
      "/v2/casework/catalog?project_id=" + encodeURIComponent(projectId),
      { signal: c.signal },
    )
      .then(setProfiles)
      .catch((e) => {
        if (e.name !== "AbortError") setCatalogError(e.message);
      });
    return () => c.abort();
  }, [form.task_type, projectId]);
  const [preview, setPreview] = useState<
    components["schemas"]["TaskPreflight"] | null
  >(null);
  const [previewError, setPreviewError] = useState("");
  const [previewBusy, setPreviewBusy] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api("/v2/capabilities", {
      signal: controller.signal,
    })
      .then((data) => {
        setCatalog(data.capabilities);
        setCatalogError("");
      })
      .catch((error) => {
        if (error.name !== "AbortError") setCatalogError(error.message);
      });
    return () => controller.abort();
  }, []);
  const capability = catalog.find((c) => c.id === form.task_type);
  const [quality, setQuality] = useState({
      min_records: 1,
      min_length: 1,
      ...initial?.quality,
      required_fields: (initial?.quality?.required_fields || []).join(", "),
    }),
    [interval, setInterval] = useState(1),
    [unit, setUnit] = useState(86400);
  const previewInput = useRef("");
  previewInput.current = JSON.stringify({ form, quality });
  const update = (key: string, value: any) =>
    setForm({ ...form, [key]: value });
  useEffect(() => {
    setPreview(null);
    setPreviewError("");
  }, [form, quality]);
  function taskRequest(): components["schemas"]["TaskInput"] {
    if (form.task_type === "autonomous_analysis") {
      throw new Error("自主任务请前往任务工作台创建。");
    }
    if (form.task_type === "case_analysis" && scenarioStatus(edition)) {
      throw new Error("请选择已有配套资料的场景。");
    }
    return {
      name: form.name,
      goal: form.goal,
      task_type: form.task_type,
      case_id: form.task_type === "case_analysis" ? form.case_id : null,
      case_scope:
        form.task_type === "case_analysis"
          ? form.case_scope || "reference"
          : "reference",
      ...(form.input_refs.length ? { input_refs: form.input_refs } : {}),
      mode: form.mode,
      service_class: form.service_class,
      idempotency_key: form.idempotency_key,
      deadline_seconds: form.deadline_seconds,
      max_cost_cny: form.max_cost_cny,
      max_revisions: form.max_revisions,
      allow_partial: form.allow_partial,
      use_project_knowledge:
        canSearchProjectKnowledge && form.use_project_knowledge,
      project_id: projectId,
      workflow_id: form.workflow_id || null,
      quality: {
        ...quality,
        required_fields: splitList(quality.required_fields),
      },
    };
  }
  if (form.task_type === "autonomous_analysis") {
    return (
      <Modal title="在任务工作台创建自主任务" onClose={onClose}>
        <div className="modal-body">
          <p>
            自主任务由平台分析资料需求并规划执行，请在任务工作台新建；此处不会复制为通用任务或创建计划。
          </p>
          <a
            className="button"
            href={`/?project=${encodeURIComponent(projectId)}`}
          >
            前往任务工作台新建
          </a>
        </div>
      </Modal>
    );
  }
  return (
    <FormModal
      wide
      title={schedule ? "创建定时计划" : "按已有流程执行"}
      onClose={onClose}
      submit={schedule ? "创建计划" : "提交并自动执行"}
      onSubmit={async () => {
        const task = taskRequest();
        const result = await mutate(
          async () => {
            await post("/v2/tasks/preflight", task);
            return post(
              schedule ? "/v2/schedules" : "/v2/tasks",
              schedule
                ? {
                    project_id: projectId,
                    name: form.name,
                    interval_seconds: interval * unit,
                    timezone: "Asia/Shanghai",
                    task_template: task,
                  }
                : task,
            );
          },
          schedule ? "计划任务已创建" : "任务已受理",
        );
        afterCreate?.(result);
      }}
    >
      <p className="muted small">
        {schedule
          ? "选定处理方式，系统会定期执行。"
          : "需要确定处理步骤或指定已发布流程时，在这里选择。"}
        <a href={`/?project=${encodeURIComponent(projectId)}`}>
          让系统根据描述规划任务
        </a>
      </p>
      {catalogError && (
        <p className="warning" role="alert">
          能力目录读取失败：{catalogError}
        </p>
      )}
      <div className="form-grid">
        <Field label="任务名称">
          <input
            required
            maxLength={100}
            value={form.name}
            onChange={(e) => update("name", e.target.value)}
          />
        </Field>
        <Field label="任务类型">
          <select
            value={form.task_type}
            onChange={(e) => {
              const selected = catalog.find((c) => c.id === e.target.value);
              const mode =
                !offline && selected?.modes.includes("cloud")
                  ? "cloud"
                  : selected?.modes[0] || "local";
              const leavingCase = form.task_type === "case_analysis";
              if (leavingCase)
                setQuality({
                  min_records: 1,
                  min_length: 1,
                  required_fields: "",
                });
              setForm({
                ...form,
                ...(leavingCase && {
                  case_id: "",
                  case_scope: "reference",
                  input_refs: [],
                  name: "",
                  goal: "",
                }),
                task_type: e.target.value,
                workflow_id: "",
                mode,
                use_project_knowledge:
                  !leavingCase &&
                  mode === "cloud" &&
                  form.use_project_knowledge,
                max_cost_cny: mode === "cloud" ? form.max_cost_cny || 1 : 0,
              });
            }}
          >
            {Object.entries(taskTypes)
              .filter(([id]) => id !== "autonomous_analysis")
              .map(([id, label]) => (
                <option
                  value={id}
                  key={id}
                  disabled={!catalog.find((c) => c.id === id)?.available}
                >
                  {label}
                  {catalog.find((c) => c.id === id)?.available
                    ? ""
                    : "（暂未接入）"}
                </option>
              ))}
          </select>
        </Field>
      </div>
      <HelpNote>
        {capability?.description || "正在读取服务端能力目录…"}
      </HelpNote>
      {form.task_type === "case_analysis" && (
        <Field label="分析用例" hint="系统提供流程和配套资料。">
          <select
            required
            value={form.case_id || ""}
            onChange={(e) => {
              const id = e.target.value;
              const next = profiles.find((p) => p.id === id);
              setForm({
                ...form,
                ...(next
                  ? editionDraft(next)
                  : {
                      case_id: "",
                      workflow_id: "",
                      input_refs: [],
                      name: "",
                      goal: "",
                    }),
              });
            }}
          >
            <option value="">选择用例</option>
            {profiles.map((p) => (
              <option key={p.id} value={p.id} disabled={!!scenarioStatus(p)}>
                {p.id} · {p.title}
                {scenarioStatus(p)}
              </option>
            ))}
          </select>
        </Field>
      )}
      <Field label="任务目标">
        <textarea
          required
          rows={3}
          maxLength={8000}
          value={form.goal}
          onChange={(e) => update("goal", e.target.value)}
          placeholder="具体描述期望产物和处理范围"
        />
      </Field>
      {edition ? (
        <fieldset>
          <legend>本次输入原件</legend>
          <ul>
            {edition.inputs.map((f: string) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
          <p>{edition.scope_note}</p>
        </fieldset>
      ) : (
        <div className="task-materials">
          <WorkspaceFiles
            assets={assets}
            selected={form.input_refs}
            cloud={form.mode === "cloud"}
            onChange={(refs) => update("input_refs", refs)}
          />
          <p className="muted">
            {form.input_refs.length
              ? "提交前会重新检查所选资料能否使用。"
              : "不指定资料时，系统会根据任务目标查找工作空间中可用的资料。"}
          </p>
        </div>
      )}
      <div className="form-grid">
        <Field label="执行模式">
          <select
            value={form.mode}
            onChange={(e) =>
              setForm({
                ...form,
                mode: e.target.value,
                use_project_knowledge:
                  e.target.value === "cloud" && form.use_project_knowledge,
                max_cost_cny: e.target.value === "cloud" ? 1 : 0,
              })
            }
          >
            {(edition ? ["cloud"] : ["cloud", "local", "rehearsal"])
              .filter(
                (mode) =>
                  mode === form.mode ||
                  (capability?.modes.includes(mode) &&
                    !(offline && mode === "cloud")),
              )
              .map((mode) => (
                <option
                  key={mode}
                  value={mode}
                  disabled={
                    !capability?.modes.includes(mode) ||
                    (offline && mode === "cloud")
                  }
                >
                  {modeName(mode)}
                </option>
              ))}
          </select>
        </Field>
        <Field label="复用流程">
          <select
            value={form.workflow_id}
            onChange={(e) => update("workflow_id", e.target.value)}
          >
            <option value="">自动匹配能力与流程</option>
            {workflows
              .filter(
                (w) =>
                  w.status === "published" &&
                  w.source !== "downstream_v1" &&
                  !w.task_case_id &&
                  w.task_type === form.task_type &&
                  (form.task_type !== "case_analysis" ||
                    w.id ===
                      profiles.find((p) => p.id === form.case_id)?.workflow_id),
              )
              .map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name} · v{w.current_version}
                </option>
              ))}
          </select>
        </Field>
      </div>
      {form.mode === "cloud" && form.task_type !== "case_analysis" && (
        <p className="warning">
          模型只会处理已授权的公开资料。分析、复核和修订产生的费用都计入本次上限。
        </p>
      )}
      {canSearchProjectKnowledge && (
        <label className="check">
          <input
            type="checkbox"
            checked={form.use_project_knowledge}
            onChange={(event) =>
              update("use_project_knowledge", event.target.checked)
            }
          />
          允许智能体额外检索这个工作空间的公开资料
        </label>
      )}
      {form.mode === "rehearsal" && (
        <p className="warning">
          演练只验证配置和调用路径，产物明确标记为演练，不代表离线模型推理或任务质量。
        </p>
      )}
      {schedule && (
        <div className="form-grid">
          <Field label="每隔" hint="创建后先执行一次。关闭页面后仍会定时执行。">
            <input
              type="number"
              required
              min={1}
              max={Math.floor(31536000 / unit)}
              step={1}
              value={interval || ""}
              onChange={(e) => setInterval(Number(e.target.value))}
            />
          </Field>
          <Field label="时间单位">
            <select
              value={unit}
              onChange={(e) => setUnit(Number(e.target.value))}
            >
              <option value={60}>分钟</option>
              <option value={3600}>小时</option>
              <option value={86400}>天</option>
            </select>
          </Field>
        </div>
      )}
      {form.mode === "cloud" && (
        <Field label="每次执行的费用上限（元）">
          <input
            type="number"
            required
            min={0.01}
            max={10}
            step="0.01"
            value={form.max_cost_cny}
            onChange={(e) => update("max_cost_cny", Number(e.target.value))}
          />
        </Field>
      )}
      <details className="taskcase-settings">
        <summary>处理时限与交付要求（可选）</summary>
        <Field
          label="排队优先级"
          hint="优先任务排在前面。普通任务等待一分钟后会提高优先级。"
        >
          <select
            value={form.service_class}
            onChange={(e) => update("service_class", e.target.value)}
          >
            <option value="batch">普通</option>
            <option value="interactive">优先</option>
          </select>
        </Field>
        <div className="form-grid three">
          <Field label="最长处理时间（秒）">
            <input
              type="number"
              min={1}
              max={86400}
              value={form.deadline_seconds}
              onChange={(e) =>
                update("deadline_seconds", Number(e.target.value))
              }
            />
          </Field>
          <Field
            label="最多重试次数"
            hint="包括结果修订与临时错误重试。权限不足或费用不明时会暂停。"
          >
            <input
              type="number"
              min={0}
              max={2}
              value={form.max_revisions}
              onChange={(e) => update("max_revisions", Number(e.target.value))}
            />
          </Field>
          <Field label="最少记录数">
            <input
              type="number"
              min={0}
              value={quality.min_records}
              onChange={(e) =>
                setQuality({ ...quality, min_records: Number(e.target.value) })
              }
            />
          </Field>
          <Field label="最少文本长度">
            <input
              type="number"
              min={0}
              value={quality.min_length}
              onChange={(e) =>
                setQuality({ ...quality, min_length: Number(e.target.value) })
              }
            />
          </Field>
          <Field label="结果必须包含的列名（用逗号分开）">
            <input
              value={quality.required_fields}
              onChange={(e) =>
                setQuality({ ...quality, required_fields: e.target.value })
              }
            />
          </Field>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={form.allow_partial}
            onChange={(e) => update("allow_partial", e.target.checked)}
          />
          允许部分交付，明确列出缺失范围
        </label>
      </details>
      <section className="preflight-summary">
        <button
          type="button"
          disabled={previewBusy}
          onClick={async () => {
            const expectedInput = previewInput.current;
            setPreviewBusy(true);
            setPreviewError("");
            setPreview(null);
            try {
              const result = await post("/v2/tasks/preflight", taskRequest());
              if (previewInput.current === expectedInput) setPreview(result);
            } catch (error) {
              if (previewInput.current === expectedInput)
                setPreviewError((error as Error).message);
            } finally {
              setPreviewBusy(false);
            }
          }}
        >
          {previewBusy ? "正在检查…" : "预览执行方案"}
        </button>
        <p className="muted small">
          查看将使用的智能体版本，不创建任务、不调用模型。提交时会再次验证。
        </p>
        {previewError && (
          <p className="warning" role="alert">
            {previewError}
          </p>
        )}
        {preview && (
          <div role="status">
            <strong>预检查通过</strong>
            {preview.knowledge_scope && (
              <p>
                已检索 {preview.knowledge_scope.eligible} 份可用公开资料，匹配{" "}
                {preview.knowledge_scope.matched} 份，本次选入{" "}
                {preview.knowledge_scope.selected} 份。
                {preview.knowledge_scope.matched >
                  preview.knowledge_scope.selected &&
                  "优先保留手动选择的资料，其余按相关性选入。"}
              </p>
            )}
            {preview.warnings?.map((message) => (
              <p key={message} className="warning">
                {message}
              </p>
            ))}
            <div className="tags">
              {preview.selected_agents?.map((agent) => (
                <span key={String(agent.agent_id)}>
                  {String(agent.name)} · v{String(agent.version)}
                </span>
              ))}
            </div>
            {preview.existing_task_id && <p>相同请求已存在，将返回原任务。</p>}
          </div>
        )}
      </section>
    </FormModal>
  );
}
export function WorkflowForm({
  item,
  agents,
  onClose,
  mutate,
}: Common & {
  item?: Item;
  agents: Item[];
}) {
  const [form, setForm] = useState<Item>({
    name: "",
    description: "",
    task_type: "text_analysis",
    nodes: [],
    ...item,
  });
  const [configTexts, setConfigTexts] = useState<Record<string, string>>(
    Object.fromEntries(
      (item?.nodes || []).map((n: Item) => [
        n.id,
        JSON.stringify(n.config || {}, null, 2),
      ]),
    ),
  );
  const update = (key: string, value: any) =>
    setForm({ ...form, [key]: value });
  return (
    <FormModal
      wide
      title={item ? "编辑流程定义" : "创建复用流程"}
      onClose={onClose}
      submit="保存流程"
      onSubmit={() => {
        const issues = workflowIssues(form.nodes, agents, form.task_type);
        if (issues.length) throw new Error(issues.join("；"));
        const body = {
          name: form.name,
          description: form.description,
          task_type: form.task_type,
          nodes: form.nodes.map((n: Item) => ({
            id: n.id,
            label: n.label,
            agent_id: n.agent_id,
            depends_on: n.depends_on || [],
            config: parseObject(
              configTexts[n.id] || JSON.stringify(n.config || {}),
              "节点配置",
            ),
          })),
        };
        return mutate(
          () =>
            item
              ? put(idPath("workflows", item.id), body)
              : post("/v2/workflows", body),
          "流程定义已保存",
        );
      }}
    >
      <div className="form-grid">
        <Field label="流程名称">
          <input
            required
            maxLength={100}
            value={form.name}
            onChange={(e) => update("name", e.target.value)}
          />
        </Field>
        <Field label="任务类型">
          <select
            value={form.task_type}
            onChange={(e) => update("task_type", e.target.value)}
          >
            {Object.entries(taskTypes).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label="流程说明">
        <textarea
          value={form.description}
          onChange={(e) => update("description", e.target.value)}
        />
      </Field>
      <WorkflowBuilder
        nodes={form.nodes}
        agents={agents}
        taskType={form.task_type}
        onChange={(nodes) => update("nodes", nodes)}
        configTexts={configTexts}
        onConfigChange={(id, value) =>
          setConfigTexts((current) => ({ ...current, [id]: value }))
        }
      />
      <HelpNote>
        发布时检查循环依赖与智能体可用性，并冻结各节点的智能体版本。任务自动评审由执行协调器负责。
      </HelpNote>
    </FormModal>
  );
}
