# 导入路径

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析，首段为 `common/`、`frontend/` 或 `backend/`。见 `<SPEC_ROOT>/README.md`「路径基准」。本文 `src/*` 指业务项目根下源码，与规范库路径含义不同。

业务项目统一 `@/` 绝对路径：移动引用方文件时不改它的 `import` 语句。

## 范围

- 约束业务项目源码（Vue 系 `src/`、React/Next.js `src/` 或项目根、小程序 `miniprogram/`）。
- 不约束：构建配置 glob 与 CSS `url()`、规范库 `.md` 示例代码、第三方裸包
  （`vue`、`dayjs`、`@arco-design/web-vue` 等 `@scope/pkg` 形态不受影响）。

## 别名

- 只允许单一业务别名 `@/`，禁止 `@components` 等多别名。
- Vue：`@/` = `src/`（`tsconfig paths {"@/*":["src/*"]}` + `vite resolve.alias {"@": "./src"}`）。
- React / Next.js：见 `frontend/frameworks/react/README.md` 与 `frontend/frameworks/react/nextjs/README.md`；Vite React 与 Vue 同构配 `paths` + `resolve.alias`，Next.js 使用内置 `tsconfig.json` `paths` 别名。
- 小程序：`@/` = `miniprogram/`（`tsconfig baseUrl:"." + paths {"@/*":["miniprogram/*"]}`，
  由开发者工具 `typescript` 编译插件解析，无需第三方插件）。
- 测试映射：Vitest 沿用 vite alias；Jest（`ts-jest`）配
  `moduleNameMapper {"^@/(.*)$": "<rootDir>/src/$1"}`（小程序侧指向 `<rootDir>/miniprogram/$1`）。

## 禁用相对

- `from './…'`、`from '../…'` 一律违规，含同目录兄弟文件；跨目录必须 `@/`。
- 覆盖静态 `import` / `export … from`、动态 `import()`（含路由懒加载）与 `require()`。
- CSS `@import` / `url()` 与模板静态资源豁免。

## 后缀

- `@/` 导入一律带文件后缀：`.vue` 必带，`.ts/.js` 必带。
- `/index` 结尾视同带后缀：`@/api/index` 合法；`@/api`、`@/logic/foo` 违规
  （后者改 `@/logic/foo.ts`）。
- Vue 链配 `allowImportingTsExtensions`（要求 `noEmit`，与 `vue-tsc --noEmit` 同构）。
  小程序链（`CommonJS` + `node` 解析 + 有 `outDir`）若未启用该选项，纯 TS 文件经同目录 `index.ts` 重导出并以 `/index` 结尾引用，不得裸名引用。是否启用检查 `tsconfig` 的 `allowImportingTsExtensions` 字段。

## 运行检查

在规范库根运行 `python3 scripts/check-import-path.py <业务源码目录>`。目录应选业务源码入口，例如 Vue 的 `src` 或小程序的 `miniprogram`，不是整个工作区。由维护者在业务工作区外准备 Node.js 和 npm 安装的 TypeScript，并把这套工具的 `node` 与 `tsc` 放到宿主 PATH。只有扫描到 `.vue` 才需要在同一 npm 安装位置准备 `@vue/compiler-sfc`。命令行和 Hook 共用一套检查，不运行被检查项目的配置或依赖，也不自动安装解析工具。

检查静态、动态导入及 `require()` 的字面量路径，跨行也识别；不把注释、字符串示例、组件模板或 CSS 当作导入，也不推断运行时变量拼成的路径。退出码 0 表示已扫描的文件没有违规；1 表示发现违规；2 表示检查未完成，例如缺少解析工具或源码无法解析。使用 `--json` 时同时检查退出码；`checked: 0` 表示没有检查到源码，不是对业务项目的验收。文件路径和行号指向导入字符串所在行。

## 迁移

- 增量：新代码一律 `@/`；存量文件改动时顺手把该文件内相对导入转掉，不单独立项全量重写。

## 检查清单

- [ ] 无 `./` / `../` 相对导入（含动态 `import()` 与 `export … from`）
- [ ] `@/` 全部带文件后缀或 `/index` 结尾
- [ ] 别名唯一，无新增业务别名
- [ ] `tsconfig paths` 与构建侧 alias 双配（Vue：vite；小程序：开发者工具插件；Jest：`moduleNameMapper`）
- [ ] 小程序链未开 `allowImportingTsExtensions` 时，纯 TS 经 `index` 重导出
