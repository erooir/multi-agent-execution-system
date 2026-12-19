import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { adminSession } from "./admin-session";
import { workspacePage } from "./workspace-navigation";

test("系统资产包可预览和重复导入，损坏的文件不会触发写入", async ({ page }) => {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  const name = "可迁移的合成助手" + Date.now();
  const saved = await page.request.post("/api/v2/agents", {
    data: {
      name,
      capabilities: ["structured_transform"],
      tool_ids: ["structured_transform"],
      modalities: ["structured"],
    },
  });
  expect(saved.ok()).toBeTruthy();
  const agent = await saved.json();
  expect(
    (await page.request.post("/api/v2/agents/" + agent.id + "/publish")).ok(),
  ).toBeTruthy();
  let imports = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/api/v2/system-assets/import")) imports++;
  });
  await page.goto("/");
  await workspacePage(page, "设置");
  await page.getByRole("button", { name: "系统资产", exact: true }).click();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出系统资产" }).click();
  const buffer = await readFile(await (await downloaded).path());
  const data = JSON.parse(buffer.toString());
  expect(data.format).toBe("hangzhi.library/1");
  expect(data.entries.find((r: any) => r.key === agent.id)?.spec.name).toBe(
    name,
  );
  expect(
    data.entries.filter((r: any) => r.key.startsWith("system-")),
  ).toHaveLength(0);
  const upload = page.getByLabel("资产包文件");
  const confirm = page.getByRole("button", { name: /确认导入/ });
  await upload.setInputFiles({
    name: "invalid.json",
    mimeType: "application/json",
    buffer: Buffer.from("not JSON"),
  });
  await expect(page.getByText(/无法识别这个文件/)).toBeVisible();
  await expect(confirm).toHaveCount(0);
  await upload.setInputFiles({
    name: "assets.json",
    mimeType: "application/json",
    buffer,
  });
  await expect(confirm).toContainText(
    "确认导入 " + data.entries.length + " 项",
  );
  expect(imports).toBe(0);
  await confirm.click();
  await expect(
    page.getByText(
      "导入完成。新增 0 项，已有 " + data.entries.length + " 项。",
      { exact: false },
    ),
  ).toBeVisible();
  expect(imports).toBe(1);
  const after = await (await page.request.get("/api/v2/agents")).json();
  expect(
    after.filter((a: any) => a.name === name).map((a: any) => a.id),
  ).toEqual([agent.id]);
});

test("配套资料齐全时返回同一新建页，替换草稿须确认，不默认授权模型", async ({
  page,
}) => {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  const project = await (
    await page.request.post("/api/v2/projects", {
      data: { name: "配套原件" + Date.now() },
    })
  ).json();
  let sampleRequests = 0;
  page.on("request", (r) => {
    if (r.url().includes("demo-sample")) sampleRequests++;
  });
  let current: any;
  await page.route("**/api/v2/casework/catalog*", async (route) => {
    const response = await route.fetch();
    const rows = await response.json();
    current = rows.find((row: any) => row.id === "G03");
    current.requires_inputs = false;
    await route.fulfill({ response, json: rows });
  });
  await page.goto("/?project=" + project.id);
  const goal = page.getByRole("textbox", { name: "任务目标", exact: true });
  await goal.fill("这是未提交的草稿");
  await workspacePage(page, "场景分析");
  const select = page
    .locator(".cc-card")
    .filter({ hasText: "G03 ·" })
    .getByRole("button", { name: "用配套原件新建" });
  await select.click();
  await page.keyboard.press("Escape");
  await workspacePage(page, "新建任务");
  await expect(goal).toHaveValue("这是未提交的草稿");
  await workspacePage(page, "场景分析");
  await select.click();
  await page.getByRole("button", { name: "替换草稿" }).click();
  await expect(goal).toHaveValue(current.case_request.goal);
  await expect(page.getByLabel(/允许模型处理/)).not.toBeChecked();
  const submitted = page.waitForRequest(
    (req) =>
      req.method() === "POST" && req.url().endsWith("/api/v2/task-cases"),
  );
  await page.route("**/api/v2/task-cases", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({
          status: 409,
          json: { detail: { message: "原件已撤回。" } },
        })
      : route.continue(),
  );
  await page.getByRole("button", { name: "创建任务", exact: true }).click();
  expect((await submitted).postDataJSON()).toMatchObject({
    project_id: project.id,
    scenario_id: current.id,
    title: current.title,
    goal: current.case_request.goal,
    output_requirements: current.outputs.join("、"),
    mode: "cloud",
    public_egress_authorized: false,
  });
  await expect(page.getByText("原件已撤回。")).toBeVisible();
  await expect(goal).toHaveValue(current.case_request.goal);
  expect(sampleRequests).toBe(0);
});
