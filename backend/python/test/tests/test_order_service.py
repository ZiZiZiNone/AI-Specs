from dataclasses import replace
import sys
import unittest
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.models import (
    ConflictError,
    DEFAULT_IDEMPOTENCY_TTL,
    InvalidInputError,
    ListOrdersQuery,
    NestedTransactionError,
    OrderInput,
)
from src.repository import MemoryOrderStore
from src.service import OrderService


class OrderServiceTest(unittest.TestCase):
    def test_idempotency_scoped_per_user_and_ttl(self) -> None:
        now = [1763884800]
        store = MemoryOrderStore()
        svc = OrderService(store, store, clock=lambda: now[0])

        o1 = svc.create(OrderInput("u1", "sku-1", 2, 500, "k1"))
        o2 = svc.create(OrderInput("u2", "sku-1", 1, 500, "k1"))
        self.assertNotEqual(o1.id, o2.id)

        replay = svc.create(OrderInput("u1", "sku-1", 2, 500, "k1"))
        self.assertEqual(replay.id, o1.id)

        with self.assertRaises(ConflictError):
            svc.create(OrderInput("u1", "sku-1", 2, 500, "k1", coupon_code="VIP"))

        now[0] += DEFAULT_IDEMPOTENCY_TTL + 60
        o3 = svc.create(OrderInput("u1", "sku-1", 2, 500, "k1"))
        self.assertNotEqual(o3.id, o1.id)

    def test_order_rejects_non_integer_counts_and_cents_without_writing(self) -> None:
        store = MemoryOrderStore()
        svc = OrderService(store, store, clock=lambda: 1763884800)
        exact = svc.create(OrderInput("u1", "sku-1", 2, 25, "normal"))
        self.assertEqual(exact.total_cents, 50)
        wide = svc.create(OrderInput("u1", "sku-1", 3, 10**24, "wide"))
        self.assertEqual(wide.total_cents, 3 * 10**24)

        for field in ("quantity", "unit_price_cents"):
            for value in (True, False, 1.5, "25", float("nan"), float("inf"), 0, -1):
                with self.subTest(field=field, value=value):
                    # Emulate a runtime value that bypassed the static type annotation.
                    quantity = cast(int, value) if field == "quantity" else 1
                    price = cast(int, value) if field == "unit_price_cents" else 25
                    key = f"{field}:{value!r}"
                    with self.assertRaises(InvalidInputError) as rejected:
                        svc.create(OrderInput("u1", "sku-1", quantity, price, key))
                    self.assertEqual(rejected.exception.error_code, 40001)
                    self.assertIsNone(store.find_by_key("u1", key, 1763884800))

        result = svc.list_orders(ListOrdersQuery(user_id="u1"))
        self.assertEqual(result["page"]["total"], 2)

    def test_order_validates_text_before_opening_transaction(self) -> None:
        class CountingStore(MemoryOrderStore):
            opened = 0

            def transaction(self):
                self.opened += 1
                return super().transaction()

        store = CountingStore()
        svc = OrderService(store, store, clock=lambda: 1763884800)
        for user_id, item_id in (("reader-1", "纸书"), ("walker-2", "车票")):
            valid = OrderInput(user_id, item_id, 1, 100, "key-1")
            by_field = {
                field: (None, False, 17, b"text", [], "", " \t")
                for field in ("user_id", "item_id", "idempotency_key")
            }
            by_field["coupon_code"] = (None, False, 17, b"text", [])
            for field, values in by_field.items():
                for value in values:
                    with self.subTest(user_id=user_id, field=field, value=value):
                        opened = store.opened
                        with self.assertRaises(InvalidInputError) as rejected:
                            svc.create(replace(valid, **{field: value}))
                        self.assertEqual(rejected.exception.error_code, 40001)
                        self.assertEqual(store.opened, opened)

        self.assertEqual(svc.list_orders(ListOrdersQuery())["page"]["total"], 0)
        persisted = svc.create(OrderInput(" u ", "货品 ", 1, 100, " k ", " 春 "))
        self.assertEqual((persisted.user_id, persisted.item_id, persisted.coupon_code), (" u ", "货品 ", " 春 "))
        self.assertEqual(svc.create(OrderInput(" u ", "货品 ", 1, 100, " k ", " 春 ")).id, persisted.id)
        self.assertEqual(svc.create(OrderInput("u", "货品", 1, 100, "k")).coupon_code, "")

    def test_list_clamps_page_size_and_rejects_unknown_sort(self) -> None:
        store = MemoryOrderStore()
        svc = OrderService(store, store)
        svc.create(OrderInput("u1", "sku-1", 1, 100, "k1"))
        res = svc.list_orders(ListOrdersQuery(user_id="u1", page=1, page_size=500))
        self.assertEqual(res["page"]["pageSize"], 100)

        with self.assertRaises(InvalidInputError):
            svc.list_orders(ListOrdersQuery(user_id="u1", sort_by="drop_table"))

    def test_list_defaults_only_when_sort_direction_is_omitted(self) -> None:
        store = MemoryOrderStore()
        svc = OrderService(store, store)
        svc.create(OrderInput("u1", "first", 1, 200, "k1"))
        svc.create(OrderInput("u1", "second", 1, 100, "k2"))

        for field, ascending in (("created_at", ["first", "second"]), ("total_cents", ["second", "first"])):
            for query, expected in (
                (ListOrdersQuery(sort_by=field), ascending),
                (ListOrdersQuery(sort_by=field, sort_order="asc"), ascending),
                (ListOrdersQuery(sort_by=field, sort_order="desc"), ascending[::-1]),
            ):
                with self.subTest(query=query):
                    self.assertEqual([item.item_id for item in svc.list_orders(query)["items"]], expected)
            for invalid in ("", "descending", "ASC", " desc ", 1):
                with self.subTest(field=field, invalid=invalid):
                    with self.assertRaises(InvalidInputError) as rejected:
                        svc.list_orders(ListOrdersQuery(sort_by=field, sort_order=cast(str, invalid)))
                    self.assertEqual(rejected.exception.error_code, 40001)

    def test_list_rejects_non_integer_pagination_before_querying(self) -> None:
        store = MemoryOrderStore()
        svc = OrderService(store, store)
        for number in range(5):
            svc.create(OrderInput("u1", f"sku-{number}", 1, 100, f"k-{number}"))

        for page, page_size, expected in ((2, 2, (2, 2, 2)), (0, 0, (1, 20, 5)), (1, 101, (1, 100, 5))):
            with self.subTest(page=page, page_size=page_size):
                result = svc.list_orders(ListOrdersQuery(page=page, page_size=page_size))
                self.assertEqual((result["page"]["page"], result["page"]["pageSize"], len(result["items"])), expected)
        for field in ("page", "page_size"):
            for invalid in (True, False, 1.25, "2", None, float("nan"), float("inf")):
                with self.subTest(field=field, invalid=invalid):
                    query = ListOrdersQuery(**{field: cast(int, invalid)})
                    with self.assertRaises(InvalidInputError) as rejected:
                        svc.list_orders(query)
                    self.assertEqual(rejected.exception.error_code, 40001)

    def test_nested_transaction_rejected_and_rollback_counted(self) -> None:
        store = MemoryOrderStore()
        with self.assertRaises(NestedTransactionError):
            with store.transaction():
                with store.transaction():
                    pass
        self.assertEqual(store.rollbacks, 1)

    def test_scope_key_and_payload_hash_avoid_delimiter_collision(self) -> None:
        store = MemoryOrderStore()
        svc = OrderService(store, store, clock=lambda: 1763884800)

        first = svc.create(OrderInput("a:b", "sku-1", 1, 100, "c"))
        second = svc.create(OrderInput("a", "sku-1", 1, 100, "b:c"))
        self.assertNotEqual(first.id, second.id)

        svc.create(OrderInput("u1", "a", 1, 100, "k-delim", coupon_code="1|q=1|p=100|c=x"))
        with self.assertRaises(ConflictError) as rejected:
            svc.create(OrderInput("u1", "a|q=1|p=100|c=1", 1, 100, "k-delim", coupon_code="x"))
        self.assertEqual(rejected.exception.error_code, 40901)


if __name__ == "__main__":
    unittest.main()
