import { expect, test } from "@playwright/test";
import { adminSession } from "./admin-session";
import { workspacePage } from "./workspace-navigation";

test("读取场景失败时可原地重试，工具服务延迟不影响场景选择", async ({
  page,
}) => {
  expect((await adminSession(page.context())).ok()).toBeTruthy();
  const project = await (
    await page.request.post("/api/v2/projects", {
      data: { name: "目录恢复" + Date.now() },
    })
  ).json();
  let attempts = 0,
    migrationCalls = 0;
  page.on("request", (r) => {
    if (/casework\/(install|.*demo-sample)/.test(r.url())) migrationCalls++;
  });
  await page.route("**/api/v2/casework/catalog*", async (route) => {
    attempts++;
    if (attempts <= 2) return route.fulfill({ status: 503, json: {} });
    return route.continue();
  });
  await page.route("**/api/v2/capabilities", (r) =>
    r.fulfill({ status: 503, json: {} }),
  );
  await page.goto("/manage?view=casework&project=" + project.id);
  await page.getByRole("button", { name: "重新读取" }).click();
  await expect(page.locator(".cc-card")).toHaveCount(30);
  expect(attempts).toBe(3);
  await page
    .locator(".cc-card")
    .first()
    .getByRole("button", { name: "用自己的资料新建" })
    .click();
  const goal = page.getByRole("textbox", { name: "任务目标", exact: true });
  await expect(goal).not.toHaveValue("");
  await goal.fill("暂时保留的合成目标");
  await workspacePage(page, "场景分析");
  await page
    .locator(".cc-card")
    .last()
    .getByRole("button", { name: "用自己的资料新建" })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "取消", exact: true })
    .click();
  await page
    .getByRole("button", { name: "新建任务", exact: true })
    .first()
    .click();
  await expect(goal).toHaveValue("暂时保留的合成目标");
  expect(migrationCalls).toBe(0);
});
