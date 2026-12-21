# 表单验证

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析，首段为 `common/`、`frontend/` 或 `backend/`。见 `<SPEC_ROOT>/README.md`「路径基准」。示例均引自 `frontend/examples/golden/` 自包含示例。

验证规则在 Logic，UI 只触发和展示。

## 验证时机

### onChange 验证（实时验证）
**适用场景**：
- 格式类验证（手机号、邮箱、身份证）
- 长度限制（用户名、密码）
- 特殊字符限制

**时机**：
- 用户输入后立即验证
- 显示实时反馈（字符计数、格式提示）

**注意**：
- 不在首次输入时显示错误（等待 onBlur）
- 已显示错误后，onChange 实时更新错误状态

---

### onBlur 验证（失焦验证）
**适用场景**：
- 必填项检查
- 复杂格式验证
- 唯一性检查（需要调接口）

**时机**：
- 用户离开字段时触发
- 首次显示错误提示

**注意**：
- 用户未输入就失焦，不显示错误（除非已提交过）
- 异步验证显示 loading 状态

---

### onSubmit 验证（提交验证）
**适用场景**：
- 所有字段的完整验证
- 跨字段关联验证
- 最终兜底验证

**时机**：
- 用户点击提交按钮时
- 阻止不合法表单提交

**注意**：
- 即使前面验证通过，提交时也要重新验证
- 聚焦到第一个错误字段
- 显示所有错误信息

#### 代码触发也要经过同一个提交入口

优先使用原生提交按钮；若对话框、工具栏等需要用代码触发提交，使用 `form.requestSubmit(submitter)`，并传入实际关联的提交按钮。这样同样执行适用的浏览器约束验证，随后由 `submit` 事件进入统一处理。不要用 `form.submit()` 代替，它不会执行交互式约束验证，也不会触发该事件。

有「保存草稿」和「正式提交」等多个按钮时，在提交处理器按 `event.submitter` 区分动作；如果构建原生表单数据还需要提交按钮的字段，用 `new FormData(form, event.submitter)` 传入已确认的提交按钮。验收从实际入口检查无效输入没有提交，合法输入在按钮点击和程序触发下走同一处理，并保留各自意图。服务端仍独立校验。参见 [HTML 标准：表单提交方法](https://html.spec.whatwg.org/multipage/forms.html#dom-form-requestsubmit-dev)。

---

## 验证规则定义

### 规则位置
**强制要求**：
- 验证规则定义在 Logic 文件中
- 禁止在组件内写验证逻辑
- 禁止在事件处理函数内写验证判断

### 标准结构

规则表按字段泛型化，`validator` 拿到该字段的精确类型。
**禁止 `validator?: (value: any) => boolean`**——这会让规则写错字段类型时不被发现
（见 `frontend/rules/typescript.md`「规则」：禁止无理由 any；负向实例见 `frontend/examples/golden/anti-examples.md`「7. 校验层放弃类型」）。

```typescript
// ✅ Logic 中定义验证规则，类型随字段收窄
export interface ValidationRule<V> {
  required?: boolean;
  pattern?: RegExp;
  min?: number;          // 字符串按长度，数字按数值，数组按元素个数
  max?: number;
  validator?: (value: V) => boolean;
  message: string;
}

export type ValidationRules<T> = { [K in keyof T]?: ValidationRule<T[K]>[] };
export type ValidationErrors<T> = { [K in keyof T]?: string };
```

**示例**
来源：`frontend/examples/golden/form-validation.md`「1. 规则定义在 Logic」：同一份规则同时服务新增与编辑入口。

```typescript
// ✅ 验证规则示例：同一份规则同时服务新增与编辑入口
export const ticketValidationRules: ValidationRules<TicketFormValues> = {
  code: [
    { required: true, message: '请输入工单编号' },
    { pattern: CODE_PATTERN, message: '工单编号格式为 TK- 加 6 位数字，如 TK-000123' },
  ],
  title: [
    { required: true, message: '请输入标题' },
    { min: 4, max: TITLE_MAX_LENGTH, message: `标题长度为 4-${TITLE_MAX_LENGTH} 个字符` },
  ],
};
```

**规则执行顺序有一条硬约束**：非必填字段留空时必须跳过后续规则，
否则空值会撞上格式校验，产出"请输入正确的手机号"这类误报。

```typescript
// ✅
if (rule.required && isEmptyValue(value)) return rule.message;
if (isEmptyValue(value)) return null;   // 非必填留空，后续规则不适用
// 格式规则在定义时不带 g 或 y。接收外部规则时见下文。
if (rule.pattern && !rule.pattern.test(String(value))) return rule.message;
```

---

## 验证错误展示

### 字段级错误
**展示位置**：
- 输入框下方，紧邻输入框
- 红色文字，14px 字号
- 左对齐

**展示时机**：
- onBlur 后首次显示
- onChange 实时更新（已显示错误后）
- onSubmit 后显示所有错误

**交互要求**：
- 输入框边框变红
- 显示错误图标（可选）
- 错误消失时平滑过渡

**示例**
来源：`frontend/examples/golden/form-validation.md`「1. 规则定义在 Logic」与 `frontend/frameworks/vue3/ui/arco/README.md`「一、表单校验：弃用 Arco rules」：字段级错误由外部错误对象驱动，组件内不持有 errors，不调用组件库 validate。

```vue
<!-- ✅ 字段级错误展示：错误文案由 Hook 传入，组件只负责呈现 -->
<a-form-item
  field="code"
  label="工单编号"
  :validate-status="errors.code ? 'error' : undefined"
  :help="errors.code"
>
  <a-input
    :model-value="values.code"
    @update:model-value="(v: string) => emit('change', 'code', v)"
    @blur="emit('blur', 'code')"
  />
</a-form-item>
```

要点：`validate-status` + `help` 由外部错误对象驱动，
组件内不持有 `errors`，也不调用组件库的 `validate()`。

---

### 表单级错误
**展示位置**：
- 表单顶部
- 提交按钮上方

**适用场景**：
- 后端返回的、无法归属到单一字段的错误
- 跨字段验证错误
- 重复提交/并发冲突错误

**示例**：
- "开始时间不能晚于结束时间"
- "该订单已被处理，请刷新后重试"

**归属判定**（重要）：后端错误若能对应到某个具体字段，应转为字段级并聚焦该字段，
比顶部提示更有助于用户修正。仅在无法归属时才升为表单级。

```
问：这个错误由哪个输入引起？
  ├─ 单一字段（编号重复、邮箱已注册）→ 字段级 + 聚焦该字段
  ├─ 多字段关系（时间区间、总额与明细不符）→ 表单级
  └─ 与输入无关（并发冲突、无权限、服务不可用）→ 表单级
```

**示例**
来源：`frontend/examples/golden/form-validation.md`「6. 提交失败：字段级 vs 表单级」：编号冲突落到字段，其余归表单级。

```typescript
// ✅ 按归属分流：编号冲突落到字段，其余归表单级
if (!result.success) {
  if (result.error.code === 'CODE_TAKEN') {
    setFieldError('code', result.error.message);
    return { isSuccess: false, focusField: 'code', message: result.error.message };
  }
  formError.value = result.error.message;
  return { isSuccess: false, focusField: null, message: result.error.message };
}
```

```vue
<!-- ✅ 表单级错误展示：顶部一条，提交按钮上方 -->
<a-alert v-if="formError" type="error" class="mb-4">{{ formError }}</a-alert>
```

---

## 常用验证规则

### 必填验证
```typescript
// 规则定义
{ required: true, message: '请输入XXX' }

// 判定标准
- 字符串：非空且 trim 后长度 > 0
- 已解析的普通数字：必须是有限数值；0 不是空值
- 数组：length > 0
- 布尔：必须明确 true/false（不能 undefined）
```

### 格式验证

同一个输入分别在失焦和提交时校验，格式结果应一致。字段格式默认用不带 `g`、`y` 的正则；复用带这两个标志的普通 `RegExp` 调用 `test()`，会受上一次留下的 `lastIndex` 影响。若规则由其他模块传入且必须保留原标志，用新实例从位置 0 匹配，不读写共享游标。不要直接去掉 `y`，否则“必须从指定位置匹配”会变成允许往后查找。

验收复用同一个规则，连续校验两次合法值，再交替校验合法值和非法值；失焦与提交的结论不能因调用顺序变化。处理带 `y` 的外部配置时，另测只有中间片段匹配的值仍失败。具体写法见 `frontend/examples/golden/form-validation.md`「1. 规则定义在 Logic」。匹配语义见 [ECMAScript 正则匹配](https://tc39.es/ecma262/2025/multipage/text-processing.html#sec-regexpbuiltinexec)。

**手机号**：
```typescript
{ pattern: /^1[3-9]\d{9}$/, message: '请输入正确的手机号' }
```

**邮箱**：
```typescript
{ pattern: /^[^\s@]+@[^\s@]+\.[^\s@]+$/, message: '请输入正确的邮箱地址' }
```

**身份证**：
```typescript
{ pattern: /^[1-9]\d{5}(19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}[\dXx]$/, message: '请输入正确的身份证号' }
```

**URL**：
```typescript
{ pattern: /^https?:\/\/.+/, message: '请输入正确的网址' }
```

### 长度验证：先约定计数单位

字符串的「字符」不是统一单位。例如 `👩‍💻` 通常显示为 1 个可见字符，包含 3 个 Unicode 码点、5 个 UTF-16 代码单元和 11 个 UTF-8 字节。数组按元素个数计数。

| 字段约定 | JavaScript 中怎么数 |
| --- | --- |
| 用户看到的字符（字素簇） | 用 [`Intl.Segmenter`](https://tc39.es/ecma402/#sec-intl.segmenter) 的 `granularity: 'grapheme'`；分开计数提示和提交校验时复用同一个函数 |
| Unicode 码点 | 用字符串迭代器，例如 `[...value].length`；它不合并组合重音或相连的表情 |
| UTF-16 代码单元 | 用 `value.length`；不要把它当可见字符数或字节数 |
| UTF-8 字节 | 用 [`TextEncoder`](https://encoding.spec.whatwg.org/#interface-textencoder) 编码后读 `byteLength`；只在接口确实按 UTF-8 字节限制时使用 |

字段同时有可见字符上限和接口字节上限时分别检查，并提示是哪项超限。不能用原生 `maxlength` 代替可见字符或 UTF-8 字节校验。先确认目标端支持所用的分段能力；不支持时不要悄悄切换计数单位。用同一组合成样例核对计数提示、提交及服务端约定：至少包含 ASCII、中文、单个表情、组合重音、连接表情、恰好到上限和超出上限。

### 范围验证
```typescript
{ min: 0, max: 100, message: '请输入0-100之间的数字' }

// 适用于数字类型
```

### 数字表单：空值、零与无效值分开

原生 `input[type=number]` 优先使用表单的约束验证处理必填、上下限和步长。自定义提交时也要先判断控件的有效性，不把无法解析的输入当作留空。验证通过后，控件值为空按合同保留缺省状态；有值再读取 `valueAsNumber`，确认是有限数字。不要先用 `Number(input.value)`：空字符串会变成 0，反过来用真值判断也会误拒合法的 0。

用实际表单提交路径分别验收可选留空、必填留空、合法 0、超出范围和不匹配步长。若业务支持小数，配置并验证允许的小数步长。文本控件和第三方数字组件按其实际输出区分留空、无效和值，不假定它们提供同一个 DOM 接口。参见 [HTML 数字输入](https://html.spec.whatwg.org/multipage/input.html#number-state-(type=number))。

### 自定义验证
```typescript
{
  validator: (value) => {
    // 自定义逻辑
    return true/false;
  },
  message: '自定义错误信息'
}
```

---


### 界面锁定不等于提交字段

构造原生表单提交数据或 `new FormData(form)` 时，普通禁用控件不会进入表单数据。业务要求“不能编辑但必须随表单提交”时，支持 `readonly` 的已命名文本控件可以设为只读；下拉框等不支持 `readonly` 的控件，保持显示锁定，并在统一提交入口从表单模型写入约定值。若走原生提交，也可用同一来源维护一个已命名的隐藏字段。单值字段只写一次；不能把隐藏或只读当作服务端校验。

`fieldset disabled` 会禁用它包含的原生控件，但不禁用其第一个直属 `legend` 中的控件（控件仍可能因自身或其他祖先被禁用）。子控件的 `.disabled` 只反映它自身的属性，不能用来判断是否受字段组禁用影响。按原生提交合同收集值时优先直接读 `FormData`；确需单独判断普通原生输入的实际禁用状态时，可用 `element.matches(':disabled')`，不要只查 `element.disabled`。打开、锁定再恢复一个实际表单，核对普通子控件、首个 legend 内的控件，以及自身单独禁用的控件是否正确进入载荷。参见 [HTML 标准：表单控件禁用规则](https://html.spec.whatwg.org/multipage/form-control-infrastructure.html#enabling-and-disabling-form-controls:-the-disabled-attribute)。

若异步提交时临时禁用整组输入，在同一个提交入口先同步占用防重入锁，再用当前表单生成本次载荷，最后禁用控件并发送。先禁用再构造 `FormData` 会漏掉原本应提交的字段；不要为了补救而把本来应省略的禁用字段也加入。失败后恢复可编辑状态，重试时重新取值。

用实际提交路径检查发送的键和值：必须提交的锁定字段恰有一份；业务约定省略的禁用字段仍不存在；合法空串和 `0` 不被当成缺省。若提交时会禁用整组，再验证首次载荷完整、等待中不能重复发送、失败后改值重试提交的是新值。参见 [HTML 表单数据构造](https://html.spec.whatwg.org/multipage/form-control-infrastructure.html#constructing-the-entry-list) 和 [HTML readonly](https://html.spec.whatwg.org/multipage/input.html#the-readonly-attribute)。

### 保留同名控件的多值

将原生表单转成 JSON 时，先按接口约定区分单值和多值。同名复选框组或多选下拉若要提交全部选中项，对该字段用 `formData.getAll(name)`；`get(name)` 只取第一项，`Object.fromEntries(formData)` 对同名项只保留最后一项。若接口本来接收表单数据，可直接提交 `FormData`，不先压成普通对象。哪些字段允许空数组、应省略或需报错，由接口约定；有值时不要用真值过滤合法空串。

从真实提交入口验收无选、一选、多选，检查载荷保留约定的顺序与重复值，并确认未选和禁用控件没有被误加入。参见 [WHATWG FormData.getAll](https://xhr.spec.whatwg.org/#dom-formdata-getall)。

### 从数据模型构造 FormData 时逐字段编码

程序调用 `append` 或 `set` 时，`FormData` 会把非文件值转换成字符串；直接传 `undefined` 或 `null` 不会省略字段，而会写入字符串 `"undefined"` 或 `"null"`。不要把普通对象的每个值原样传进去。按 multipart 接口合同逐字段构造：缺值应省略就不调用；文本空串、数字零或布尔假若是合法输入，用约定的字符串表示发送，不用真值过滤；多值字段逐项添加，不把数组整体转成逗号文本。

如果更新必须区分「不修改」和「清空」，使用接口已定义的明确表示，例如清除标志；没有约定时不自行把 `null` 编成普通文本。重复字段的空列表也不会自动带上一个清除指令。用实际接收入口分别核对缺键、显式清空、字面 `"null"`、空串、`0`、`false` 和重复字段，检查收到的键值而非只看提交成功。参见 [WHATWG FormData.append](https://xhr.spec.whatwg.org/#dom-formdata-append) 与 [Web IDL 的 USVString 转换](https://webidl.spec.whatwg.org/#es-USVString)。

### Fetch 发送原生 FormData 时让运行时填写分隔参数

用 Fetch 发送原生 `FormData` 到约定接收 multipart 的接口时，把它直接作为 `body`，不要手填 `Content-Type`。运行时会生成与正文一致的 `multipart/form-data; boundary=…`；手填不带 boundary 的同名头、猜一个 boundary，或沿用封装默认的 `application/json`，都会让接收方无法按实际格式解析。若请求封装默认添加这个头，只对这次原生 FormData 请求移除它，保留其他必要请求头；不要关闭服务端检查。只有调用方自行序列化 multipart 正文时，才同时声明与实际序列化一致的分隔参数。

从真实接收入口确认能解析正文，而不是只观察发起请求。覆盖文本、重复字段、带名称与原始字节的文件、允许的空值，以及调用端仍写死头部的失败对照；核对失败不替换原数据。参见 [Fetch 标准：提取请求正文](https://fetch.spec.whatwg.org/#concept-bodyinit-extract)。

### 单选下拉区分没选中和选中了空字符串

当单选下拉允许一项的值为 `""`，且业务区分「没有选中」与「选择了空值项」时，不能只判断 `select.value === ""`：两种状态都会返回空字符串。例如列表刷新后给控件恢复一个已下架选项的值，可能没有任何选项被选中，并不代表用户选了空值项。判断界面状态时用 `select.selectedIndex === -1` 识别无选中项；以原生表单载荷为准时，为该控件保留唯一名称，并从 `new FormData(form).get(name)` 区分未进入载荷的 `null` 与已选空值的 `""`。前者不应替换成后者，按合同省略或提示重选。

从实际提交入口覆盖选中空值、选中合法的 `"0"`、恢复不存在的旧值、清空选项与正常选中，检查发送的状态是否与界面一致。如果空值项只是提示且不允许提交，则按必填合同检验，不把它标记为合法选项。参见 [HTML select](https://html.spec.whatwg.org/multipage/form-elements.html#the-select-element) 与 [WHATWG FormData.get](https://xhr.spec.whatwg.org/#dom-formdata-get)。

### 批量选择：全选框的半选不等于已选

全选范围是当前操作中允许选择的条目，不把禁用条目计入该范围。以原生 `input[type=checkbox]` 为例，选中数大于 0 且小于范围内条目总数时，将 DOM 属性 `input.indeterminate` 设为 `true`；其他时候设为 `false`。不存在只写进 HTML 就能生效的 `indeterminate` 特性。对非空范围，只有全部选中时才将 `checked` 设为 `true`；范围为空时禁用全选框。条目选择或范围变化后重新计算两个属性。

半选只改变控件的显示状态，不会替你改变 `checked` 或提交数据。全选框只作批量操作入口时不给它提交字段名；执行或提交时使用实际选中的可操作条目。先明确作用范围是当前页还是全部结果，不能靠控件样式暗示。通过实际控件验收无选、半选、全选、可选范围为空及禁用条目，核对批量点击只影响范围内的条目、提交值和界面状态一致。参见 [HTML 复选框规范](https://html.spec.whatwg.org/multipage/input.html#checkbox-state-(type=checkbox))。

## 特殊场景处理

### 异步验证
**适用场景**：
- 用户名唯一性检查
- 邀请码有效性检查
- 动态验证规则（需要调接口）

**处理流程**：
1. 显示验证中状态（loading 图标）
2. 调用验证接口
3. 根据结果显示成功/失败

**防抖要求**：
- 用户停止输入 500ms 后才发起请求
- 输入期间取消上一次请求
- **格式尚未合法时不发起请求**：格式错误的值查唯一性是无意义请求

**示例**
来源：`frontend/examples/golden/form-validation.md`「5. 异步唯一性校验」：防抖加前置格式门槛加取消在途请求。

```typescript
// ✅ 异步验证：防抖 + 前置格式门槛 + 取消在途请求
const codeCheck = useAsyncSearch<boolean>(
  async (code, signal) => {
    const result = await checkTicketCode(code, editingId.value, { signal });
    if (!result.success) return null;                 // 校验接口失败不阻塞用户填写
    if (result.data.isTaken) {
      form.setFieldError('code', '该工单编号已存在，请更换后重试');
      return true;
    }
    return false;
  },
  { delayMs: 500 },
);

function handleChange(field: keyof TicketFormValues, value: unknown): void {
  form.values[field] = value;
  form.handleChange(field);

  // 仅在本地格式校验已通过时才查唯一性
  if (field === 'code') {
    if (!validateField(form.values, 'code')) codeCheck.trigger(String(value));
    else codeCheck.cancel();
  }
}
```

**校验接口本身失败时不得阻塞提交**：把网络故障算成"编号已占用"会让用户无路可走。
此时应放行本地校验，由后端在提交时做最终裁决。

---

### 依赖验证
**适用场景**：
- 确认密码（依赖密码字段）
- 结束时间（依赖开始时间）
- 省市区联动

**处理流程**：
1. 依赖关系声明在 Logic（不散落在事件处理里）
2. 被依赖字段变化时，触发依赖字段重新验证
3. 依赖字段**尚未 touched 且未提交过**时，只清除旧错误、不新增错误

**示例**
来源：`frontend/examples/golden/form-validation.md`「1. 规则定义在 Logic」：依赖关系是业务规则，声明在 Logic，不写在事件处理里。

```typescript
// ✅ 依赖关系是业务规则，声明在 Logic，而非写在事件处理里
export function resolveDependentFields(
  changed: keyof TicketFormValues,
): readonly (keyof TicketFormValues)[] {
  return changed === 'needsFollowUp' ? ['followUpAt'] : [];
}
```

依赖关系增多时改为常量映射表，避免 if/else 链：

```typescript
// ✅ 多依赖时的形态
const FIELD_DEPENDENTS: Partial<
  Record<keyof TicketFormValues, readonly (keyof TicketFormValues)[]>
> = {
  needsFollowUp: ['followUpAt'],
};
```

```typescript
// ✅ Hook 编排联动：不给用户还没碰过的字段扣分
for (const dependent of resolveDependentFields(field)) {
  if (touched[dependent] || isSubmitted.value) applyFieldError(dependent);
  else delete errors[dependent];
}
```

---

### 动态表单验证
**适用场景**：
- 根据用户选择显示/隐藏字段
- 不同角色不同验证规则

**处理流程**：
1. 根据条件动态生成验证规则
2. 隐藏字段不参与验证
3. 提交时只验证可见字段
4. **隐藏字段的残留值不得进入提交载荷**

**示例**
来源：`frontend/examples/golden/form-validation.md`「4. 动态可见性与隐藏字段」：可见性判定在 Logic，页面与提交共用同一份判据。

```typescript
// ✅ 可见性判定在 Logic，页面与提交共用同一份判据
export function resolveVisibleFields(
  values: TicketFormValues,
): readonly (keyof TicketFormValues)[] {
  return TICKET_FIELD_ORDER.filter((field) => {
    if (field === 'followUpAt') return values.needsFollowUp;
    return true;
  });
}

export function validateForm(values: TicketFormValues): ValidationErrors<TicketFormValues> {
  const visible = resolveVisibleFields(values);
  const errors: ValidationErrors<TicketFormValues> = {};
  for (const field of visible) {
    const message = validateField(values, field);
    if (message) errors[field] = message;
  }
  return errors;
}
```

```typescript
// ✅ 提交载荷剔除隐藏字段残留，避免把上次填的回访时间带给后端
export function toSubmitPayload(values: TicketFormValues): Omit<TicketFormValues, 'id'> {
  return {
    ...values,
    followUpAt: values.needsFollowUp ? values.followUpAt : null,
  };
}
```

```typescript
// ❌ 只在渲染层做 v-if 隐藏，校验与提交仍带着旧值
// 用户勾掉"需要回访"后仍因 followUpAt 校验失败而无法提交，且旧值被提交
```

---

### 数组/列表验证
**适用场景**：
- 动态添加的表单项
- 批量编辑

**处理要求**：
- 每项独立验证
- 显示具体哪一项有错误
- 支持添加/删除后重新验证
- 集合级约束（数量上限、整体不可为空）与单项约束分开报，且**集合级优先**

**示例**
来源：`frontend/examples/golden/form-validation.md`「7. 附件校验」：先判集合级数量，再判单项类型与大小。

```typescript
// ✅ 数组验证：先判集合级（数量），再判单项（类型/大小）
export function checkAttachment(
  file: AttachmentCandidate,
  existing: readonly TicketAttachment[],
): AttachmentCheckResult {
  // 数量超限时先报数量：此时用户该做的是移除已有附件，而非换文件
  if (existing.length >= MAX_ATTACHMENT_COUNT) {
    return { isValid: false, reason: 'count',
      message: `最多上传 ${MAX_ATTACHMENT_COUNT} 个附件，请先移除已有附件` };
  }
  if (!ACCEPTED_ATTACHMENT_TYPES.includes(file.type)) {
    return { isValid: false, reason: 'type', message: '仅支持 jpg、png、pdf 格式的附件' };
  }
  if (file.size > MAX_ATTACHMENT_SIZE) {
    return { isValid: false, reason: 'size',
      message: `附件大小超过 ${formatMegabytes(MAX_ATTACHMENT_SIZE)}，请选择更小的文件` };
  }
  return { isValid: true };
}
```

边界须显式断言（恰好等于上限应通过，避免 `>` / `>=` 写错）：

```typescript
it('should_accept_file_exactly_at_size_limit', () => {
  const result = checkAttachment({ name: 'a.png', size: MAX_ATTACHMENT_SIZE, type: 'image/png' }, []);
  expect(result.isValid).toBe(true);
});
```

---

## 验证反馈优化

### 首次提交前
- 不显示任何错误（除非用户已离开字段）
- 提供输入提示（placeholder/helper text）
- 格式要求说明（如"6-20个字符"）

### 首次提交后
- 显示所有错误
- 自动聚焦第一个错误字段
- 滚动到错误位置

### 修正错误时
- 实时清除已修正的错误
- 保持其他错误显示
- 给予正向反馈（如绿色对勾）

---

## 提交处理

### 提交前
```typescript
1. 禁用提交按钮
2. 显示 loading 状态
3. 执行完整验证
4. 验证失败：恢复按钮 + 显示错误
5. 验证通过：继续提交
```

### 提交中
```typescript
1. 保持按钮禁用
2. 显示"提交中..."
3. 禁止重复点击
4. 提供取消按钮（可选）
```

### 提交后
**成功**：
- 跳转到目标页面或
- 关闭弹窗/抽屉或
- 显示"保存成功"提示（1秒后消失）
- 不静默成功，必须有反馈

**失败**：
- 恢复按钮可用
- 保留用户输入
- 显示错误信息（表单级或字段级）
- 错误展示见 `frontend/rules/error-handling.md`「展示方式」：能归属到字段的按字段级展示并聚焦，无法归属的升为表单级。

---

## 用户体验细节

### 保留用户输入
- 提交失败后不清空表单
- 页面刷新前提示保存
- 支持草稿保存（可选）

### 放弃编辑时同时重置字段和自定义错误

表单提供「放弃修改」或「开始下一笔」时，先确认业务上是恢复到初始值还是清空；HTML 的 `form.reset()` 恢复控件的默认值，并不等于全部清空。它也不会清除 `setCustomValidity()` 设置的错误。只在确实已执行重置时，另外清除旧值对应的自定义错误（例如 `input.setCustomValidity("")`）、错误提示和 `aria-invalid`，并按新值判断是否仍需提示。受框架状态控制的字段和错误也应从同一个重置入口恢复，不只重置 DOM。被取消的重置保留值和错误。

用实际表单验收初始值不为空、已修改的复选框、拒绝放弃编辑、旧自定义错误挡住原提交，以及重置后新值可提交；缺必填项时仍须阻止，不因清旧错误而关掉原生校验。参见 [HTML 输入重置算法](https://html.spec.whatwg.org/multipage/input.html#the-input-element) 和 [HTML 表单重置流程](https://html.spec.whatwg.org/multipage/form-control-infrastructure.html#resetting-a-form)。

### 输入便利性
- Tab 键切换字段
- 普通单行表单优先保留浏览器原生回车提交。若实现自定义回车提交（如聊天输入框或搜索框），键盘事件的 `isComposing` 为 true 时，不执行提交，也不阻止输入法确认候选字；仅在非组合输入的正常回车上执行该快捷键。至少在目标浏览器和实际输入法中分别验证候选确认后没有提交、下一次普通回车只提交一次。参考 [W3C UI Events：isComposing](https://www.w3.org/TR/uievents/#dom-keyboardevent-iscomposing)。
- 数字输入框支持上下箭头
- 日期选择器快捷选择

### 错误定位
- 提交失败后自动聚焦第一个错误
- 滚动到错误位置（如表单很长）
- 高亮错误字段

**聚焦顺序不得依赖对象键序**：`Object.keys(errors)[0]` 的顺序由赋值顺序决定，
与表单视觉顺序无关，会出现"跳到中间字段"的现象。显式维护顺序表：

```typescript
// ✅ 字段顺序 = 表单视觉顺序
export const TICKET_FIELD_ORDER: readonly (keyof TicketFormValues)[] = [
  'code', 'title', 'priority', 'assigneeId',
  'contactPhone', 'description', 'followUpAt', 'attachments',
];

export function resolveFirstErrorField(
  errors: ValidationErrors<TicketFormValues>,
): keyof TicketFormValues | null {
  return TICKET_FIELD_ORDER.find((field) => Boolean(errors[field])) ?? null;
}
```

聚焦动作属于 DOM 操作，由 UI 侧的小工具承担，Logic 只回答"聚焦哪个字段"
（见 `frontend/examples/golden/form-validation.md`「3. 聚焦顺序不依赖对象键序」：顺序表等于表单视觉顺序）。

---

## 检查清单

- [ ] 验证规则定义在 Logic，不在组件内
- [ ] 规则表按字段泛型化，validator 无 any
- [ ] 非必填字段留空时跳过后续规则（不产生格式误报）
- [ ] 必填字段有明确标识（*）
- [ ] 首次输入不显示错误（等待 onBlur 或 submit）
- [ ] 提交时重新验证所有字段
- [ ] 验证失败聚焦到第一个错误字段
- [ ] 聚焦顺序来自显式顺序表，不依赖 Object.keys
- [ ] 异步验证有 loading 状态
- [ ] 异步验证有防抖处理（500ms）
- [ ] 异步验证在本地格式合法后才发起
- [ ] 校验接口自身失败时不阻塞提交
- [ ] 提交中禁用按钮并显示 loading
- [ ] 提交失败保留用户输入
- [ ] 后端错误能归属到字段时按字段级展示并聚焦
- [ ] 错误信息清晰友好，不是技术术语
- [ ] 依赖字段变化时触发关联字段重新验证
- [ ] 依赖字段未 touched 时只清错误不新增错误
- [ ] 隐藏字段不参与验证
- [ ] 隐藏字段残留值不进入提交载荷
- [ ] 集合级约束（数量上限）先于单项约束报出
- [ ] 边界值（恰好等于上限）有断言覆盖
