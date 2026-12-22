# 设计系统与 Design Tokens 规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本文件定义多端一致的组件化设计系统与令牌工程约束；具体样式书写细节、无障碍对比度数值与 UI 交互状态分别以 `frontend/rules/style.md`、`frontend/rules/accessibility.md`、`frontend/rules/ui-states.md` 为准，不重复。

## 1. 三层 Design Tokens 架构

所有视觉常量收敛于唯一令牌源（如 JSON Tokens → 自动生成 CSS Variables / TS 常量 / 移动端主题文件），严禁在页面与组件中散落硬编码色值、像素圆角与随意阴影：

| 层级 | 作用 | 示例 | 业务代码允许直接引用吗 |
|---|---|---|---|
| **Primitive（基础色板/标尺）** | 客观物理值（色阶、字号标尺、4px 间距网格） | `blue-600`、`space-4` | ❌ 否（仅令牌层消费） |
| **Semantic（语义令牌）** | 表达用途，驱动明暗主题与品牌切换 | `color-surface-default`、`color-text-danger`、`color-action-primary` | ✅ 是（推荐） |
| **Component（组件令牌）** | 复杂组件局部可覆盖契约 | `button-primary-bg`、`dialog-radius` | 仅对应组件内 |

## 2. 主题切换与跨端一致

- **明暗模式同源**：Light / Dark / 高对比度主题只重映射 **Semantic 层**；禁止在业务组件里写 `isDark ? '#111' : '#fff'` 分叉硬编码。
- **跨平台同步**：Web、管理后台与跨端 App 共享同一份语义令牌契约与命名规范（W3C Design Tokens 思路），改动品牌色或间距标尺只需改一处。
- **字阶与排版节奏**：正文字号、行高与字重从有限排版令牌选取；数字对齐类表格/金额统一使用等宽数字（`tabular-nums`）。

## 3. 组件契约与完整状态矩阵

基础组件进入共享设计系统前，必须显式定义 Props / Slots / Events 与无障碍语义，并覆盖全部适用视觉状态：
- `Default`、`Hover`、`Focus-visible`（键盘聚焦环不可粗暴 `outline: none`）、`Active`、`Disabled`、`Loading`、`Error`、`Empty`。
- 禁止用多个布尔标志位拼接出冲突变体（如同时传 `primary`、`danger`、`ghost`），改用互斥枚举 `variant` 与 `size`（衔接 `common/rules/reusability.md`「抽象决策」）。

## 4. Design-to-Code 交付纪律

- **先复用后新建**：实现界面前先查现有设计系统与组件库；确需新增基础组件时须满足 ≥ 2 个真实消费点或经设计/产品确认纳入规范，避免每个页面造一套“长得几乎一样的弹窗/按钮”。
- **视觉还原核对**：涉及布局与关键交互改动的页面，交付前核对窄屏/桌面断点、暗黑模式、长文本溢出截断与键盘可达性。

## 检查清单

- [ ] 业务代码无散落硬编码 Hex 色值、魔法像素间距或 `isDark` 颜色三元硬编码
- [ ] 颜色与对比度引用 Semantic 层令牌，切换明暗主题不出现不可读元素
- [ ] 新增共享组件具备互斥 `variant` 枚举与完整状态矩阵（含 `Focus-visible` / `Disabled` / `Error`）
- [ ] 已先检索复用现有组件库，无重复造轮子按钮/弹窗
