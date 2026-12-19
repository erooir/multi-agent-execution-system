import { reasonNames } from "./domain.ts";

export const signedOut = "hangzhi:session-expired";

export function taskFailure(code?: string) {
  return (
    (code && reasonNames[code]) ||
    "这次未能完成任务。请检查资料和任务要求，或联系管理员查看运行记录。"
  );
}

const labels: Record<string, string> = {
  name: "名称",
  title: "标题",
  goal: "任务目标",
  description: "说明",
  project_id: "工作空间",
  output_requirements: "交付要求",
  max_cost_cny: "费用上限",
  input_refs: "所选资料",
  file: "文件",
  username: "用户名",
  password: "密码",
  members: "工作空间成员",
  instructions: "智能体说明",
  public_egress_authorized: "模型使用授权",
  interval_seconds: "执行间隔",
  expires_at: "有效期",
};

function validationMessage(error: any) {
  const name = labels[error?.loc?.at(-1)] || "输入内容";
  const limits = error?.ctx || {};
  switch (error?.type) {
    case "missing":
      return "请填写" + name;
    case "string_too_short":
      return name + "至少需要 " + limits.min_length + " 个字";
    case "string_too_long":
      return name + "最多可填 " + limits.max_length + " 个字";
    case "less_than_equal":
      return name + "不能超过 " + limits.le;
    case "greater_than":
      return name + "需要大于 " + limits.gt;
    default:
      return "请检查" + name + "的格式";
  }
}

async function requestError(response: Response, path: string) {
  const { detail } = await response.json().catch(() => ({}));
  const status = response.status;
  const code = detail?.code;
  const message = typeof detail === "string" ? detail : detail?.message;
  if (
    status === 401 &&
    !path.startsWith("/auth/") &&
    typeof window !== "undefined"
  )
    window.dispatchEvent(new Event(signedOut));
  const fallback: Record<number, string> = {
    401:
      path === "/auth/login"
        ? "用户名或密码不正确，请重试。"
        : "登录已过期，请重新登录。",
    403: "当前账号没有这项操作的权限。",
    404: "记录不存在，可能已被删除。",
    409: "记录已经变化，请刷新后重试。",
    413: "文件过大，请缩小后再上传。",
    422: "请检查填写的内容。",
    429: "请求过于频繁，请稍后再试。",
  };
  const text =
    (code && reasonNames[code]) ||
    (Array.isArray(detail) && detail.length
      ? [...new Set(detail.map(validationMessage))].slice(0, 3).join("。")
      : typeof message === "string" &&
          /[\u4e00-\u9fa5]/.test(message) &&
          message.length < 450
        ? message
        : fallback[status] || "服务暂时没有完成请求，请稍后再试。");
  return new ApiError(text, status, code);
}

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}
async function request(path: string, options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  const read = (options.method || "GET").toUpperCase() === "GET";
  // Never replay a mutation. A failed acknowledgement may still mean the task was created.
  for (let attempt = 0; ; attempt++) {
    const timeout = AbortSignal.timeout(read ? 30000 : 600000);
    const signal = options.signal
      ? AbortSignal.any([options.signal, timeout])
      : timeout;
    try {
      const response = await fetch("/api" + path, {
        ...options,
        headers,
        signal,
        credentials: "same-origin",
      });
      if (response.ok) return response;
      if (!read || attempt || ![502, 503, 504].includes(response.status))
        throw await requestError(response, path);
      await response.body?.cancel();
    } catch (e) {
      if (options.signal?.aborted || e instanceof ApiError) throw e;
      if (timeout.aborted)
        throw new ApiError(
          read
            ? "读取超时，请重试。"
            : "等待时间过长，请先刷新记录确认提交结果。",
          408,
        );
      if (!read || attempt)
        throw new ApiError(
          read
            ? "暂时连不上服务，请稍后重试。"
            : "未收到服务确认，请先刷新记录核对操作结果。",
          0,
        );
    }
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
}

export async function api<T = any>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await request(path, options);
  if (response.status === 204) return undefined as T;
  try {
    return await response.json();
  } catch (e) {
    if (options.signal?.aborted) throw e;
    throw new ApiError("服务返回的内容不完整，请刷新后重试。", response.status);
  }
}
export const post = (path: string, body: unknown = {}) =>
  api(path, { method: "POST", body: JSON.stringify(body) });
export const put = (path: string, body: unknown = {}) =>
  api(path, { method: "PUT", body: JSON.stringify(body) });
export const remove = (path: string) => api(path, { method: "DELETE" });
export const idPath = (kind: string, id: string) =>
  `/v2/${kind}/${encodeURIComponent(id)}`;

export async function readAssetContent(id: string) {
  const response = await request(idPath("data-assets", id) + "/content");
  const mediaType = response.headers.get("content-type") || "";
  if (mediaType.includes("application/json")) return response.json();
  if (mediaType.startsWith("text/")) return response.text();
  return { binary: true, media_type: mediaType };
}
