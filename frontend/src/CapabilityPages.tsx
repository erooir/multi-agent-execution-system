import { useEffect, useState } from "react";
import { Boxes, Plus, RefreshCw } from "lucide-react";
import { api, idPath, post } from "./api";
import { parseObject, splitList, time } from "./domain";
import type { Item, Mutation, Notify } from "./types";
import { mcpConnectorId } from "./toolCatalogModel";
import {
  Badge,
  Empty,
  ErrorLine,
  Field,
  FormModal,
  JsonView,
  Modal,
  Panel,
  SectionTitle,
} from "./ui";

type Props = {
  canEdit: boolean;
  isAdmin: boolean;
  mutate: Mutation;
  notify: Notify;
  connectorId?: string;
};

const kindNames: Record<string, string> = {
  skill: "文档技能包",
  agno_toolkit: "Agno 工具包",
  http_tool: "HTTP JSON 工具",
  mcp_server: "MCP 服务",
};

export function SkillImport({
  mutate,
  onClose,
  reload,
}: {
  mutate: Mutation;
  onClose: () => void;
  reload: () => void | Promise<void>;
}) {
  const [file, setFile] = useState<File>();
  return (
    <FormModal
      title="导入文档技能包"
      onClose={onClose}
      submit="导入技能包"
      onSubmit={async () => {
        if (!file) throw new Error("请选择技能包文件");
        const body = new FormData();
        body.append("file", file);
        await mutate(
          () =>
            api("/v2/capability-definitions/skills/import", {
              method: "POST",
              body,
            }),
          "技能已导入。请在扩展管理中检查并发布。",
        );
        await reload();
      }}
    >
      <Field
        label="文档技能包 ZIP"
        hint="选择含 SKILL.md 和参考文档的压缩包。仅接收文本，不能包含可执行文件。"
      >
        <input
          required
          type="file"
          accept=".zip"
          onChange={(e) => setFile(e.target.files?.[0])}
        />
      </Field>
    </FormModal>
  );
}

export default function CapabilityPages({
  canEdit,
  isAdmin,
  mutate,
  notify,
  connectorId,
}: Props) {
  const [definitions, setDefinitions] = useState<Item[]>([]),
    [catalog, setCatalog] = useState<Item>({ tools: [], skills: [] }),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [create, setCreate] = useState<
      "skill" | "http_tool" | "agno_toolkit" | null
    >(null),
    [publish, setPublish] = useState<Item | null>(null),
    [versions, setVersions] = useState<Item | null>(null),
    [mapping, setMapping] = useState("{}"),
    [form, setForm] = useState<Item>({});

  async function load() {
    try {
      const [items, available] = await Promise.all([
        api<Item[]>("/v2/capability-definitions"),
        connectorId ? null : api<Item>("/v2/capabilities"),
      ]);
      setDefinitions(
        items.filter((item) =>
          connectorId
            ? item.kind === "mcp_server" && item.id === connectorId
            : item.kind !== "mcp_server",
        ),
      );
      if (available) setCatalog(available);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, [connectorId]);

  function open(kind: NonNullable<typeof create>) {
    setForm({
      name: "",
      description: "",
      provider: "calculator",
      include_tools: "",
      url: "",
      secret_ref: "",
      input_schema: '{"type":"object","properties":{}}',
      output_schema: '{"type":"object"}',
    });
    setCreate(kind);
  }

  async function action(item: Item, name: string) {
    await mutate(
      () => post(`${idPath("capability-definitions", item.id)}/${name}`),
      `接入能力${name === "revoke" ? "撤销" : "状态"}已更新`,
    );
    await load();
  }

  return (
    <>
      {!connectorId && (
        <SectionTitle
          title="技能与工具扩展"
          actions={
            <>
              <button aria-label="刷新接入能力目录" onClick={() => void load()}>
                <RefreshCw size={17} />
              </button>
              {canEdit && (
                <button onClick={() => open("skill")}>导入文档技能包</button>
              )}
              {isAdmin && (
                <button className="primary" onClick={() => open("http_tool")}>
                  <Plus size={17} /> 接入工具
                </button>
              )}
            </>
          }
        />
      )}
      {error && <ErrorLine>{error}</ErrorLine>}
      {!connectorId && (
        <div className="metric-grid three">
          <div className="metric">
            <span>已登记接入能力</span>
            <strong>{definitions.length}</strong>
          </div>
          <div className="metric">
            <span>可授权工具</span>
            <strong>
              {catalog.tools?.filter((tool: Item) => !mcpConnectorId(tool))
                .length || 0}
            </strong>
          </div>
          <div className="metric">
            <span>可授权技能（Skill）</span>
            <strong>{catalog.skills?.length || 0}</strong>
          </div>
        </div>
      )}
      {loading && <p role="status">正在读取接入配置…</p>}
      {!loading && (
        <Panel title={connectorId ? undefined : "系统扩展"}>
          {definitions.length ? (
            <div className={connectorId ? undefined : "asset-grid"}>
              {definitions.map((item) => (
                <Panel key={item.id}>
                  <div className="row-between">
                    <span className="asset-icon">
                      <Boxes size={23} />
                    </span>
                    <Badge status={item.status} />
                  </div>
                  <h3>{item.name}</h3>
                  <p>{kindNames[item.kind] || item.kind}</p>
                  <p className="muted">
                    平台版本 v{item.current_version || "—"} ·{" "}
                    {item.native_driver || "Agno"}
                  </p>
                  {item.upstream_version && (
                    <small>上游版本 {item.upstream_version}</small>
                  )}
                  <div className="actions">
                    {item.kind === "mcp_server" &&
                      isAdmin &&
                      item.status !== "revoked" && (
                        <button onClick={() => void action(item, "discover")}>
                          原生发现
                        </button>
                      )}
                    {canEdit &&
                      item.can_edit &&
                      (item.kind === "skill" || isAdmin) &&
                      item.status !== "revoked" && (
                        <button
                          onClick={() => {
                            setPublish(item);
                            setMapping("{}");
                          }}
                        >
                          发布新版本
                        </button>
                      )}
                    <button
                      onClick={async () => {
                        try {
                          const history = await api<Item[]>(
                            `${idPath("capability-definitions", item.id)}/versions`,
                          );
                          setVersions({ ...item, history });
                        } catch (e) {
                          notify((e as Error).message, true);
                        }
                      }}
                    >
                      版本
                    </button>
                    {canEdit &&
                      item.can_edit &&
                      item.status === "published" && (
                        <button onClick={() => void action(item, "disable")}>
                          停用
                        </button>
                      )}
                    {canEdit && item.can_edit && item.status === "disabled" && (
                      <button onClick={() => void action(item, "enable")}>
                        启用
                      </button>
                    )}
                    {canEdit &&
                      item.can_edit &&
                      !["revoked", "destroyed"].includes(item.status) && (
                        <button
                          className="danger subtle"
                          onClick={() => void action(item, "revoke")}
                        >
                          撤销
                        </button>
                      )}
                  </div>
                  <JsonView value={item} label="定义与来源元数据" />
                </Panel>
              ))}
            </div>
          ) : (
            <Empty
              title={connectorId ? "未找到此连接器的配置" : "尚未接入外部能力"}
              description={
                connectorId
                  ? undefined
                  : "可导入文档技能包，或由管理员接入只读 HTTP JSON 工具。"
              }
            />
          )}
        </Panel>
      )}

      {create === "skill" && (
        <SkillImport
          mutate={mutate}
          onClose={() => setCreate(null)}
          reload={load}
        />
      )}
      {create && create !== "skill" && (
        <FormModal
          wide
          title="接入外部能力"
          onClose={() => setCreate(null)}
          onSubmit={async () => {
            const base = {
              name: form.name,
              description: form.description,
            };
            const path = create === "agno_toolkit" ? "toolkits" : "tools";
            const body =
              create === "agno_toolkit"
                ? {
                    ...base,
                    provider: form.provider,
                    include_tools: splitList(form.include_tools),
                  }
                : {
                    ...base,
                    url: form.url,
                    secret_ref: form.secret_ref || null,
                    input_schema: parseObject(form.input_schema, "输入 Schema"),
                    output_schema: parseObject(
                      form.output_schema,
                      "输出 Schema",
                    ),
                  };
            await mutate(
              () => post(`/v2/capability-definitions/${path}`, body),
              "接入能力已保存",
            );
            await load();
          }}
        >
          <Field label="接入类型">
            <select
              value={create}
              onChange={(e) =>
                setCreate(
                  e.target.value === "agno_toolkit"
                    ? "agno_toolkit"
                    : "http_tool",
                )
              }
            >
              <option value="agno_toolkit">Agno 工具包</option>
              <option value="http_tool">只读 HTTP JSON 工具</option>
            </select>
          </Field>
          <Field label="名称">
            <input
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </Field>
          <Field label="说明">
            <textarea
              value={form.description}
              onChange={(e) =>
                setForm({ ...form, description: e.target.value })
              }
            />
          </Field>
          {create === "agno_toolkit" && (
            <>
              <Field label="Agno 工具包">
                <select
                  value={form.provider}
                  onChange={(e) =>
                    setForm({ ...form, provider: e.target.value })
                  }
                >
                  <option value="calculator">CalculatorTools · 计算</option>
                  <option value="duckduckgo">DuckDuckGoTools · 公开搜索</option>
                </select>
              </Field>
              <Field
                label="允许功能"
                hint="英文逗号分隔；留空表示该工具包的默认功能。发布前由 Agno 校验。"
              >
                <input
                  value={form.include_tools}
                  onChange={(e) =>
                    setForm({ ...form, include_tools: e.target.value })
                  }
                  placeholder="add, multiply"
                />
              </Field>
            </>
          )}
          {create === "http_tool" && (
            <>
              <Field label="固定 POST URL">
                <input
                  required
                  type="url"
                  value={form.url}
                  onChange={(e) => setForm({ ...form, url: e.target.value })}
                />
              </Field>
              <Field label="密钥引用" hint="只填服务端环境变量名，不填密钥值。">
                <input
                  value={form.secret_ref}
                  onChange={(e) =>
                    setForm({ ...form, secret_ref: e.target.value })
                  }
                />
              </Field>
              <Field label="输入 JSON Schema">
                <textarea
                  className="mono"
                  rows={5}
                  value={form.input_schema}
                  onChange={(e) =>
                    setForm({ ...form, input_schema: e.target.value })
                  }
                />
              </Field>
              <Field label="输出 JSON Schema">
                <textarea
                  className="mono"
                  rows={5}
                  value={form.output_schema}
                  onChange={(e) =>
                    setForm({ ...form, output_schema: e.target.value })
                  }
                />
              </Field>
            </>
          )}
        </FormModal>
      )}

      {publish && (
        <FormModal
          title={`发布「${publish.name}」新版本`}
          onClose={() => setPublish(null)}
          onSubmit={async () => {
            await mutate(
              () =>
                post(
                  `${idPath("capability-definitions", publish.id)}/publish`,
                  {
                    tool_bindings:
                      publish.kind === "skill"
                        ? parseObject(mapping, "工具映射")
                        : {},
                  },
                ),
              "新版本已发布",
            );
            await load();
          }}
        >
          {publish.kind === "skill" ? (
            <Field
              label="工具映射 JSON"
              hint="将技能（Skill）的 allowed-tools 名称映射到平台工具 ID；不会静默扩大权限。"
            >
              <textarea
                className="mono"
                rows={5}
                value={mapping}
                onChange={(e) => setMapping(e.target.value)}
              />
            </Field>
          ) : (
            <p className="note">
              发布会冻结当前定义或原生 MCP 发现快照，历史版本保持不变。
            </p>
          )}
        </FormModal>
      )}

      {versions && (
        <Modal
          wide
          title={`${versions.name} · 版本`}
          onClose={() => setVersions(null)}
        >
          <div className="modal-body">
            {versions.history?.length ? (
              versions.history.map((item: Item) => (
                <article className="record" key={item.id}>
                  <strong>v{item.version}</strong>
                  <p className="muted">
                    {time(item.created_at)} · {item.native_driver || "Agno"} ·{" "}
                    {item.checksum?.slice(0, 16)}
                  </p>
                  <JsonView value={item.spec} label="不可变定义或发现快照" />
                </article>
              ))
            ) : (
              <Empty title="尚未发布版本" />
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
