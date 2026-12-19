import type { Item } from "./types";

export function mcpConnectorId(tool: Item): string | null {
  if (tool.kind !== "mcp" && tool.adapter !== "mcp") return null;
  return tool.server_id || "project-tables";
}

export const toolGroups = {
  sources: "通用资料",
  mcp: "MCP 表格",
  evidence: "文档与媒体证据",
  analysis: "统计与空间分析",
  media: "多模态读取",
  scripts: "隔离脚本处理",
  other: "其他工具",
};

export function toolGroup(tool: Item): keyof typeof toolGroups {
  if (tool.kind === "mcp") return "mcp";
  const namespace = tool.id.split(".")[0];
  if (namespace === "data") return "sources";
  if (namespace === "evidence") return "evidence";
  if (
    ["document", "image", "pdf", "audio", "video", "media"].includes(namespace)
  )
    return "media";
  if (namespace === "script") return "scripts";
  if (["table", "stats", "series", "geo", "raster"].includes(namespace))
    return "analysis";
  return "other";
}

export type CatalogKind = "tools" | "skills";

export function eligibleAgents(
  agents: Item[],
  spec: Item,
  kind: CatalogKind,
): Item[] {
  const key = kind === "tools" ? "tool_id" : "skill_id";
  const refs = kind === "tools" ? "tool_refs" : "skill_refs";
  return agents.filter((agent) => {
    if (
      agent.status !== "published" ||
      !agent.current_version ||
      !spec.checksum
    )
      return false;
    if (
      kind === "tools" &&
      agent.role_contract &&
      !agent.role_contract.grants?.includes(spec.id)
    )
      return false;
    const matchesVersion = (value: unknown) =>
      String(value) === String(spec.version);
    return (
      agent[refs]?.some(
        (ref: Item) => ref[key] === spec.id && matchesVersion(ref.version),
      ) &&
      agent.runtime_bindings?.[kind]?.some(
        (frozen: Item) =>
          frozen.id === spec.id &&
          matchesVersion(frozen.version) &&
          frozen.checksum === spec.checksum,
      )
    );
  });
}

export function catalogMatches(item: Item, query: string, group?: string) {
  const words = query.trim().toLowerCase().split(/\s+/);
  const text = [item.label, item.name, item.id, item.description, group]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  return words.every((word) => text.includes(word));
}

export const maxToolRefs = 48;
export const maxSkillRefs = 12;

// Match the exact published version, including tool aliases set when a skill was published.
export function agentGrants(form: Item, catalog: Item) {
  const tools: Item[] = catalog.tools;
  const skills: Item[] = catalog.skills;
  const stale: {
    key: "skill_refs" | "tool_refs";
    ref: Item;
    name: string;
    replacement?: Item;
  }[] = [];
  const selected = new Set<string>();
  const missing = new Set<string>();
  const add = new Map<string, Item>();
  for (const ref of form.tool_refs) {
    const tool = tools.find((t) => t.id === ref.tool_id);
    if (!tool || String(tool.version) !== String(ref.version)) {
      stale.push({
        key: "tool_refs",
        ref,
        name: tool?.label || ref.tool_id,
        replacement: tool && { tool_id: tool.id, version: tool.version },
      });
      continue;
    }
    selected.add(tool.id);
    selected.add(tool.name);
  }
  for (const ref of form.skill_refs) {
    const skill = skills.find((s) => s.id === ref.skill_id);
    if (!skill || String(skill.version) !== String(ref.version)) {
      stale.push({
        key: "skill_refs",
        ref,
        name: skill?.name || ref.skill_id,
        replacement: skill && {
          skill_id: skill.id,
          version: String(skill.version),
        },
      });
      continue;
    }
    for (const alias of skill.required_tools || []) {
      const name = skill.tool_bindings?.[alias] || alias;
      if (selected.has(name)) continue;
      const tool = tools.find((t) => t.id === name || t.name === name);
      if (tool) add.set(tool.id, tool);
      missing.add(tool?.label || name);
    }
  }
  return { stale, missing: [...missing], required: [...add.values()] };
}
