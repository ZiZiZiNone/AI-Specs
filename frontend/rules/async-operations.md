# 异步操作

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析，首段为 `common/`、`frontend/` 或 `backend/`。见 `<SPEC_ROOT>/README.md`「路径基准」。

统一异步语法、错误捕获、并发控制。

## 异步语法

### 优先使用 async/await
**强制要求**：
- 所有异步操作优先使用 async/await
- 禁止使用 Promise.then().catch() 链式调用。路由懒加载的动态 `import()` 形态除外。
- 禁止回调函数嵌套

**正确示例**：
```typescript
// ✅ async/await
async function fetchUserData(id: string) {
  const user = await userService.fetchUser(id);
  const orders = await orderService.fetchOrders(user.id);
  return { user, orders };
}
```

**错误示例**：
```typescript
// ❌ Promise 链式调用
function fetchUserData(id: string) {
  return userService.fetchUser(id)
    .then(user => orderService.fetchOrders(user.id))
    .then(orders => ({ user, orders }));
}
```

---

## 错误捕获

### try-catch 位置
**规则**：
- Service 层：在唯一的请求出口 try-catch，业务方法不重复包裹
- Logic 层：消费 Result 判断分支，不 try-catch（Service 已保证不抛异常）
- UI 层：不 try-catch（通过状态管理处理错误）

### Service 层错误捕获
捕获必须收敛到唯一的请求出口（统一封装的 httpClient / request），
业务 Service 方法只描述"调哪个接口、返回什么类型"。

```typescript
// ✅ 唯一出口承担 try-catch、HTTP 状态码与业务 code === 0 双层校验及错误归一
async function request<T>(method: string, path: string, options: RequestOptions): Promise<Result<T>> {
  try {
    const response = await send(method, path, options);
    if (response.status < 200 || response.status >= 300) {
      return { ok: false, error: toStandardError(response.status, response.payload, response.headers) };
    }
    if (!isEnvelope(response.payload)) {
      return { ok: false, error: INVALID_RESPONSE_ERROR };
    }
    if (response.payload.code !== 0) {
      return { ok: false, error: toBusinessError(response.status, response.payload) };
    }
    return { ok: true, data: response.payload.data as T, requestId: response.payload.requestId ?? '' };
  } catch (error) {
    return { ok: false, error: toTransportError(error) };
  }
}

// ✅ 业务方法一行转发，不再套 try-catch
export function fetchUser(id: string): Promise<Result<User>> {
  return httpClient.get(`/api/users/${id}`);
}
```

```typescript
// ❌ 每个业务方法各写一遍 try-catch
export async function fetchUser(id: string): Promise<Result<User>> {
  try {
    return { ok: true, data: await httpClient.get(`/api/users/${id}`) };
  } catch (error) {
    return { ok: false, error: transformError(error) };
  }
}
// 问题：N 个接口产出 N 份重复捕获，错误归一规则会逐渐漂移不一致
```

**强制要求**：
- Service 层整体不向上抛异常，一律返回 Result
- try-catch 与错误归一只有一份实现，位于请求出口
- 返回统一的 Result 类型（`{ ok: true, data }` / `{ ok: false, error }`）
- 业务方法禁止重复包裹 try-catch


### Logic 层错误处理
```typescript
// ✅ Logic 处理业务错误
async function loadUserData(id: string) {
  setState('loading');
  
  const result = await userService.fetchUser(id);
  
  if (!result.ok) {
    setState('error');
    setError(result.error.message);
    return;
  }
  
  setState('success');
  setData(result.data);
}
```

**规则**：
- 接收 Service 返回的 Result
- 根据 `ok` 判断成功/失败
- 转换错误为 UI 状态
- 不向上抛出异常

### UI 层错误展示
```typescript
// ✅ UI 根据状态展示
{state === 'error' && <ErrorMessage message={error} />}
```

**规则**：
- 不 try-catch
- 通过状态展示错误
- 展示方式见 `frontend/rules/error-handling.md`「展示方式」：全局错误走 Modal 对话框、页面级错误走错误占位组件、表单错误走表单顶部错误提示、操作错误走 Toast 提示。

---

## 并发控制

### 并发请求
**适用场景**：
- 多个独立接口可以同时发起
- 互不依赖的数据加载

**先分清 Promise 拒绝与业务失败**：本规范的 Service 返回 `Result`。返回 `{ ok: false, error }` 仍是 Promise 正常完成，不会让 `Promise.all` 拒绝。多个此类 Service 可以用 `Promise.all` 同时发起；等返回后，逐项读取 `ok`，再决定是否能展示部分数据。

```typescript
const [userResult, orderResult] = await Promise.all([
  userService.fetchUser(id),
  orderService.fetchOrders(id)
]);
```

如果输入的 Promise 本身会拒绝，`Promise.all` 会在出现拒绝时拒绝，但不会取消其他在途任务。需要保留其余完成结果时，使用 `Promise.allSettled` 等待每项完成或拒绝；`status === 'fulfilled'` 只能证明 Promise 正常完成。如果其值仍是 `Result`，还要检查 `value.ok`。见 [ECMAScript Promise 规范](https://tc39.es/ecma262/multipage/control-abstraction-objects.html#sec-promise.all)。


---

### 顺序请求
**适用场景**：
- 后续请求依赖前一个请求的结果

**正确写法**：
```typescript
// ✅ 顺序依赖
const userResult = await userService.fetchUser(id);
if (!userResult.ok) return;

const ordersResult = await orderService.fetchOrders(userResult.data.id);
```

**错误写法**：
```typescript
// ❌ 不必要的顺序
const user = await userService.fetchUser(id);
const config = await configService.fetchConfig(); // 不依赖 user，应该并发
```

---

### 竞态条件处理
**问题场景**：
- 用户快速切换 Tab/页面
- 快速输入触发多次搜索
- 旧请求结果覆盖新请求

**解决方案 1：取消旧请求**
```typescript
// ✅ 使用 AbortController
let abortController: AbortController | null = null;

async function search(keyword: string) {
  // 取消上一次请求
  if (abortController) {
    abortController.abort();
  }
  
  abortController = new AbortController();
  
  const result = await searchService.search(keyword, {
    signal: abortController.signal
  });
  
  // 处理结果
}
```

**解决方案 2：忽略过期结果**
```typescript
// ✅ 使用请求 ID
let latestRequestId = 0;

async function search(keyword: string) {
  const requestId = ++latestRequestId;
  
  const result = await searchService.search(keyword);
  
  // 只处理最新请求的结果
  if (requestId !== latestRequestId) return;
  
  // 处理结果
}
```

**示例**
来源：`frontend/examples/golden/list-page.md`「竞态双保险」：AbortController 中断在途请求，序号判定已返回但已过期的结果。

上述两种方案**须同时使用**：AbortController 负责中断在途请求，
序号负责判定「已返回但已过期」的结果。封装一次，供列表/详情/记录共用。

```typescript
// ✅ 完整的竞态处理：双保险 + 作用域销毁时自动清理
export function useRequestGuard() {
  let activeController: AbortController | null = null;
  let latestToken = 0;

  function start() {
    // 先更新当前控制器与序号，再取消旧控制器（防止同步 abort 监听器启动的新请求被覆盖）
    const previous = activeController;
    const controller = new AbortController();
    activeController = controller;
    const token = ++latestToken;
    previous?.abort();

    return {
      signal: controller.signal,
      // 纯查询：不提前清空 activeController，保证 abortAll() 仍可中止当前请求
      isStale: () => token !== latestToken,
      done: () => {
        if (activeController === controller) activeController = null;
      },
    };
  }

  function abortAll(): void {
    const previous = activeController;
    activeController = null;
    latestToken += 1;
    previous?.abort();
  }

  onScopeDispose(abortAll);
  return { start, abortAll };
}
```

调用方（同一列表只接受最新查询）：成功数据、错误提示和结束加载都属于当前请求。旧请求完成时，即使只是执行 `finally`，也不能关闭新请求的加载状态。控制器登记的清理仍调用 `done()`，它只清理自己的登记。

```typescript
const request = guard.start();
loading.value = true;
errorMessage.value = null;

try {
  // signal 必须真正传给请求，否则 abort 不会中断任何东西
  const result = await fetchTicketList(query.value, { signal: request.signal });
  if (request.isStale()) return;
  if (result.ok) rows.value = result.data.items;
  else if (result.error.kind !== 'CANCELED') errorMessage.value = result.error.message;
} finally {
  if (!request.isStale()) loading.value = false;
  request.done();
}
```

验收：先发 A 再发 B。让 A 在 B 等待时失败，页面应继续显示 B 的加载状态、不显示 A 的错误；让 B 先成功、A 后成功，页面应保留 B 的数据。另验 B 自己失败时仍会显示错误。

```typescript
// ❌ 建了 controller 但 signal 从未下传；且用对象引用做新旧判定
abortControllerRef.current = new AbortController();
const result = await fetchUserList(params);        // 没传 signal
if (currentParamsRef.current !== params) return;   // 引用比较，语义不稳定
```

---

## 防抖与节流

### 防抖（Debounce）
**适用场景**：
- 搜索输入
- 窗口 resize
- 表单自动保存

**规则**：
- 用户停止操作 N 毫秒后才执行
- 推荐延迟：搜索 300ms，自动保存 1000ms

**示例**
来源：`frontend/examples/golden/form-validation.md`「5. 异步唯一性校验」：新输入同时废弃上一次的定时器与在途请求。

```typescript
// ✅ 搜索防抖：新输入同时废弃上一次的定时器与在途请求
function trigger(keyword: string): void {
  if (timer !== null) clearTimeout(timer);
  controller?.abort();

  isSearching.value = true;
  timer = setTimeout(async () => {
    const current = new AbortController();
    controller = current;

    const data = await search(keyword, current.signal);
    if (current.signal.aborted) return;   // 定时器已触发但请求被后续输入取消

    result.value = data;
    isSearching.value = false;
  }, delayMs);
}
```

```typescript
// ❌ 只清定时器不取消请求：已发出的旧请求仍会回来覆盖新结果
if (timer !== null) clearTimeout(timer);
timer = setTimeout(() => search(keyword), delayMs);
```

---

### 节流（Throttle）
**适用场景**：
- 滚动加载
- 按钮防重复点击
- 高频事件（mousemove）

**规则**：
- N 毫秒内只执行一次
- 推荐间隔：滚动 200ms，点击 1000ms

**示例**

```typescript
// ✅ 节流：首次立即执行，其后间隔内忽略；配套 cancel 供卸载时清理
export function createThrottle<A extends unknown[]>(
  handler: (...args: A) => void,
  intervalMs: number,
) {
  let lastRunAt = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let lastArgs: A | null = null;

  function invoke(...args: A): void {
    const now = Date.now();
    const remaining = intervalMs - (now - lastRunAt);

    if (remaining <= 0) {
      lastRunAt = now;
      lastArgs = null;
      handler(...args);
      return;
    }
    // 保存最新参数，确保尾随调用执行的是最后一次事件数据
    lastArgs = args;
    if (timer === null) {
      timer = setTimeout(() => {
        const pendingArgs = lastArgs;
        timer = null;
        lastArgs = null;
        lastRunAt = Date.now();
        if (pendingArgs !== null) handler(...pendingArgs);
      }, remaining);
    }
  }

  invoke.cancel = () => {
    if (timer !== null) clearTimeout(timer);
    timer = null;
    lastArgs = null;
  };
  return invoke;
}
```

```typescript
// ❌ 无 cancel：组件卸载后残留定时器仍会触发回调，操作已销毁的状态
window.addEventListener('scroll', throttle(onScroll, 200));
```

绑定与解绑须成对，解绑时同时 cancel（Vue 侧用 `onScopeDispose`，见 `frontend/frameworks/vue3/composable.md`「用 onScopeDispose 而非 onUnmounted」）。

---

## 重试机制

### 幂等性前置判断

以 [接口幂等与重试契约](../../common/rules/api-contract.md#幂等与重试契约) 为准。仅以下三类请求允许自动重试：**`GET`**（可显式关闭）、显式声明幂等的 **`PUT`/`DELETE`**、或携带 **`Idempotency-Key`** 的写请求（同一次逻辑请求的所有尝试必须复用同一键、同一作用域与相同载荷）。不能仅凭调用方传来 `retryable: true` 放行非幂等写请求。

```typescript
// ❌ 不区分幂等性，一律重试
const result = await fetchWithRetry(() => api.createTicket(values), 3);
// 问题：首次请求已到达服务端但响应丢失时，重试会创建出 2-3 条重复工单
```

### 自动重试
**适用场景**：接口契约列出的网络超时和 HTTP 429、502、503、504。不能把所有 5xx 都标成可重试。

**规则**：
- 先验证操作是否允许自动重试，再验证本次失败是否属于可重试类型；两者都成立才进入退避。
- 最多尝试 3 次（首次 + 最多 2 次重试，基线退避 1s、2s 并叠加上限与随机抖动；尊重服务端 `Retry-After`）
- 使用有上限的指数退避和随机抖动；按接口契约处理服务端的等待提示。
- 依据 StandardError.retryable 决定，不在调用点各自判断状态码
- 重试期间若请求已被取消（signal.aborted），立即停止后续重试


**示例**：使用 [可中断的重试示例](../examples/golden/service-layer.md#3-幂等性决定是否重试)。退避等待要随取消立即结束；等待返回后、下一次调用请求封装前，再检查一次取消。验收同时核对等待是否结束，以及请求封装是否真的没有被再次调用。不把客户端取消解释成服务端已退出或已回滚。

```typescript
// ✅ 非幂等写操作显式关闭重试
export function createTicket(values: Omit<TicketFormValues, 'id'>) {
  return httpClient.post<Ticket>('/api/tickets', { body: values, retryable: false });
}
```

```typescript
// ❌ 无幂等判断、抛异常而非返回 Result、用 any
async function fetchWithRetry(fetcher: () => Promise<any>, maxRetries = 3) {
  for (let i = 0; i < maxRetries; i++) {
    try { return await fetcher(); }
    catch (error) {
      if (i === maxRetries - 1) throw error;
      await sleep(2 ** i * 1000);
    }
  }
}
```

---

### 手动重试
**适用场景**：
- 用户可感知的错误
- 需要用户确认的重试

**规则**：
- 提供"重试"按钮
- 保留原有参数
- 显示重试次数（可选）

**示例**
来源：`frontend/examples/golden/list-page.md`「6. 页面只做组装」：重试入口调用原本的加载函数，不另写重试版逻辑。

```typescript
// ✅ 手动重试：复用同一个 load，参数从当前查询条件重新取，不缓存旧参数副本
return { state, list, total, errorMessage, reload: load };
```

```vue
<!-- ✅ 错误占位提供重试入口，重试动作由上层注入 -->
<ErrorPlaceholder :message="errorMessage" @retry="reload" />
```

要点：重试入口调用的是原本的加载函数，而不是另写一份「重试版」逻辑——
两份实现会随时间漂移。

---

## 超时处理

### 请求超时
**规则**：
- 所有请求必须设置超时
- 默认超时：10 秒
- 上传/下载超时：根据文件大小动态设置
- 超时必须**真正中断请求**，不能只是不再等待
- 超时与外部取消须合并为同一个 signal，并可区分二者

实现和取消先后顺序见 [超时与外部取消联动](../examples/golden/service-layer.md#2-超时与外部取消联动)。

```typescript
// ❌ 只设超时不中断：超时后请求仍在后台占用连接，结果回来还可能覆盖新状态
const result = await Promise.race([api.fetchData(), rejectAfter(10000)]);
```

---

### 超时反馈
**UI 处理**：
- 显示"请求超时，请检查网络后重试"
- 提供重试按钮
- 记录超时日志

---

## 加载状态管理

### 基础加载状态
```typescript
// ✅ 标准状态管理
const [state, setState] = useState<UIState>('idle');
const [data, setData] = useState<Data | null>(null);
const [error, setError] = useState<string | null>(null);

async function loadData() {
  setState('loading');
  setError(null);
  
  const result = await service.fetchData();
  
  if (result.ok) {
    setState('success');
    setData(result.data);
  } else {
    setState('error');
    setError(result.error.message);
  }
}
```

五态判定见 `frontend/rules/ui-states.md`「状态定义」：idle、loading、success、error、empty 按数据与错误组合判定。

---

### 多接口状态管理
**全部成功才可用**：
```typescript
// ✅ 全部成功
const results = await Promise.all([fetchA(), fetchB()]);
if (results.every(r => r.ok)) {
  setState('success');
} else {
  setState('error');
}
```

**部分成功可用（Service 均返回 Result）**：
```typescript
const results = await Promise.all([fetchA(), fetchB()]);
const successData = results.flatMap(result => result.ok ? [result.data] : []);
if (successData.length > 0) {
  setState('success');
  setData(successData);
} else {
  setState('error');
}
```

验收：组合两个接口，令一个返回成功数据、另一个返回业务错误。允许部分成功的页面只展示成功数据，并按失败接口的状态说明缺失原因；要求全部成功的页面不可进入成功态。当两个都失败时，不把错误结果当作空数据或成功数据。


---

## 取消请求

### 使用 AbortController
```typescript
// ✅ 取消请求
const abortController = new AbortController();

const result = await fetch(url, {
  signal: abortController.signal
});

// 需要取消时
abortController.abort();
```

**适用场景**：
- 组件卸载时取消请求
- 用户快速切换时取消旧请求
- 用户主动取消长时间操作

**示例**
来源：`frontend/examples/golden/list-page.md`「竞态双保险」：作用域销毁时统一中断，无需每个 Hook 自己写卸载钩子。

```typescript
// ✅ 作用域销毁时统一中断，无需每个 Hook 自己写卸载钩子
onScopeDispose(abortAll);
```

**取消不是错误**：被取消的请求须在上层被识别为预期行为，不进入 error 态。

```typescript
// ✅
if (!result.ok) {
  if (result.error.kind === 'CANCELED') return;   // 静默返回
  errorMessage.value = result.error.message;
}
```

```typescript
// ❌ 用户快速切换筛选时，被取消的旧请求把页面打成错误态
if (!result.ok) state.value = 'error';
```

---

## 乐观更新

### 适用场景
- 点赞/收藏
- 简单状态切换
- 用户体验优先的操作

### 实现流程
```typescript
// ✅ 乐观更新
async function toggleLike(id: string) {
  // 1. 立即更新 UI
  const oldState = isLiked;
  setIsLiked(!isLiked);
  
  // 2. 发送请求
  const result = await likeService.toggle(id);
  
  // 3. 失败时回滚
  if (!result.ok) {
    setIsLiked(oldState);
    showError('操作失败，请重试');
  }
}
```

**注意**：
- 必须有回滚机制
- 失败要有明确提示
- 不适用于关键操作（支付、删除）

---

## 轮询

### 短轮询
**适用场景**：
- 实时性要求不高（>5秒）
- 简单的状态查询

**实现**：
```typescript
// ✅ 短轮询（跨环境定时器类型 + 在途防重叠 + Vue 作用域自动停止）
let pollingTimer: ReturnType<typeof setInterval> | null = null;
let isPollingInFlight = false;

function startPolling() {
  if (pollingTimer !== null) return;
  pollingTimer = setInterval(async () => {
    if (isPollingInFlight) return;
    isPollingInFlight = true;
    try {
      await fetchData();
    } finally {
      isPollingInFlight = false;
    }
  }, 5000); // 5秒轮询一次
}

function stopPolling() {
  if (pollingTimer !== null) {
    clearInterval(pollingTimer);
    pollingTimer = null;
  }
  isPollingInFlight = false;
}

// Vue composable 使用 onScopeDispose（组件内亦可用 onUnmounted）
onScopeDispose(stopPolling);
```

---

### 长轮询
**适用场景**：
- 实时性要求高
- 服务端支持长连接

**实现**：
```typescript
// ✅ 长轮询
async function longPolling() {
  while (isActive) {
    const result = await fetchWithTimeout(30000);
    if (result.ok) {
      handleData(result.data);
    }
    await sleep(1000); // 短暂间隔后继续
  }
}
```

---

## 检查清单

- [ ] 所有异步操作使用 async/await
- [ ] try-catch 收敛在唯一请求出口，业务 Service 方法未重复包裹
- [ ] Service 层整体不向上抛异常
- [ ] 返回统一的 Result 类型（`{ ok: true, data }` / `{ ok: false, error }`）
- [ ] Logic 层处理了错误状态
- [ ] 独立请求使用 Promise.all 并发
- [ ] 依赖请求按顺序执行
- [ ] 搜索输入有防抖处理（300ms）
- [ ] 同一列表快速切换时取消旧请求；旧请求不能更改数据、错误提示或加载状态
- [ ] 仅 `429`/`502`/`503`/`504` 与超时/断连按有上限指数退避 + 抖动重试（最多尝试 3 次），尊重 `Retry-After`
- [ ] **仅 `GET`、显式幂等 `PUT`/`DELETE` 或携带 `Idempotency-Key` 的写请求开启自动重试**
- [ ] 所有请求设置了超时（默认10秒）
- [ ] 超时与外部取消联动（超时后底层请求确实被中断）
- [ ] 组件卸载时取消了未完成的请求
- [ ] 乐观更新有失败回滚机制，且快照在写入前保存
- [ ] 轮询在组件卸载时停止

## v2.0 强制修正：useRequestGuard 取消旧请求与可中断退避

- `useRequestGuard.start()` 发起新请求前**必须主动调用旧 `AbortController.abort()`**（单飞覆盖模式），仅靠递增序号丢弃旧响应而不中断网络连接属于违规实现。
- 退避等待函数必须接入 `AbortSignal`，取消信号到达时立即终止等待，禁止在取消后继续发起下一轮重试。
- 可运行参考实现见 `frontend/frameworks/vue3/test/src/hooks/useRequestGuard.mjs` 与 `frontend/frameworks/vue3/test/src/services/httpClient.mjs`。
