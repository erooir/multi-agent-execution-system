import { test, expect } from "@playwright/test";

test("真实浏览器：上游接入、失败保留、任务完成、双视角、复制、事件续传与产物权限", async ({
  page,
  playwright,
}) => {
  const name = `浏览器验收-${Date.now()}`;
  await page.goto("/manage");
  await page
    .getByLabel("用户名", { exact: true })
    .fill(process.env.HANGZHI_SMOKE_USERNAME || "admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.HANGZHI_SMOKE_PASSWORD || "synthetic-browser-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "主导航" })).toBeVisible();
  if (process.env.HANGZHI_BROWSER_CLOUD_SMOKE === "1")
    await page.context().storageState({ path: "../.local/browser-auth.json" });
  const created = await page.request.post("/api/v2/projects", {
    data: { name, description: "浏览器自动验收，仅含合成资料" },
  });
  expect(created.ok()).toBeTruthy();
  const project = await created.json();
  const source = await page.request.post("/api/v2/data-assets", {
    data: {
      project_id: project.id,
      name,
      source_id: name,
      source_version: "1",
      modality: "structured",
      media_type: "application/json",
      content: [
        { name: "A", amount: 2 },
        { name: "B", amount: 3 },
      ],
      classification: "local",
      provenance: "合成上游接口验收",
    },
  });
  expect(source.ok()).toBeTruthy();
  await page.goto("/manage?view=tasks");
  await page.locator(".wb-group-row").filter({ hasText: name }).click();
  await page
    .locator("main")
    .getByRole("button", { name: "按已有流程执行", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  const settings = await page.request.get(
    "/api/v2/bootstrap?scope=current&include_library=false",
  );
  expect(settings.ok()).toBeTruthy();
  const { system } = await settings.json();
  await expect(dialog.getByLabel("执行模式")).toHaveValue(
    system.offline ? "local" : "cloud",
  );
  await dialog.getByLabel("任务类型").selectOption("structured_transform");
  await dialog.getByLabel("任务名称", { exact: true }).fill(name);
  await dialog
    .getByLabel("任务目标", { exact: true })
    .fill(`规范化来源 ${name} 的记录并保留字段。`);
  await expect(
    dialog
      .getByRole("combobox", { name: "执行模式", exact: true })
      .getByRole("option", { name: "模型调用", exact: true }),
  ).toHaveCount(0);
  await dialog.getByText("处理时限与交付要求（可选）").click();
  await dialog.getByLabel("排队优先级").selectOption("interactive");
  await dialog
    .getByRole("button", { name: "预览执行方案", exact: true })
    .click();
  await expect(dialog.getByRole("status")).toContainText("预检查通过");
  const fault = "**/api/v2/tasks/preflight";
  await page.route(fault, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        detail: {
          code: "fixture_unavailable",
          message: "合成故障：预检查暂不可用",
        },
      }),
    }),
  );
  await dialog.getByRole("button", { name: "提交并自动执行" }).click();
  await expect(dialog.getByRole("alert")).toContainText("合成故障");
  await expect(dialog.getByLabel("任务名称", { exact: true })).toHaveValue(
    name,
  );
  await page.unroute(fault);
  const accepted = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/v2/tasks") &&
      response.request().method() === "POST",
  );
  await dialog.getByRole("button", { name: "提交并自动执行" }).click();
  const task = await (await accepted).json();
  expect(task.request.service_class).toBe("interactive");
  const full = await (
    await page.request.get("/api/v2/tasks/" + task.id)
  ).json();
  expect(full.snapshot.agents[0].agent_id).toBe("system-structured_transform");
  await expect(page.locator(".task-strip .badge")).toHaveText("成功", {
    timeout: 20000,
  });
  await page.getByRole("button", { name: "执行图与实例", exact: true }).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(1);
  await page
    .getByRole("button", { name: "结构化数据整理", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /运行实例/ })
    .click();
  await page.getByRole("button", { name: "查看所属任务" }).click();
  await expect(page.locator(".task-strip .badge")).toHaveText("成功");
  await page.getByRole("button", { name: /结果与产物/ }).click();
  await expect(page.locator(".quality-results")).toContainText("记录格式");
  await expect(page.locator(".quality-results .check-fail")).toHaveCount(0);
  await page.getByRole("button", { name: "查看内容", exact: true }).click();
  await expect(
    page.getByRole("dialog").getByRole("columnheader", { name: "amount" }),
  ).toBeVisible();
  await expect(page.getByRole("dialog").locator("tbody tr")).toHaveCount(2);
  await page.getByRole("dialog").getByLabel("筛选产物记录").fill("B");
  await expect(page.getByRole("dialog").locator("tbody tr")).toHaveCount(1);
  await expect(page.getByRole("dialog").locator("tbody tr")).toContainText("3");
  await page.keyboard.press("Escape");
  const detail = await (
    await page.request.get(`/api/v2/tasks/${task.id}`)
  ).json();
  expect(detail.snapshot.scheduling.policy_version).toBe(
    "interactive-aging-v1",
  );
  const artifact = detail.result.artifacts[0].id;
  expect(
    (await page.request.get(`/api/v2/artifacts/${artifact}/download`)).status(),
  ).toBe(200);
  const anonymous = await playwright.request.newContext({
    baseURL: process.env.HANGZHI_BROWSER_URL || "http://127.0.0.1:8000",
  });
  expect(
    (await anonymous.get(`/api/v2/artifacts/${artifact}/download`)).status(),
  ).toBe(401);
  await anonymous.dispose();
  const last = detail.events.at(-1).sequence;
  const resumed = await page.request.get(`/api/v2/tasks/${task.id}/stream`, {
    headers: { "Last-Event-ID": String(last - 1) },
  });
  expect(await resumed.text()).toContain(`id: ${last}`);
  await page.getByRole("button", { name: "复制为新任务" }).click();
  await expect(
    page.getByRole("dialog").getByLabel("任务名称", { exact: true }),
  ).toHaveValue(`${name}（重试）`);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(
    page
      .locator("tr")
      .filter({ has: page.getByTitle(task.id, { exact: true }) })
      .locator(".badge"),
  ).toHaveText("成功");
  await page
    .getByRole("button", { name: "工作台·任务中心", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "运行统计", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".monitor-grid strong")).toHaveCount(4);
  await expect(page.locator(".latency-value")).not.toContainText("暂无样本");
  const metrics = await (
    await page.request.get(`/api/v2/metrics?project_id=${project.id}`)
  ).json();
  expect(metrics.latency.sample_count).toBe(1);
  expect(metrics.latency.p50_seconds).toBeGreaterThan(0);
  const windowChanged = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v2/metrics?") &&
      new URL(response.url()).searchParams.get("window_hours") === "168",
  );
  await page.getByLabel("观测统计窗口").selectOption("168");
  expect((await windowChanged).ok()).toBeTruthy();
  await expect(page.locator(".latency-value")).not.toContainText("暂无样本");
  await page.screenshot({
    path: `../.local/browser-iteration.png`,
    fullPage: true,
  });
});

test("浏览器查看已完成真实云任务的MCP参数、结果和证据", async ({ browser }) => {
  test.skip(
    process.env.HANGZHI_BROWSER_CLOUD_SMOKE !== "1",
    "真实云任务检查需显式启用；离线CI不创建或读取云端验收运行",
  );
  const context = await browser.newContext({
    storageState: "../.local/browser-auth.json",
    baseURL: process.env.HANGZHI_BROWSER_URL || "http://127.0.0.1:8000",
  });
  try {
    const tasks = await (await context.request.get("/api/v2/tasks")).json();
    const task = tasks.find(
      (item: any) =>
        item.status === "succeeded" &&
        item.request.mode === "cloud" &&
        item.tool_calls?.some((call: any) => call.kind === "mcp"),
    );
    test.skip(!task, "本环境尚无真实云端MCP验收记录；CI不调用付费模型");
    const page = await context.newPage();
    const project = (
      await (await context.request.get("/api/v2/projects")).json()
    ).find((p: any) => p.id === task.project_id);
    await page.goto("/manage?view=tasks");
    await page
      .locator(".wb-group-row")
      .filter({ hasText: project.name })
      .click();
    await page
      .locator("tr")
      .filter({ has: page.getByTitle(task.id, { exact: true }) })
      .getByRole("button")
      .first()
      .click();
    await page.getByRole("button", { name: /^工具与技能/ }).click();
    const row = page
      .locator("tr")
      .filter({ hasText: "mcp.tables.aggregate" })
      .filter({ hasText: "已完成" })
      .first();
    await row.getByRole("button", { name: "查看输入与输出" }).click();
    await expect(page.getByRole("dialog")).toContainText('"groups"');
    await expect(page.getByRole("dialog")).toContainText('"result_checksum"');
    await page.keyboard.press("Escape");
    await page.screenshot({
      path: "../.local/browser-tools.png",
      fullPage: true,
    });
  } finally {
    await context.close();
  }
});
