import test from 'node:test';
import assert from 'node:assert/strict';

import { createRequestGuard } from '@/hooks/useRequestGuard.mjs';
import { requestJson } from '@/services/httpClient.mjs';
import { parseTicketQuery, serializeTicketQuery, applyQueryPatch, resolvePageAfterRemoval } from '@/logic/ticketQuery.logic.mjs';
import { createTicketFormController } from '@/logic/ticketValidation.logic.mjs';
import { createSessionStore, createAuthGuard } from '@/router/sessionGuard.mjs';

test('useRequestGuard aborts previous in-flight request and marks it stale', () => {
  const guard = createRequestGuard();
  const r1 = guard.start();
  assert.equal(r1.signal.aborted, false);

  const r2 = guard.start();
  assert.equal(r1.signal.aborted, true, 'first request must be aborted when second starts');
  assert.equal(r1.isStale(), true);
  assert.equal(r2.signal.aborted, false);
  assert.equal(r2.isStale(), false);

  guard.abortAll();
  assert.equal(r2.signal.aborted, true);
});

test('httpClient treats HTTP 200 with non-zero code as BIZ_ERROR and never retries POST', async () => {
  let calls = 0;
  const fetchImpl = async () => {
    calls += 1;
    return { status: 200, json: async () => ({ code: 10401, message: '优惠券已过期', data: null }) };
  };
  const res = await requestJson({ fetchImpl, url: '/api/v1/orders', method: 'POST' });
  assert.equal(res.ok, false);
  assert.equal(res.error?.kind, 'BIZ_ERROR');
  assert.equal(res.error?.code, 10401);
  assert.equal(calls, 1);
});

test('httpClient aborts retry backoff immediately when signal cancels', async () => {
  let calls = 0;
  const controller = new AbortController();
  const fetchImpl = async () => {
    calls += 1;
    setTimeout(() => controller.abort(), 10);
    return { status: 503, json: async () => ({ code: 50300, message: 'busy' }) };
  };
  const started = Date.now();
  const res = await requestJson({
    fetchImpl,
    url: '/api/v1/tickets',
    method: 'GET',
    signal: controller.signal,
    maxRetries: 2,
    baseDelayMs: 500,
  });
  const elapsed = Date.now() - started;
  assert.equal(res.ok, false);
  assert.equal(res.error?.kind, 'CANCELED');
  assert.equal(calls, 1, 'must not issue second attempt after abort during backoff');
  assert.ok(elapsed < 250, `backoff was not interrupted promptly (${elapsed}ms)`);
});

test('httpClient short-circuits when external signal is already aborted', async () => {
  let calls = 0;
  const controller = new AbortController();
  controller.abort();
  const res = await requestJson({
    fetchImpl: async () => { calls += 1; return { status: 200, json: async () => ({ code: 0, data: {} }) }; },
    url: '/api/v1/tickets',
    signal: controller.signal,
  });
  assert.equal(res.ok, false);
  assert.equal(res.error?.kind, 'CANCELED');
  assert.equal(calls, 0);
});

test('ticketQuery supports round-trip URL serialization, sort page reset, and batch removal page clamp', () => {
  const parsed = parseTicketQuery({ keyword: ['bug', 'other'], page: '3', pageSize: '500', sortBy: 'priority', sortOrder: 'asc' });
  assert.equal(parsed.keyword, 'bug');
  assert.equal(parsed.pageSize, 100);

  const roundTrip = parseTicketQuery(serializeTicketQuery(parsed));
  assert.deepEqual(roundTrip, parsed);

  const afterSort = applyQueryPatch(parsed, { sortOrder: 'desc' });
  assert.equal(afterSort.page, 1, 'changing sortOrder must reset page to 1');

  assert.equal(resolvePageAfterRemoval({ page: 3, pageSize: 20 }, 42, 3), 2);
  assert.equal(resolvePageAfterRemoval({ page: 1, pageSize: 20 }, 5, 5), 1);
});

test('ticketQuery validates the whole decoded positive integer before applying its page size cap', () => {
  /** @type {Array<[string, number, number]>} */
  const cases = [
    ['12', 12, 12], ['0012', 12, 12], ['120', 120, 100],
    ['9007199254740991', 9007199254740991, 100],
    ['9007199254740993', 1, 20], ['12x', 1, 20], ['12.5', 1, 20],
    ['12e2', 1, 20], ['12\n', 1, 20], ['+12', 1, 20], [' 12', 1, 20],
    ['0', 1, 20], ['-12', 1, 20], ['', 1, 20],
  ];
  for (const [value, page, pageSize] of cases) {
    const url = new URL('https://example.test/tickets');
    url.searchParams.set('page', value);
    url.searchParams.set('pageSize', value);
    const parsed = parseTicketQuery(Object.fromEntries(new URL(url.href).searchParams));
    assert.deepEqual([parsed.page, parsed.pageSize], [page, pageSize], JSON.stringify(value));
    assert.deepEqual(parseTicketQuery(serializeTicketQuery(parsed)), parsed);
  }
  const missing = parseTicketQuery({});
  assert.deepEqual([missing.page, missing.pageSize], [1, 20]);
});

test('ticketForm clears fixed errors, strips hidden fields, guards blur, and locks duplicate submit', async () => {
  /** @type {any} */ let receivedPayload = null;
  let submitCalls = 0;
  const form = createTicketFormController(
    { title: '', description: 'desc', needCallback: false, contactPhone: '13800138000', attachments: ['a.png'] },
    async (payload) => {
      submitCalls += 1;
      receivedPayload = payload;
      await new Promise((r) => setTimeout(r, 20));
      return { ok: true, data: { id: 't-1' } };
    },
  );

  // 未输入失焦不报错
  form.handleBlur('title');
  assert.equal(form.state.errors.title, undefined);

  // 首次提交触发错误
  const failRes = await form.submit();
  assert.equal(failRes.ok, false);
  assert.ok(form.state.errors.title);

  // 修复字段后再次并发提交：旧错彻底清除、隐藏字段 contactPhone 被剔除、并发只提交一次
  form.setField('title', '修复登录超时');
  const [p1, p2] = await Promise.all([form.submit(), form.submit()]);
  assert.equal(p1.ok, true);
  assert.equal(p2.skipped, true);
  assert.equal(submitCalls, 1);
  assert.deepEqual(form.state.errors, {});
  assert.equal('contactPhone' in receivedPayload, false, 'hidden field must not leak into payload');
  assert.deepEqual(receivedPayload.attachments, ['a.png']);
});

test('ticketForm requires a real boolean callback choice before submitting', async () => {
  for (const title of ['合成工单甲', '合成工单乙']) {
    let calls = 0;
    /** @type {Array<{needCallback: boolean, contactPhone?: string}>} */
    const submitted = [];
    const form = createTicketFormController(
      { title, description: '', needCallback: false, contactPhone: '10000000000' },
      async (payload) => {
        calls += 1;
        submitted.push(payload);
        return { ok: true };
      },
    );

    for (const wrong of ['false', 'true', '', 0, 1, null, undefined, [], {}]) {
      form.setField('needCallback', wrong);
      const outcome = await form.submit();
      assert.equal(outcome.ok, false);
      assert.ok(form.state.errors.needCallback);
      assert.equal('contactPhone' in form.state.errors, false);
      assert.equal(calls, 0);
    }

    form.setField('needCallback', true);
    for (const wrong of ['', 10000000000, true, [], {}, '123']) {
      form.setField('contactPhone', wrong);
      assert.equal((await form.submit()).ok, false);
      assert.ok(form.state.errors.contactPhone);
      assert.equal(calls, 0);
    }

    form.setField('needCallback', false);
    assert.equal((await form.submit()).ok, true);
    assert.equal(submitted.at(-1)?.needCallback, false);
    assert.equal('contactPhone' in (submitted.at(-1) ?? {}), false);
    assert.deepEqual(form.state.errors, {});

    form.setField('needCallback', true);
    form.setField('contactPhone', '10000000000');
    assert.equal((await form.submit()).ok, true);
    assert.equal(submitted.at(-1)?.needCallback, true);
    assert.equal(submitted.at(-1)?.contactPhone, '10000000000');
    assert.equal(calls, 2);
  }
});

test('sessionGuard awaits single-flight ensureLoaded and prevents first-screen auth bypass', async () => {
  let fetchCount = 0;
  const session = createSessionStore(async () => {
    fetchCount += 1;
    await new Promise((r) => setTimeout(r, 15));
    return { id: 'u1', role: 'viewer' };
  });
  const guard = createAuthGuard(session, (user, routeName) => routeName !== 'admin' || user?.role === 'admin');

  const [r1, r2] = await Promise.all([
    guard({ name: 'admin', fullPath: '/admin', meta: { requiresAuth: true } }),
    guard({ name: 'tickets', fullPath: '/tickets', meta: { requiresAuth: true } }),
  ]);
  assert.equal(fetchCount, 1, 'concurrent navigations must share one single-flight session fetch');
  assert.deepEqual(r1, { name: 'forbidden' });
  assert.equal(r2, true);
});

test('httpClient retains HTTP status when JSON is invalid and does not retry invalid 2xx', async () => {
  for (const { status, body, kind, calls: expected } of [
    { status: 302, body: '{"code":0,"data":{}}', kind: 'HTTP_ERROR', calls: 1 },
    { status: 403, body: '<h1>Forbidden</h1>', kind: 'HTTP_ERROR', calls: 1 },
    { status: 404, body: null, kind: 'HTTP_ERROR', calls: 1 },
    { status: 503, body: '<h1>Unavailable</h1>', kind: 'HTTP_ERROR', calls: 2 },
    { status: 200, body: '{', kind: 'INVALID_RESPONSE', calls: 1 },
    { status: 204, body: null, kind: 'INVALID_RESPONSE', calls: 1 },
  ]) {
    let calls = 0;
    const outcome = await requestJson({
      fetchImpl: async () => {
        calls += 1;
        return new Response(body, { status });
      },
      url: '/demo',
      maxRetries: 1,
      baseDelayMs: 1,
    });
    assert.equal(outcome.ok, false);
    assert.equal(outcome.error?.kind, kind);
    assert.equal(outcome.error?.status, status);
    assert.equal(calls, expected);
  }
});

test('useRequestGuard keeps the newest request when abort starts another synchronously', () => {
  const guard = createRequestGuard();
  const first = guard.start();
  let newest = first;
  first.signal.addEventListener('abort', () => { newest = guard.start(); });
  const second = guard.start();
  assert.notEqual(newest, first);
  assert.equal(first.isStale(), true);
  assert.equal(second.isStale(), true);
  assert.equal(second.signal.aborted, true);
  assert.equal(newest.isStale(), false);
  first.done();
  second.done();
  guard.abortAll();
  assert.equal(newest.signal.aborted, true);
  assert.equal(newest.isStale(), true);
});

test('useRequestGuard invalidates the old request before notifying abort listeners', () => {
  const guard = createRequestGuard();
  const first = guard.start();
  let staleWhenAborted = false;
  let newest = first;
  first.signal.addEventListener('abort', () => {
    staleWhenAborted = first.isStale();
    newest = guard.start();
  });
  guard.abortAll();
  assert.equal(staleWhenAborted, true);
  assert.notEqual(newest, first);
  assert.equal(newest.isStale(), false);
  assert.equal(newest.signal.aborted, false);
  guard.abortAll();
  assert.equal(newest.signal.aborted, true);
});

test('ticket form honors HTTP and business failures instead of treating a resolved result as success', async () => {
  for (const scenario of [
    { status: 503, body: { code: 7, message: '暂时无法保存' }, kind: 'HTTP_ERROR' },
    { status: 200, body: { code: 'TITLE_TAKEN', message: '工单标题已存在' }, kind: 'BIZ_ERROR' },
  ]) {
    const responses = [scenario, { status: 201, body: { code: 0, data: { id: 't-2' } } }];
    const form = createTicketFormController(
      { title: '待保存工单', description: '该内容应在失败后保留', needCallback: false, attachments: [] },
      (payload) => requestJson({
        method: 'POST', url: '/fixtures/tickets', body: JSON.stringify(payload),
        async fetchImpl() {
          const response = responses.shift();
          if (!response) throw new Error('unexpected duplicate request');
          return new Response(JSON.stringify(response.body), { status: response.status });
        },
      }),
    );

    const first = await form.submit();
    assert.equal(first.ok, false);
    assert.deepEqual(first.error, {
      kind: scenario.kind, status: scenario.status, code: scenario.body.code, message: scenario.body.message,
    });
    assert.equal(responses.length, 1, 'the failed write must not be sent twice');
    assert.equal(form.state.isSubmitting, false);
    assert.equal(form.state.values.description, '该内容应在失败后保留');

    const second = await form.submit();
    assert.equal(second.ok, true);
    assert.deepEqual(second.data, { id: 't-2' });
    assert.equal(responses.length, 0);
    assert.equal(form.state.isSubmitting, false);
  }
});

test('httpClient keeps the first cancellation cause when transport cleanup finishes later', async () => {
  const results = [];
  for (const first of ['external', 'timeout']) {
    const external = new AbortController();
    let calls = 0;
    let sawAbort = false;
    const result = await requestJson({
      url: '/fixtures/tickets', method: 'POST', signal: external.signal, timeoutMs: 0,
      fetchImpl(_url, { signal }) {
        calls += 1;
        return new Promise((_resolve, reject) => {
          signal.addEventListener('abort', () => {
            sawAbort = true;
            if (first === 'timeout') external.abort();
            setTimeout(() => reject(new Error('transport cleanup completed')), 15);
          }, { once: true });
          if (first === 'external') external.abort();
        });
      },
    });
    results.push([result.error?.kind, calls, sawAbort]);
  }
  assert.deepEqual(results, [['CANCELED', 1, true], ['TIMEOUT', 1, true]]);
});
