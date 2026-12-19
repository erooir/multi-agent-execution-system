import assert from "node:assert/strict";
import test from "node:test";
import {
  graphLayout,
  money,
  parseObject,
  projectItems,
  randomId,
  splitList,
  statusNames,
  taskSummary,
  terminal,
} from "../src/domain.ts";

test("empty task history never creates a success metric", () => {
  assert.deepEqual(taskSummary([]), {
    total: 0,
    active: 0,
    succeeded: 0,
    failed: 0,
    terminal: 0,
  });
  assert.equal(money(null), "—");
  assert.equal(money(undefined), "—");
  assert.equal(money(0), "0.0000");
});
test("partial and cancelled results remain separate from success", () => {
  const values = [
    "accepted",
    "running",
    "succeeded",
    "partial",
    "failed",
    "cancelled",
  ].map((status) => ({ status }));
  assert.deepEqual(taskSummary(values), {
    total: 6,
    active: 2,
    succeeded: 1,
    failed: 1,
    terminal: 4,
  });
  assert.equal(terminal.has("waiting_review"), false);
  assert.equal(statusNames.waiting_review, undefined);
});
test("project view scopes all visible entities by exact project id", () => {
  assert.deepEqual(
    projectItems(
      [
        { id: "a", project_id: "one" },
        { id: "b", project_id: "two" },
        { id: "c" },
      ],
      "one",
    ).map((x) => x.id),
    ["a"],
  );
  assert.deepEqual(projectItems(undefined, "one"), []);
});
test("graph layout follows dependencies, never fabricates sequential edges", () => {
  const nodes = graphLayout([
    { id: "c", depends_on: ["a", "b"] },
    { id: "a", depends_on: [] },
    { id: "b", depends_on: [] },
  ]);
  assert.equal(nodes.find((n) => n.id === "c").position.x, 330);
  assert.equal(nodes.find((n) => n.id === "a").position.x, 0);
  assert.equal(nodes.find((n) => n.id === "b").position.x, 0);
  assert.notEqual(
    nodes.find((n) => n.id === "a").position.y,
    nodes.find((n) => n.id === "b").position.y,
  );
});
test("sibling groups are centred, vertical layouts keep dependency direction", () => {
  const input = [
    { id: "s" },
    { id: "a", depends_on: ["s"] },
    { id: "b", depends_on: ["s"] },
  ];
  for (const vertical of [true, false]) {
    const [s, a, b] = graphLayout(input, vertical).map((n) => n.position);
    const axis = vertical ? "x" : "y",
      forward = vertical ? "y" : "x";
    assert.equal(s[axis], (a[axis] + b[axis]) / 2);
    assert.ok(a[forward] > s[forward] && b[forward] === a[forward]);
  }
});
test("runtime node ids are used instead of database record ids", () => {
  const nodes = graphLayout([
    { id: "record1", node_id: "parse" },
    { id: "record2", node_id: "review", depends_on: ["parse"] },
  ]);
  assert.equal(nodes[1].position.x, 330);
  assert.equal(nodes[1].graphId, "review");
});
test("malformed dependency cycles cannot hang the rendering process", () => {
  assert.equal(
    graphLayout([
      { id: "a", depends_on: ["b"] },
      { id: "b", depends_on: ["a"] },
    ]).length,
    2,
  );
});
test("configuration JSON rejects arrays/null, member lists normalize whitespace", () => {
  assert.throws(() => parseObject("[]"));
  assert.throws(() => parseObject("null"));
  assert.deepEqual(parseObject('{"max_chars":100}'), { max_chars: 100 });
  assert.deepEqual(splitList("one， two\none,,two"), ["one", "two"]);
});
test("image OCR and understanding remain distinct, explicit task capabilities", async () => {
  const { taskTypes } = await import("../src/domain.ts");
  assert.equal(taskTypes.image_ocr, "图片 OCR");
  assert.equal(taskTypes.image_understand, "图像理解");
  assert.equal(statusNames.uncertain, "结果不确定");
});
test("randomId produces RFC 4122 v4 UUIDs with and without crypto.randomUUID", () => {
  const uuidV4 =
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
  assert.match(randomId(), uuidV4);

  const original = globalThis.crypto;
  Object.defineProperty(globalThis, "crypto", {
    configurable: true,
    value: {
      getRandomValues: (arr) => original.getRandomValues(arr),
    },
  });
  try {
    const a = randomId();
    const b = randomId();
    assert.match(a, uuidV4);
    assert.match(b, uuidV4);
    assert.notEqual(a, b);
  } finally {
    Object.defineProperty(globalThis, "crypto", {
      configurable: true,
      value: original,
    });
  }
});

test("上传前统一检查数量、重名和大小，音视频按合计 128 MB 计算", async () => {
  const { uploadIssue } = await import("../src/domain.ts");
  const audio = { name: "audio.M4A", size: 118_000_000 };
  const text = { name: "data.csv", size: 10_000_000 };
  assert.equal(uploadIssue([audio, text], 48), "");
  assert.match(uploadIssue([audio, text], 49), /50 份/);
  assert.match(uploadIssue([audio, text, { name: "1.md", size: 1 }]), /合计/);
  assert.match(uploadIssue([{ ...text, size: text.size + 1 }]), /10 MB/);
  assert.match(uploadIssue([text, { ...text, name: "DATA.CSV" }]), /同名/);
  assert.match(uploadIssue([{ ...text, size: 0 }]), /空文件/);
});
