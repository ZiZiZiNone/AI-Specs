---
name: ai-specs-backend
description: Bundled offline floor skill for multi-language backend engineering (all 14 languages indexed in backend/README.md), architecture patterns, concurrency, security, and testing grounded in AI-Specs backend rules.
---
# ai-specs-backend（内包含后端工程兜底技能）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 执行步骤

1. **锁定核心红线**：读 `backend/README.md` 与 `backend/rules/core-principles.md`（落实 `BE-101` 至 `BE-108`）。
2. **按语言单点加载**：对照 `backend/README.md`「现有子目录与技术栈覆盖矩阵」（覆盖 Go、PHP、Python、TypeScript / Node.js、Java、Rust、C# / .NET、C++、C、Kotlin/JVM、Zig、Dart、Ruby、Swift 共 14 种语言），仅进入本次项目命中的 1 个语言目录。
3. **按模式取用**：遇鉴权、并发锁、缓存、韧性、在线 DDL 或异步 Outbox 时，按需读 `backend/patterns/` 对应文档与 `backend/protocol/decision-trees.md`。
4. **交付前门禁**：过 `backend/checklists/detailed-check.md` 并执行 `scripts/check-security-hygiene.py` 与对应语言测试套件。
