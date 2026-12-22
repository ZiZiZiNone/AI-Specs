#![forbid(unsafe_code)]

use std::collections::hash_map::DefaultHasher;
use std::collections::HashMap;
use std::hash::{Hash, Hasher};

pub const DEFAULT_PAGE_SIZE: usize = 20;
pub const MAX_PAGE_SIZE: usize = 100;
pub const DEFAULT_TTL_SEC: u64 = 86_400;

#[derive(Debug, PartialEq, Eq)]
pub enum DomainError {
    InvalidInput(&'static str),
    Conflict(&'static str),
}

#[derive(Debug, Clone)]
pub struct OrderInput {
    pub user_id: String,
    pub item_id: String,
    pub quantity: u32,
    pub unit_price_cents: i64,
    pub idempotency_key: String,
    pub coupon_code: String,
}

fn hash_field(h: &mut DefaultHasher, bytes: &[u8]) {
    bytes.len().hash(h);
    h.write(bytes);
    0xffu8.hash(h);
}

impl OrderInput {
    /// 零依赖演示哈希：采用域分离 + 长度前缀防分隔符碰撞。
    /// 注意：DefaultHasher 非密码学安全且跨 Rust 版本不保证稳定；生产必须改用 sha2 / blake3。
    pub fn payload_hash(&self) -> u64 {
        let mut h = DefaultHasher::new();
        hash_field(&mut h, b"ai-specs:order-payload:v1");
        hash_field(&mut h, self.user_id.as_bytes());
        hash_field(&mut h, self.item_id.as_bytes());
        hash_field(&mut h, self.quantity.to_string().as_bytes());
        hash_field(&mut h, self.unit_price_cents.to_string().as_bytes());
        hash_field(&mut h, self.coupon_code.as_bytes());
        h.finish()
    }
}

#[derive(Debug, Clone)]
pub struct ListQuery {
    pub user_id: String,
    pub page: usize,
    pub page_size: usize,
    pub sort_by: String,
    pub desc: bool,
}

#[derive(Debug, Clone)]
pub struct OrderRecord {
    pub seq: u64,
    pub id: String,
    pub user_id: String,
    pub total_cents: i64,
    pub payload_hash: u64,
    pub idem_expires_at: u64,
}

#[derive(Debug, Clone)]
pub struct PageResult {
    pub items: Vec<OrderRecord>,
    pub page: usize,
    pub page_size: usize,
    pub total: usize,
}

#[derive(Default)]
pub struct MemoryOrderStore {
    seq: u64,
    orders: HashMap<String, OrderRecord>,
    by_scope: HashMap<(String, String), String>,
}

impl MemoryOrderStore {
    pub fn find_by_key(&self, user_id: &str, key: &str, now_ts: u64) -> Option<OrderRecord> {
        let sk = (user_id.to_owned(), key.to_owned());
        let oid = self.by_scope.get(&sk)?;
        let rec = self.orders.get(oid)?;
        if rec.idem_expires_at > now_ts { Some(rec.clone()) } else { None }
    }

    pub fn insert(&mut self, input: &OrderInput, now_ts: u64) -> Result<OrderRecord, DomainError> {
        if self.find_by_key(&input.user_id, &input.idempotency_key, now_ts).is_some() {
            return Err(DomainError::Conflict("duplicate idempotency key"));
        }
        let total_cents = i64::from(input.quantity)
            .checked_mul(input.unit_price_cents)
            .ok_or(DomainError::InvalidInput("order total exceeds integer range"))?;
        self.seq += 1;
        let rec = OrderRecord {
            seq: self.seq,
            id: format!("ord-{}", self.seq),
            user_id: input.user_id.clone(),
            total_cents,
            payload_hash: input.payload_hash(),
            idem_expires_at: now_ts + DEFAULT_TTL_SEC,
        };
        let sk = (input.user_id.clone(), input.idempotency_key.clone());
        self.orders.insert(rec.id.clone(), rec.clone());
        self.by_scope.insert(sk, rec.id.clone());
        Ok(rec)
    }

    pub fn list(&self, q: &ListQuery) -> Result<PageResult, DomainError> {
        if q.sort_by != "created_at" && q.sort_by != "total_cents" {
            return Err(DomainError::InvalidInput("unknown sort field"));
        }
        let mut matched: Vec<OrderRecord> = self.orders.values()
            .filter(|o| q.user_id.is_empty() || o.user_id == q.user_id)
            .cloned()
            .collect();
        matched.sort_by(|a, b| {
            let ord = if q.sort_by == "total_cents" {
                a.total_cents.cmp(&b.total_cents).then(a.seq.cmp(&b.seq))
            } else {
                a.seq.cmp(&b.seq)
            };
            if q.desc { ord.reverse() } else { ord }
        });
        let total = matched.len();
        let start = q.page.saturating_sub(1).saturating_mul(q.page_size).min(total);
        let end = start + q.page_size.min(total - start);
        Ok(PageResult { items: matched[start..end].to_vec(), page: q.page, page_size: q.page_size, total })
    }
}

pub struct OrderService {
    store: MemoryOrderStore,
}

impl OrderService {
    pub fn new(store: MemoryOrderStore) -> Self {
        Self { store }
    }

    pub fn create(&mut self, input: &OrderInput, now_ts: u64) -> Result<OrderRecord, DomainError> {
        if input.user_id.trim().is_empty() || input.item_id.trim().is_empty()
            || input.idempotency_key.trim().is_empty() || input.quantity == 0 || input.unit_price_cents <= 0
        {
            return Err(DomainError::InvalidInput("invalid order parameters"));
        }
        if let Some(existing) = self.store.find_by_key(&input.user_id, &input.idempotency_key, now_ts) {
            if existing.payload_hash != input.payload_hash() {
                return Err(DomainError::Conflict("idempotency payload mismatch"));
            }
            return Ok(existing);
        }
        self.store.insert(input, now_ts)
    }

    pub fn list(&self, q: &ListQuery) -> Result<PageResult, DomainError> {
        let safe_page = q.page.max(1);
        let safe_size = if q.page_size == 0 { DEFAULT_PAGE_SIZE } else { q.page_size.min(MAX_PAGE_SIZE) };
        let normalized = ListQuery {
            user_id: q.user_id.clone(),
            page: safe_page,
            page_size: safe_size,
            sort_by: q.sort_by.clone(),
            desc: q.desc,
        };
        self.store.list(&normalized)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mk(user: &str, key: &str, coupon: &str) -> OrderInput {
        OrderInput {
            user_id: user.into(), item_id: "sku-1".into(), quantity: 2,
            unit_price_cents: 500, idempotency_key: key.into(), coupon_code: coupon.into(),
        }
    }

    #[test]
    fn scoped_idempotency_ttl_and_pagination_work() {
        let mut svc = OrderService::new(MemoryOrderStore::default());
        let mut now = 1_763_884_800;
        let o1 = svc.create(&mk("u1", "k1", ""), now).expect("u1 ok");
        let o2 = svc.create(&mk("u2", "k1", ""), now).expect("u2 ok");
        assert_ne!(o1.id, o2.id);

        let replay = svc.create(&mk("u1", "k1", ""), now).expect("replay ok");
        assert_eq!(replay.id, o1.id);
        assert_eq!(svc.create(&mk("u1", "k1", "VIP"), now).err(), Some(DomainError::Conflict("idempotency payload mismatch")));

        now += DEFAULT_TTL_SEC + 60;
        let o3 = svc.create(&mk("u1", "k1", ""), now).expect("after ttl ok");
        assert_ne!(o3.id, o1.id);

        let list = svc.list(&ListQuery { user_id: "u1".into(), page: 1, page_size: 500, sort_by: "created_at".into(), desc: false }).expect("list ok");
        assert_eq!(list.page_size, MAX_PAGE_SIZE);
        assert_eq!(svc.list(&ListQuery { user_id: "u1".into(), page: 1, page_size: 20, sort_by: "evil".into(), desc: false }).err(), Some(DomainError::InvalidInput("unknown sort field")));
    }

    #[test]
    fn out_of_range_totals_are_rejected_without_storing_or_advancing_sequence() {
        let mut svc = OrderService::new(MemoryOrderStore::default());
        let now = 1_763_884_800;
        for (key, quantity, unit_price, expected) in [
            ("normal", 2, 25, Some(50)),
            ("exact", 1, i64::MAX, Some(i64::MAX)),
            ("near", 2, i64::MAX / 2, Some(i64::MAX - 1)),
            ("large-2", 2, i64::MAX / 2 + 1, None),
            ("large-3", 3, i64::MAX / 3 + 1, None),
        ] {
            let mut input = mk("u1", key, "");
            input.quantity = quantity;
            input.unit_price_cents = unit_price;
            let result = svc.create(&input, now);
            match expected {
                Some(total) => assert_eq!(result.expect("valid total").total_cents, total),
                None => assert_eq!(result.err(), Some(DomainError::InvalidInput("order total exceeds integer range"))),
            }
        }
        let list = svc.list(&ListQuery { user_id: "u1".into(), page: 1, page_size: 20, sort_by: "created_at".into(), desc: false }).expect("list");
        assert_eq!(list.total, 3);
        assert_eq!(svc.store.seq, 3);
    }

    #[test]
    fn list_keeps_requested_page_and_returns_no_items_past_end() {
        let mut svc = OrderService::new(MemoryOrderStore::default());
        for key in ["a", "b", "c", "d", "e"] {
            svc.create(&mk("u1", key, ""), 1_763_884_800).expect("seed order");
        }
        for (user, page, size, items, total) in [
            ("u1", 1, 4, 4, 5),
            ("u1", 2, 4, 1, 5),
            ("u1", 3, 4, 0, 5),
            ("u1", usize::MAX / 2 + 2, 4, 0, 5),
            ("absent", usize::MAX, 100, 0, 0),
        ] {
            let q = ListQuery { user_id: user.into(), page, page_size: size, sort_by: "created_at".into(), desc: false };
            let result = svc.list(&q).expect("list succeeds");
            assert_eq!((result.page, result.page_size, result.items.len(), result.total), (page, size, items, total));
        }
    }

    #[test]
    fn scope_key_and_payload_hash_avoid_delimiter_collision() {
        let mut svc = OrderService::new(MemoryOrderStore::default());
        let now = 1_763_884_800;

        let first = svc.create(&mk("a:b", "c", ""), now).expect("first ok");
        let second = svc.create(&mk("a", "b:c", ""), now).expect("second ok");
        assert_ne!(first.id, second.id);

        let left = OrderInput {
            user_id: "u1".into(),
            item_id: "a".into(),
            quantity: 1,
            unit_price_cents: 100,
            idempotency_key: "k-delim".into(),
            coupon_code: "1|q=1|p=100|c=x".into(),
        };
        let right = OrderInput {
            user_id: "u1".into(),
            item_id: "a|q=1|p=100|c=1".into(),
            quantity: 1,
            unit_price_cents: 100,
            idempotency_key: "k-delim".into(),
            coupon_code: "x".into(),
        };
        svc.create(&left, now).expect("seed delim ok");
        assert_eq!(
            svc.create(&right, now).err(),
            Some(DomainError::Conflict("idempotency payload mismatch"))
        );
    }
}
