import type { Item } from "./types.ts";
const modeLabels: Record<string, string> = {
  local: "本地处理",
  cloud: "模型调用",
  rehearsal: "配置演练 · 非推理结果",
};
export const modeName = (mode: string) => modeLabels[mode] || mode || "—";
export const taskTypes: Record<string, string> = {
  autonomous_analysis: "自主任务分析",
  case_analysis: "用例任务",
  structured_transform: "结构化数据整理",
  source_summary: "来源文本整理",
  text_analysis: "文本分析",
  image_inspect: "图片元数据检查",
  image_ocr: "图片 OCR",
  image_understand: "图像理解",
  audio_transcribe: "音频转写",
  video_analyze: "视频分析",
};
export const statusNames: Record<string, string> = {
  candidate: "候选待评测",
  evaluated: "已评测",
  unconfigured: "尚未对接",
  stopped: "已停止",
  accepted: "已受理",
  planning: "规划中",
  queued: "排队中",
  running: "运行中",
  evaluating: "自动评审中",
  revising: "修订中",
  succeeded: "成功",
  partial: "部分交付",
  failed: "失败",
  cancelled: "已取消",
  draft: "草稿",
  published: "已发布",
  disabled: "已停用",
  retired: "已退役",
  destroyed: "已销毁",
  active: "有效",
  revoked: "已撤回",
  released: "已释放",
  abandoned: "异常释放",
  pending: "待执行",
  completed: "已完成",
  uncertain: "结果不确定",
  passed: "通过",
  rejected: "未通过",
  promoted: "已晋升",
  rolled_back: "已回滚",
  ready: "就绪",
  online: "在线",
  offline: "离线",
  healthy: "正常",
  stale: "心跳过期",
  unknown: "未知",
  enabled: "已启用",
  skipped: "已跳过",
  unsupported: "未支持",
};
export function intervalLabel(seconds: number) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "未设置";
  for (const [factor, unit] of [
    [86400, "天"],
    [3600, "小时"],
    [60, "分钟"],
    [1, "秒"],
  ] as const) {
    if (seconds % factor === 0) return "每 " + seconds / factor + " " + unit;
  }
  return "每 " + seconds + " 秒";
}
export const reasonNames: Record<string, string> = {
  task_case_cleanup_pending: "任务正在完成执行清理，请稍后再删除记录。",
  invalid_schedule: "计划时间或任务内容有误，请重新设置计划。",
  schedule_principal_unavailable: "创建计划的账号已停用或没有执行权限。",
  invalid_timestamp: "时间无效，请重新设置。",
  offline_policy: "系统当前为离线模式。",
  worker_unavailable: "后台服务尚未启动。",
  queue_full: "等待中的任务较多，请稍后重试。",
  capacity_exceeded: "系统繁忙，请稍后重试。",
  expired_input: "所选资料已过期，请换用有效资料。",
  revoked_input: "所选资料已经撤回，请重新选择。",
  data_egress_blocked: "资料未获云端外发授权",
  model_input_too_large: "模型上下文超限，请缩小资料或交付范围",
  model_connection_failed: "无法连接模型服务，请检查网络和代理",
  model_timeout: "模型请求超时，可复制任务后重试",
  model_auth_failed: "模型密钥或账户授权无效",
  model_not_configured: "尚未配置模型密钥",
  model_balance_insufficient: "模型账户余额不足",
  model_rate_limited: "模型服务限流，请稍后重试",
  model_service_failed: "模型服务响应失败",
  model_call_failed: "模型未返回有效响应",
  model_call_limit: "达到任务模型调用次数上限",
  tool_call_limit: "达到本轮工具调用次数上限",
  model_output_invalid: "模型结果缺少必要内容，请重试或简化交付要求",
  model_output_truncated: "模型输出被截断，请缩小任务范围",
  ledger_unavailable: "费用记录暂时无法读取，请检查存储位置和权限后重试",
  no_compatible_agent: "没有匹配且已授权的智能体",
  planning_sandbox_unavailable:
    "流程生成组件暂时不可用。请检查平台安装是否完整，修复后可直接重试，已上传的资料会保留。",
  planning_context_changed: "生成流程时资料或可用能力发生了变化，请重新生成。",
  planning_token_limit: "规划内容过长，请精简目标或分批处理资料。",
  planning_timeout: "生成流程超时，请检查模型服务后重试。",
  planning_no_progress:
    "规划连续三次重复同一结果，已停止。可补充资料或调整交付要求后再试。",
  plan_capability_unavailable:
    "尚未生成可执行的流程。请查看流程检查记录，简化目标或补充所需能力后重试。",
  invalid_draft_plan: "草稿生成未通过检查，请补充处理顺序或允许更多规划次数。",
  workflow_reuse_stale: "已发布流程或评测资料已更新，请重新生成流程。",
  capability_version_changed: "原任务使用的工具版本已不可用，请重新选择工具",
  mcp_unavailable: "MCP 服务未完成调用",
  tool_input_invalid: "工具参数或资料格式不符合要求",
  internal_output_invalid: "前一步结果缺少来源或内容不完整",
  insufficient_data: "输入数据不足",
  unsupported_capability: "尚无已验证能力",
  quality_not_met: "未达到质量要求",
  deadline_exceeded: "超过任务时限",
  budget_exhausted: "预算不足",
  execution_uncertain: "调用结果不确定",
  permission_denied: "权限不足",
  data_revoked: "输入已撤回",
  model_unavailable: "模型不可用",
};
export const roles = {
  requester: "任务用户",
  admin: "平台管理员",
  operator: "空间成员",
  reviewer: "只读用户",
};
export const terminal = new Set([
  "succeeded",
  "partial",
  "failed",
  "cancelled",
]);
export const statusTone = (status: string) =>
  [
    "succeeded",
    "passed",
    "published",
    "active",
    "released",
    "ready",
    "healthy",
    "online",
    "promoted",
    "completed",
  ].includes(status)
    ? "good"
    : ["failed", "rejected", "revoked", "abandoned", "destroyed"].includes(
          status,
        )
      ? "bad"
      : [
            "partial",
            "revising",
            "disabled",
            "retired",
            "stale",
            "unknown",
          ].includes(status)
        ? "warn"
        : "neutral";
export const splitList = (value: string) => [
  ...new Set(
    value
      .split(/[,，\n]/)
      .map((x) => x.trim())
      .filter(Boolean),
  ),
];
export function randomId(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") {
    return c.randomUUID();
  }
  if (!c || typeof c.getRandomValues !== "function") {
    throw new Error("浏览器缺少安全的随机数接口，无法生成唯一请求标识");
  }
  const bytes = new Uint8Array(16);
  c.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
  return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10, 16).join("")}`;
}
export function parseObject(value: string, name = "JSON"): Item {
  const parsed = JSON.parse(value || "{}");
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
    throw new Error(`${name} 必须是 JSON 对象`);
  return parsed;
}
export const money = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value) ? value.toFixed(4) : "—";
export const time = (value: any) =>
  value && !isNaN(new Date(value).getTime())
    ? new Date(value).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      })
    : "—";
export function projectItems(items: Item[] | undefined, projectId: string) {
  return (items || []).filter((item) => item.project_id === projectId);
}
export function taskSummary(tasks: Item[]) {
  const done = tasks.filter((t) => terminal.has(t.status));
  return {
    total: tasks.length,
    active: tasks.length - done.length,
    succeeded: done.filter((t) => t.status === "succeeded").length,
    failed: done.filter((t) => t.status === "failed").length,
    terminal: done.length,
  };
}
export function graphLayout(
  items: Item[],
  vertical = false,
): (Item & { graphId: string; position: { x: number; y: number } })[] {
  const byId = new Map(items.map((n) => [String(n.node_id || n.id), n]));
  const depths = new Map<string, number>();
  const depth = (id: string, seen = new Set<string>()): number => {
    if (depths.has(id)) return depths.get(id)!;
    if (seen.has(id)) return 0;
    const next = new Set(seen).add(id);
    const parents = (byId.get(id)?.depends_on || []).filter((p: string) =>
      byId.has(p),
    );
    const result = parents.length
      ? Math.max(...parents.map((p: string) => depth(p, next))) + 1
      : 0;
    depths.set(id, result);
    return result;
  };
  const counts = new Map<number, number>();
  for (const id of byId.keys())
    counts.set(depth(id), (counts.get(depth(id)) || 0) + 1);
  const widest = Math.max(1, ...counts.values());
  const lanes = new Map<number, number>();
  return items.map((n) => {
    const id = String(n.node_id || n.id),
      column = depth(id),
      row = lanes.get(column) || 0;
    lanes.set(column, row + 1);
    const centered = row + (widest - (counts.get(column) || 1)) / 2;
    const position = vertical
      ? { x: centered * 152, y: column * 121 }
      : { x: column * 330, y: centered * 212 };
    return { ...n, graphId: id, position };
  });
}

const mediaExtensions = [
  ".mp3",
  ".mp4",
  ".wav",
  ".flac",
  ".mov",
  ".webm",
  ".m4a",
  ".ogg",
];
const extensions = [
  ".txt",
  ".md",
  ".csv",
  ".json",
  ".jsonl",
  ".pdf",
  ".docx",
  ".xlsx",
  ".geojson",
  ".srt",
  ".vtt",
  ".png",
  ".jpg",
  ".jpeg",
  ".gif",
  ".webp",
  ".bmp",
  ".tif",
  ".tiff",
  ...mediaExtensions,
];

export const uploadAccept = extensions.join(",");
export function uploadIssue(files: File[], referenceCount = 0): string {
  if (files.length + referenceCount > 50)
    return "每次最多提交 50 份资料，请分批添加。";
  let total = 0;
  const names = new Set<string>();
  for (const file of files) {
    const filename = file.name.toLowerCase();
    if (names.has(filename))
      return `已选过同名文件「${file.name}」，请先移除原文件或改名。`;
    names.add(filename);
    const extension = filename.match(/\.[^.]+$/)?.[0] || "";
    if (!extensions.includes(extension))
      return `暂不支持「${file.name}」的格式。`;
    if (!file.size) return `「${file.name}」是空文件，请检查后再添加。`;
    const maxMB = mediaExtensions.includes(extension) ? 128 : 10;
    if (file.size > maxMB * 1_000_000)
      return `「${file.name}」太大，此类型每份最多 ${maxMB} MB。`;
    total += file.size;
    if (total > 128_000_000) return "一次上传合计最多 128 MB，请分批添加。";
  }
  return "";
}
