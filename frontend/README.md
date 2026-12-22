# frontend

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

先选项目正在用的前端框架，再读本次任务需要的规则。

## 用法

- 通用规则（宪法、四条通用原则、命名抽象、测试、重构、性能、注释、任务边界）在 `common/`，
  **不在本目录重复**；本目录只放前端专属结论。
先看项目依赖和入口，再从下表选择对应框架。命中组件库时才读它的规则。

| 项目使用 | 规范入口 | 参考工程的验证步骤 |
| --- | --- | --- |
| Vue 3 | [Vue 3](frameworks/vue3/README.md) | [Vue 3 验证](frameworks/vue3/test/README.md) |
| React / Next.js | [React / Next.js](frameworks/react/README.md) | [React 验证](frameworks/react/test/README.md) |
| 微信小程序 | [微信小程序](frameworks/miniprogram/README.md) | [小程序验证](frameworks/miniprogram/test/README.md) |
| 跨端 App（Flutter / React Native / Expo） | [跨端移动应用](frameworks/mobile-cross-platform/README.md) | 暂无内置切片，按业务项目实跑 |

未收录的框架只用通用规范，不套用其他框架的规则。

## 子目录

- 查规则：[前端核心原则](rules/core-principles.md)、[设计系统与令牌](rules/design-system.md)、[状态与实现决策](protocol/decision-trees.md)、[接口调用](rules/api.md)（`frontend/rules/api.md`）、[复杂表单场景](rules/form-validation-scenarios.md)。
- 找做法：[页面和组件模式](patterns/README.md)、[示例](examples/golden/README.md)。
- 交付时：[前端自检清单](checklists/detailed-check.md)。

## 工作流

1. **判定框架** → 按「用法」表读命中的框架。
2. **分析任务** → `common/protocol/task-analysis.md` 定类型，`common/protocol/task-boundary.md` 定授权面
3. **查询模式与决策** → `frontend/patterns/`、`frontend/protocol/decision-trees.md`
4. **实现代码** → 遵守 `common/principles.md` 与 `frontend/rules/`、`frontend/frameworks/`
5. **验收检查** → `frontend/checklists/detailed-check.md` 与 `common/protocol/final-gate.md`，
   构建 / 类型检查 / 测试**必须实际执行**

## 说明

- 框架目录内涉及 UI 组件库时进入其 `ui/<组件库>/` 二级目录；无对应目录时不套用其他库规范。

参考工程的运行命令见「用法」表。业务项目用本项目的命令；命中必跑，缺工具就标为阻塞。
