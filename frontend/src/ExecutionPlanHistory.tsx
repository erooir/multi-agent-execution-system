import Graph from "./Graph";
import { textValue } from "./taskCases";

type Step = {
  id: string;
  label?: string;
  name?: string;
  depends_on?: string[];
  inputs?: { kind: string; source: string; name: string; output: string }[];
  outputs?: Record<string, string>;
  success_criteria?: string[] | string;
  tool_ids?: string[];
  skill_ids?: string[];
  role?: string;
  agent_name?: string;
  goal?: string;
};

const validationLabels: Record<string, string> = {
  unknown_tool: "工具不在可用目录中",
  unknown_skill: "技能不在可用目录中",
  skill_dependency_unavailable: "技能所需工具不可用",
  tool_limit_exceeded: "这一步选择的工具过多",
  unavailable_reusable_agent: "原智能体已不可用",
  reuse_binding_mismatch: "选定的智能体没有相应的工具或技能",
  repair_no_change: "未针对审核问题调整原流程",
  invalid_plan_contract: "有步骤缺少必要说明，或说明过长",
  DUPLICATE_DELIVERY_OUTPUT: "两份成果指向了同一个输出，请分别指定",
  UNAVAILABLE_CAPABILITY: "所选智能体或工具当前不适用于这项任务",
  external_grant_required: "外部工具需要交给已有相应权限的智能体使用",
  downstream_delivery: "此接口需要一份完整的结构化交付结果",
  construction_rejected: "模型没有生成完整、可读取的流程",
  DEPENDENCIES_SHAPE: "没有列清楚这一步要等哪些步骤完成",
  DEPENDENCY_REFERENCE: "这一步引用了不存在的前置步骤",
  CYCLE: "几个步骤在互相等待，无法开始",
  INPUT_SHAPE: "步骤需要的资料或上一步结果没有说明完整",
  INPUT_ALIAS: "同一步的输入重名或缺少名称",
  PUBLIC_REFERENCE: "所需资料不在本任务的可用范围内",
  NODE_REFERENCE: "找不到提供输入的步骤",
  NODE_FIELD: "步骤缺少名称、处理方法或能力说明",
  OUTPUTS_SHAPE: "没有说明这一步要交出什么结果",
  OUTPUT_REFERENCE: "前面的步骤无法提供这里需要的结果",
  DELIVERY_REFERENCE: "最终交付内容没有对应到具体步骤的结果",
  DELIVERY_COVERAGE: "任务要求的部分成果还没有安排交付",
  NODES_REQUIRED: "流程中没有可执行的步骤",
  UNKNOWN_CAPABILITY: "步骤需要的能力不在可用目录内",
  AGENT_SELECTION_MISMATCH: "选定的智能体与可用能力不符",
  incomplete_delivery: "有分支没有用于任何交付成果",
  skill_limit_exceeded: "这一步选择的技能过多",
  plan_request_limit: "剩余的模型调用次数不足以执行全部步骤和审核",
};

function validationLabel(error: Record<string, any>) {
  const step = Number.isInteger(error.step) ? `步骤 ${error.step}：` : "";
  const label =
    validationLabels[error.code] ||
    "这一步没有通过流程检查，请核对处理方法和必要资料";
  const identifiers = [error.skill_id, error.id].filter(
    (v) => typeof v === "string",
  );
  return `${step}${label}${identifiers.length ? " · " + identifiers.join(" / ") : ""}`;
}

function normalizationLabel(change: Record<string, any>) {
  const step = Number.isInteger(change.step) ? `步骤 ${change.step}：` : "";
  if (change.action === "canonical_tool_id")
    return `${step}匹配工具名称 ${change.from} → ${change.to}`;
  if (change.action === "skill_dependency_added")
    return `${step}补齐技能 ${change.skill_id} 所需工具 ${change.tool_id}`;
  return `${step}调整了所需工具`;
}

function title(step: Step) {
  return step.label || step.name || step.id;
}

function PlanSteps({
  plan,
  capabilities,
  executable,
}: {
  plan: Record<string, any>;
  executable: boolean;
  capabilities: Map<string, string>;
}) {
  const steps: Step[] = plan.steps || [];
  if (!steps.length) return null;
  const labels = new Map(steps.map((step) => [step.id, title(step)]));
  const roots = steps.filter((step) => !step.depends_on?.length);
  const graphNodes: { id: string; outputs: Record<string, string> }[] =
    plan.graph?.nodes || [];
  const ports = new Map(
    [...steps, ...graphNodes].map((n) => [n.id, n.outputs]),
  );
  const outputs = new Map(
    [...ports].map(([id, values]) => [
      id,
      Object.values(values || {}).join("、"),
    ]),
  );
  const deliveries = new Map<string, string[]>();
  for (const d of plan.deliveries || []) {
    deliveries.set(d.node, [...(deliveries.get(d.node) || []), d.name]);
  }
  if (!deliveries.size && plan.delivery_node)
    deliveries.set(plan.delivery_node, []);
  return (
    <>
      {executable ? (
        <>
          {roots.length > 1 && plan.computation && (
            <p>最先的 {roots.length} 项工作可以同时开始。</p>
          )}
          <Graph
            nodes={steps.map((step, i) => ({
              id: step.id || "step-" + (i + 1),
              label: title(step),
              depends_on: step.depends_on || [],
              description:
                outputs.get(step.id) ||
                step.goal ||
                textValue(step.success_criteria),
              role: step.agent_name || step.role,
              delivery: deliveries.has(step.id),
            }))}
          />
        </>
      ) : (
        <strong>未执行的拟定步骤</strong>
      )}
      <ol>
        {steps.map((step, i) => (
          <li key={step.id || i}>
            <strong>{title(step)}</strong>
            {deliveries.has(step.id) && (
              <span className="taskcase-delivery">最终交付</span>
            )}
            {!!deliveries.get(step.id)?.length && (
              <p>交付　{deliveries.get(step.id)!.join("、")}</p>
            )}
            {!!step.depends_on?.length && (
              <p>
                等
                {step.depends_on
                  .map((k) => "「" + (labels.get(k) || k) + "」")
                  .join("、")}
                完成后开始。
              </p>
            )}
            {step.inputs
              ?.filter((b) => b.kind === "NODE")
              .map((b) => (
                <p key={b.name}>
                  从「{labels.get(b.source) || b.source}」读取
                  {ports.get(b.source)?.[b.output] || b.name}
                </p>
              ))}
            {outputs.get(step.id) && <p>产出　{outputs.get(step.id)}</p>}
            {step.success_criteria && (
              <p>检查　{textValue(step.success_criteria)}</p>
            )}
            {(!!step.tool_ids?.length || !!step.skill_ids?.length) && (
              <details className="taskcase-step-tools">
                <summary>查看所选工具和技能</summary>
                {!!step.tool_ids?.length && (
                  <small>
                    {executable ? "可用工具" : "计划工具"}：
                    {step.tool_ids
                      .map((key) => capabilities.get(key) || key)
                      .join("、")}
                  </small>
                )}
                {!!step.skill_ids?.length && (
                  <small>
                    技能：
                    {step.skill_ids
                      .map((key) => capabilities.get(key) || key)
                      .join("、")}
                  </small>
                )}
              </details>
            )}
          </li>
        ))}
      </ol>
    </>
  );
}

const actionNames: Record<string, string> = {
  set_focus: "确定本轮重点",
  inspect_source: "查看资料内容",
  inspect_table: "读取表格",
  search_sources: "检索资料",
  list_project: "查看项目目录",
  read_project_file: "阅读项目文件",
  search_project: "搜索项目代码和文档",
  query_capabilities: "查找可用能力",
  inspect_capability: "了解所选能力",
  read_history: "回看之前的规划记录",
  read_plan: "查看当前方案",
  consult: "征求助手建议",
  compute_plan: "计算流程",
  check_plan: "检查流程",
  read_candidates: "比较备选方案",
  submit_candidate: "选用备选方案",
  submit: "提交方案",
};

const outcomeNames: Record<string, string> = {
  DETAILS_AVAILABLE_REVIEW_BEFORE_COMMIT: "等待核对所选能力",
  ADVICE: "已收到建议",
  NOT_CALLED: "本轮未调用助手",
  INCOMPLETE: "未完成",
  INTERRUPTED: "中途停止",
  COMMITTED: "已确认方案",
  UNKNOWN: "未找到",
};

type PlanningStep = {
  tool: string;
  file_read?: { path: string; line: number; characters: number };
  run?: number;
  status?: string;
  issues?: string[];
};

function PlanningActivity({ record }: { record: Record<string, any> }) {
  const activity: PlanningStep[] =
    record.activity ?? record.actions?.map((tool: string) => ({ tool })) ?? [];
  const alternatives: {
    run: number;
    graph: { nodes: { description: string }[] };
  }[] =
    record.candidates?.filter(
      (row: Record<string, any>) => row.graph?.nodes?.length,
    ) || [];
  const counts = [
    record.source_reads > 0 && `读取资料 ${record.source_reads} 次`,
    record.advice_received > 0 && `获得助手建议 ${record.advice_received} 次`,
    record.expanded && "已根据进展增加规划次数和时间",
    record.stop_reason === "no_progress" &&
      "连续三次没有新进展，已停止重复尝试",
  ].filter(Boolean);
  return (
    <>
      <p className="taskcase-muted">
        本轮规划请求模型 {record.calls} 次，计算流程 {record.runs} 次
        {record.run ? `，采用第 ${record.run} 次计算的方案` : ""}。
      </p>
      {!!counts.length && (
        <p className="taskcase-muted">{counts.join("，")}。</p>
      )}
      {(!!activity.length || !!alternatives.length) && (
        <details className="taskcase-plan-validation">
          <summary>查看规划过程</summary>
          <ol>
            {activity.map((step, index) => {
              const title = step.run
                ? `第 ${step.run} 次计算流程`
                : actionNames[step.tool] || "整理规划要求";
              const outcome = step.issues?.length
                ? [
                    ...new Set(
                      step.issues.map(
                        (code) => validationLabels[code] || "检查未通过",
                      ),
                    ),
                  ].join("、")
                : outcomeNames[step.status || ""];
              return (
                <li key={index}>
                  {title}
                  {step.file_read &&
                    ` · ${step.file_read.path}，从第 ${step.file_read.line} 行读取 ${step.file_read.characters} 个字符`}
                  {outcome && ` · ${outcome}`}
                </li>
              );
            })}
          </ol>
          {alternatives.map(({ run, graph }) => (
            <p key={run}>
              第 {run} 次计算的备选方案（未执行）　
              {graph.nodes.map((n) => n.description).join("、")}
            </p>
          ))}
        </details>
      )}
    </>
  );
}

export default function ExecutionPlanHistory({
  plans,
  runs,
  capabilities,
}: {
  plans: Record<string, any>[];
  runs: Record<string, any>[];
  capabilities: Map<string, string>;
}) {
  if (!plans.length && !runs.some((run) => run.planning)) return null;
  return (
    <div className="taskcase-execution-section">
      <h3>任务流程</h3>
      {plans.map((plan, index) => {
        const rejected = plan.status === "rejected";
        const requiresData = plan.status === "requires_data";
        const executable = plan.status === "frozen";
        const proof = plan.computation;
        const status = rejected
          ? "检查未通过 · 未执行"
          : requiresData
            ? "需补充资料 · 未执行"
            : executable
              ? "已通过检查"
              : "历史记录";
        const corrections: string[] = plan.rejected_attempts || [];
        return (
          <details
            className={`taskcase-plan${rejected ? " is-rejected" : ""}`}
            key={plan.id || index}
            open={index === plans.length - 1}
          >
            <summary>
              流程 v{plan.version || index + 1} · {status}
            </summary>
            {typeof plan.reason === "string" && !rejected && (
              <p>
                {plan.reason.replace(
                  /[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*/g,
                  (key) =>
                    key === "model.reason"
                      ? "模型推理"
                      : capabilities.get(key) || key,
                )}
              </p>
            )}
            {requiresData && (
              <p className="taskcase-notice">资料不足，补齐后会重新规划。</p>
            )}
            {proof && <PlanningActivity record={proof} />}
            {!!plan.validation_errors?.length && (
              <div className="taskcase-plan-validation">
                <strong>未通过的原因</strong>
                <ul>
                  {plan.validation_errors.map(
                    (error: Record<string, any>, i: number) => (
                      <li key={i}>{validationLabel(error)}</li>
                    ),
                  )}
                </ul>
              </div>
            )}
            {!!corrections.length && (
              <p className="taskcase-plan-correction">
                已修正
                {corrections
                  .map((id) => {
                    const idx = plans.findIndex((item) => item.id === id);
                    return idx === -1
                      ? "之前流程"
                      : `流程 v${plans[idx].version || idx + 1}`;
                  })
                  .join("、")}{" "}
                {"中的问题，重新检查通过。"}
              </p>
            )}
            {!!plan.normalizations?.length && (
              <details className="taskcase-plan-validation">
                <summary>系统自动匹配的工具</summary>
                <ul>
                  {plan.normalizations.map(
                    (change: Record<string, any>, i: number) => (
                      <li key={i}>{normalizationLabel(change)}</li>
                    ),
                  )}
                </ul>
                <small>实际使用情况见工具调用记录。</small>
              </details>
            )}
            <PlanSteps
              plan={plan}
              capabilities={capabilities}
              executable={executable}
            />
          </details>
        );
      })}
      {runs.map(
        (run, i) =>
          run.planning && (
            <details
              className="taskcase-plan"
              key={run.id}
              open={i === runs.length - 1}
            >
              <summary>任务处理 {i + 1} · 规划中止，未执行本轮方案</summary>
              <PlanningActivity record={run.planning} />
            </details>
          ),
      )}
    </div>
  );
}
