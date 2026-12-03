---
name: ai-specs
description: 开发、测试、审查或交付时，按项目读取 AI-Specs 的现行规范与门禁。
---

# AI-Specs

1. 将当前项目绝对路径传给 `ai_specs.read_spec`。直接读文件时，优先找项目的 `.ai-spec/README.md`，其次找 `AI_SPEC_ROOT` 下的 README，缺少本地库时读 [AI-Specs 公开入口](https://github.com/ZiZiZiNone/AI-Specs/blob/HEAD/README.md)。
2. 按入口确定授权、读取命中的规范并实跑适用检查。启用项目 Hooks 时，仍须通过它要求的规范入口和交付检查。

本 Skill 附带只读 MCP。在本 Skill 目录运行 `uv run --script ./scripts/spec_mcp.py`。
