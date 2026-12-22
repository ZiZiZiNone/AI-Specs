import crypto from 'node:crypto';

export const DEFAULT_PAGE_SIZE = 20;
export const MAX_PAGE_SIZE = 100;
export const DEFAULT_IDEMPOTENCY_TTL = 86400;

/**
 * @typedef {object} OrderInput
 * @property {string} userId
 * @property {string} itemId
 * @property {number} quantity
 * @property {number} unitPriceCents
 * @property {string} idempotencyKey
 * @property {string | null} [couponCode]
 */

/**
 * @typedef {object} OrderRecord
 * @property {number} seq
 * @property {string} id
 * @property {string} userId
 * @property {string} itemId
 * @property {number} quantity
 * @property {number} totalCents
 * @property {string} couponCode
 * @property {string} status
 * @property {string} payloadHash
 * @property {number} idemExpiresAt
 */

/**
 * @typedef {object} ListOrdersQuery
 * @property {string} userId
 * @property {number} page
 * @property {number} pageSize
 * @property {string} sortBy
 * @property {string} sortOrder
 */

/**
 * @typedef {object} ListOrdersOptions
 * @property {string} [userId]
 * @property {number} [page]
 * @property {number} [pageSize]
 * @property {string} [sortBy]
 * @property {string} [sortOrder]
 */

/**
 * @typedef {object} PageResult
 * @property {readonly OrderRecord[]} items
 * @property {{ page: number, pageSize: number, total: number, totalPages: number }} page
 */

/**
 * @typedef {object} OrderRepository
 * @property {(userId: string, key: string, nowTs: number) => OrderRecord | null} findByKey
 * @property {(input: OrderInput, totalCents: number, nowTs: number, ttlSeconds: number) => OrderRecord} insert
 * @property {(query: ListOrdersQuery) => PageResult} list
 */

/**
 * @typedef {object} TxRunner
 * @property {<T>(fn: () => T) => T} run
 */

export class DomainError extends Error {
  /**
   * @param {number} errorCode
   * @param {string} message
   * @param {Record<string, unknown>} [context]
   */
  constructor(errorCode, message, context = {}) {
    super(message);
    this.errorCode = errorCode;
    this.context = context;
  }
}

/** @param {OrderInput} input */
export function computePayloadHash(input) {
  const canonical = JSON.stringify([
    input.userId,
    input.itemId,
    input.quantity,
    input.unitPriceCents,
    input.couponCode ?? '',
  ]);
  return crypto.createHash('sha256').update(canonical).digest('hex');
}

/**
 * @param {string} userId
 * @param {string} key
 */
function makeScopeKey(userId, key) {
  return `${userId.length}:${userId}:${key.length}:${key}`;
}

export class MemoryOrderStore {
  constructor() {
    this.seq = 0;
    /** @type {Map<string, OrderRecord>} */
    this.orders = new Map();
    /** @type {Map<string, string>} */
    this.byScope = new Map();
    this.inTx = false;
    /** @type {Map<string, OrderRecord>} */
    this.stagedOrders = new Map();
    /** @type {Map<string, string>} */
    this.stagedScope = new Map();
    this.rollbacks = 0;
  }

  /**
   * @template T
   * @param {() => T} fn
   * @returns {T}
   */
  run(fn) {
    if (this.inTx) throw new DomainError(50002, 'Nested transaction is not supported');
    this.inTx = true;
    this.stagedOrders.clear();
    this.stagedScope.clear();
    try {
      const out = fn();
      for (const [id, ord] of this.stagedOrders) this.orders.set(id, ord);
      for (const [sk, id] of this.stagedScope) this.byScope.set(sk, id);
      return out;
    } catch (err) {
      this.rollbacks += 1;
      throw err;
    } finally {
      this.stagedOrders.clear();
      this.stagedScope.clear();
      this.inTx = false;
    }
  }

  /**
   * @param {string} userId
   * @param {string} key
   * @param {number} nowTs
   * @returns {OrderRecord | null}
   */
  findByKey(userId, key, nowTs) {
    const sk = makeScopeKey(userId, key);
    if (this.inTx) {
      const stagedId = this.stagedScope.get(sk);
      if (stagedId !== undefined) return this.stagedOrders.get(stagedId) ?? null;
    }
    const id = this.byScope.get(sk);
    if (!id) return null;
    const ord = this.orders.get(id);
    return ord && ord.idemExpiresAt > nowTs ? ord : null;
  }

  /**
   * @param {OrderInput} input
   * @param {number} totalCents
   * @param {number} nowTs
   * @param {number} ttlSeconds
   * @returns {OrderRecord}
   */
  insert(input, totalCents, nowTs, ttlSeconds) {
    if (this.findByKey(input.userId, input.idempotencyKey, nowTs)) {
      throw new DomainError(40901, 'Duplicate idempotency key', { userId: input.userId });
    }
    this.seq += 1;
    const ord = Object.freeze({
      seq: this.seq, id: `ord-${this.seq}`, userId: input.userId, itemId: input.itemId,
      quantity: input.quantity, totalCents, couponCode: input.couponCode ?? '',
      status: 'created', payloadHash: computePayloadHash(input), idemExpiresAt: nowTs + ttlSeconds,
    });
    const sk = makeScopeKey(input.userId, input.idempotencyKey);
    if (this.inTx) {
      this.stagedOrders.set(ord.id, ord);
      this.stagedScope.set(sk, ord.id);
    } else {
      this.orders.set(ord.id, ord);
      this.byScope.set(sk, ord.id);
    }
    return ord;
  }

  /**
   * @param {ListOrdersQuery} query
   * @returns {PageResult}
   */
  list(query) {
    if (!['created_at', 'total_cents'].includes(query.sortBy)) {
      throw new DomainError(40001, 'Unknown sort field', { sortBy: query.sortBy });
    }
    const matched = [...this.orders.values()].filter((o) => !query.userId || o.userId === query.userId);
    const desc = query.sortOrder === 'desc' ? -1 : 1;
    matched.sort((a, b) => {
      const cmp = query.sortBy === 'total_cents' ? (a.totalCents - b.totalCents || a.seq - b.seq) : (a.seq - b.seq);
      return cmp * desc;
    });
    const total = matched.length;
    const totalPages = total > 0 ? Math.ceil(total / query.pageSize) : 0;
    const start = (query.page - 1) * query.pageSize;
    return {
      items: matched.slice(start, start + query.pageSize),
      page: { page: query.page, pageSize: query.pageSize, total, totalPages },
    };
  }
}

/** @param {unknown} value */
function isNonBlankText(value) {
  return typeof value === 'string' && value.trim() !== '';
}

export class OrderService {
  /**
   * @param {OrderRepository} repo
   * @param {TxRunner} tx
   * @param {() => number} [clock]
   */
  constructor(repo, tx, clock = () => Math.floor(Date.now() / 1000)) {
    this.repo = repo;
    this.tx = tx;
    this.clock = clock;
  }

  /**
   * @param {OrderInput} input
   * @returns {OrderRecord}
   */
  create(input) {
    if (!isNonBlankText(input.userId) || !isNonBlankText(input.itemId) || !isNonBlankText(input.idempotencyKey) ||
        (input.couponCode != null && typeof input.couponCode !== 'string') ||
        !Number.isSafeInteger(input.quantity) || input.quantity <= 0 ||
        !Number.isSafeInteger(input.unitPriceCents) || input.unitPriceCents <= 0) {
      throw new DomainError(40001, 'Invalid order parameters');
    }
    const totalCents = input.quantity * input.unitPriceCents;
    if (!Number.isSafeInteger(totalCents)) {
      throw new DomainError(40001, 'Order total exceeds the exact integer range');
    }
    const nowTs = this.clock();
    return this.tx.run(() => {
      const existing = this.repo.findByKey(input.userId, input.idempotencyKey, nowTs);
      if (existing) {
        if (existing.payloadHash !== computePayloadHash(input)) {
          throw new DomainError(40901, 'Idempotency key payload mismatch', { userId: input.userId });
        }
        return existing;
      }
      return this.repo.insert(input, totalCents, nowTs, DEFAULT_IDEMPOTENCY_TTL);
    });
  }

  /**
   * @param {ListOrdersOptions} [options]
   * @returns {PageResult}
   */
  list({ userId = '', page = 1, pageSize = DEFAULT_PAGE_SIZE, sortBy = 'created_at', sortOrder = 'asc' } = {}) {
    if (sortOrder !== 'asc' && sortOrder !== 'desc') {
      throw new DomainError(40001, 'Unknown sort direction', { field: 'sortOrder' });
    }
    if (!Number.isSafeInteger(page) || !Number.isSafeInteger(pageSize)) {
      throw new DomainError(40001, 'Page and page size must be safe integers');
    }
    const safePage = Math.max(1, page);
    const safeSize = pageSize <= 0 ? DEFAULT_PAGE_SIZE : Math.min(pageSize, MAX_PAGE_SIZE);
    return this.repo.list({ userId, page: safePage, pageSize: safeSize, sortBy, sortOrder });
  }
}
