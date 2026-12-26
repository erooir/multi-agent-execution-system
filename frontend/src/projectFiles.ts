// A project is a single task attachment. Only browser-selected, relative text files
// can enter it. The server never needs a path or a connection to the user's machine.
export type ProjectSelection = {
  name: string;
  entries: { path: string; file: File }[];
  skipped: number;
};

const excludedDirectory =
  /^(node_modules|__pycache__|venv|env|vendor|build|dist|out|target|coverage|cache|bower_components|site-packages|generated)$/i;
const textFile =
  /^(?:Dockerfile|Makefile|CMakeLists\.txt|README|LICENSE|Procfile|.*\.(?:[cm]?[jt]sx?|svelte|vue|html?|css|scss|less|pyi?|ipynb|go|rs|java|kt|kts|scala|[ch]|[ch]pp|[ch]xx|cc|cs|swift|rb|php|r|lua|exs?|dart|fs|m|mm|sql|sh|bash|ps1|bat|cmd|proto|graphql|gradle|mdx?|rst|txt|toml|xml|ya?ml|jsonc?|ini|cfg|properties))$/i;
const excludedFile =
  /(?:^|[._-])(?:secrets?|credentials?|tokens?|passwd|passwords?|private[-_]?key|service[-_]?account|id_rsa|id_ed25519|env|lock|min)(?:[._-]|$)/i;
const sensitiveText =
  /-----BEGIN (?:[\w-]+ )*PRIVATE KEY-----|(?:\b(?:sk-|gh[pousr]_|github_pat_)[a-z\d_-]{20,})|(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)["']?\s*[:=]\s*(?!process\.env\.|os\.(?:getenv|environ)|import\.meta\.env\.)["']?[a-z\d_+./-]{12,}/i;

function safePart(name: string) {
  return (
    !!name &&
    name.length <= 255 &&
    !name.startsWith(".") &&
    !/[<>:"/\\|?*\p{Cc}\p{Cf}\p{Cs}]|[. ]$/u.test(name) &&
    !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name)
  );
}

export function selectProject(files: File[]): ProjectSelection {
  const root = files[0]?.webkitRelativePath?.split("/")[0];
  if (!root || !safePart(root))
    throw new Error("请选择包含源码或说明文件的项目文件夹。");
  const entries: ProjectSelection["entries"] = [];
  const paths = new Set<string>();
  for (const file of files) {
    const [base, ...parts] = file.webkitRelativePath.split("/");
    const path = parts.join("/");
    if (
      root !== base ||
      !path ||
      parts.at(-1) !== file.name ||
      path.length > 800 ||
      !parts.every(safePart) ||
      parts.slice(0, -1).some((part) => excludedDirectory.test(part)) ||
      !textFile.test(file.name) ||
      excludedFile.test(file.name) ||
      paths.has(path)
    )
      continue;
    paths.add(path);
    entries.push({ path, file });
  }
  if (!entries.length)
    throw new Error("该文件夹中没有可提交的源码或文本文件。");
  entries.sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  return {
    name: Array.from(root).slice(0, 138).join(""),
    entries,
    skipped: files.length - entries.length,
  };
}

export async function projectSnapshot(project: ProjectSelection) {
  const parts: BlobPart[] = ["HANGZHI-PROJECT/1\n"];
  const decoder = new TextDecoder("utf-8", { fatal: true });
  const encoder = new TextEncoder();
  let total = (parts[0] as string).length;
  if (project.entries.length > 5000)
    throw new Error("最多可选 5000 个项目文件，请改选子文件夹。");
  for (const { path, file } of project.entries) {
    const tooLarge =
      "项目文件夹连同路径信息最多 10 MB，请移除大文件或改选子文件夹。";
    if (total + file.size > 10_000_000) throw new Error(tooLarge);
    let text: string;
    try {
      text = decoder.decode(await file.arrayBuffer());
    } catch {
      throw new Error(
        "无法读取「" + path + "」，请移除或另存为 UTF-8 后重新选择文件夹。",
      );
    }
    if (text.includes("\0") || sensitiveText.test(text))
      throw new Error(
        "「" + path + "」包含二进制内容或疑似密钥，请移除该文件后再提交。",
      );
    // The reader indexes Unicode code points, not UTF-16 units or UTF-8 bytes.
    const header =
      JSON.stringify([
        path,
        text.replace(/[\u{10000}-\u{10ffff}]/gu, "_").length,
      ]) + "\n";
    total += encoder.encode(header).length + encoder.encode(text).length + 1;
    if (total > 10_000_000) throw new Error(tooLarge);
    parts.push(header, text, "\n");
  }
  return new File(parts, project.name + ".project.txt", { type: "text/plain" });
}
