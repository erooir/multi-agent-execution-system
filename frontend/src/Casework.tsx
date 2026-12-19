import { useEffect, useState } from "react";
import { ArrowRight, Layers3, Search, Users } from "lucide-react";
import { api } from "./api";
import type { Item } from "./types";
import { SectionTitle, Empty, ErrorLine } from "./ui";
import { scenarioStatus } from "./taskCases";
import SemanticEvidence from "./SemanticEvidence";
import { CaseRoleComparison, caseRoleAgent } from "./CaseRoles";
import "./case-catalog.css";

const families: Record<string, string> = {
  B: "战场情报",
  T: "科技情报",
  G: "地理态势",
};

export default function Casework({
  projectId,
  canSubmit,
  agents,
  assets,
  tasks,
  offline,
  onTask,
  onUse,
  onAgent,
  onWorkflow,
}: {
  projectId: string;
  canSubmit: boolean;
  agents: Item[];
  assets: Item[];
  tasks: Item[];
  offline: boolean;
  onTask: (id: string) => void;
  onUse: (row: Item, originals: boolean) => void;
  onAgent: (id: string) => void;
  onWorkflow: (id: string) => void;
}) {
  const [catalog, setCatalog] = useState<Item[]>();
  const [tab, setTab] = useState<"catalog" | "roles" | "semantic">("catalog");
  const [family, setFamily] = useState("all");
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [compareId, setCompareId] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    // The optional workspace identifies the user's permitted originals, never a set of definitions.
    const scope = projectId
      ? "?project_id=" + encodeURIComponent(projectId)
      : "";
    setError("");
    api<Item[]>("/v2/casework/catalog" + scope, { signal: controller.signal })
      .then((rows) => {
        if (!controller.signal.aborted) setCatalog(rows);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [projectId, retry]);
  const list = catalog || [];
  const needle = query.trim().toLowerCase();
  const matches = list.filter(
    (p) =>
      (family === "all" || p.id[0] === family) &&
      [p.id, p.title, p.case_request.goal, ...p.inputs, ...p.outputs]
        .join(" ")
        .toLowerCase()
        .includes(needle),
  );
  return (
    <>
      <SectionTitle
        eyebrow="SCENARIOS"
        title="场景分析"
        description="场景与智能体全系统共用。选择场景后可修改任务要求，提交前不会开始执行。"
      />
      <div className="segmented">
        <button
          className={tab === "catalog" ? "selected" : ""}
          aria-pressed={tab === "catalog"}
          onClick={() => setTab("catalog")}
        >
          <Layers3 size={16} />
          场景目录
        </button>
        <button
          className={tab === "roles" ? "selected" : ""}
          aria-pressed={tab === "roles"}
          onClick={() => setTab("roles")}
        >
          <Users size={16} />
          对比场景
        </button>
        {canSubmit && !offline && (
          <button
            className={tab === "semantic" ? "selected" : ""}
            aria-pressed={tab === "semantic"}
            onClick={() => setTab("semantic")}
          >
            核对公开资料
          </button>
        )}
      </div>
      {tab === "semantic" ? (
        <SemanticEvidence {...{ projectId, assets, tasks, offline, onTask }} />
      ) : error ? (
        <ErrorLine>
          {error}{" "}
          <button onClick={() => setRetry((n) => n + 1)}>重新读取</button>
        </ErrorLine>
      ) : !catalog ? (
        <p role="status">正在读取场景…</p>
      ) : tab === "roles" ? (
        <CaseRoleComparison
          catalog={list}
          agents={agents}
          initial={compareId}
        />
      ) : (
        <>
          <div className="cc-filters">
            {Object.entries({ all: "全部场景", ...families }).map(
              ([id, name]) => (
                <button
                  key={id}
                  onClick={() => setFamily(id)}
                  aria-pressed={family === id}
                  className={"cc-chip" + (family === id ? " on" : "")}
                >
                  {name}{" "}
                  <i>
                    {id === "all"
                      ? list.length
                      : list.filter((p) => p.id.startsWith(id)).length}
                  </i>
                </button>
              ),
            )}
            <label className="cc-search">
              <Search size={16} />
              <input
                aria-label="搜索场景"
                type="search"
                placeholder="按场景、资料或结果查找"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
          </div>
          {!matches.length && (
            <Empty
              title="没有匹配的场景"
              description="试试其他关键词或分类。"
              action={
                <button
                  onClick={() => {
                    setQuery("");
                    setFamily("all");
                  }}
                >
                  清除筛选
                </button>
              }
            />
          )}
          <div className="cc-grid">
            {matches.map((item) => {
              const status = scenarioStatus(item);
              const agent = caseRoleAgent(agents, item.id, "analyze");
              return (
                <article
                  key={item.id}
                  className={"cc-card cc-" + item.id[0].toLowerCase()}
                >
                  <div className="cc-kicker">
                    <span>
                      {item.id} · {families[item.id[0]]}
                    </span>
                    <span className={"cc-state" + (status ? " warn" : "")}>
                      <i />
                      {status || "已配备原件"}
                    </span>
                  </div>
                  <h3>{item.title}</h3>
                  <p className="cc-result">{item.outputs.join("、")}</p>
                  <div className="cc-cta">
                    {canSubmit && (
                      <>
                        {!status && (
                          <button
                            className="cc-primary"
                            onClick={() => onUse(item, true)}
                          >
                            用配套原件新建 <ArrowRight size={14} />
                          </button>
                        )}
                        <button
                          className={status ? "cc-primary" : "cc-ghost"}
                          onClick={() => onUse(item, false)}
                        >
                          用自己的资料新建
                        </button>
                      </>
                    )}
                    <button
                      className="cc-ghost"
                      onClick={() => {
                        setCompareId(item.id);
                        setTab("roles");
                      }}
                    >
                      对比
                    </button>
                  </div>
                  <div className="cc-details">
                    <details>
                      <summary>
                        任务目标和所需资料（{item.inputs.length} 份）
                      </summary>
                      <p>{item.case_request.goal}</p>
                      <ul>
                        {item.inputs.map((name: string) => (
                          <li key={name}>{name}</li>
                        ))}
                      </ul>
                      <p>{item.scope_note}</p>
                      {status && (
                        <p>
                          使用自己的资料时只沿用目标和交付要求，系统会根据实际资料重新规划步骤。
                        </p>
                      )}
                    </details>
                    <div className="cc-links">
                      {agent && (
                        <button
                          className="link-button"
                          onClick={() => onAgent(agent.id)}
                        >
                          查看智能体
                        </button>
                      )}
                      {item.published && (
                        <button
                          className="link-button"
                          onClick={() => onWorkflow(item.workflow_id)}
                        >
                          查看流程
                        </button>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        </>
      )}
    </>
  );
}
