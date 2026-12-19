import { test, expect } from "@playwright/test";
import { adminSession } from "./admin-session";
import { group, workspacePage } from "./workspace-navigation";

test("当前交付的 30 个场景跨两个空间共用发布版本，自己的资料只关联到选中的任务", async ({
  page,
}) => {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  const create = async (name: string) =>
    (
      await page.request.post("/api/v2/projects", {
        data: { name: name + Date.now() },
      })
    ).json();
  const first = await create("场景甲"),
    second = await create("场景乙");
  const bootstrap = async (id: string) =>
    (
      await page.request.get("/api/v2/bootstrap?scope=current&project_id=" + id)
    ).json();
  const before = await bootstrap(first.id);
  const idVersions = (state: any) =>
    state.agents
      .filter((a: any) => a.edition_executor)
      .map((a: any) => [a.id, a.current_version, a.updated_at])
      .sort();
  expect(idVersions(before)).toHaveLength(32);
  expect(idVersions(await bootstrap(second.id))).toEqual(idVersions(before));
  const file = await page.request.post("/api/v2/data-assets", {
    data: {
      name: "自带的合成观测",
      source_id: "test",
      source_version: "1",
      provenance: "公开合成测试",
      modality: "structured",
      media_type: "application/json",
      project_id: second.id,
      classification: "public",
      content: [
        { year: 2025, value: 50 },
        { year: 2026, value: 52 },
      ],
    },
  });
  expect(file.ok()).toBeTruthy();
  const source = await file.json();
  const activity: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST") activity.push(new URL(r.url()).pathname);
  });
  await page.goto("/manage?view=casework&project=" + first.id);
  const cards = page.locator(".cc-card");
  await expect(cards).toHaveCount(30);
  for (const name of ["战场情报", "地理态势", "科技情报"]) {
    await page.locator(".cc-chip").filter({ hasText: name }).click();
    await expect(cards).toHaveCount(10);
  }
  await group(page, second.id).click();
  await expect(cards).toHaveCount(30);
  await page.getByLabel("搜索场景").fill("G03");
  await expect(cards).toHaveCount(1);
  await cards.getByText(/任务目标和所需资料/).click();
  const goal = await cards.locator("details p").first().textContent();
  await cards.getByRole("button", { name: "用自己的资料新建" }).click();
  await expect(page).toHaveURL(new RegExp("/\\?project=" + second.id + "$"));
  await expect(
    page.getByRole("textbox", { name: "任务目标", exact: true }),
  ).toHaveValue(goal!);
  await page.getByText("从工作空间选择", { exact: true }).click();
  await page.getByLabel(/自带的合成观测/).check();
  await expect(page.getByLabel(/允许模型处理/)).not.toBeChecked();
  await page.getByRole("button", { name: "创建任务", exact: true }).click();
  await expect(page.locator(".taskcase-overview")).toBeVisible();
  const id = new URL(page.url()).searchParams.get("task_case");
  const task = await (
    await page.request.get("/api/v2/task-cases/" + id)
  ).json();
  expect(task.project_id).toBe(second.id);
  expect(task.input_refs).toEqual([source.id]);
  expect(task.edition_case_id).toBeFalsy();
  expect(task.public_egress_authorized).toBe(false);
  expect(activity).toEqual([
    "/api/v2/task-cases",
    "/api/v2/task-cases/" + id + "/materials",
  ]);
  await group(page, first.id).click();
  await expect(
    page.getByRole("textbox", { name: "任务目标", exact: true }),
  ).toHaveValue("");
  await expect(page.locator(".wb-task-row")).toHaveCount(0);
  await workspacePage(page, "场景分析");
  await expect(cards).toHaveCount(30);
  expect(idVersions(await bootstrap(second.id))).toEqual(idVersions(before));
});

test("流程图在首次打开、移动宽度和重新适配后完整居中", async ({ page }) => {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  await page.goto("/manage?view=casework");
  await page.locator(".cc-card").first().getByText("查看流程").click();
  const canvas = page.getByRole("dialog").locator(".graph .react-flow").first();
  const centered = () =>
    canvas.evaluate((root) => {
      const frame = root.getBoundingClientRect();
      const nodes = Array.from(root.querySelectorAll(".react-flow__node")).map(
        (n) => n.getBoundingClientRect(),
      );
      const l = Math.min(...nodes.map((n) => n.left)) - frame.left,
        r = frame.right - Math.max(...nodes.map((n) => n.right));
      const t = Math.min(...nodes.map((n) => n.top)) - frame.top,
        b = frame.bottom - Math.max(...nodes.map((n) => n.bottom));
      return (
        nodes.length === 3 &&
        frame.width > 0 &&
        Math.min(l, r, t, b) > 0 &&
        Math.abs(l - r) < 8 &&
        Math.abs(t - b) < 8
      );
    });
  for (const width of [1440, 390, 1200]) {
    await page.setViewportSize({ width, height: 890 });
    await expect.poll(centered).toBe(true);
  }
  const viewport = canvas.locator(".react-flow__viewport");
  const prior = await viewport.getAttribute("style");
  await canvas.getByRole("button", { name: "放大", exact: true }).click();
  await expect.poll(() => viewport.getAttribute("style")).not.toBe(prior);
  await canvas.getByRole("button", { name: "居中显示全部步骤" }).click();
  await expect.poll(centered).toBe(true);
});
