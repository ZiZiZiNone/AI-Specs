"use strict";

const fs = require("node:fs");
const path = require("node:path");
const utf8 = new TextDecoder("utf-8", { fatal: true });

const languages = new Map([
  ["js", ".js"], ["jsx", ".jsx"], ["ts", ".ts"], ["tsx", ".tsx"],
  ["mjs", ".mjs"], ["mts", ".mts"], ["cjs", ".cjs"], ["cts", ".cts"],
]);

function vueScripts(source, file, parse) {
  const { descriptor, errors } = parse(source, { filename: file });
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

function extract(ts, source, file, parseVue) {
  const host = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, false);
  const blocks = file.endsWith(".vue") ? vueScripts(source, file, parseVue) : [{ text: source, file, offset: 0 }];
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
  const ts = require(input.typescript);
  const parseVue = input.vue ? require(input.vue).parse : null;
  return input.files.map((rel) => {
    const file = path.join(input.root, rel);
    try {
      return extract(ts, utf8.decode(fs.readFileSync(file)), file, parseVue);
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
