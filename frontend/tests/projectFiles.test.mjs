import test from "node:test";
import assert from "node:assert/strict";
import { projectSnapshot, selectProject } from "../src/projectFiles.ts";

function source(path, body = "示例") {
  const file = new File([body], path.split("/").at(-1));
  Object.defineProperty(file, "webkitRelativePath", { value: "应用/" + path });
  return file;
}

test("a project snapshot preserves relative paths, line endings and Unicode offsets", async () => {
  const selection = selectProject([
    source("前端/index.ts", "乙"),
    source("api/index.ts", "甲📦\r\nx"),
    source(".git/config.ini"),
    source("node_modules/lib/index.ts"),
    source("../outside.md"),
    source("client.secrets.json"),
    source("package-lock.json"),
    source("test.exe"),
    source("docs/.env.local"),
  ]);
  assert.equal(selection.skipped, 7);
  const file = await projectSnapshot(selection);
  assert.equal(file.name, "应用.project.txt");
  assert.equal(
    await file.text(),
    'HANGZHI-PROJECT/1\n["api/index.ts",5]\n甲📦\r\nx\n["前端/index.ts",1]\n乙\n',
  );
});

test("a directory selection can be narrowed, and binary or sensitive files never enter the upload", async () => {
  const selection = selectProject([
    source("a.ts", "a\0b"),
    source("b.py", "print(1)"),
  ]);
  await assert.rejects(projectSnapshot(selection), /a.ts/);
  selection.entries.shift();
  assert.doesNotMatch(await (await projectSnapshot(selection)).text(), /a.ts/);
  await assert.rejects(
    projectSnapshot(
      selectProject([source("sample.js", "-----BEGIN RSA PRIVATE KEY-----")]),
    ),
    /密钥/,
  );
  await assert.rejects(
    projectSnapshot(
      selectProject([source("readme.md", new Uint8Array([0xff]))]),
    ),
    /UTF-8/,
  );
  assert.throws(() => selectProject([source("dist/entry.js")]), /没有可提交/);
});

test("environment lookups remain readable but literal credentials require removal", async () => {
  const fromEnv =
    "const apiKey = process.env.API_KEY; const password = import.meta.env.DEMO;";
  assert.match(
    await (
      await projectSnapshot(selectProject([source("config.ts", fromEnv)]))
    ).text(),
    /process.env/,
  );
  await assert.rejects(
    projectSnapshot(
      selectProject([
        source("config.json", '{"password":"synthetic-value-only"}'),
      ]),
    ),
    /密钥/,
  );
});
