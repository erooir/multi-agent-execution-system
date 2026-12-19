import { useState } from "react";
import { ArrowUpRight, Bot } from "lucide-react";
import type { Item } from "./types";
import { modeName, taskTypes, time } from "./domain";
import { Badge, Empty, Field, JsonView } from "./ui";
import { ParameterSummary } from "./ToolParameters";
import { changedVersionFields, versionFields } from "./workflowEditorModel";
import { RoleFacts } from "./CaseRoles";
import AgentToolPreview from "./AgentToolPreview";
import AgentScope from "./AgentScope";

const modalities: Record<string, string> = {
  text: "文本",
  structured: "结构化数据",
  image: "图像",
  audio: "音频",
  video: "视频",
};
export function AgentDetails({
  agent,
  agents,
  workflows,
  onAgent,
  onWorkflow,
  canEdit,
  published,
  assets,
  offline = false,
  initialToolId,
}: {
  agent: Item;
  agents: Item[];
  workflows: Item[];
  onAgent: (id: string) => void;
  onWorkflow?: (id: string) => void;
  canEdit: boolean;
  published?: Item;
  assets: Item[];
  offline?: boolean;
  initialToolId?: string | null;
}) {
  // Versions load separately; do not present an edited draft as a published grant.
  const version =
    published &&
    (published.agent_id || published.definition_id) === agent.id &&
    published.version === agent.current_version
      ? published
      : undefined;
  const specs: Item[] = version?.runtime_bindings?.tools || [];
  const dualMode = Boolean(
    agent.executor_bindings?.local?.id && agent.executor_bindings?.cloud?.id,
  );
  const previews = specs.filter(
    (s) =>
      s.local_preview === true &&
      (!version?.role_contract ||
        version.role_contract.grants?.includes(s.id)) &&
      version?.tool_refs?.some(
        (r: Item) => r.tool_id === s.id && r.version === s.version,
      ),
  );
  const referenced = workflows.filter((workflow) =>
    workflow.nodes?.some((node: Item) => node.agent_id === agent.id),
  );
  return (
    <>
      <div className="asset-description">
        <Bot size={23} />
        <div>
          <h3>
            {agent.purpose === "general" ? "通用能力" : "任务专用能力"} ·{" "}
            {agent.structure === "atomic" ? "元智能体" : "复合智能体"}
          </h3>
          <p>{agent.description || "尚未填写职责说明"}</p>
        </div>
      </div>
      <AgentScope agent={agent} />
      {version?.role_contract && (
        <section className="asset-role">
          <h3>岗位职责与工具 · v{version.version}</h3>
          <RoleFacts
            role={version.role_contract}
            tools={specs}
            agent={version}
          />
        </section>
      )}
      {version && !version.role_contract && agent.case_role && (
        <p className="muted">
          {agent.edition_case_id
            ? "负责 " + agent.edition_case_id + " 场景的专题分析。"
            : agent.case_role === "prepare"
              ? "所有场景共用，负责读取和核对任务资料。"
              : "所有场景共用，负责独立核对证据和交付结果。"}
        </p>
      )}
      {agent.status === "draft" && (
        <p className="draft-boundary">
          正在查看工作草稿。
          {agent.current_version
            ? `上次发布的 v${agent.current_version} 授权单独列在下方。`
            : "首次发布后即可绑定任务或试用已授权工具。"}
        </p>
      )}
      <div className="asset-summary-grid">
        <section>
          <span>当前定义的执行方式</span>
          <strong>
            {dualMode
              ? "本地处理 / 模型调用"
              : agent.execution_strategy === "tool_agent"
                ? "自主选择授权工具"
                : "固定流程执行"}
          </strong>
          <small>
            {dualMode
              ? offline
                ? "离线部署仅支持本地处理"
                : "按任务所选模式执行，模型请求通过统一网关"
              : agent.model_policy === "local"
                ? modeName("local")
                : offline
                  ? "离线部署已停用模型调用"
                  : modeName("cloud")}
          </small>
        </section>
        <section>
          <span>
            {agent.status === "published" ? "当前发布版本" : "最近发布版本"}
          </span>
          <strong>
            {agent.current_version ? `v${agent.current_version}` : "尚未发布"}
          </strong>
          <small>任务绑定不可变快照</small>
        </section>
        <section>
          <span>输入模态</span>
          <strong>
            {(agent.modalities || [])
              .map((value: string) => modalities[value] || value)
              .join("、") || "未声明"}
          </strong>
          <small>实际支持情况由能力目录验证</small>
        </section>
      </div>
      <h3>任务能力</h3>
      <div className="tags">
        {agent.capabilities?.map((value: string) => (
          <span key={value}>{taskTypes[value] || value}</span>
        ))}
      </div>
      <div className="asset-detail-columns">
        <section>
          <h3>
            {version
              ? `v${version.version} 已冻结的能力、工具与文档技能包`
              : "发布版本的能力、工具与文档技能包"}
          </h3>
          <div className="binding-list">
            {(version?.tool_ids || []).map((id: string) => (
              <div key={id}>
                <span>{taskTypes[id] || id}</span>
                <small>任务能力入口</small>
              </div>
            ))}
            {(version?.tool_refs || []).map((ref: Item) => (
              <div key={ref.tool_id}>
                <span>
                  {specs.find((s) => s.id === ref.tool_id)?.label ||
                    ref.tool_id}
                  <small>{ref.tool_id}</small>
                </span>
                <small>工具 v{ref.version}</small>
              </div>
            ))}
            {(version?.skill_refs || []).map((ref: Item) => (
              <div key={ref.skill_id}>
                <code>{ref.skill_id}</code>
                <small>文档技能包 v{ref.version}</small>
              </div>
            ))}
            {!version?.tool_ids?.length &&
              !version?.tool_refs?.length &&
              !version?.skill_refs?.length && (
                <p className="muted">
                  {version
                    ? "未授权工具或文档技能包。"
                    : "尚无可读取的已发布版本。"}
                </p>
              )}
          </div>
          {previews.length > 0 && !canEdit && (
            <p className="note">
              当前账号可查看授权。在有操作权限的工作空间中可以试用。
            </p>
          )}
          {previews.length > 0 && canEdit && agent.status !== "published" && (
            <p className="note">本地试用仅开放给当前启用的已发布定义。</p>
          )}
          {canEdit &&
            version &&
            agent.status === "published" &&
            previews.length > 0 && (
              <AgentToolPreview
                key={version.id + ":" + (initialToolId || "")}
                agent={agent}
                version={version}
                specs={previews}
                assets={assets}
                initialToolId={
                  previews.some((s) => s.id === initialToolId)
                    ? initialToolId
                    : undefined
                }
              />
            )}
        </section>
        <section>
          <h3>默认执行参数</h3>
          <ParameterSummary parameters={agent.parameters} />
        </section>
      </div>
      <h3>执行指令</h3>
      <pre className="prose">{agent.instructions || "未设置额外执行指令"}</pre>
      {agent.structure === "composite" && (
        <section>
          <h3>复合成员 · 固定版本</h3>
          <div className="binding-list">
            {(agent.members || []).map((member: Item) => {
              const definition = agents.find(
                (item) => item.id === member.agent_id,
              );
              return (
                <div key={member.agent_id}>
                  <button
                    className="link-button"
                    disabled={!definition}
                    onClick={() => onAgent(member.agent_id)}
                  >
                    {definition?.name || member.agent_id}
                    <ArrowUpRight size={14} />
                  </button>
                  <span>v{member.version}</span>
                  {definition && <Badge status={definition.status} />}
                </div>
              );
            })}
          </div>
          <p className="note">
            成员版本固定，不同任务创建独立上下文；成员权限受复合边界约束。
          </p>
        </section>
      )}
      <section>
        <h3>直接引用此定义的流程 · {referenced.length}</h3>
        {referenced.length ? (
          <div className="binding-list">
            {referenced.map((workflow) => (
              <div key={workflow.id}>
                {onWorkflow ? (
                  <button
                    className="link-button"
                    onClick={() => onWorkflow(workflow.id)}
                  >
                    {workflow.name}
                    <ArrowUpRight size={14} />
                  </button>
                ) : (
                  <span>{workflow.name}</span>
                )}
                <span>v{workflow.current_version || "—"}</span>
                <Badge status={workflow.status} />
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">没有系统流程直接使用这个智能体。</p>
        )}
      </section>
      <JsonView value={agent} label="完整定义与标识" />
    </>
  );
}

function VersionValue({ field, value }: { field: string; value: any }) {
  if (value === undefined || value === null || value === "")
    return <span className="muted">未设置</span>;
  if (["capabilities", "tool_ids"].includes(field))
    return (
      <span>
        {value.map((item: string) => taskTypes[item] || item).join("、") ||
          "无"}
      </span>
    );
  if (field === "modalities")
    return (
      <span>
        {value.map((item: string) => modalities[item] || item).join("、") ||
          "无"}
      </span>
    );
  if (field === "parameters") return <ParameterSummary parameters={value} />;
  if (typeof value === "object")
    return (
      <pre className="version-value">{JSON.stringify(value, null, 2)}</pre>
    );
  if (field === "model_policy")
    return <span className="version-text">{modeName(value)}</span>;
  const names: Record<string, string> = {
    general: "通用",
    specialized: "任务专用",
    atomic: "元智能体",
    composite: "复合智能体",
    fixed: "固定流程执行",
    tool_agent: "自主工具型",
  };
  return <span className="version-text">{names[value] || String(value)}</span>;
}

export function AgentVersions({
  versions,
  currentVersion,
}: {
  versions: Item[];
  currentVersion: number;
}) {
  const ordered = [...versions].sort((a, b) => b.version - a.version);
  const [leftId, setLeftId] = useState("");
  const [rightId, setRightId] = useState("");
  if (!ordered.length)
    return (
      <Empty
        title="尚无发布版本"
        description="发布后保存不可变快照，可供流程与任务引用。"
      />
    );
  const left =
    ordered.find((item) => item.id === leftId) || ordered[1] || ordered[0];
  const right = ordered.find((item) => item.id === rightId) || ordered[0];
  const changes = changedVersionFields(left, right);
  return (
    <>
      {ordered.length > 1 && (
        <section className="version-comparison">
          <h3>版本差异</h3>
          <div className="form-grid">
            <Field label="对比基线">
              <select
                value={left.id}
                onChange={(event) => setLeftId(event.target.value)}
              >
                {ordered.map((version) => (
                  <option key={version.id} value={version.id}>
                    v{version.version} · {time(version.created_at)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="目标版本">
              <select
                value={right.id}
                onChange={(event) => setRightId(event.target.value)}
              >
                {ordered.map((version) => (
                  <option key={version.id} value={version.id}>
                    v{version.version} · {time(version.created_at)}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          {changes.length ? (
            <div className="version-diff-list">
              {changes.map((field) => (
                <div className="version-diff" key={field}>
                  <h4>{versionFields[field]}</h4>
                  <div>
                    <section>
                      <small>v{left.version}</small>
                      <VersionValue field={field} value={left[field]} />
                    </section>
                    <section>
                      <small>v{right.version}</small>
                      <VersionValue field={field} value={right[field]} />
                    </section>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="note">
              两个版本的职责、能力、指令、授权、成员和参数相同。
            </p>
          )}
        </section>
      )}
      {ordered.map((version) => (
        <article className="record" key={version.id}>
          <div className="row-between">
            <h3>
              v{version.version}{" "}
              {version.version === currentVersion && (
                <span className="current-version">当前稳定版本</span>
              )}
            </h3>
            <span className="muted">{time(version.created_at)}</span>
          </div>
          <div className="tags">
            {version.capabilities?.map((id: string) => (
              <span key={id}>{taskTypes[id] || id}</span>
            ))}
            <span>{version.members?.length || 0} 个成员</span>
            <span>{version.tool_refs?.length || 0} 项版本化工具授权</span>
            <span>{version.skill_refs?.length || 0} 项文档技能包授权</span>
          </div>
          <ParameterSummary parameters={version.parameters} />
          <JsonView value={version} label="不可变配置快照与引用" />
        </article>
      ))}
    </>
  );
}
