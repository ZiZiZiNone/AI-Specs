"use strict";

const fs = require("node:fs");
const path = require("node:path");

const languages = new Map([
  ["js", ".js"], ["jsx", ".jsx"], ["ts", ".ts"], ["tsx", ".tsx"],
  ["mjs", ".mjs"], ["mts", ".mts"], ["cjs", ".cjs"], ["cts", ".cts"],
]);

function locate(name, folder) {
  try {
    return require.resolve(name, { paths: [folder] });
  } catch (error) {
    if (error.code !== "MODULE_NOT_FOUND") throw error;
    return null;
  }
}

function loadTypeScript(root, tsc) {
  const installed = locate("typescript", root);
  if (installed) return require(installed);
  if (tsc) {
    const real = fs.realpathSync(tsc);
    const bin = path.dirname(real);
    const candidates = [
      path.join(bin, "..", "lib", "typescript.js"),
      path.join(bin, "node_modules", "typescript", "lib", "typescript.js"),
      path.join(bin, "..", "typescript", "lib", "typescript.js"),
    ];
    const api = candidates.find((candidate) => fs.existsSync(candidate));
    if (api) return require(api);
  }
  throw new Error("缺少 TypeScript：请安装项目锁定版本，或确保 npm 的 tsc 在 PATH 内");
}

function vueScripts(source, file) {
  const folder = path.dirname(file);
  const api = locate("@vue/compiler-sfc", folder) || locate("vue/compiler-sfc", folder);
  if (!api) throw new Error("缺少 Vue SFC 编译器：请安装该 Vue 项目的锁定依赖");
  const { descriptor, errors } = require(api).parse(source, { filename: file });
  if (errors.length) throw new Error("无法解析 Vue 单文件组件");
  return [descriptor.script, descriptor.scriptSetup].filter(Boolean).map((block) => {
    const language = block.lang ?? "js";
    const ext = languages.get(language);
    if (!ext) throw new Error(`不支持的 Vue script 语言：${language}`);
    return { text: block.content, file: file + ext, offset: block.loc.start.offset };
  });
}

function specifier(ts, node) {
  if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
    return node.moduleSpecifier;
  }
  if (ts.isImportEqualsDeclaration(node) && ts.isExternalModuleReference(node.moduleReference)) {
    return node.moduleReference.expression;
  }
  if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) {
    return node.argument.literal;
  }
  if (ts.isCallExpression(node) && (node.expression.kind === ts.SyntaxKind.ImportKeyword ||
      (ts.isIdentifier(node.expression) && node.expression.text === "require"))) {
    return node.arguments[0];
  }
  return undefined;
}

function extract(ts, source, file) {
  const host = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, false);
  const blocks = file.endsWith(".vue") ? vueScripts(source, file) : [{ text: source, file, offset: 0 }];
  const specs = [];
  for (const block of blocks) {
    const tree = block.offset === 0 && block.file === file
      ? host : ts.createSourceFile(block.file, block.text, ts.ScriptTarget.Latest, false);
    if (tree.parseDiagnostics.length) {
      const issue = tree.parseDiagnostics[0];
      const line = host.getLineAndCharacterOfPosition(block.offset + issue.start).line + 1;
      throw new Error(`第 ${line} 行存在语法错误，未完成导入检查`);
    }
    function visit(node) {
      const spec = specifier(ts, node);
      if (spec && ts.isStringLiteralLike(spec)) {
        const pos = block.offset + spec.getStart(tree);
        specs.push({ line: host.getLineAndCharacterOfPosition(pos).line + 1, spec: spec.text });
      }
      ts.forEachChild(node, visit);
    }
    visit(tree);
  }
  return specs;
}

function main(input) {
  const ts = loadTypeScript(input.root, input.tsc);
  return input.files.map((rel) => {
    const file = path.join(input.root, rel);
    try {
      return extract(ts, fs.readFileSync(file, "utf8"), file);
    } catch (error) {
      throw new Error(`${rel}: ${error.message}`);
    }
  });
}

try {
  process.stdout.write(JSON.stringify(main(JSON.parse(fs.readFileSync(0, "utf8")))));
} catch (error) {
  process.stderr.write(error.message + "\n");
  process.exitCode = 2;
}
