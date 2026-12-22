# 示例：Service 层

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

来源：本示例自包含，不依赖外部工程；代码即规范结论的完整载体。
示范：`frontend/rules/api.md`「参数校验、响应数据转换、错误归一统一在 Service 内处理。」、 `frontend/rules/error-handling.md`「根据错误码/类型转换为用户友好的提示」「是否可重试；须被重试逻辑真实消费，不可只标不用」、 [前端重试机制](../../rules/async-operations.md#重试机制)

## 1. 统一请求出口承担 try-catch

**解决的问题**：N 个接口若各写一遍 try-catch，会产出 N 份重复捕获，
错误归一规则随时间漂移不一致。

来源：`services/httpClient.ts`

```typescript
async function attemptOnce<T>(
  method: string,
  path: string,
  options: RequestOptions,
): Promise<Result<T>> {
  const guard = withTimeout(options.timeoutMs ?? DEFAULT_TIMEOUT_MS, options.signal);

  try {
    const response = await send(method, path, options, guard.signal);
    const httpFailed = response.status < 200 || response.status >= 300;
    if (httpFailed) {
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
    if (isAbortError(error)) {
      return { ok: false, error: guard.isTimeout() ? TIMEOUT_ERROR : CANCELED_ERROR };
    }
    return { ok: false, error: NETWORK_ERROR };
  } finally {
    guard.dispose();
  }
}
```

业务方法只描述接口语义，不再包裹 try-catch：

```typescript
// services/ticket.service.ts
export function fetchTicketDetail(
  id: string,
  context: RequestContext = {},
): Promise<Result<TicketDetail>> {
  return httpClient.get(`/api/tickets/${id}`, { signal: context.signal });
}
```

---

## 2. 超时与外部取消联动

**解决的问题**：只设超时不中断底层请求，超时后请求仍在后台占用连接；
只接外部 signal 则超时无法生效。二者需合并为一个 signal。 外部取消先发生时立即清除超时计时器，不能因底层稍后才结束就把取消报成超时。若超时先发生，后续外部取消不更改该次请求的中断原因。

来源：`services/httpClient.ts`

```typescript
function withTimeout(timeoutMs: number, externalSignal?: AbortSignal) {
  const controller = new AbortController();
  if (externalSignal?.aborted) {
    controller.abort();
    return { signal: controller.signal, isTimeout: () => false, dispose: () => {} };
  }
  let timedOut = false;

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const onExternalAbort = () => {
    clearTimeout(timer);
    controller.abort();
  };
  externalSignal?.addEventListener('abort', onExternalAbort, { once: true });

  return {
    signal: controller.signal,
    // 用于区分"超时"与"用户取消"：前者是故障，后者是预期行为
    isTimeout: () => timedOut,
    dispose: () => {
      clearTimeout(timer);
      externalSignal?.removeEventListener('abort', onExternalAbort);
    },
  };
}
```

---

## 3. 幂等性决定是否重试

**解决的问题**：请求调用方的布尔开关不应越过重放条件。仅对 **`GET`**、显式声明幂等的 **`PUT`/`DELETE`**（`options.idempotent === true`）或携带 **`Idempotency-Key`** 的写请求，在网络超时/断连或 HTTP **`429`/`502`/`503`/`504`** 下执行有上限的指数退避 + 随机抖动重试，并尊重 **`Retry-After`** 响应头（超过上限则中止重试返回错误）。契约细则见 [接口契约](../../../common/rules/api-contract.md#幂等与重试契约)。

来源：`services/httpClient.ts` + `services/ticket.service.ts`

```typescript
function delayWithSignal(ms: number, signal?: AbortSignal): Promise<boolean> {
  if (signal?.aborted) return Promise.resolve(false);
  return new Promise((resolve) => {
    function finish(completed: boolean) {
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
      resolve(completed);
    }
    const onAbort = () => finish(false);
    const timer = setTimeout(() => finish(true), ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

function canAutoRetry(method: string, options: RequestOptions): boolean {
  if (options.retryable === false) return false;
  const upper = method.toUpperCase();
  if (upper === 'GET') return true;
  if ((upper === 'PUT' || upper === 'DELETE') && options.idempotent === true) return true;
  return Boolean(options.headers?.['Idempotency-Key'] || options.headers?.['idempotency-key']);
}

async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<Result<T>> {
  if (options.signal?.aborted) return { ok: false, error: CANCELED_ERROR };
  const allowRetry = canAutoRetry(method, options);
  let lastResult = await attemptOnce<T>(method, path, options);

  for (let attempt = 1; allowRetry && attempt < MAX_ATTEMPTS; attempt += 1) {
    if (lastResult.ok || !lastResult.error.retryable) break;
    if (options.signal?.aborted) return { ok: false, error: CANCELED_ERROR };

    const delayMs = resolveRetryDelayMs(lastResult.error.retryAfterMs, attempt - 1); // 指数退避 + 抖动，尊重 Retry-After
    if (delayMs === null) break;
    const ok = await delayWithSignal(delayMs, options.signal);
    if (!ok || options.signal?.aborted) return { ok: false, error: CANCELED_ERROR };
    lastResult = await attemptOnce<T>(method, path, options);
  }
  return lastResult;
}
```

```typescript
// 非幂等写操作显式关闭重试
export function createTicket(values: Omit<TicketFormValues, 'id'>) {
  return httpClient.post('/api/tickets', { body: values, retryable: false });
}
```

---

## 4. 错误归一为 StandardError

**解决的问题**：UI 需要知道"能否重试"与"给用户看什么话"，
不应让每个调用点各自解析状态码。

来源：`services/errorMapper.ts`

```typescript
export function toStandardError(
  status: number,
  payload: unknown,
  headers?: Headers,
): StandardError {
  const retryable = [429, 502, 503, 504].includes(status);
  const retryAfterMs = retryable ? parseRetryAfterMs(headers) : undefined;
  // 错误种类与能否重试分别判断
  if (status >= 500) {
    return {
      kind: 'HTTP_ERROR',
      status,
      code: 'SERVER_ERROR',
      message: '服务暂时不可用，请稍后重试',
      type: 'network',
      details: payload,
      retryable,
      retryAfterMs,
    };
  }

  const business = readBusinessError(payload);
  if (business) {
    return {
      kind: 'HTTP_ERROR',
      status,
      code: business.code,
      message: business.message,
      type: 'business',
      details: payload,
      retryable,
      retryAfterMs,
    };
  }

  const mapped = HTTP_MESSAGES[status];
  return mapped
    ? { kind: 'HTTP_ERROR', status, ...mapped, type: 'business', details: payload, retryable, retryAfterMs }
    : {
        kind: 'HTTP_ERROR',
        status,
        code: `HTTP_${status}`,
        message: '操作失败，请稍后重试或联系管理员',
        type: 'business',
        details: payload,
        retryable,
        retryAfterMs,
      };
}
```

配套断言（`services/errorMapper.spec.ts`）确保文案不泄漏技术术语：

```typescript
it('should_produce_user_readable_message_without_technical_terms', () => {
  const error = toStandardError(500, { stack: 'Error: at handler' });
  expect(error.message).not.toContain('500');
  expect(error.message).not.toContain('Error');
});
```

## v2.0 关键修复说明（已同步至可运行切片 `frontend/frameworks/vue3/test/`）

1. **HTTP 200 业务码强制校验**：收到 HTTP 2xx 响应解析 JSON 后，必须检查 `payload.code === 0`；非零一律归入业务失败分支并返回标准化错误对象（对齐 `common/rules/api-contract.md`）。
2. **`withTimeout` 预判已中止信号**：进入 `withTimeout` 首行先判 `if (externalSignal?.aborted)`，若外部已取消则立即返回已中止信号，不再发出网络请求。
3. **可中断的指数退避等待**：重试循环中的 `delayWithSignal(ms, signal)` 必须监听 `signal` 的 `abort` 事件并立即 `clearTimeout` 退出；退避结束后再次检查 `signal?.aborted` 再发起下一次尝试。
