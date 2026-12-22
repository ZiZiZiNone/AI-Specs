# AI-Specs

给 AI 开发助手用的工程规范和校验脚本。业务项目引用本库，不复制规范文件。

**第一次接入：** 把规范库根目录的绝对路径写进业务项目的 `AGENTS.md`。见[接入模板](INTEGRATION.md#方式一业务项目的-agentsmd推荐作用域最准)。

## 路径基准

`<SPEC_ROOT>` 是本库根目录，不是业务项目根目录。规范里的相对路径从这里算；在业务项目中读取时，拼成 `<SPEC_ROOT>/…`。

## 加载策略

开工前按顺序读**核心必读 4 件**：**本页** → [通用硬规则](common/rules/constitution.md) → [工程原则](common/principles.md) → [任务边界](common/protocol/task-boundary.md)。启用 Hooks 时，适配器还会额外注入基础协作 **4 件**（[任务分析](common/protocol/task-analysis.md) · [用户沟通](common/rules/communication.md) · [交付检查](common/protocol/final-gate.md) · [命令规则](common/rules/command-shell.md)，合计 8 件 `BASE_RULES`）。

只读当前任务命中的部分。没有对应技术栈时，只用通用规则：

| 要做的事 | 从这里开始 |
| --- | --- |
| 从 0 到工业级全链路规划 | [全链路总纲](common/rules/lifecycle-blueprint.md)（按阶段与体量跳读，禁全量通读） |
| 前端开发 | [前端规范](frontend/README.md)，再选 Vue、React、小程序或跨端 App |
| 后端开发 | [后端规范](backend/README.md) → [后端原则](backend/rules/core-principles.md)，再选对应语言 |
| 交付运维 / AI 应用 / 产品实验 | 按需取 [交付运维](common/rules/delivery-and-ops.md) · [AI 应用](common/rules/ai-app-engineering.md) · [产品与实验](common/rules/product-and-analytics.md) |
| 写作 | [写作规范](writing/README.md)，只选当前场景 |
| 查具体规则或找 Skill | [规范索引](INDEX.md)；未指定 Skill 且任务需要时再看 [Skill 入口](skills/README.md) |

## 工作流

1. [定清任务与权限](common/protocol/task-analysis.md)，再动手。
2. 实跑命中的校验。例如改 PHP 就跑 PHP 检查。缺工具、跳过或没跑，不算通过。
3. 按[交付检查](common/protocol/final-gate.md)核对结果。执行命令前看[命令规则](common/rules/command-shell.md)。

## 安装与运行

改动本规范库后，在库根运行 `python3 scripts/check-all.py`。缺少任一工具或检查失败，命令都会报错。提交前也要处理警告。

只想验证某个参考工程？加 `--stack`，例如 `python3 scripts/check-all.py --stack php`。这不会运行全库检查，也不能替代业务项目自己的测试。

[接入与自动校验](INTEGRATION.md) · [Hooks 配置](hooks/README.md) · [报告规范问题](REPORTING.md)
