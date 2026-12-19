import assert from "node:assert/strict";
import test from "node:test";
import {
  agentGrants,
  catalogMatches,
  eligibleAgents,
  toolGroup,
} from "../src/toolCatalogModel.ts";

test("目录按部署条目的实际标识分类，检索覆盖中文分组、操作名和工具标识", () => {
  const tool = {
    id: "series.baseline_anomaly",
    name: "baseline_anomaly",
    label: "基线异常",
  };
  assert.equal(toolGroup(tool), "analysis");
  assert.equal(toolGroup({ id: "data.read_source" }), "sources");
  assert.equal(toolGroup({ id: "evidence.pdf_page" }), "evidence");
  assert.equal(toolGroup({ id: "project.query", kind: "mcp" }), "mcp");
  assert.equal(toolGroup({ id: "external.example" }), "other");
  assert.equal(catalogMatches(tool, "统计 BASELINE", "统计与空间分析"), true);
  assert.equal(catalogMatches(tool, "MCP", "统计与空间分析"), false);
});

test("系统工具按智能体许可与发布版本匹配，不再依赖当前工作空间", () => {
  const item = { id: "geo.overlay_area", version: 1, checksum: "current" };
  const base = {
    id: "authorized",
    project_id: "p",
    status: "published",
    current_version: 2,
    role_contract: { grants: [item.id] },
    tool_refs: [{ tool_id: item.id, version: 1 }],
    runtime_bindings: { tools: [item] },
  };
  const candidates = [
    base,
    ...[
      { status: "draft" },
      { status: "disabled" },
      { current_version: 0 },
      { role_contract: { grants: [] } },
      { tool_refs: [] },
      { tool_refs: [{ tool_id: item.id, version: 2 }] },
      { runtime_bindings: { tools: [{ ...item, checksum: "old" }] } },
      { runtime_bindings: { tools: [{ ...item, version: 2 }] } },
      { runtime_bindings: undefined },
    ].map((override) => ({ ...base, id: "excluded", ...override })),
  ];
  assert.deepEqual(eligibleAgents(candidates, item, "tools"), [base]);
  assert.deepEqual(
    eligibleAgents(candidates, { ...item, checksum: undefined }, "tools"),
    [],
  );
});

test("文档技能包按版本匹配持有智能体，其依赖不自动成为智能体工具授权", () => {
  const skill = {
    id: "evidence-analysis",
    version: "1.0.0",
    checksum: "s",
    required_tools: ["list_sources"],
  };
  const agent = {
    project_id: "p",
    status: "published",
    current_version: 1,
    skill_refs: [{ skill_id: skill.id, version: skill.version }],
    runtime_bindings: { skills: [skill] },
  };
  assert.deepEqual(eligibleAgents([agent], skill, "skills"), [agent]);
  assert.deepEqual(eligibleAgents([agent], skill, "tools"), []);
});

test("技能使用发布时绑定的工具。别名、版本升级和失效授权能分别处理", () => {
  const tool = {
    id: "custom",
    name: "safe_read",
    version: 2,
    label: "读取目录",
  };
  const skill = {
    id: "example",
    version: 3,
    required_tools: ["read", "custom"],
    tool_bindings: { read: "custom" },
    name: "文档检索",
  };
  const form = {
    skill_refs: [{ skill_id: skill.id, version: "3" }],
    tool_refs: [],
  };
  const catalog = { tools: [tool], skills: [skill] };
  assert.deepEqual(agentGrants(form, catalog), {
    stale: [],
    missing: ["读取目录"],
    required: [tool],
  });
  const old = agentGrants(
    { ...form, tool_refs: [{ tool_id: "custom", version: 1 }] },
    catalog,
  );
  assert.deepEqual(old.stale[0].replacement, { tool_id: "custom", version: 2 });
  assert.deepEqual(
    agentGrants({ ...form, tool_refs: [old.stale[0].replacement] }, catalog),
    { stale: [], missing: [], required: [] },
  );
  assert.equal(
    agentGrants(form, { tools: [tool], skills: [] }).stale[0].replacement,
    undefined,
  );
});
