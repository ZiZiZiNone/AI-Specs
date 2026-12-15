# 许愿式编程自动门禁

路径基准为规范库根 <SPEC_ROOT>。见 `README.md`「路径基准」。

本目录提供零第三方依赖的 Python 适配器。运行环境为 Python 3.10+。用户沟通、进度、选型与验证依照 `common/rules/communication.md`、`common/rules/reusability.md` 和 `common/protocol/final-gate.md`。

## 接入

1. 本库使用项目级 `.codex/hooks.json`。其它项目复制到各自的项目配置，并把脚本改为规范库绝对路径。Codex 在 Hooks 页面审查并信任后生效。
2. Claude Code 将 `hooks/settings.example.json` 中的配置合并到 `.claude/settings.json`，同样替换路径及 Python 命令。保持 `PostToolUseFailure` 启用，失败命令也要有记录。
3. 用 `python3 hooks/test_hooks.py` 验证适配器。在接入后的会话中查宿主的 Hooks 页面，确认事件已加载且命令可运行。`/hooks` 可查看支持该命令的宿主配置。

原生回归用 `python3 hooks/test_native.py codex` 或 `python3 hooks/test_native.py claude`。可用 `--executable` 指定 CLI。Windows Codex 优先使用 MXC 沙箱。模型响应由本地夹具提供。

宿主接口见 [Codex Hooks](https://learn.chatgpt.com/docs/hooks) 与 [Claude Code Hooks](https://code.claude.com/docs/en/hooks)。其它宿主可以接自定义 JSON 适配层，确认事件和退出码契约后再声明覆盖。

## 强制检查与可观察范围

| 时点 | 可硬性检查 | 边界 |
|---|---|---|
| 开工 | 命中开发或写作时，执行项目入口读取完整规范。输出截断时按门禁提示逐文件读取 | 新技术栈出现后补读对应规范 |
| 进度 | 动手前用中文说目标和验收，后续有实质变化时用中文更新。用户明确要求静默时从其约定 | 依赖宿主提供本轮消息与下一次事件 |
| 开发和测试 | 逐个验证改动的包，运行其行为测试及已声明的 `build`、`typecheck`。修改本库须跑 `scripts/check-all.py` | 空跑、全跳过或只跑筛选用例无法放行。用例是否覆盖验收条件仍须人工或模型核对 |
| 汇报 | 检查本轮变更后的退出码、虚假通过和汇报正文。常规汇报过长、堆技术细节会打回。明确要求的正式报告过写作检查 | 只检查宿主给出的回复。Stop 可要求重写，宿主管理已经展示的内容和重试上限 |

编辑 `.php` 源文件时，即使没有 `composer.json`，Hook 也会要求读 PHP 入口、风格和测试规则。按拦截提示逐份加载；普通文档编辑不因此加载 PHP。能提前拦截的范围取决于宿主是否提供目标路径；通过工具改动后，交付检查仍会核对已发现的 PHP 路径。

改动 PHP 后，在对应项目根目录运行 PHP 行为测试。Hook 优先用最近的 Composer 或 PHPUnit 配置定位项目。没有配置时，找最近的 `test/run.php` 或 `tests/run.php` 测试入口；都没有才用工作区根目录。命令要成功，且结果至少有一项测试通过。相邻项目的测试、Python 测试或 PHP 语法检查都不能代替它。语法、格式和静态检查仍按 [PHP 测试规范](../backend/php/testing.md) 实跑。

临时新建的 PHP 文件删掉后，如果 Git 能确认它不在改动或暂存中，就不会仅因它要求跑 PHP 测试。删除原本受 Git 跟踪的 PHP 文件仍是改动。

验证命令单独执行，便于宿主观察该命令自身的退出结果。帮助、列举、空跑、管道、组合命令以及输出中自行打印的成功字样不算通过。Codex 把工具调用与同轮运行记录按调用 ID 对应，检查原生结果。明确失败的测试不会被无关的静态检查覆盖。参考工程检查不替代业务项目的行为测试；`--stack` 的通过也不替代本库全量检查。需要本人授权时，应明确当前状态、操作入口及恢复验证的步骤。

新需求会清空上一轮验证证据，未验证的源码变更带入下一轮。需求、授权、规范理解和实际用户验收按 `common/protocol/task-analysis.md` 核对。能强制的范围以已信任且已启用的 Hooks 为准。

适配器发现违规返回退出码 `2`，相同违规再次提交仍会被拦。宿主可限制续跑次数，已经显示的内容由宿主管理。放行默认不输出，开场提供简短的规范指引。会话状态存放于临时目录，仅保留验证结果、命令指纹和必要的校验元数据。
