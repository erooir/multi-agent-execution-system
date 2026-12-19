import { currentGroup, workspacePage } from "./workspace-navigation";
import { test, expect } from "@playwright/test";
import { adminSession } from "./admin-session";

test("普通用户可从统一入口提交任务，原有问答 API 不会绕过资料授权", async ({
  page,
  browser,
  baseURL,
}) => {
  test.setTimeout(105_000);
  const manager = await browser.newContext({ baseURL });
  const stamp = Date.now();
  try {
    const login = await adminSession(manager);
    expect(login.ok()).toBeTruthy();
    await page.goto("/");
    await page.getByRole("button", { name: /注册任务账号/ }).click();
    await page.getByLabel("用户名", { exact: true }).fill("ask_" + stamp);
    await page.getByLabel("显示名", { exact: true }).fill("问答验收");
    await page
      .getByLabel("密码", { exact: true })
      .fill("synthetic-question-" + stamp);
    const signed = page.waitForResponse((r) =>
      r.url().endsWith("/api/auth/register"),
    );
    await page.getByRole("button", { name: "注册并登录", exact: true }).click();
    const register = await signed;
    expect(register.status()).toBe(201);
    const user = (await register.json()).user;
    await expect(page.getByText("还没有可用的工作空间")).toBeVisible();
    expect(user.role).toBe("requester");
    const projectResponse = await manager.request.post("/api/v2/projects", {
      data: { name: "自然语言验收-" + stamp },
    });
    expect(projectResponse.ok()).toBeTruthy();
    const project = await projectResponse.json();
    const settings = await manager.newPage();
    await settings.goto("/");
    await workspacePage(settings, "设置");
    await settings
      .getByRole("button", { name: "空间与成员", exact: true })
      .click();
    const accounts = settings
      .getByRole("row")
      .filter({ hasText: user.username });
    await accounts.getByRole("button", { name: "修改账号" }).click();
    const dialog = settings.getByRole("dialog");
    await dialog.getByLabel("显示名", { exact: true }).fill("任务用户" + stamp);
    await dialog.getByRole("button", { name: "保存", exact: true }).click();
    await expect(accounts).toContainText("任务用户" + stamp);
    const row = settings.getByRole("row").filter({ hasText: project.name });
    await row.getByRole("button", { name: "管理成员", exact: true }).click();
    await dialog
      .getByRole("checkbox", { name: new RegExp(user.username) })
      .check();
    await dialog.getByRole("button", { name: "保存", exact: true }).click();
    await expect(row).toContainText("任务用户" + stamp);
    await page.getByRole("button", { name: "重新检查权限" }).click();
    await expect(currentGroup(page)).toHaveAttribute(
      "data-project-id",
      project.id,
    );
    for (const [name, content] of [
      [
        "海冰年度观测表",
        [
          {
            kind: "policy",
            start_year: 2000,
            target_year: 2004,
            baseline_years: [2000, 2002],
            extent_unit: "km²",
          },
          ...[10, 12, 14, 11, 9].map((extent, i) => ({
            year: 2000 + i,
            month: 9,
            hemisphere: "N",
            extent,
          })),
        ],
      ],
      ["内部办公用品清单", [{ item: "文件夹", quantity: 42 }]],
    ]) {
      expect(
        (
          await manager.request.post("/api/v2/data-assets", {
            data: {
              project_id: project.id,
              name,
              modality: "structured",
              media_type: "application/json",
              content,
              source_id: name,
              provenance: "synthetic",
              classification: name === "海冰年度观测表" ? "public" : "local",
            },
          })
        ).ok(),
      ).toBeTruthy();
    }
    const calls: string[] = [];
    page.on("request", (req) => {
      if (req.url().includes("/api/v2/"))
        calls.push(new URL(req.url()).pathname);
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/questions");
    await expect(currentGroup(page)).toHaveAttribute(
      "data-project-id",
      project.id,
    );
    await expect(page.getByRole("link", { name: "管理工作台" })).toHaveCount(0);
    const question =
      "请复算北半球 9 月海冰范围，2004 年比 2000 至 2002 年基线平均少多少？在这五年中排名第几？";
    // The unified portal submits task cases, including at the old /questions URL.
    await page
      .getByRole("textbox", { name: "任务目标", exact: true })
      .fill(question);
    await expect(page.getByLabel(/允许模型处理/)).not.toBeChecked();
    const posted = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" &&
        r.url().endsWith("/api/v2/task-cases"),
    );
    await page.getByRole("button", { name: "创建任务", exact: true }).click();
    const created = await posted;
    expect(created.status()).toBe(201);
    expect(created.request().postDataJSON()).toEqual({
      project_id: project.id,
      goal: question,
      output_requirements: "",
      mode: "cloud",
      title: "",
      max_cost_cny: 2,
      public_egress_authorized: false,
      idempotency_key: expect.any(String),
    });
    const goal = page.locator(".taskcase-goal").filter({ hasText: question });
    await expect(goal).toBeVisible();
    const taskUrl = "/api/v2/task-cases/" + (await created.json()).id;
    const task = await (await page.request.get(taskUrl)).json();
    expect(task.public_egress_authorized).toBe(false);
    expect(task.goal).toBe(question);
    await page.reload();
    await expect(goal).toBeVisible();
    const submitted = await page.request.post("/api/v2/questions", {
      data: {
        project_id: project.id,
        question: "仅根据《海冰年度观测表》概括哪些年份有记录？",
        idempotency_key: "ask-" + stamp,
      },
    });
    expect(submitted.status()).toBe(202);
    const unavailable = await submitted.json();
    expect(unavailable.status).toBe("failed");
    expect(unavailable.missing.join("")).toContain("没有获准");
    const own = await (
      await page.request.get("/api/v2/questions?project_id=" + project.id)
    ).json();
    expect(own).toHaveLength(1);
    expect(own[0].id).toBe(unavailable.id);
    const record = await (
      await page.request.get("/api/v2/questions/" + own[0].id)
    ).json();
    expect(record.status).toBe("failed");
    expect(record.answer).toBeFalsy();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
    expect(
      calls.every(
        (path) =>
          path === "/api/v2/question-projects" ||
          path === "/api/v2/task-cases" ||
          path.startsWith("/api/v2/task-cases/"),
      ),
    ).toBeTruthy();
    for (const path of [
      "bootstrap",
      "agents",
      "tasks",
      "data-assets",
      "workers",
    ])
      expect((await page.request.get("/api/v2/" + path)).status()).toBe(403);
    await page.goto("/manage");
    await expect(page).toHaveURL(
      new URL("/?project=" + project.id, baseURL).href,
    );
    await expect(page.locator(".taskcase-create")).toBeVisible();
    await accounts.getByRole("button", { name: "修改账号" }).click();
    await dialog.getByLabel("允许登录").uncheck();
    await dialog.getByRole("button", { name: "保存", exact: true }).click();
    await expect(accounts).toContainText("已停用");
    expect((await page.request.get("/api/auth/me")).status()).toBe(401);
  } finally {
    await manager.close();
  }
});
