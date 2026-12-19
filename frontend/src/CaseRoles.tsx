import { useEffect, useState } from "react";
import { api } from "./api";
import type { Item } from "./types";
import { Field, Panel } from "./ui";

const stages: Record<string, string> = {
  prepare: "资料解析",
  analyze: "专业分析",
  review: "独立核查",
};
export function caseRoleAgent(agents: Item[], caseId: string, stage: string) {
  return agents.find(
    (agent) => agent.case_role === stage && agent.edition_case_id === caseId,
  );
}

export function RoleFacts({
  role,
  tools,
  agent,
  showDuty = true,
}: {
  role: Item;
  tools: Item[];
  agent?: Item;
  showDuty?: boolean;
}) {
  const labels = new Map(tools.map((t) => [t.id, t.label || t.name]));
  labels.set("case_analysis", "场景分析");
  return (
    <>
      {showDuty && <p>{role.duty}</p>}
      <dl className="role-facts">
        <dt>执行阶段</dt>
        <dd>{stages[role.stage] || role.stage}</dd>
        {agent && (
          <>
            <dt>负责的智能体</dt>
            <dd>{agent.name}</dd>
          </>
        )}
        <dt>输入</dt>
        <dd>{role.inputs?.join("；") || "—"}</dd>
        <dt>交付内容</dt>
        <dd>{role.outputs?.join("、") || "—"}</dd>
        <dt>验收检查</dt>
        <dd>
          {role.acceptance?.length ? (
            <ul className="role-checks">
              {role.acceptance.map((check: string) => (
                <li key={check}>{check}</li>
              ))}
            </ul>
          ) : (
            "未声明"
          )}
        </dd>
        <dt>可用工具</dt>
        <dd>
          {role.grants?.length ? (
            <ul className="role-tools">
              {role.grants.map((id: string) => (
                <li key={id}>
                  <span>{labels.get(id) || id}</span>
                </li>
              ))}
            </ul>
          ) : (
            "无独立工具授权"
          )}
        </dd>
        {role.skills?.length > 0 && (
          <>
            <dt>分析技能</dt>
            <dd>
              {role.skills.map((id: string) => labels.get(id) || id).join("、")}
            </dd>
          </>
        )}
      </dl>
    </>
  );
}

export function CaseRoleComparison({
  catalog,
  agents,
  initial,
}: {
  catalog: Item[];
  agents: Item[];
  initial: string;
}) {
  const [tools, setTools] = useState<Item[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    api<Item>("/v2/capabilities", { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted)
          setTools([...(data.tools || []), ...(data.skills || [])]);
      })
      .catch(() => {
        /* The published version identifiers remain available without optional labels. */
      });
    return () => controller.abort();
  }, []);
  const [left, setLeft] = useState(initial);
  const [right, setRight] = useState("");
  const first = catalog.find((p) => p.id === left) || catalog[0];
  const second =
    catalog.find((p) => p.id === right && p.id !== first?.id) ||
    catalog.find((p) => p.id !== first?.id);
  if (!first || !second)
    return <Panel title="对比场景">至少需要两个场景。</Panel>;
  const sides = [first, second];
  return (
    <Panel title="对比场景">
      <div className="role-pair">
        {sides.map((p, index) => (
          <div key={index} className="role-column">
            <Field label={index === 0 ? "第一个场景" : "第二个场景"}>
              <select
                value={p.id}
                onChange={(e) =>
                  index === 0
                    ? setLeft(e.target.value)
                    : setRight(e.target.value)
                }
              >
                {catalog.map((row) => (
                  <option
                    key={row.id}
                    value={row.id}
                    disabled={row.id === sides[1 - index].id}
                  >
                    {row.id} · {row.title}
                  </option>
                ))}
              </select>
            </Field>
            <h3>{p.title}</h3>
            {p.role_contract ? (
              <RoleFacts
                role={p.role_contract}
                tools={tools}
                agent={caseRoleAgent(agents, p.id, "analyze")}
              />
            ) : (
              <p>暂无资料说明。</p>
            )}
          </div>
        ))}
      </div>
    </Panel>
  );
}
