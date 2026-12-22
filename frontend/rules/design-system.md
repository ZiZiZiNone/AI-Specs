# 设计系统与 Design Tokens 规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本文件定义多端一致的组件化设计系统与令牌工程约束；具体样式书写与工具类共存细节见 `frontend/rules/style.md`，无障碍细则见 `frontend/rules/accessibility.md`，页面数据五态流转见 `frontend/rules/ui-states.md`，不重复。

## 1. 三层 Design Tokens 架构

所有视觉常量收敛于唯一令牌源（遵循 W3C Design Tokens Community Group **2025.10** 格式规范的 JSON → 构建生成 CSS Variables / TS 常量 / 移动端主题文件），严禁在页面与组件中散落硬编码色值、魔法间距或第二套调色板（衔接 `frontend/rules/style.md`「设计 token 单一来源」）：

| 层级 | 作用 | 示例 | 业务代码允许直接引用吗 |
| --- | --- | --- | --- |
| **Primitive（基础色板/标尺）** | 客观物理值（色阶、字号标尺、间距网格） | `primitive.color.blue.600`、`primitive.space.4` | ❌ 否（仅令牌层消费） |
| **Semantic（语义令牌）** | 表达用途，驱动明暗主题与品牌切换 | `semantic.color.surface.default`、`semantic.color.text.danger` | ✅ 是（推荐） |
| **Component（组件令牌）** | 复杂组件局部可覆盖契约 | `component.button.primary.bg` | 仅对应组件内 |

**常见失效模式**：业务组件直接写 `#2563eb` 或引用 `blue-600`；一旦新增暗色主题或换品牌色，需要全文检索替换，极易漏改导致低对比度残影。

按 **DTCG 2025.10** 格式约定，属性元信息以 `$` 前缀标识（`$type`、`$value`、`$description`），颜色 `$value` 使用包含 `colorSpace`、`components` 与 `hex` 回退值的结构化对象，层级间通过 `{token.path}` 别名引用：

```json
{
  "primitive": {
    "color": {
      "$type": "color",
      "blue": {
        "600": {
          "$value": { "colorSpace": "srgb", "components": [0.145, 0.388, 0.922], "alpha": 1, "hex": "#2563eb" },
          "$description": "基础蓝 600，仅供语义层别名引用"
        }
      },
      "neutral": {
        "0": {
          "$value": { "colorSpace": "srgb", "components": [1, 1, 1], "alpha": 1, "hex": "#ffffff" }
        },
        "950": {
          "$value": { "colorSpace": "srgb", "components": [0.039, 0.039, 0.043], "alpha": 1, "hex": "#0a0a0b" }
        }
      }
    },
    "space": {
      "$type": "dimension",
      "4": { "$value": { "value": 16, "unit": "px" } }
    }
  },
  "semantic": {
    "color": {
      "$type": "color",
      "surface": { "default": { "$value": "{primitive.color.neutral.0}" } },
      "text": { "primary": { "$value": "{primitive.color.neutral.950}" } },
      "action": { "primary": { "$value": "{primitive.color.blue.600}" } }
    }
  },
  "component": {
    "button": {
      "primaryBg": { "$type": "color", "$value": "{semantic.color.action.primary}" }
    }
  }
}
```

## 2. 主题切换与跨端一致

- **明暗模式同源**：Light / Dark / 高对比度主题只重映射 **Semantic 层** CSS 变量；禁止在业务组件里写 `isDark ? '#111827' : '#ffffff'` 分叉硬编码。
- **系统偏好与手动覆盖协同**：默认跟随 `@media (prefers-color-scheme: dark)`，用户显式切换时通过根属性（如 `[data-theme="dark"]` / `[data-theme="light"]`）覆盖同一组 Semantic 变量，保证 SSR/CSR 首屏与切换逻辑一致。
- **动效无障碍与字阶数字对齐**：
  - 非必要位移动画与缩放必须响应 `@media (prefers-reduced-motion: reduce)` 降级或关闭。
  - 金额、计数、计时器与表格数字列统一启用 `font-variant-numeric: tabular-nums;`，避免数字变化时列宽抖动或纵向错位。
- **跨平台同步**：Web、管理后台与跨端 App 从同一份 Semantic 令牌命名契约构建产物，改品牌色或字号标尺只改唯一源。

```css
/* ❌ 反例：业务组件内按主题分支硬编码颜色、忽略动效偏好、表格数字比例宽抖动 */
.card-dark { background: #111827; color: #f9fafb; }
.price { font-size: 14px; }
.drawer { transition: transform 320ms ease; }

/* ✅ 正例：只重映射语义层变量，响应系统主题与减弱动效偏好，数字列等宽对齐 */
:root {
  --color-surface-default: #ffffff;
  --color-text-primary: #0a0a0b;
  --color-text-muted: #52525b;
  --color-border-strong: #71717a;
  --color-action-primary: #2563eb;
  --color-focus-ring: #1d4ed8;
}

@media (prefers-color-scheme: dark) {
  :root:not([data-theme='light']) {
    --color-surface-default: #0a0a0b;
    --color-text-primary: #fafafa;
    --color-text-muted: #a1a1aa;
    --color-border-strong: #71717a;
    --color-action-primary: #60a5fa;
    --color-focus-ring: #93c5fd;
  }
}

:root[data-theme='dark'] {
  --color-surface-default: #0a0a0b;
  --color-text-primary: #fafafa;
  --color-text-muted: #a1a1aa;
  --color-border-strong: #71717a;
  --color-action-primary: #60a5fa;
  --color-focus-ring: #93c5fd;
}

.metric-value {
  color: var(--color-text-primary);
  font-variant-numeric: tabular-nums;
}

.drawer {
  transition: transform 200ms ease;
}

@media (prefers-reduced-motion: reduce) {
  .drawer {
    transition: none;
  }
}
```

## 3. 组件契约与完整状态矩阵

基础组件进入共享设计系统前，必须显式定义 Props / Slots / Events、语义角色与完整交互状态。

### 互斥变体（禁止布尔参数汤）

禁止用多个布尔标志位拼接出冲突外观（如同时传 `primary`、`danger`、`ghost`），衔接 `common/rules/reusability.md`「抽象决策」中“≥ 3 个布尔标志位”过度抽象红灯：

```typescript
// ❌ 反例：布尔汤允许多种非法组合（primary + danger + ghost 同时为 true）
interface BadButtonProps {
  primary?: boolean;
  secondary?: boolean;
  danger?: boolean;
  ghost?: boolean;
  small?: boolean;
  large?: boolean;
}

// ✅ 正例：互斥联合枚举 + 清晰的尺寸与状态契约
type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost';
type ButtonSize = 'sm' | 'md' | 'lg';

interface ButtonProps {
  variant: ButtonVariant;
  size?: ButtonSize;
  type?: 'button' | 'submit' | 'reset';
  disabled?: boolean;
  loading?: boolean;
  ariaLabel?: string; // 仅纯图标按钮必填；有可见文本时禁覆盖可见标签
}
```

### 完整交互状态矩阵

共享交互组件按适用范围必须覆盖以下状态；页面级加载与数据五态流转规则见 `frontend/rules/ui-states.md`「状态枚举」，键盘焦点与 `aria-disabled` 规则见 `frontend/rules/accessibility.md`「核心规则」：

| 状态 | 视觉/令牌契约 | 行为与无障碍要求 | 常见失效模式 |
| --- | --- | --- | --- |
| **Default** | Semantic 常规背景/文字/边框令牌 | 正文对比度 ≥ 4.5:1（大字 ≥ 3:1）；控件边界与图标 ≥ 3:1（WCAG 2.2 SC 1.4.3 / 1.4.11） | 灰边框或占位符对比度不足 |
| **Hover** | 仅微调语义层交互色阶，不改变布局尺寸 | 仅作增强反馈，关键信息不依赖 Hover 暴露 | Hover 加粗或增宽导致文字抖动 |
| **Focus-visible** | 显式 `:focus-visible` 焦点环（`outline` + `outline-offset`） | 焦点轮廓必须可见（SC 2.4.7）且与相邻背景对比度 ≥ 3:1（SC 1.4.11）；高标准推荐至少 2px 周长等效指示器（SC 2.4.13 AAA） | 全局 `outline: none` 或被父级 `overflow: hidden` 裁切 |
| **Active** | 按压语义色阶反馈 | 鼠标按下与键盘激活均给出即时确认 | 缺少按下态导致用户重复点击 |
| **Disabled** | 降低对比/去交互光标，语义区分于 Error | 默认原生 `disabled`；若需保留键盘可达说明原因，改用 `aria-disabled="true"` 并在动作入口同步拦截 | 仅加灰样式不阻断回车/函数调用触发 |
| **Loading** | 内联指示器 + 锁定尺寸防抖动 | 置 `aria-busy="true"` 并防重复提交；长耗时可取消 | Loading 替换文案导致按钮宽度跳变 |
| **Error** | 错误语义色 + **图标或文案**（非纯红绿表达） | 输入控件标注 `aria-invalid="true"` 与 `aria-describedby` | 只把边框变红，无错误文案与读屏关联 |
| **Empty** | 图标 + 明确说明 + 下一步可操作引导 | 区分“本来没有”与“筛选无结果”（见 `frontend/rules/ui-states.md`） | 仅留白或只写“无数据” |

```css
/* ❌ 反例：粗暴移除焦点环，键盘用户完全迷失当前位置 */
.btn:focus { outline: none; }

/* ✅ 正例：保留键盘焦点环，使用语义令牌并确保不被紧贴边框吞没 */
.btn:focus-visible {
  outline: 2px solid var(--color-focus-ring);
  outline-offset: 2px;
}
```

## 4. Design-to-Code 交付纪律

- **先复用后新建**：实现界面前先检索业务仓库现有设计系统与组件库；确需新增基础组件时须满足 ≥ 2 个真实消费点或经设计/产品确认纳入规范，避免每个页面重复造出视觉微差的弹窗/按钮（衔接 `common/rules/reusability.md`）。
- **令牌变更单点评审**：改动 Primitive / Semantic 令牌属于影响全局的变更，需同步列出受影响主题与组件，并确认 Light / Dark 双模式均未引入对比度回归。
- **状态到样式收敛**：业务状态映射（如工单状态徽标颜色）放 Logic 常量表，模板只查表，遵循 `frontend/rules/style.md`。

## 5. 验收验证流程

涉及设计令牌、主题或共享组件改动的 PR 交付前执行以下验证：

1. **静态与构建校验**：
   - 检查本次改动文件中无散落硬编码 Hex 色值、无业务组件直接引用 Primitive 令牌、无 `isDark` 颜色三元硬编码；
   - 实跑令牌编译/构建与类型检查，确认不存在未解析的 `{token.path}` 别名或非法布尔参数组合。
2. **双主题与对比度核验**：
   - 在浏览器分别切换 Light 与 Dark（含系统偏好与 `[data-theme]` 手动切换）检查关键页面；
   - 用开发者工具或对比度检查工具实测：正文 ≥ 4.5:1、大字（≥ 24px 常规或 ≥ 18.66px 加粗）≥ 3:1、可交互控件边界/图标与 `:focus-visible` 焦点环 ≥ 3:1。
3. **键盘、动效与排版核验**：
   - 全程仅用键盘走通 `Tab` / `Shift+Tab` / `Enter` / `Space` / `Esc`，确认焦点环完整可见且未被 `overflow: hidden` 裁切；
   - 在浏览器仿真开启 `prefers-reduced-motion: reduce`，确认非必要动画已降级或关闭；
   - 检查表格/KPI/金额在数字动态更新时无横向抖动（已应用 `tabular-nums`）；
   - 核对移动端与桌面断点、长文本（含长英文单词与多行中文）截断/换行，以及 `Disabled`、`Loading`、`Error`、`Empty` 各态视觉呈现。

## 参考标准

- W3C Design Tokens Community Group — [官网](https://www.designtokens.org/) · [Format Module 2025.10](https://www.designtokens.org/tr/2025.10/format/) · [GitHub](https://github.com/design-tokens/community-group)
- W3C WCAG 2.2 — [Contrast (Minimum) 1.4.3](https://www.w3.org/TR/WCAG22/#contrast-minimum) · [Non-text Contrast 1.4.11](https://www.w3.org/TR/WCAG22/#non-text-contrast) · [Focus Visible 2.4.7](https://www.w3.org/TR/WCAG22/#focus-visible) · [Understanding Focus Appearance 2.4.13](https://www.w3.org/WAI/WCAG22/Understanding/focus-appearance.html)
- MDN CSS 参考 — [CSS Custom Properties](https://developer.mozilla.org/en-US/docs/Web/CSS/Using_CSS_custom_properties) · [`prefers-color-scheme`](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-color-scheme) · [`prefers-reduced-motion`](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion) · [`font-variant-numeric`](https://developer.mozilla.org/en-US/docs/Web/CSS/font-variant-numeric)

## 检查清单

- [ ] 业务代码无散落硬编码 Hex 色值、魔法间距、Primitive 直引或 `isDark` 颜色三元硬编码
- [ ] Light / Dark 主题仅重映射 Semantic 层令牌，双模式对比度均满足 WCAG 2.2 AA（正文 ≥ 4.5:1，UI 与焦点环 ≥ 3:1）
- [ ] 共享组件使用互斥 `variant` / `size` 联合枚举，无布尔标志位参数汤
- [ ] 交互组件覆盖适用状态矩阵（`Default`/`Hover`/`Focus-visible`/`Active`/`Disabled`/`Loading`/`Error`/`Empty`），无裸 `outline: none`
- [ ] 表格/金额/计数数字已启用 `tabular-nums`，非必要动效已响应 `prefers-reduced-motion: reduce`
- [ ] 已先检索复用现有组件库，并完成断点、长文本与键盘可达验收
