import { expect, test, type Page } from "@playwright/test";
import { adminSession } from "./admin-session";
import { group, workspacePage } from "./workspace-navigation";

async function openProject(page: Page) {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  const response = await page.request.post("/api/v2/projects", {
    data: { name: "任务入口_" + Date.now() },
  });
  expect(response.status()).toBe(201);
  const project = await response.json();
  await page.goto("/?project=" + project.id);
  await expect(page.locator(".taskcase-create")).toBeVisible();
  return project;
}

const menu = async (page: Page, name: string, operation: string) => {
  await page
    .getByRole("button", { name: name + "的更多操作", exact: true })
    .click();
  await page.getByRole("menuitem", { name: operation, exact: true }).click();
};

test("空间和任务条目可直接操作，新建入口唯一，草稿不跨空间", async ({
  page,
}) => {
  const first = await openProject(page);
  const entry = page.url();
  const goal = page.getByRole("textbox", { name: "任务目标", exact: true });
  await goal.fill("测试草稿与任务创建");
  await page.reload();
  await expect(goal).toHaveValue("测试草稿与任务创建");
  await workspacePage(page, "任务中心");
  await page
    .getByRole("main")
    .getByRole("button", { name: "新建任务", exact: true })
    .click();
  await expect(page).toHaveURL(entry);
  await expect(goal).toHaveValue("测试草稿与任务创建");
  const name = "新空间_" + Date.now(),
    task = "核对我的资料";
  await page.getByRole("button", { name: "新建工作空间", exact: true }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("工作空间名称").fill(name);
  await form.getByRole("button", { name: "创建", exact: true }).click();
  await expect(page.locator(".wb-group-row.is-current")).toContainText(name);
  await expect(goal).toHaveValue("");
  await goal.fill(task);
  await page.getByRole("button", { name: "创建任务", exact: true }).click();
  await expect(page.locator(".taskcase-overview")).toContainText(task);
  const address = page.url();
  await menu(page, task, "重命名任务");
  await form.getByLabel("任务名称").fill("改名之后");
  await form.getByRole("button", { name: "保存" }).click();
  await expect(page.locator(".wb-task-row-title")).toHaveText("改名之后");
  await group(page, first.id).click();
  await expect(goal).toHaveValue("测试草稿与任务创建");
  await page.goBack();
  await expect(page).toHaveURL(address);
  await expect(page.locator(".taskcase-overview h2")).toHaveText("改名之后");
  await menu(page, "改名之后", "使用相同目标新建");
  await expect(goal).toHaveValue(task);
  await menu(page, "改名之后", "删除任务");
  await form.getByRole("button", { name: "删除记录" }).click();
  await expect(page.locator(".wb-task-row")).toHaveCount(0);
  await menu(page, name, "重命名");
  await form.getByLabel("工作空间名称").fill(name + "改名");
  await form.getByRole("button", { name: "保存" }).click();
  await menu(page, name + "改名", "删除工作空间");
  await form.getByRole("button", { name: "永久删除" }).click();
  await expect(
    page.locator(".wb-group-row").filter({ hasText: name }),
  ).toHaveCount(0);
  await group(page, first.id).click();
  await expect(goal).toHaveValue("测试草稿与任务创建");
});

test("工作台汇总暂时不可用时仍能保存任务，切换页面不重放写入", async ({
  page,
}) => {
  const first = await openProject(page);
  await page.route("**/api/v2/bootstrap?*", (r) =>
    r.fulfill({ status: 503, json: {} }),
  );
  await page.reload();
  await expect(page.locator(".taskcase-create")).toBeVisible();
  await expect(page.getByText(/工作台的部分数据暂时无法读取/)).toBeVisible();
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let submitted!: () => void;
  const stored = new Promise<void>((resolve) => {
    submitted = resolve;
  });
  let writes = 0;
  await page.route("**/api/v2/task-cases", async (r) => {
    if (r.request().method() !== "POST") return r.continue();
    writes++;
    const response = await r.fetch();
    submitted();
    await held;
    return r.fulfill({ response });
  });
  await page
    .getByRole("textbox", { name: "任务目标", exact: true })
    .fill("延迟保存的首项任务");
  await page.getByRole("button", { name: "创建任务", exact: true }).click();
  await stored;
  await page.unroute("**/api/v2/bootstrap?*");
  await page.getByRole("button", { name: "工作台·任务中心" }).click();
  await expect(page).toHaveURL(/view=workdesk/);
  release();
  await expect(page.getByText(/已保存任务，可以在原工作空间/)).toBeVisible();
  await page
    .getByRole("button", { name: "新建任务", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("textbox", { name: "任务目标", exact: true }),
  ).toHaveValue("");
  await expect(page.locator(".wb-task-row-title")).toHaveText(
    "延迟保存的首项任务",
  );
  expect(writes).toBe(1);
  await expect(group(page, first.id)).toHaveAttribute("aria-current", "true");
});

test("附件失败时任务和说明仍存在，在同一条任务下补交，不需要接口凭据", async ({
  page,
}) => {
  await openProject(page);
  const file = {
    name: "monthly.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("month,value\nJan,1\nFeb,2\n"),
  };
  const attach = async () => {
    await page.getByLabel("选择任务文件").setInputFiles(file);
    await page.getByRole("checkbox", { name: /我确认所选文件/ }).check();
  };
  await page
    .getByRole("textbox", { name: "任务目标", exact: true })
    .fill("统计 monthly.csv 的合计并核对来源");
  await attach();
  const chooser = page.getByLabel("选择任务文件");
  await chooser.setInputFiles({
    ...file,
    name: "empty.csv",
    buffer: Buffer.alloc(0),
  });
  await expect(page.getByText(/是空文件/)).toBeVisible();
  await chooser.setInputFiles({ ...file, name: "MONTHLY.CSV" });
  await expect(page.getByText(/已选过同名文件/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "移除 monthly.csv", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("checkbox", { name: /我确认所选文件/ }),
  ).toBeChecked();
  const url = "**/api/v2/task-cases/*/materials";
  await page.route(url, (r) =>
    r.fulfill({ status: 503, json: { detail: "合成上传失败" } }),
  );
  await page.getByRole("button", { name: "创建任务", exact: true }).click();
  await expect(page.getByText(/任务已保存，合成上传失败/)).toBeVisible();
  await expect(page.locator(".taskcase-overview")).toBeVisible();
  const id = page.url();
  await page.unroute(url);
  await attach();
  const saved = page.waitForResponse((r) => r.url().endsWith("/materials"));
  await page.getByRole("button", { name: "提交资料", exact: true }).click();
  const response = await saved;
  expect(response.status()).toBe(201);
  const task = await response.json();
  expect(task.input_refs).toHaveLength(1);
  expect(task.public_egress_authorized).toBe(false);
  await page.reload();
  await expect(page).toHaveURL(id);
  await expect(page.locator(".wb-task-row")).toHaveCount(1);
  await expect(page.locator(".taskcase-content")).toContainText("monthly.csv");
});
