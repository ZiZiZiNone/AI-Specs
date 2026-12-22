# Vue 3 响应式

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

ref / reactive / shallowRef 的选择与 watch 使用边界。

## 选择决策

```
问：要存的是什么？
  ├─ 基本类型（string/number/boolean/null）→ ref
  ├─ 整体替换的数组或对象（列表数据、详情对象）→ shallowRef
  ├─ 需要按字段读写的表单值对象 → reactive
  └─ 能由其他状态算出 → computed（不要存）
```

### ref
- 基本类型一律用 ref。
- 需要整体替换引用、且内部不做深层字段读写时也用 ref。

### shallowRef
- **列表数据、详情对象等"整体替换"的引用类型优先 shallowRef**。
- 理由：这类数据每次都是接口返回的新对象，深层代理无收益，只增加代理开销；
  且能避免"改了内部字段却期待整体刷新"的模糊写法。
- 更新方式必须是整体赋值：`list.value = next`，不得 `list.value.push(x)`。

```typescript
// ✅ 列表整体替换
const list = shallowRef<Ticket[]>([]);
list.value = result.data.items;

// ✅ 行内乐观更新也整体替换
const next = [...list.value];
next[index] = { ...next[index], priority };
list.value = next;
```

```typescript
// ❌ 用 shallowRef 却做深层修改，视图不更新
list.value[index].priority = 'urgent';
```

### reactive
- 仅用于**需要按字段读写**的场景，典型是表单值对象。
- 理由：表单要支持 `values[field] = value` 的字段级写入，用 ref 需处处 `.value` 且整体
  替换会让字段级更新更繁琐。
- 解构必须用 `toRefs`，否则丢失响应性。
- 普通 `reactive` 对象可嵌套。访问已有可变响应式对象时会重用同一代理，不会因为外层也是 `reactive` 就出现第二份字段值。只需组织已有状态而不追踪外层属性替换时，用普通对象；外层属性本身也要响应赋值时，再使用响应式容器。
- 区分普通对象属性和集合元素：深层 `reactive` 对象的属性会自动解包 ref；响应式数组元素或 `Map` 的值不会自动解包，需要 `.value`。这不等于容器返回的 ref 一定与原 ref 引用相等。

```typescript
const values = reactive({ route: "R1" });
const errors = ref<string[]>([]);

// 仅组织已有状态，保留 errors 的 ref 接口
const viewModel = { values, errors };

// 需要追踪替换才让容器响应；页面仍读同一个 values 代理
const state = reactive({ values, errors });
// state.values === values；state.errors 已解包，无须 .value
```

验收让页面直接读取已有状态，再分别通过原代理和外层对象更新字段，核对两次渲染；如果外层还装有 ref，另验读取和赋值是否按合同解包。参见 [Vue 代理与原对象](https://vuejs.org/guide/essentials/reactivity-fundamentals.html#reactive-proxy-vs-original) 和 [ref 解包细节](https://vuejs.org/guide/essentials/reactivity-fundamentals.html#additional-ref-unwrapping-details)。

### computed
- 派生值一律 computed，不冗余存一份（见 `frontend/rules/store.md`「派生值实时计算（selector/计算属性），不冗余存一份」）。
- computed 内禁止副作用（请求、赋值、写 Store）。

---

## watch 使用边界

### 触发源
- 监听 ref/computed：直接传入，不要写成 `() => x.value` 除非需要取子字段。
- 监听多个源用数组形式，不要写多个 watch 做同一件事。

### immediate
- 需要"进入即执行一次"时用 `immediate: true`，不要另写一次 onMounted 调用。
- 与 `deep` 同时开启前先确认触发源是否真的会深层变化。

### deep 与字段变化

- 只关心几个字段时，用返回基本值的 getter；多个字段可放进同一个监听源数组。这样回调能得到这些字段前一次和本次的值，不会因为无关字段变化而执行。默认调度下，同一轮同步修改可能合并为一次回调；不要用它记录每个中间状态。
- 需要响应整棵对象里的修改时才做深度侦听。直接把 reactive 对象传给 `watch` 默认就是深度侦听；getter 返回对象时，默认只监听对象替换，确需侦听内部修改才加 `deep: true`。对同一对象的内部修改，深度回调的两个参数可能指向同一对象，旧参数不是修改前的快照。
- 不依赖整对象深度侦听来比较修改前后。如果合同要保留复杂对象的旧值，显式保存独立的业务字段快照；只想显示是否与上次保存值有差异时，用 `computed` 对照保存快照，不用侦听器另存一份派生标志。

```typescript
watch(
  [() => values.route, () => values.slot],
  (current, previous) => notifyRouteChange({ current, previous }),
);
```

从实际表单分别验证就地改动、整体替换、无关字段和重复相同值；如果回调用到旧值，核对它确是修改前的值，不只检查回调触发次数。参见 [Vue 监听源与深度侦听](https://vuejs.org/guide/essentials/watchers.html#deep-watchers)。

### flush
- 默认 `flush: 'pre'`，不要随意改。
- 需要读取更新后的 DOM 时才用 `flush: 'post'`，并说明原因。
- `flush: 'sync'` 禁用（易造成重复触发与死循环），除非有明确记录的理由。

### 副作用清理
- watch 内启动的定时器/请求，必须在 `onWatcherCleanup` 或 `onScopeDispose` 中清理。
- 切换监听目标时先取消上一目标的在途请求（见 composable.md 竞态处理）。

```typescript
// ✅ 切换 id 时取消旧请求再加载
watch(
  id,
  () => {
    guard.abortAll();
    void load();
  },
  { immediate: true },
);
```

### 禁止
- ❌ watch 内写业务判断（下沉 Logic）
- ❌ 用 watch 同步两个状态（改用 computed 派生）
- ❌ watch 里再改自己的触发源（循环触发）

---

## 检查清单

- [ ] 基本类型用 ref，整体替换的引用类型用 shallowRef
- [ ] reactive 仅用于按字段读写的表单值
- [ ] 外层响应式容器用于跟踪实际赋值；ref 解包符合消费方合同
- [ ] reactive 解构用了 toRefs
- [ ] shallowRef 的更新是整体赋值，无深层字段修改
- [ ] 派生值用 computed，未冗余存储
- [ ] computed 内无副作用
- [ ] 只关心少数字段时用字段 getter；深度侦听的旧值未当作历史快照
- [ ] flush 保持默认，改动有说明
- [ ] watch 内的定时器/请求有清理
- [ ] watch 内无业务判断、无状态同步、无自触发

## v2.0 响应式高频陷阱补全

- **`onWatcherCleanup` 版本门槛**：仅适用于 **Vue 3.5+**；低于 3.5 的项目继续使用 `watch` 回调的第三参数 `onCleanup`。
- **`markRaw`**：第三方重量级非响应式实例（ECharts、Map、Monaco Editor、WebSocket）必须用 `markRaw()` 包裹后再存入 `ref`/`shallowRef`，避免被 Proxy 代理引发性能退化或方法异常。
- **`watchEffect` 异步断链**：仅在第一个 `await` 之前同步读取的响应式依赖会被追踪，`await` 之后读取的依赖不会触发重新执行。
- **`computed` 返回新对象误触发**：当 `computed` 返回新字面量对象（如从 `route.query` 派生查询对象）时，无关 query 参数变化也会生成新引用；监听时应比较序列化键或指定具体字段。
