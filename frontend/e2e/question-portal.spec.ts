import { currentGroup } from "./workspace-navigation";
import { test, expect } from "@playwright/test";
import { adminSession } from "./admin-session";

test("普通用户可从统一入口提交任务，原有问答 API 仍能依据项目资料交付答复", async ({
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
    const register = await page.request.post("/api/auth/register", {
      data: {
        username: "ask_" + stamp,
        name: "问答验收",
        password: "synthetic-question-" + stamp,
      },
    });
    expect(register.ok()).toBeTruthy();
    const user = (await register.json()).user;
    expect(user.role).toBe("requester");
    const projectResponse = await manager.request.post("/api/v2/projects", {
      data: { name: "自然语言验收-" + stamp },
    });
    expect(projectResponse.ok()).toBeTruthy();
    const project = await projectResponse.json();
    expect(
      (
        await manager.request.put(
          "/api/v2/projects/" + project.id + "/members",
          { data: { members: [user.id] } },
        )
      ).ok(),
    ).toBeTruthy();
    for (const [name, content] of [
      [
        "G03 北极九月海冰年度观测",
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
              classification: "local",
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
    await page.getByLabel("任务目标").fill(question);
    await page.getByText("执行设置", { exact: true }).click();
    await page.getByLabel("处理方式").selectOption("local");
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
      mode: "local",
      max_cost_cny: 2,
      public_egress_authorized: false,
      idempotency_key: expect.any(String),
    });
    const goal = page.locator(".taskcase-goal").filter({ hasText: question });
    await expect(goal).toBeVisible();
    const outcomeUrl =
      "/api/v2/task-cases/" + (await created.json()).id + "/outcome";
    await expect
      .poll(
        async () => (await (await page.request.get(outcomeUrl)).json()).status,
        { timeout: 60_000 },
      )
      .toBe("succeeded");
    const outcome = await (await page.request.get(outcomeUrl)).json();
    expect(outcome.result.citations.length).toBeGreaterThan(0);
    expect(outcome.result.answer).not.toContain("办公用品");
    await page.reload();
    await expect(goal).toBeVisible();
    await expect(page.locator(".taskcase-result")).toContainText(
      outcome.result.answer.slice(0, 15),
    );

    // Keep exercising the separate question contract without a management session.
    const submitted = await page.request.post("/api/v2/questions", {
      data: {
        project_id: project.id,
        question,
        idempotency_key: "ask-" + stamp,
      },
    });
    expect(submitted.status()).toBe(202);
    const questionUrl = "/api/v2/questions/" + (await submitted.json()).id;
    await expect
      .poll(
        async () => (await (await page.request.get(questionUrl)).json()).status,
        { timeout: 60_000 },
      )
      .toBe("succeeded");
    const answer = await (await page.request.get(questionUrl)).json();
    expect(answer.answer).toMatch(
      /(3|三).*?(平方|km|公里)|(少|低|差).*?(3|三)/,
    );
    const own = await (
      await page.request.get("/api/v2/questions?project_id=" + project.id)
    ).json();
    expect(own).toHaveLength(1);
    const summary = await (
      await page.request.get("/api/v2/questions/" + own[0].id)
    ).json();
    expect(summary.status).toBe("succeeded");
    expect(summary.citations.length).toBeGreaterThan(0);
    expect(summary.answer).not.toContain("办公用品");
    expect(summary.answer).toBe(answer.answer);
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
    await expect(page).toHaveURL(new URL("/", baseURL).href);
    await expect(goal).toBeVisible();
  } finally {
    await manager.close();
  }
});
