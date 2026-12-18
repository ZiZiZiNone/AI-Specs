import test from 'node:test';
import assert from 'node:assert/strict';

import { createMiniRequestClient } from '@/services/request.mjs';
import { createMiniPagination } from '@/logic/pagination.mjs';
import { createNavigator } from '@/utils/navigate.mjs';

test('miniprogram request coalesces concurrent 401 into single wx.login refresh and replays once', async () => {
  let token = 'expired';
  let refreshCount = 0;
  const wxApi = {
    request({ header, success, complete }) {
      setTimeout(() => {
        if (header.Authorization !== 'Bearer fresh') {
          success({ statusCode: 401, data: { code: 40101, message: 'expired' } });
        } else {
          success({ statusCode: 200, data: { code: 0, data: { ok: true } } });
        }
        complete?.();
      }, 5);
      return { abort() {} };
    },
  };

  const client = createMiniRequestClient({
    wxApi,
    getToken: () => token,
    refreshToken: async () => {
      refreshCount += 1;
      await new Promise((r) => setTimeout(r, 15));
      token = 'fresh';
      return true;
    },
  });

  const [r1, r2, r3] = await Promise.all([
    client({ url: '/a' }),
    client({ url: '/b' }),
    client({ url: '/c' }),
  ]);
  assert.equal(refreshCount, 1, 'concurrent 401s must trigger exactly one refresh');
  assert.equal(r1.ok, true);
  assert.equal(r2.ok, true);
  assert.equal(r3.ok, true);
});

test('miniprogram pagination sets loadingMore before async fetch, blocks re-entry, and writes 2D page patch', async () => {
  const patches = [];
  const pager = createMiniPagination(async (page) => {
    await new Promise((r) => setTimeout(r, 15));
    return { ok: true, data: { items: [{ id: `p${page}-1` }], page: { page, totalPages: 2 } } };
  });

  const [a, b] = await Promise.all([
    pager.loadNext((p) => patches.push(p)),
    pager.loadNext((p) => patches.push(p)),
  ]);
  assert.equal(a.ok, true);
  assert.equal(b.skipped, true, 'concurrent onReachBottom must be blocked');
  assert.equal(patches[0].loadingMore, true, 'loadingMore must be set before awaiting fetch');
  assert.deepEqual(patches[1]['listPages[0]'], [{ id: 'p1-1' }]);
  assert.equal(pager.data.hasMore, true);
});

test('miniprogram navigateSafe falls back to redirectTo at 10-layer stack and blocks unauthenticated cold start', async () => {
  const calls = [];
  const wxApi = {
    navigateTo: (o) => { calls.push(['navigateTo', o.url]); o.success(); },
    redirectTo: (o) => { calls.push(['redirectTo', o.url]); o.success(); },
  };

  const navFull = createNavigator({
    wxApi,
    getCurrentPagesFn: () => new Array(10).fill({}),
    ensureAppReady: async () => {},
    isLoggedIn: () => true,
  });
  const mode1 = await navFull('/pages/detail/index?id=1', { requiresAuth: true });
  assert.equal(mode1, 'redirectTo:stack_full');

  const navGuest = createNavigator({
    wxApi,
    getCurrentPagesFn: () => [{}],
    ensureAppReady: async () => {},
    isLoggedIn: () => false,
  });
  const mode2 = await navGuest('/pages/order/index', { requiresAuth: true });
  assert.equal(mode2, 'redirectTo:login');
  assert.equal(calls[1][0], 'redirectTo');
});

test('miniprogram rejected page clears loading and retry requests the same page', async () => {
  const calls = [];
  const patches = [];
  const pager = createMiniPagination(async (page) => {
    calls.push(page);
    if (calls.length === 1) throw new Error('internal client detail');
    return { ok: true, data: { items: [{ id: 'retry-success' }], page: { totalPages: 1 } } };
  });
  const setData = (patch) => patches.push(patch);
  assert.deepEqual(await pager.loadNext(setData), { ok: false });
  assert.deepEqual(patches.at(-1), { loadingMore: false, errorMessage: '加载失败，请重试' });
  assert.equal(pager.data.page, 0);
  assert.deepEqual(pager.data.listPages, []);
  assert.deepEqual(await pager.loadNext(setData), { ok: true });
  assert.deepEqual(calls, [1, 1]);
  assert.deepEqual(pager.data.listPages, [[{ id: 'retry-success' }]]);
  assert.equal(pager.data.errorMessage, null);
});

test('miniprogram old rejection after reset cannot end the new page loading', async () => {
  const patches = [];
  let rejectOld = (_err) => {};
  let finishNew = (_result) => {};
  let calls = 0;
  const pager = createMiniPagination(() => new Promise((resolve, reject) => {
    if (++calls === 1) rejectOld = reject;
    else finishNew = resolve;
  }));
  const setData = (patch) => patches.push(patch);
  const old = pager.loadNext(setData);
  pager.reset(setData);
  const current = pager.loadNext(setData);
  rejectOld(new Error('old failure'));
  assert.deepEqual(await old, { stale: true });
  assert.equal(pager.data.loadingMore, true);
  assert.equal(pager.data.errorMessage, null);
  assert.equal(patches.length, 3);
  finishNew({ ok: true, data: { items: [{ id: 'fresh' }], page: { totalPages: 1 } } });
  assert.deepEqual(await current, { ok: true });
  assert.deepEqual(pager.data.listPages, [[{ id: 'fresh' }]]);
});

test('miniprogram resetting a filter replaces rendered pages before loading the new first page', async () => {
  let filter = 'old';
  const visible = { listPages: /** @type {string[][]} */ ([]), page: 0, hasMore: true, loadingMore: false, errorMessage: null };
  /** @param {Record<string, unknown>} patch */
  const setData = (patch) => {
    for (const [key, value] of Object.entries(structuredClone(patch))) {
      const index = /^listPages\[(\d+)\]$/.exec(key);
      if (index) {
        if (!Array.isArray(value) || value.some((item) => typeof item !== 'string')) throw new Error('expected a page of strings');
        visible.listPages[Number(index[1])] = value;
      } else {
        Object.assign(visible, { [key]: value });
      }
    }
  };
  const pager = createMiniPagination(async (page) => ({
    ok: true, data: { items: [`${filter}-${page}`], page: { totalPages: filter === 'old' ? 2 : 1 } },
  }));
  await pager.loadNext(setData);
  await pager.loadNext(setData);
  assert.deepEqual(visible.listPages, [['old-1'], ['old-2']]);
  filter = 'new';
  pager.reset(setData);
  assert.deepEqual(visible, { listPages: [], page: 0, hasMore: true, loadingMore: false, errorMessage: null });
  await pager.loadNext(setData);
  assert.deepEqual(visible.listPages, [['new-1']]);
  assert.equal(visible.page, 1);
  assert.equal(visible.hasMore, false);
});

test('miniprogram navigation waits for native confirmation and surfaces failure', async () => {
  for (const stackSize of [1, 10]) {
    for (const succeeds of [true, false]) {
      const calls = [];
      const handlers = [];
      const wxApi = {
        navigateTo(options) { calls.push(['navigateTo', options.url]); handlers.push(options); },
        redirectTo(options) { calls.push(['redirectTo', options.url]); handlers.push(options); },
      };
      const navigate = createNavigator({
        wxApi,
        getCurrentPagesFn: () => new Array(stackSize).fill({}),
        ensureAppReady: async () => {},
        isLoggedIn: () => true,
      });
      const outcome = [];
      const pending = navigate('/pages/detail/index').then(
        (mode) => outcome.push(mode),
        (error) => outcome.push(error.message),
      );
      await new Promise((resolve) => setTimeout(resolve, 0));
      const method = stackSize === 10 ? 'redirectTo' : 'navigateTo';
      assert.deepEqual(calls, [[method, '/pages/detail/index']]);
      assert.deepEqual(outcome, [], 'dispatch alone is not a successful navigation');
      if (succeeds) handlers[0].success();
      else handlers[0].fail({ errMsg: 'internal platform diagnostic' });
      await pending;
      assert.deepEqual(outcome, [succeeds ? (stackSize === 10 ? 'redirectTo:stack_full' : 'navigateTo') : '页面跳转失败']);
      assert.equal(calls.length, 1, 'failure must not cause an unrequested fallback or retry');
    }
  }
});

test('miniprogram treats only 2xx with business code zero as request success', async () => {
  for (const [statusCode, code, expected] of [
    [200, 0, 'success'], [201, 0, 'success'], [200, 7, 'BIZ_ERROR'],
    [302, 0, 'HTTP_ERROR'], [304, 0, 'HTTP_ERROR'], [404, 7, 'HTTP_ERROR'], [503, 7, 'HTTP_ERROR'],
  ]) {
    const client = createMiniRequestClient({
      wxApi: {
        request({ success, complete }) {
          success({ statusCode, data: { code, data: { done: true } } });
          complete();
          return { abort() {} };
        },
      },
      getToken: () => '',
      refreshToken: async () => { throw new Error('unexpected refresh'); },
    });
    const result = await client({ url: '/fixtures/orders' });
    if (expected === 'success') {
      assert.deepEqual(result, { ok: true, data: { done: true } });
    } else {
      assert.equal(result.ok, false, `HTTP ${statusCode}, business code ${code}`);
      assert.equal(result.error.kind, expected);
      if (expected === 'HTTP_ERROR') assert.equal(result.error.status, statusCode);
    }
  }
});

test('miniprogram refresh failures return a result to every waiting request without replay', async () => {
  for (const mode of ['false', 'throw', 'reject']) {
    let token = 'expired';
    let refreshes = 0;
    const calls = [];
    const client = createMiniRequestClient({
      wxApi: {
        request({ url, header, success, complete }) {
          calls.push(url);
          success(header.Authorization === 'Bearer fresh'
            ? { statusCode: 200, data: { code: 0, data: url } }
            : { statusCode: 401, data: { code: 40101 } });
          complete();
          return { abort() {} };
        },
      },
      getToken: () => token,
      refreshToken() {
        if (++refreshes > 1) {
          token = 'fresh';
          return true;
        }
        if (mode === 'throw') throw new Error('internal renewal error');
        if (mode === 'reject') return Promise.reject(new Error('internal renewal error'));
        return false;
      },
    });

    const results = await Promise.allSettled([
      client({ url: '/orders' }),
      client({ url: '/shipments' }),
    ]);
    const expired = { ok: false, error: { kind: 'UNAUTHORIZED', status: 401, code: 40101, message: '登录已过期' } };
    assert.deepEqual(results, Array.from({ length: 2 }, () => ({ status: 'fulfilled', value: expired })), mode);
    assert.equal(refreshes, 1);
    assert.deepEqual(calls, ['/orders', '/shipments']);

    assert.deepEqual(await client({ url: '/orders' }), { ok: true, data: '/orders' });
    assert.equal(refreshes, 2, 'a new request may start a new refresh');
    assert.deepEqual(calls, ['/orders', '/shipments', '/orders', '/orders']);
  }
});

test('miniprogram treats a second 401 as unauthorized and never refreshes twice for one request', async () => {
  const actual = [];
  for (const [status, code] of [[401, 0], [403, 40301], [200, 0]]) {
    let calls = 0;
    let refreshes = 0;
    const client = createMiniRequestClient({
      wxApi: {
        request({ success, complete }) {
          success(++calls === 1
            ? { statusCode: 401, data: { code: 40101 } }
            : { statusCode: status, data: { code, data: 'saved result' } });
          complete();
          return { abort() {} };
        },
      },
      getToken: () => '',
      refreshToken: async () => { refreshes += 1; return true; },
    });
    const result = await client({ url: '/fixtures/orders' });
    actual.push([result.ok, result.error?.kind, result.error?.status, result.data, calls, refreshes]);
  }
  assert.deepEqual(actual, [
    [false, 'UNAUTHORIZED', 401, undefined, 2, 1],
    [false, 'HTTP_ERROR', 403, undefined, 2, 1],
    [true, undefined, undefined, 'saved result', 2, 1],
  ]);
});

test('miniprogram rejects malformed successful page data without committing it and retries the same page', async () => {
  const malformed = [
    null, { ok: true }, { ok: true, data: { items: [] } },
    { ok: true, data: { items: 'wrong', page: { totalPages: 2 } } },
    ...['2', -1, 1.5, Infinity].map(totalPages => ({ ok: true, data: { items: [], page: { totalPages } } })),
  ];
  for (const response of malformed) {
    const requests = [];
    const patches = [];
    const pager = createMiniPagination(async (page) => {
      requests.push(page);
      if (requests.length === 2) return response;
      return { ok: true, data: { items: page === 1 ? ['keep'] : [], page: { totalPages: 2 } } };
    });
    const setData = (patch) => patches.push(patch);
    assert.deepEqual(await pager.loadNext(setData), { ok: true });
    assert.deepEqual(await pager.loadNext(setData), { ok: false });
    assert.deepEqual(pager.data.listPages, [['keep']]);
    assert.equal(pager.data.page, 1);
    assert.equal(pager.data.hasMore, true);
    assert.equal(pager.data.loadingMore, false);
    assert.equal(pager.data.errorMessage, '返回的分页数据格式不正确，请重试');
    assert.equal(Object.hasOwn(patches.at(-1), 'listPages[1]'), false);
    assert.deepEqual(await pager.loadNext(setData), { ok: true });
    assert.deepEqual(requests, [1, 2, 2]);
    assert.deepEqual(pager.data.listPages, [['keep'], []]);
    assert.equal(pager.data.errorMessage, null);
  }
});
