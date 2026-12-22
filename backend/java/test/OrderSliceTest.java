import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.LongSupplier;

public final class OrderSliceTest {
    private static void updateNullablePart(MessageDigest digest, String value) {
        if (value == null) {
            digest.update((byte) 0);
            digest.update((byte) ';');
            return;
        }
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        digest.update((byte) 1);
        digest.update((Integer.toString(bytes.length) + ":").getBytes(StandardCharsets.US_ASCII));
        digest.update(bytes);
        digest.update((byte) ';');
    }

    record ScopeKey(String userId, String idempotencyKey) {}

    record OrderInput(String userId, String itemId, int quantity, long unitPriceCents, String idempotencyKey, String couponCode) {
        String payloadHash() {
            try {
                MessageDigest digest = MessageDigest.getInstance("SHA-256");
                updateNullablePart(digest, userId);
                updateNullablePart(digest, itemId);
                updateNullablePart(digest, Integer.toString(quantity));
                updateNullablePart(digest, Long.toString(unitPriceCents));
                updateNullablePart(digest, couponCode);
                return HexFormat.of().formatHex(digest.digest());
            } catch (Exception e) {
                throw new IllegalStateException(e);
            }
        }
    }

    record ListQuery(String userId, int page, int pageSize, String sortBy, String sortOrder) {}
    record OrderRecord(long seq, String id, String userId, long totalCents, String payloadHash, long idemExpiresAt) {}
    record PageMeta(int page, int pageSize, int total, int totalPages) {}
    record PageResult(List<OrderRecord> items, PageMeta page) {}

    static final class DomainException extends RuntimeException {
        private static final long serialVersionUID = 1L;
        final int errorCode;
        DomainException(int errorCode, String message) {
            super(message);
            this.errorCode = errorCode;
        }
    }

    static final class MemoryOrderStore {
        private static final Set<String> ALLOWED_SORTS = Set.of("created_at", "total_cents");
        private long seq = 0;
        private final Map<String, OrderRecord> orders = new HashMap<>();
        private final Map<ScopeKey, String> byScope = new HashMap<>();

        OrderRecord findByKey(String userId, String key, long nowTs) {
            String id = byScope.get(new ScopeKey(userId, key));
            if (id == null) return null;
            OrderRecord rec = orders.get(id);
            return rec.idemExpiresAt() > nowTs ? rec : null;
        }

        OrderRecord insert(OrderInput in, long totalCents, long nowTs, long ttlSec) {
            if (findByKey(in.userId(), in.idempotencyKey(), nowTs) != null) {
                throw new DomainException(40901, "Duplicate idempotency key");
            }
            seq++;
            OrderRecord rec = new OrderRecord(seq, "ord-" + seq, in.userId(), totalCents, in.payloadHash(), nowTs + ttlSec);
            orders.put(rec.id(), rec);
            byScope.put(new ScopeKey(in.userId(), in.idempotencyKey()), rec.id());
            return rec;
        }

        PageResult list(ListQuery q) {
            if (q == null || q.userId() == null || q.sortBy() == null || !ALLOWED_SORTS.contains(q.sortBy())) {
                throw new DomainException(40001, "Unknown sort field");
            }
            List<OrderRecord> matched = new ArrayList<>();
            for (OrderRecord r : orders.values()) {
                if (q.userId().isEmpty() || r.userId().equals(q.userId())) matched.add(r);
            }
            Comparator<OrderRecord> cmp = q.sortBy().equals("total_cents")
                ? Comparator.comparingLong(OrderRecord::totalCents).thenComparingLong(OrderRecord::seq)
                : Comparator.comparingLong(OrderRecord::seq);
            matched.sort(q.sortOrder().equals("desc") ? cmp.reversed() : cmp);
            int total = matched.size();
            int totalPages = total > 0 ? (total - 1) / q.pageSize() + 1 : 0;
            if (q.page() > totalPages) {
                return new PageResult(List.of(), new PageMeta(q.page(), q.pageSize(), total, totalPages));
            }
            int start = (q.page() - 1) * q.pageSize();
            int end = Math.min(start + q.pageSize(), total);
            return new PageResult(matched.subList(start, end), new PageMeta(q.page(), q.pageSize(), total, totalPages));
        }
    }

    static final class OrderService {
        private static final int MAX_PAGE_SIZE = 100;
        private static final long TTL_SEC = 86400;
        private final MemoryOrderStore store;
        private final LongSupplier clock;

        OrderService(MemoryOrderStore store, LongSupplier clock) {
            this.store = store;
            this.clock = clock;
        }

        OrderRecord create(OrderInput in) {
            if (in == null || in.userId() == null || in.itemId() == null || in.idempotencyKey() == null ||
                in.userId().isBlank() || in.itemId().isBlank() || in.idempotencyKey().isBlank() ||
                in.quantity() <= 0 || in.unitPriceCents() <= 0) {
                throw new DomainException(40001, "Invalid input");
            }
            long totalCents;
            try {
                totalCents = Math.multiplyExact((long) in.quantity(), in.unitPriceCents());
            } catch (ArithmeticException overflow) {
                throw new DomainException(40001, "Order total exceeds integer range");
            }
            long now = clock.getAsLong();
            OrderRecord existing = store.findByKey(in.userId(), in.idempotencyKey(), now);
            if (existing != null) {
                if (!existing.payloadHash().equals(in.payloadHash())) {
                    throw new DomainException(40901, "Idempotency payload mismatch");
                }
                return existing;
            }
            return store.insert(in, totalCents, now, TTL_SEC);
        }

        PageResult list(ListQuery q) {
            if (q == null || (!"asc".equals(q.sortOrder()) && !"desc".equals(q.sortOrder()))) {
                throw new DomainException(40001, "Unknown sort direction");
            }
            int safePage = Math.max(1, q.page());
            int safeSize = q.pageSize() <= 0 ? 20 : Math.min(q.pageSize(), MAX_PAGE_SIZE);
            return store.list(new ListQuery(q.userId(), safePage, safeSize, q.sortBy(), q.sortOrder()));
        }
    }

    private static int passed = 0;

    private static void assertTrue(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
        passed++;
    }

    private static void verifyExactTotals() {
        long now = 1763884800L;
        MemoryOrderStore store = new MemoryOrderStore();
        OrderService svc = new OrderService(store, () -> now);
        record Case(String key, int quantity, long price, Long expected) {}
        List<Case> cases = List.of(
            new Case("normal", 2, 25, 50L),
            new Case("upper", 1, Long.MAX_VALUE, Long.MAX_VALUE),
            new Case("near", 2, Long.MAX_VALUE / 2, Long.MAX_VALUE - 1),
            new Case("zero", 1, 0, null),
            new Case("negative", 1, -25, null),
            new Case("overflow-2", 2, Long.MAX_VALUE / 2 + 1, null),
            new Case("overflow-3", 3, Long.MAX_VALUE / 3 + 1, null)
        );
        List<String> wrong = new ArrayList<>();
        for (Case value : cases) {
            OrderInput input = new OrderInput("u1", "sku", value.quantity(), value.price(), value.key(), "");
            try {
                long total = svc.create(input).totalCents();
                if (value.expected() == null || total != value.expected()) wrong.add(value.key() + ": total=" + total);
            } catch (DomainException error) {
                if (value.expected() != null || error.errorCode != 40001 ||
                    store.findByKey("u1", value.key(), now) != null) wrong.add(value.key() + ": invalid rejection");
            }
        }
        PageResult list = svc.list(new ListQuery("u1", 1, 20, "created_at", "asc"));
        if (list.page().total() != 3) wrong.add("stored=" + list.page().total());
        assertTrue(wrong.isEmpty(), "exact totals: " + wrong);
    }

    private static void verifySortDirection() {
        OrderService svc = new OrderService(new MemoryOrderStore(), () -> 1763884800L);
        String first = svc.create(new OrderInput("u1", "first", 1, 200, "k1", "")).id();
        String second = svc.create(new OrderInput("u1", "second", 1, 100, "k2", "")).id();

        List<String> wrong = new ArrayList<>();
        for (String field : List.of("created_at", "total_cents")) {
            List<String> ascending = field.equals("created_at") ? List.of(first, second) : List.of(second, first);
            for (String direction : List.of("asc", "desc")) {
                List<String> actual = svc.list(new ListQuery("u1", 1, 20, field, direction))
                    .items().stream().map(OrderRecord::id).toList();
                List<String> expected = direction.equals("asc")
                    ? ascending : List.of(ascending.get(1), ascending.get(0));
                if (!actual.equals(expected)) wrong.add(field + ":" + direction);
            }
            for (String direction : new String[] {null, "", "ASC", "descending", " desc "}) {
                try {
                    svc.list(new ListQuery("u1", 1, 20, field, direction));
                    wrong.add(field + ":" + direction + " accepted");
                } catch (DomainException error) {
                    if (error.errorCode != 40001) wrong.add(field + ":" + direction + " wrong code");
                } catch (NullPointerException error) {
                    wrong.add(field + ":" + direction + " unclassified");
                }
            }
        }
        assertTrue(wrong.isEmpty(), "sort direction: " + wrong);
    }

    public static void main(String[] args) {
        long[] now = {1763884800L};
        OrderService svc = new OrderService(new MemoryOrderStore(), () -> now[0]);

        OrderRecord o1 = svc.create(new OrderInput("u1", "sku-1", 2, 500, "k1", ""));
        OrderRecord o2 = svc.create(new OrderInput("u2", "sku-1", 1, 500, "k1", ""));
        assertTrue(!o1.id().equals(o2.id()), "different users must have isolated idempotency keys");
        assertTrue(svc.create(new OrderInput("u1", "sku-1", 2, 500, "k1", "")).id().equals(o1.id()), "same payload replays");

        boolean caughtConflict = false;
        try {
            svc.create(new OrderInput("u1", "sku-1", 2, 500, "k1", "VIP"));
        } catch (DomainException e) {
            caughtConflict = e.errorCode == 40901;
        }
        assertTrue(caughtConflict, "payload mismatch throws 40901");

        now[0] += 86460L;
        OrderRecord o3 = svc.create(new OrderInput("u1", "sku-1", 2, 500, "k1", ""));
        assertTrue(!o3.id().equals(o1.id()), "expired key creates new order");

        PageResult page = svc.list(new ListQuery("u1", 1, 500, "created_at", "asc"));
        assertTrue(page.page().pageSize() == 100, "pageSize > 100 clamps to 100");
        verifyExactTotals();
        verifySortDirection();
        verifyEdgeGuardsAndDelimiterIsolation();
        System.out.println("Java tests passed=" + passed + " failed=0");
    }

    private static void verifyEdgeGuardsAndDelimiterIsolation() {
        OrderService svc = new OrderService(new MemoryOrderStore(), () -> 1763884800L);
        OrderRecord d1 = svc.create(new OrderInput("a:b", "sku-1", 1, 100, "c", ""));
        OrderRecord d2 = svc.create(new OrderInput("a", "sku-1", 1, 100, "b:c", ""));
        assertTrue(!d1.id().equals(d2.id()), "scopeKey distinguishes (a:b, c) from (a, b:c)");

        svc.create(new OrderInput("u1", "a", 1, 100, "k-delim", "1|q=1|p=100|c=x"));
        boolean delimConflict = false;
        try {
            svc.create(new OrderInput("u1", "a|q=1|p=100|c=1", 1, 100, "k-delim", "x"));
        } catch (DomainException e) {
            delimConflict = e.errorCode == 40901;
        }
        assertTrue(delimConflict, "payloadHash rejects delimiter-crafted mismatch with 40901");

        String nullHash = new OrderInput("u1", "sku-1", 1, 100, "k-null", null).payloadHash();
        String emptyHash = new OrderInput("u1", "sku-1", 1, 100, "k-null", "").payloadHash();
        assertTrue(!nullHash.equals(emptyHash), "payloadHash distinguishes null couponCode from empty string");

        OrderInput[] invalidInputs = {
            null,
            new OrderInput(null, "sku-1", 1, 100, "k1", ""),
            new OrderInput("u1", null, 1, 100, "k1", ""),
            new OrderInput("u1", "sku-1", 1, 100, null, "")
        };
        for (OrderInput bad : invalidInputs) {
            boolean rejected = false;
            try {
                svc.create(bad);
            } catch (DomainException e) {
                rejected = e.errorCode == 40001;
            }
            assertTrue(rejected, "null order input or field returns 40001 instead of NPE");
        }

        PageResult overflowPage = svc.list(new ListQuery("u1", Integer.MAX_VALUE, 100, "created_at", "asc"));
        assertTrue(
            overflowPage.items().isEmpty()
                && overflowPage.page().page() == Integer.MAX_VALUE
                && overflowPage.page().total() == 1
                && overflowPage.page().totalPages() == 1,
            "unreachable large page returns empty items without int overflow"
        );
    }
}
