# 任务分析与启动协议

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

开工前先判定任务类型、授权面与需求完整度，再进入对应端执行模板。

## 任务类型与默认授权面

| 任务类型 | 适用场景 | 默认授权面 | 对应端模板 |
|---|---|---|---|
| **Feature** | 新增功能、页面、接口、能力模块 | 定向写 / 开放写（限需求范围） | `frontend/tasks/feature.md`、`backend/tasks/feature.md` |
| **Bugfix** | 定位并修复缺陷、回归问题 | 定向写 | `frontend/tasks/bugfix.md`、`backend/tasks/bugfix.md` |
| **Refactor** | 不改变外部行为的内部结构优化 | 定向写 | `frontend/tasks/refactor.md`、`backend/tasks/refactor.md` |
| **Review** | 代码审查、规范审计、质量评估 | **只读** | `frontend/tasks/review.md`、`backend/tasks/review.md` |
| **Hotfix** | 线上故障应急止血（先恢复服务，后补根因与回归测试） | 定向写（最小变更） | 遵循 Bugfix 模板并附回滚方案 |
| **Migration / Ops** | 数据库 Schema 演进、配置/基础设施迁移 | 定向写 | 须叠加 `common/rules/compatibility.md`、`common/rules/delivery-and-ops.md` 与 `backend/patterns/migration-online-ddl.md` |
| **Docs / Spec** | 纯文档、README、规范维护 | 定向写 | 须过 `scripts/check-citations.py --strict` |
| **Research / Spike** | 技术调研、可行性评估、方案对比 | **只读**（除非明确授权原型） | 仅输出方案报告，不改业务源码 |

## 启动流程（四步）

1. **定任务类型与授权面**：按上表确定任务类型，按 `common/protocol/task-boundary.md` 锁定授权面（只读 / 定向写 / 开放写）。
2. **做需求完整性核验**：信息不足时按 `common/protocol/requirement-completeness.md`「阻塞项与非阻塞项判定」分级处理——阻塞项一次问清，非阻塞项采用规范默认并显式说明。
3. **判定技术栈并按需加载规范**：先看本轮要改的文件，按文件类型和就近项目配置确认归属；无依赖清单不等于无技术栈，例如直接运行的 `.php` 或 `.py` 仍加载并验证对应规则。混合项目按实际改动分别判断；配置在旁支或归属不明时，不用它猜归属，也不全量加载。涉及全链路选型、阶段裁剪、CI/CD、AI 原生能力、设计系统或埋点实验时，先按 `common/rules/lifecycle-blueprint.md` 定阶段再按需取用。Hook 的识别与验证边界见 [强制检查与可观察范围](../../hooks/README.md#强制检查与可观察范围)。
4. **先方案后实现**：涉及多文件变更或契约调整时，先明确受影响文件清单与验证方式，再动工写代码。

## 逐轮交付

1. **需求**：确认本轮可验收结果、授权和仍适用的前轮约束。真实阻塞一次问清。从零开发先定首个可运行用例、启动入口和验收方式。
2. **开发**：先过项目规范入口，按技术栈、文件和场景加载命中规则。查清必要信息后立即用中文说本轮做什么、怎样验收，再动手。新增技术栈或范围变化时重新判定。
3. **测试**：用正常入口验收本轮结果，复测受影响的旧用例。变更后重跑命中的检查，留存命令和结果。见 `common/protocol/final-gate.md`。
4. **汇报**：先说可用结果和已验证范围，再给入口或必要操作。命中的检查未通过，先纠正或如实报告真实阻塞。

下一轮只更新用户改变的目标和约束，沿用仍有效的验收条件，重新验证。已获授权且仍有可做事项时继续，直到约定的结果全部实现或确有阻塞。机器检查见 `hooks/README.md`。
