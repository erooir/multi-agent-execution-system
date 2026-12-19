import { test, expect } from "@playwright/test";
import { adminSession } from "./admin-session";
import { workspacePage } from "./workspace-navigation";

test("场景对比展示实际岗位、工具和授权，系统维护的场景不能被普通编辑覆盖", async ({
  page,
}) => {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  await page.goto("/manage?view=casework");
  await page
    .locator(".cc-card")
    .filter({ hasText: "T01 ·" })
    .getByText("对比", { exact: true })
    .click();
  const columns = page.locator(".role-column");
  await expect(columns).toHaveCount(2);
  await expect(page.getByLabel("第一个场景")).toHaveValue("T01");
  await page.getByLabel("第二个场景").selectOption("G03");
  await expect(columns.first()).toContainText("专业分析");
  await expect(columns.last()).toContainText("交付内容");
  for (const col of [columns.first(), columns.last()]) {
    await expect(col.locator(".role-tools")).toContainText("场景分析");
    await expect(col.locator(".role-tools")).not.toContainText(
      "document.extract",
    );
  }
  await workspacePage(page, "智能体");
  await page.getByRole("searchbox", { name: "搜索", exact: true }).fill("T01");
  await expect(page.locator(".hub-card")).toHaveCount(1);
  await page.locator(".hub-card").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("T01");
  await expect(dialog.getByRole("button", { name: "编辑定义" })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "停用" })).toHaveCount(0);
  await expect(dialog.getByText("试用此版本的本地工具")).toBeVisible();
});
