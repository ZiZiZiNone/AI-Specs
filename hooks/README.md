# 许愿式编程自动门禁

路径基准为规范库根 <SPEC_ROOT>。见 `README.md`「路径基准」。

本目录提供零第三方依赖的 Python 适配器。运行环境为 Python 3.10+。用户沟通、进度、选型与验证依照 `common/rules/communication.md`、`common/rules/reusability.md` 和 `common/protocol/final-gate.md`。

## 接入

1. 本库使用项目级 `.codex/hooks.json`。其它项目复制到各自的项目配置，并把脚本改为规范库绝对路径。Codex 在 Hooks 页面审查并信任后生效。
2. Claude Code 将 `hooks/settings.example.json` 中的配置合并到 `.claude/settings.json`，同样替换路径及 Python 命令。保持 `PostToolUseFailure` 启用，失败命令也要有记录。
3. 用 `python3 hooks/test_hooks.py` 验证适配器。在接入后的会话中查宿主的 Hooks 页面，确认事件已加载且命令可运行。`/hooks` 可查看支持该命令的宿主配置。

跨栈实测用 `python3 hooks/test_scope_acceptance.py`（另需 Go 和可用的 C 编译器）。它运行两个临时项目的真实测试，按固定名单核对规则。此命令不启动 Codex 或 Claude，不能替代下面的原生回归。

原生回归用 `python3 hooks/test_native.py codex` 或 `python3 hooks/test_native.py claude`。可用 `--executable` 指定 CLI。Windows Codex 优先使用 MXC 沙箱。模型响应由本地夹具提供。

宿主接口见 [Codex Hooks](https://learn.chatgpt.com/docs/hooks) 与 [Claude Code Hooks](https://code.claude.com/docs/en/hooks)。其它宿主可以接自定义 JSON 适配层，确认事件和退出码契约后再声明覆盖。

## 强制检查与可观察范围

| 时点 | 可硬性检查 | 边界 |
|---|---|---|
| 开工 | 先读通用入口，再按改动加载命中的规则。输出截断时按提示逐份加载 | 未知目标不预读所有语言。宿主提供目标路径时才能在写入前拦截 |
| 进度 | 动手前用中文说目标和验收，后续有实质变化时用中文更新。用户明确要求静默时从其约定 | 依赖宿主提供本轮消息与下一次事件 |
| 开发和测试 | 每个项目和语言各自验证。检查类型要匹配：行为测试、语法检查、构建不能互相代替 | 空跑、全跳过、只跑筛选用例都不算通过。是否覆盖了用户需要的行为还要另验 |
| 汇报 | 检查本轮变更后的退出码、虚假通过和汇报正文。常规汇报过长、堆技术细节会打回。明确要求的正式报告过写作检查 | 只检查宿主给出的回复。Stop 可要求重写，宿主管理已经展示的内容和重试上限 |

改了源码，就从该语言的项目根目录运行检查。Hook 按变更路径和就近项目配置判断，不因为别处有配置就加载那里的规则。同一目录改了 Python 和 JavaScript，也要各跑一套。新需求会清空旧结果，相关改动后要重验。

从项目根只跑示例或指定少数用例，不能证明整个变更已验收。Hook 能区分从项目根发现的完整 Python unittest 套件、Go 模块递归测试和已识别的局部运行。不支持的选择方式不能替代这两类完整证据；确需另一个测试入口时，交付说明实际跑了什么、哪些行为仍未验证。

PHP 没有 Composer 或 PHPUnit 配置时，找最近的 `test/run.php` 或 `tests/run.php`；都没有就用工作区根。除了行为测试，Hook 还核对仍存在的改动 PHP 文件是否各跑过 `php -l`。批量、格式和静态检查等完整要求见 [PHP 测试规范](../backend/php/testing.md)，不能把 Hook 通过等同于全部验证通过。

临时新建的 PHP 文件删掉后，如果 Git 能确认它不在改动或暂存中，就不会仅因它要求跑 PHP 测试。删除原本受 Git 跟踪的 PHP 文件仍是改动。

验证命令单独执行，便于宿主观察该命令自身的退出结果。帮助、列举、空跑、管道、组合命令以及输出中自行打印的成功字样不算通过。Codex 把工具调用与同轮运行记录按调用 ID 对应，检查原生结果。明确失败的测试不会被无关的静态检查覆盖。参考工程检查不替代业务项目的行为测试；`--stack` 的通过也不替代本库全量检查。需要本人授权时，应明确当前状态、操作入口及恢复验证的步骤。

改本规范库才用 `scripts/check-all.py` 作为库自身的完整检查。未验证的变更会带到下一轮。用户验收仍按 `common/protocol/task-analysis.md`；宿主不提供结果、无法识别项目或缺工具时，明确说明哪些没验证，不报通过。

适配器发现违规返回退出码 `2`，相同违规再次提交仍会被拦。宿主可限制续跑次数，已经显示的内容由宿主管理。放行默认不输出，开场提供简短的规范指引。会话状态存放于临时目录，仅保留验证结果、命令指纹和必要的校验元数据。
