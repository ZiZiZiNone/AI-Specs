# 表单验证：异步、联动、动态表单与交互细节

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

基础验证时机、规则位置、错误展示与常用字段规则见 `frontend/rules/form-validation.md`；本页仅在复杂表单场景按需读取。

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
    if (!result.ok) return null;                      // 校验接口失败不阻塞用户填写
    if (result.data.isTaken) {
      form.setFieldError('code', '该工单编号已存在，请更换后重试');
      return true;
    }
    form.clearFieldError('code');
    return false;
  },
  { delayMs: 500 },
);

function handleChange<K extends keyof TicketFormValues>(field: K, value: TicketFormValues[K]): void {
  form.setField(field, value);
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
// ✅ 运行时显式解构剔除 id 与隐藏字段残留，避免仅靠类型标注而运行时泄漏
export function toSubmitPayload(values: TicketFormValues): Omit<TicketFormValues, 'id'> {
  const { id: _id, ...rest } = values;
  return {
    ...rest,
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
- 显示"保存成功"提示（3–5 秒后消失或可手动关闭）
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

