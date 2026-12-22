# scripts — 自动化规范门禁脚本（v3.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

零第三方依赖的可执行校验门禁（Python 3.10+ / Node.js 18+）：

- `scripts/check-all.py`：一键质量门禁总入口（串联全库一致性、安全、反 72 宗罪、Hooks 适配器、对抗自测与全部参考工程切片）
- `scripts/check-ai-sins.py`：COM-020 反愚蠢行为与反七大罪的源码及回复门禁（支持按规则编号行内豁免，禁止豁免 TLS 校验关闭与恒真假断言）
- `scripts/adversarial-fuzz.py`：持续自我对抗性测试引擎（验证 `hooks/adapter.py` 与 `scripts/check-ai-sins.py` 的绕过与误拦边界）
- `scripts/check-citations.py`：COM-011 引用可验伪校验（四大编号定义源、位置式引用拦截、`>` 引文逐行比对、裸路径与相对链接断链、「小节标题」存在性校验、正文行内双引号摘录与 `文件路径「小节标题」：「引文」` 指定小节核验）
- `scripts/check-spec-integrity.py`：规范库结构完整性、四大编号定义源四方一致性与硬编码本机路径泄露检测
- `scripts/check-security-hygiene.py`：COM-013 / COM-017 通用安全基线扫描（密钥泄露、XSS 注入点、Go `http.DefaultClient`、PHP `unserialize`/`global`）
- `scripts/check-import-path.py`：前端导入路径校验（`frontend/rules/import-path.md` 可执行形态，按源码语法检查；工具配置见 [导入检查入口](../frontend/rules/import-path.md#运行检查)）
- `scripts/import-path-syntax.cjs`：供 `check-import-path.py` 调用的 Node.js 源码导入语法解析辅助脚本
- `scripts/check-python-reference.py`：Python 后端参考切片测试运行器（确保至少存在实际执行并通过的用例）
- `scripts/check-skills.py`：独立建议 Skill 库与三源兜底校验
- `scripts/check-writing.py`：写作规范示例与反 AI 味自检
- `scripts/check-dogfood.py`：狗食原则自检（FE-005 禁墓碑注释、无主裸 TODO、参考代码单函数 ≤50 行 / 参数 ≤4 个、全库 100% 路径基准覆盖）
- `scripts/node-alias-loader.mjs`：零依赖 Node.js 18+ `@/` 别名解析器（供前端参考切片测试使用）
- `scripts/node-reference-reporter.mjs`：Node.js 参考切片测试报告器（确保至少存在一个未跳过且通过的叶子用例）
- `scripts/test-scripts.py`：校验脚本自身的单元测试套件
- `scripts/pre-commit.sh`：可直接挂载到 `.git/hooks/pre-commit` 的本地提交门禁脚本（自动探测 `python3` / `python`）

TypeScript、Vue 3、React 和小程序的参考测试至少要有一个未跳过且通过的用例。空文件、全部跳过、待实现用例，或只有子用例均未运行的分组，都不能通过；原生测试失败也仍会阻塞。
