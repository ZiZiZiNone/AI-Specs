# 许愿式编程自动门禁

路径基准为规范库根 <SPEC_ROOT>。见 `README.md`「路径基准」。

本目录提供 Python 3.10+ 适配器。JS、TS、Vue 文件的导入检查另外需要已由宿主准备的工具，见 [导入检查入口](../frontend/rules/import-path.md#运行检查)。Hook 仅在当前文件能归入 Vue、React 或小程序时做导入检查，缺工具则报告未完成。已确认的后端文件或尚无法区分前后端的文件不套用前端别名规则；混合目录可把已确认的前端源码目录单独交给上述命令检查，JS/TS 行为测试要求不变。用户沟通、进度、选型与验证依照 `common/rules/communication.md`、`common/rules/reusability.md` 和 `common/protocol/final-gate.md`。

## 接入

1. 本库使用项目级 `.codex/hooks.json`。其它项目复制到各自的项目配置，并把脚本改为规范库绝对路径。Codex 在 Hooks 页面审查并信任后生效。
2. Claude Code 将 `hooks/settings.example.json` 中的配置合并到 `.claude/settings.json`，同样替换路径及 Python 命令。保持 `PostToolUseFailure` 启用，失败命令也要有记录。
3. Antigravity 使用项目级 `.agents/hooks.json`（已随本库内置），其他项目可复制 `hooks/antigravity.example.json` 到 `.agents/hooks.json` 或全局 `~/.gemini/config/hooks.json` 并替换 `<YOUR_SPEC_ROOT>`。**勿在同一仓库同时挂载项目级 `.agents/hooks.json` 和全局 `~/.gemini/config/hooks.json`**（宿主会合并多处配置并顺序执行，造成重复触发）。适配器以 `--antigravity` 输出 camelCase protojson 且一律返回退出码 `0`（阻断走 `{"decision": "deny"}` 与 `{"decision": "continue"}`）。用 `python3 hooks/test_antigravity.py` 验证。
4. 用 `python3 hooks/test_hooks.py` 验证 Claude/Codex 适配器。在接入后的会话中查宿主的 Hooks 页面，确认事件已加载且命令可运行。`/hooks` 可查看支持该命令的宿主配置。

跨栈实测用 `python3 hooks/test_scope_acceptance.py`（另需 Go 和可用的 C 编译器）。它运行两个临时项目的真实测试，按固定名单核对规则。Java 的 Maven 对照用 `python3 hooks/test_maven_acceptance.py`（另需 Maven 与 JDK 17+）。Rust 的套件范围对照运行 `python3 hooks/test_rust_acceptance.py`（需 Cargo 和 Rust 编译器）。C++ 的构建、缺工具、无关测试和过期结果对照运行 `python3 hooks/test_cpp_acceptance.py`（需 Linux、CMake、CTest、C++ 编译器和 Make）。C 源码与无关测试的对照运行 `python3 hooks/test_c_acceptance.py`（需 Linux、CMake、CTest、C 编译器和 Make）。Kotlin/JVM 的直接 JUnit 对照运行 `python3 hooks/test_kotlin_acceptance.py`（工具配置见 [Kotlin 入口](../backend/kotlin/README.md)）。Swift 的 SwiftPM / Swift Testing 对照运行 `python3 hooks/test_swift_acceptance.py`（需 Linux Swift 6.4.4）。Ruby 独立项目的 Minitest 对照运行 `python3 hooks/test_ruby_acceptance.py`（需 Linux Ruby 3.4.13）。Dart 独立 VM 套件用 `python3 hooks/test_dart_acceptance.py`（Linux Dart 3.14.4，使用锁定的本地依赖缓存）。Zig 单模块用 `python3 hooks/test_zig_acceptance.py`（Linux Zig 0.17.1）。这些命令不启动 Codex 或 Claude，不能替代原生回归。

原生回归用 `python3 hooks/test_native.py codex` 或 `python3 hooks/test_native.py claude`。可用 `--executable` 指定 CLI。Windows Codex 优先使用 MXC 沙箱。模型响应由本地夹具提供。

宿主接口见 [Codex Hooks](https://learn.chatgpt.com/docs/hooks) 与 [Claude Code Hooks](https://code.claude.com/docs/en/hooks)。其它宿主可以接自定义 JSON 适配层，确认事件和退出码契约后再声明覆盖。

## 模块清单与规则入口边界

- **核心适配器与状态**：`adapter.py`（Claude/Codex 与通用 JSON 入口）、`antigravity_adapter.py`（Antigravity camelCase protojson 适配）、`engineering.py`（项目归属与规则路由）、`session_state.py`（临时状态机与跨进程锁）、`worktree.py`（工作区改动快照）、`verification_inputs.py`（受控验证输入指纹）。
- **分栈定向核验器**：`*_verify.py`（`c_verify.py`、`cpp_verify.py`、`dart_verify.py`、`dotnet_verify.py`、`kotlin_verify.py`、`ruby_verify.py`、`swift_verify.py`、`zig_verify.py`）。
- **测试与验收脚本**：`test_hooks.py`、`test_antigravity.py`、`test_native.py`、`test_dotnet_acceptance.py` 及其他 `test_*_acceptance.py`。
- **入口规则边界**：`MANDATORY_FOUR`（`antigravity_adapter.py`，必读四件：`README.md`、`common/rules/constitution.md`、`common/principles.md`、`common/protocol/task-boundary.md`）是 Antigravity 写入与非只读命令前 `RULES-ENTRY` 门禁的最小入口集；`BASE_RULES`（`adapter.py`，8 份）在此基础上补充 `common/protocol/task-analysis.md`、`common/rules/communication.md`、`common/protocol/final-gate.md`、`common/rules/command-shell.md`，供 Claude/Codex 适配器的 `--load-rules engineering` 使用。

## 强制检查与可观察范围

Antigravity 契约限制：其 `PostToolUse` 仅在失败时传入 `error`，不提供命令 `stdout`、`stderr` 或整数 `exit_code`；`Stop` 也不提供最终回复正文。因此 Antigravity 适配器**无法**检查测试输出中的实际执行/跳过用例数、`--load-rules` 输出截断或 `Stop` 最终回复正文，这些项须按 `common/protocol/final-gate.md` 结合真实证据验收。

| 时点 | 可硬性检查 | 边界 |
|---|---|---|
| 开工 | 先读通用入口，再按改动加载命中的规则。输出截断时按提示逐份加载 | 未知目标不预读所有语言。宿主提供目标路径时才能在写入前拦截 |
| 进度 | 动手前用中文说目标和验收，后续有实质变化时用中文更新。用户明确要求静默时从其约定 | 依赖宿主提供本轮消息与下一次事件 |
| 开发和测试 | 每个项目和语言各自验证。检查类型要匹配：行为测试、语法检查、构建不能互相代替 | 空跑、全跳过、只跑筛选用例都不算通过。是否覆盖了用户需要的行为还要另验 |
| 汇报 | 检查本轮变更后的退出码、虚假通过和汇报正文。常规汇报过长、堆技术细节会打回。明确要求的正式报告过写作检查 | 只检查宿主给出的回复。Stop 可要求重写，宿主管理已经展示的内容和重试上限 |

改了源码，就从该语言的项目根目录运行检查。Hook 按变更路径和就近项目配置判断，不因为别处有配置就加载那里的规则。同一目录改了 Python 和 JavaScript，也要各跑一套。新需求会清空旧结果，相关改动后要重验。

同一个 JavaScript 包可以包含多个框架。能从文件确定时，优先读该框架，例如 `.vue` 或小程序的 `.wxml`；普通 `.tsx` 本身不等于 React。自动工具识别不了归属时，先从项目配置和实际任务确认，再按各框架要求校验。包级测试通过不证明每个框架的改动都被测到。

从项目根只跑示例或指定少数用例，不算完成核对。Hook 可识别完整 Python unittest 套件、Go 模块递归测试，以及从改动所属模块执行且有实际用例结果的 Maven 测试。Rust 从所属 Cargo 项目运行 `cargo test`，可以添加不选择用例的常用选项（如 `--locked`）。只跑库、单个测试目标或指定用例时，不计为完整套件。Maven 用 `mvn test`（可加 `-B`）；只选类、跳过测试或在另一个模块跑都不算。其他入口没有可识别的执行记录时，说明实际跑了什么、哪些行为仍未验证。

如果业务项目的完整 Python unittest 套件要用 `discover -s tests`，可由项目维护者在该 Python 项目根保存 `.ai-specs-checks.json`：

```json
{"unittest": {"start_directory": "tests"}}
```

把它随项目提交，再按原命令实跑。不需要此文件就不要添加。Hook 只接受与本轮开始时 Git 里的普通文件一致的声明，不执行文件里的内容，也不把本轮临时改出的目录当整套测试。没有匹配的记录就说未验证。声明不会替代实际测试或证明用例覆盖了用户要求。

只改 SQL 迁移时，Hook 也会找所属后端：用最近、可确认且唯一的项目配置。找不到或有多个同样近的候选时，不猜归属。找到后仍需真实运行该项目的检查；迁移测试应执行脚本并验证已有数据和新写入结果。只跑未读取迁移脚本的单测不能证明迁移可用。部署目标的锁表与回滚要求仍由 [BE-108](../backend/rules/core-principles.md) 规定。

PHP 没有 Composer 或 PHPUnit 配置时，找最近的 `test/run.php` 或 `tests/run.php`；都没有就用工作区根。除了行为测试，Hook 还核对仍存在的改动 PHP 文件是否各跑过 `php -l`。批量、格式和静态检查等完整要求见 [PHP 测试规范](../backend/php/testing.md)，不能把 Hook 通过等同于全部验证通过。

临时新建的 PHP 文件删掉后，如果 Git 能确认它不在改动或暂存中，就不会仅因它要求跑 PHP 测试。删除原本受 Git 跟踪的 PHP 文件仍是改动。

验证命令单独执行，便于宿主观察该命令自身的退出结果。帮助、列举、空跑、管道、组合命令以及输出中自行打印的成功字样不算通过。Codex 把工具调用与同轮运行记录按调用 ID 对应，检查原生结果。明确失败的测试不会被无关的静态检查覆盖。参考工程检查不替代业务项目的行为测试；`--stack` 的通过也不替代本库全量检查。需要本人授权时，应明确当前状态、操作入口及恢复验证的步骤。

改本规范库才用 `scripts/check-all.py` 作为库自身的完整检查。未验证的变更会带到下一轮。用户验收仍按 `common/protocol/task-analysis.md`；宿主不提供结果、无法识别项目或缺工具时，明确说明哪些没验证，不报通过。

适配器发现违规返回退出码 `2`，相同违规再次提交仍会被拦。宿主可限制续跑次数，已经显示的内容由宿主管理。放行默认不输出，开场提供简短的规范指引。会话状态存放于临时目录，仅保留验证结果、命令指纹和必要的校验元数据。
