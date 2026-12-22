import test from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_IDEMPOTENCY_TTL, DomainError, MemoryOrderStore, OrderService } from '../src/orderService.mjs';

test('Node/TS backend order service enforces scoped idempotency, TTL, pageSize clamp, and sort whitelist', () => {
  let now = 1763884800;
  const store = new MemoryOrderStore();
  const svc = new OrderService(store, store, () => now);

  const o1 = svc.create({ userId: 'u1', itemId: 'sku-1', quantity: 2, unitPriceCents: 500, idempotencyKey: 'k1' });
  const o2 = svc.create({ userId: 'u2', itemId: 'sku-1', quantity: 1, unitPriceCents: 500, idempotencyKey: 'k1' });
  assert.notEqual(o1.id, o2.id);

  assert.equal(svc.create({ userId: 'u1', itemId: 'sku-1', quantity: 2, unitPriceCents: 500, idempotencyKey: 'k1' }).id, o1.id);
  assert.throws(
    () => svc.create({ userId: 'u1', itemId: 'sku-1', quantity: 2, unitPriceCents: 500, couponCode: 'VIP', idempotencyKey: 'k1' }),
    (err) => err instanceof DomainError && err.errorCode === 40901,
  );

  now += DEFAULT_IDEMPOTENCY_TTL + 60;
  const o3 = svc.create({ userId: 'u1', itemId: 'sku-1', quantity: 2, unitPriceCents: 500, idempotencyKey: 'k1' });
  assert.notEqual(o3.id, o1.id);

  const list = svc.list({ userId: 'u1', page: 1, pageSize: 500 });
  assert.equal(list.page.pageSize, 100);
  assert.throws(() => svc.list({ userId: 'u1', sortBy: 'evil' }), (err) => err instanceof DomainError && err.errorCode === 40001);
});

test('Node/TS order service accepts exact positive cents and rejects invalid amounts before writing', () => {
  const store = new MemoryOrderStore();
  const svc = new OrderService(store, store, () => 1763884800);
  const base = { userId: 'u1', itemId: 'sku-1', quantity: 1, unitPriceCents: 25, idempotencyKey: 'valid' };
  assert.equal(svc.create(base).totalCents, 25);
  assert.equal(svc.create({ ...base, unitPriceCents: Number.MAX_SAFE_INTEGER, idempotencyKey: 'limit' }).totalCents,
    Number.MAX_SAFE_INTEGER);

  const invalid = [0, -1, 1.5, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1];
  for (const field of ['quantity', 'unitPriceCents']) {
    invalid.forEach((value, i) => {
      assert.throws(() => svc.create({ ...base, [field]: value, idempotencyKey: `${field}-${i}` }),
        (error) => error instanceof DomainError && error.errorCode === 40001);
    });
  }
  assert.throws(() => svc.create({ ...base, quantity: 2, unitPriceCents: Number.MAX_SAFE_INTEGER, idempotencyKey: 'overflow' }),
    (error) => error instanceof DomainError && error.errorCode === 40001);
  assert.equal(svc.list({ userId: 'u1' }).page.total, 2);
  assert.equal(store.seq, 2);
  assert.equal(store.rollbacks, 0);
});

test('Node/TS order service rejects unsupported sort directions instead of defaulting to ascending', () => {
  const store = new MemoryOrderStore();
  const svc = new OrderService(store, store, () => 1763884800);
  for (const [itemId, unitPriceCents] of /** @type {Array<[string, number]>} */ ([['a', 400], ['b', 100], ['c', 100]])) {
    svc.create({ userId: 'u1', itemId, quantity: 1, unitPriceCents, idempotencyKey: itemId });
  }
  const query = { userId: 'u1', sortBy: 'total_cents', pageSize: 1 };
  for (const [sortOrder, first] of /** @type {Array<[string | undefined, string]>} */ ([[undefined, 'b'], ['asc', 'b'], ['desc', 'a']])) {
    const result = svc.list({ ...query, sortOrder });
    assert.deepEqual(result.items.map((o) => o.itemId), [first]);
    assert.equal(result.page.total, 3);
  }
  for (const sortOrder of ['', 'descending', 'ASC', ' desc ']) {
    assert.throws(() => svc.list({ ...query, sortOrder }),
      (error) => error instanceof DomainError && error.errorCode === 40001);
  }
});

test('Node/TS order list rejects invalid paging inputs while retaining integer defaults and bounds', () => {
  const store = new MemoryOrderStore();
  const svc = new OrderService(store, store, () => 1763884800);
  for (const itemId of ['a', 'b', 'c', 'd', 'e']) {
    svc.create({ userId: 'u1', itemId, quantity: 1, unitPriceCents: 100, idempotencyKey: itemId });
  }

  const controls = /** @type {Array<[{ page?: number, pageSize?: number }, number[]]>} */ ([
    [{}, [1, 20, 5]], [{ page: 2, pageSize: 2 }, [2, 2, 2]],
    [{ page: 0, pageSize: 0 }, [1, 20, 5]], [{ pageSize: 101 }, [1, 100, 5]],
  ]);
  for (const [query, expected] of controls) {
    const result = svc.list(query);
    assert.deepEqual([result.page.page, result.page.pageSize, result.items.length], expected);
  }
  for (const field of ['page', 'pageSize']) {
    for (const invalid of [true, false, 1.25, '2', null, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
      assert.throws(() => svc.list({ [field]: invalid }),
        (error) => error instanceof DomainError && error.errorCode === 40001);
    }
  }
});

test('Node/TS order records are read-only across creation, list, and replay', () => {
  const store = new MemoryOrderStore();
  const svc = new OrderService(store, store, () => 1763884800);
  const cases = [];
  for (const [userId, itemId, unitPriceCents] of /** @type {Array<[string, string, number]>} */ ([
    ['shop-one', 'notebook', 400], ['shop-two', 'pencil', 100],
  ])) {
    const input = { userId, itemId, quantity: 2, unitPriceCents, idempotencyKey: 'initial' };
    const created = svc.create(input);
    const listed = svc.list({ userId }).items[0];
    if (!listed) throw new Error('expected listed order');
    const replayed = svc.create(input);
    const acceptedEdits = [created, listed, replayed].map((record) => Reflect.set(record, 'totalCents', 1));
    const reread = svc.list({ userId }).items[0];
    if (!reread) throw new Error('expected reread order');
    cases.push([acceptedEdits, reread.totalCents, svc.create(input).totalCents, reread.id === created.id]);
  }
  assert.deepEqual(cases, [
    [[false, false, false], 800, 800, true],
    [[false, false, false], 200, 200, true],
  ]);
});

test('Node/TS order rejects non-text order fields before writing', () => {
  for (const itemId of ['notebook', 'tote']) {
    const store = new MemoryOrderStore();
    const svc = new OrderService(store, store, () => 1763884800);
    const base = { userId: 'customer', itemId, quantity: 1, unitPriceCents: 150, idempotencyKey: 'original' };
    for (const field of ['userId', 'itemId', 'idempotencyKey', 'couponCode']) {
      const wrongTypes = [0, false, [], {}];
      const invalid = field === 'couponCode' ? wrongTypes : [...wrongTypes, null, undefined, '', '  '];
      for (const value of invalid) {
        assert.throws(() => svc.create({ ...base, [field]: value }),
          (error) => error instanceof DomainError && error.errorCode === 40001);
      }
    }
    assert.equal(store.seq, 0);
    assert.equal(store.rollbacks, 0);
    assert.equal(svc.create({ ...base, couponCode: null }).couponCode, '');
    assert.equal(svc.create(base).couponCode, '');
    assert.equal(svc.create({ ...base, idempotencyKey: 'other', couponCode: 'SUMMER' }).couponCode, 'SUMMER');
    assert.equal(store.seq, 2);
  }
});

test('Node/TS order service prevents delimiter collisions in scopeKey and payloadHash', () => {
  const store = new MemoryOrderStore();
  const svc = new OrderService(store, store, () => 1763884800);

  const first = svc.create({ userId: 'a:b', itemId: 'sku-1', quantity: 1, unitPriceCents: 100, idempotencyKey: 'c' });
  const second = svc.create({ userId: 'a', itemId: 'sku-1', quantity: 1, unitPriceCents: 100, idempotencyKey: 'b:c' });
  assert.notEqual(first.id, second.id);

  svc.create({
    userId: 'u1', itemId: 'a', quantity: 1, unitPriceCents: 100,
    couponCode: '1|q=1|p=100|c=x', idempotencyKey: 'k-delim',
  });
  assert.throws(
    () => svc.create({
      userId: 'u1', itemId: 'a|q=1|p=100|c=1', quantity: 1, unitPriceCents: 100,
      couponCode: 'x', idempotencyKey: 'k-delim',
    }),
    (err) => err instanceof DomainError && err.errorCode === 40901,
  );
});
