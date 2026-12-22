---
name: ai-specs-writing
description: Bundled offline writing floor skill for AI-Specs covering business reports, articles, copywriting, serialized Chinese web novels, technical docs, and business correspondence with alignment gate and deterministic anti-AI-slop checks.
---
# ai-specs-writing（内包含兜底技能）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 执行步骤

1. **1+1 按需加载**：先读 `writing/README.md` 定位唯一主场景，仅加载 `writing/rules/core.md` 加 1 个场景文件（`report.md` / `article.md` / `copywriting.md` / `web-novel.md` / `documentation.md` / `correspondence.md`）。改稿场景追加读 `writing/examples/anti-ai-rewrites.md`。
2. **目标与信息对齐**：对齐 `common/rules/communication.md` 与 `writing/rules/core.md`——目标明确或已给大纲时直接动笔；仅当受众、目的、载体或硬约束等关键信息缺失且会显著改变成稿方向时，先一次性向用户确认（附推荐默认项）。
3. **自检与脚本校验**：按 `writing/checklists/writing-check.md` 自检；长文或落盘稿件执行（Windows 下可用 `python` 替代 `python3`）：

```bash
python3 scripts/check-writing.py <draft.md> --genre <report|article|copywriting|web-novel|documentation|correspondence|auto>
```
