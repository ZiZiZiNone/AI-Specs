# 把 AI-Specs 接入你的项目

接入只需要一份 AI-Specs 和一条指向它的说明。规范不必复制进业务源码。

## 方式一：业务项目的 AGENTS.md（推荐，作用域最准）

打开业务项目根目录的 `AGENTS.md`。工具用 `CLAUDE.md` 时改写那个文件。把下面三行加进去，并将 `<SPEC_ROOT>` 换成规范库所在的完整路径（例如 `/opt/ai-specs`）。

```text
这个项目使用 AI-Specs。开始前先读 <SPEC_ROOT>/README.md，并按它的加载策略选规则。
规范中的文件路径从 <SPEC_ROOT> 算起，不是从业务项目算起。
交付前实际运行当前任务要求的检查；没运行就明确说明，不能报通过。
```

只用一次，可以直接把这三行发给 AI。确实要让所有项目共用，才把它加到工具的全局指令。

## 和团队共用同一份规范

如果团队熟悉 Git，可用子模块把规范和项目一起取回，并让每个人读同一个提交：

```bash
git submodule add https://github.com/ZiZiZiNone/AI-Specs.git .ai-spec
git commit -m "chore: add AI-Specs as submodule"
```

新克隆后，在业务项目根运行 `git submodule update --init`。让 AI 把项目下的 `.ai-spec` 解析为完整路径来替换 `<SPEC_ROOT>`。升级时运行 `git submodule update --remote .ai-spec`，检查后再提交新的子模块指针。

## 怎么确认接入成功

给 AI 一个要改具体文件的任务。先看它能不能找到 [规范入口](README.md)，指出实际改动命中了哪部分，以及要跑哪些检查。交付时看对应的命令和结果。**能复述规则，不代表读过适用的页面，更不代表跑过检查。**

只读当前任务需要的规范。改 PHP 和 Python 就分别验证两套；只是改说明或没有对应技术栈，不要套用其他技术栈的规则。完整的加载次序和交付要求都从 [README.md](README.md) 进入。

## 让工具也做检查

- **AI 会话中：** 支持的工具（Codex、Claude Code、Antigravity）可以配置 [Hooks](hooks/README.md)。Antigravity 直接复制 `hooks/antigravity.example.json` 到 `.agents/hooks.json` 或全局 `~/.gemini/config/hooks.json` 并替换 `<YOUR_SPEC_ROOT>`；配置后要确认宿主实际加载并运行。只贴上面的提示词不等于装好了 Hook。
- **项目提交时：** 把业务项目已有的测试、语法检查、类型检查或构建按适用范围放进项目的提交或 CI 检查，别用 AI-Specs 的参考工程检查替代它们。如需附加检查，请从 [校验脚本说明](scripts/README.md) 选用。
- **修改 AI-Specs 时：** 在规范库根运行 `python3 scripts/check-all.py`。这个命令验证规范库自身，不验证外部业务项目。

使用中发现规范缺口，再看 [Agent 上报规范问题](REPORTING.md)。
