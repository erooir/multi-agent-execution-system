import assert from "node:assert/strict";
import test from "node:test";
import { addressFor, readRoute } from "../src/navigation.ts";
import { scenarioStatus } from "../src/taskCases.ts";

test("全部新建任务链接归一到同一地址，保留工作空间", () => {
  for (const url of [
    "/",
    "/manage?view=intake",
    "/?view=intake&tab=tasks",
    "/?view=unknown",
  ]) {
    assert.equal(addressFor(readRoute(url, false, "a")), "/?project=a");
  }
});

test("任务与资料的深链接可反复打开，浏览器回退时不丢记录", () => {
  const url = "/manage?view=tasks&task=abc&project=p";
  assert.equal(
    addressFor(readRoute(url)),
    "/manage?view=workdesk&tab=tasks&project=p&task=abc",
  );
  for (const address of [
    url,
    "/?project=x&task_case=旧任务",
    "/manage?project=p&view=library&asset=a",
    "/manage?view=agents",
    "/manage?view=data&project=p",
  ]) {
    const route = readRoute(address);
    assert.deepEqual(readRoute(addressFor(route)), route);
  }
});

test("任务用户不能通过管理链接载入管理台", () => {
  assert.deepEqual(readRoute("/manage?view=hub&task=t&project=a", true), {
    page: "intake",
    project: "a",
  });
  assert.deepEqual(
    readRoute("/manage?view=operations&project=a&task_case=one", true),
    { page: "intake", project: "a", taskCase: "one" },
  );
  for (const view of ["constructor", "__proto__", "toString"])
    assert.equal(readRoute("/manage?view=" + view).page, "intake");
});

test("仅发布完整并有原件的场景能用配套文件直接运行", () => {
  const ready = {
    published: true,
    requires_inputs: false,
    tools_current: true,
  };
  assert.equal(scenarioStatus(ready), "");
  assert.equal(
    scenarioStatus({ ...ready, requires_inputs: true }),
    "待提供资料",
  );
  assert.equal(
    scenarioStatus({ ...ready, tools_current: false }),
    "流程待更新",
  );
  assert.equal(scenarioStatus({ ...ready, published: false }), "暂未发布");
});
