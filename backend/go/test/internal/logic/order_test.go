package logic_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"example.com/ai-specs/order-slice/api"
	"example.com/ai-specs/order-slice/internal/controller"
	"example.com/ai-specs/order-slice/internal/dao"
	"example.com/ai-specs/order-slice/internal/logic"
	"example.com/ai-specs/order-slice/internal/model"
)

func TestOrderCreate_IdempotencyScopedPerUser(t *testing.T) {
	store := dao.NewMemOrderStore()
	now := time.Date(2026, 11, 23, 8, 0, 0, 0, time.UTC)
	svc := logic.NewOrderLogic(store, store, nil, func() time.Time { return now })
	ctrl := controller.NewOrderController(svc)
	ctx := dao.WithRequestID(context.Background(), "req-001")

	r1, err := ctrl.Create(ctx, api.CreateOrderRequest{
		UserID: "u1", ItemID: "sku-1", Quantity: 2, UnitPriceCents: 500, IdempotencyKey: "same-key",
	})
	if err != nil {
		t.Fatalf("u1 create failed: %v", err)
	}
	// 不同用户使用同一幂等键，必须隔离成功（防跨用户 DoS/探测）
	r2, err := ctrl.Create(ctx, api.CreateOrderRequest{
		UserID: "u2", ItemID: "sku-1", Quantity: 1, UnitPriceCents: 500, IdempotencyKey: "same-key",
	})
	if err != nil {
		t.Fatalf("u2 create with same key should succeed: %v", err)
	}
	if r1.ID == r2.ID {
		t.Fatalf("expected distinct order IDs for different users, got %s", r1.ID)
	}
	// 同用户同键同载荷重放返回相同结果
	r1Replay, err := ctrl.Create(ctx, api.CreateOrderRequest{
		UserID: "u1", ItemID: "sku-1", Quantity: 2, UnitPriceCents: 500, IdempotencyKey: "same-key",
	})
	if err != nil || r1Replay.ID != r1.ID {
		t.Fatalf("expected idempotent replay %s, got %s err=%v", r1.ID, r1Replay.ID, err)
	}
	// 同用户同键异载荷（含优惠券差异）必须返回 ErrConflict
	_, err = ctrl.Create(ctx, api.CreateOrderRequest{
		UserID: "u1", ItemID: "sku-1", Quantity: 2, UnitPriceCents: 500, CouponCode: "VIP10", IdempotencyKey: "same-key",
	})
	if !errors.Is(err, model.ErrConflict) {
		t.Fatalf("expected ErrConflict for payload mismatch, got %v", err)
	}
}

func TestOrderCreate_IdempotencyExpiresAfterTTL(t *testing.T) {
	store := dao.NewMemOrderStore()
	current := time.Date(2026, 11, 23, 8, 0, 0, 0, time.UTC)
	svc := logic.NewOrderLogic(store, store, nil, func() time.Time { return current })

	r1, err := svc.Create(context.Background(), api.CreateOrderRequest{
		UserID: "u1", ItemID: "sku-1", Quantity: 1, UnitPriceCents: 100, IdempotencyKey: "ttl-key",
	})
	if err != nil {
		t.Fatalf("first create failed: %v", err)
	}
	current = current.Add(logic.DefaultIdempotencyTTL + time.Minute)
	r2, err := svc.Create(context.Background(), api.CreateOrderRequest{
		UserID: "u1", ItemID: "sku-1", Quantity: 1, UnitPriceCents: 100, IdempotencyKey: "ttl-key",
	})
	if err != nil || r2.ID == r1.ID {
		t.Fatalf("expected new order after TTL expiry, got r1=%s r2=%s err=%v", r1.ID, r2.ID, err)
	}
}

func TestOrderList_ClampsPageSizeToMaxAndRejectsUnknownSort(t *testing.T) {
	store := dao.NewMemOrderStore()
	svc := logic.NewOrderLogic(store, store, nil, nil)
	for i := 0; i < 12; i++ {
		_, err := svc.Create(context.Background(), api.CreateOrderRequest{
			UserID: "u1", ItemID: "sku-1", Quantity: 1, UnitPriceCents: int64(100 * (i + 1)), IdempotencyKey: time.Duration(i).String(),
		})
		if err != nil {
			t.Fatalf("seed failed: %v", err)
		}
	}
	res, err := svc.List(context.Background(), api.ListOrdersRequest{UserID: "u1", Page: 1, PageSize: 500, SortOrder: "asc"})
	if err != nil {
		t.Fatalf("list failed: %v", err)
	}
	if res.Page.PageSize != model.MaxPageSize {
		t.Fatalf("expected pageSize clamped to %d, got %d", model.MaxPageSize, res.Page.PageSize)
	}
	if res.Items[0].ID != "ord-1" || res.Items[9].ID != "ord-10" {
		t.Fatalf("expected numeric sequence order, got first=%s tenth=%s", res.Items[0].ID, res.Items[9].ID)
	}
	_, err = svc.List(context.Background(), api.ListOrdersRequest{UserID: "u1", SortBy: "drop_table", SortOrder: "asc"})
	if !errors.Is(err, model.ErrUnknownSortField) {
		t.Fatalf("expected ErrUnknownSortField, got %v", err)
	}
}

func TestTransact_PanicTriggersRollback(t *testing.T) {
	store := dao.NewMemOrderStore()
	defer func() {
		if r := recover(); r == nil {
			t.Fatalf("expected panic to propagate")
		}
		if store.Rollbacks != 1 {
			t.Fatalf("expected rollback count 1 after panic, got %d", store.Rollbacks)
		}
	}()
	_ = store.Transact(context.Background(), func(ctx context.Context) error {
		panic("boom")
	})
}

func TestOrderCreate_RejectsOutOfRangeTotalBeforeWrite(t *testing.T) {
	store := dao.NewMemOrderStore()
	ctrl := controller.NewOrderController(logic.NewOrderLogic(store, store, nil, nil))
	ctx := context.Background()
	const limit = int64(1<<63 - 1)
	for _, tc := range []struct {
		key      string
		quantity int
		price    int64
		want     int64
		rejected bool
	}{
		{"normal", 2, 25, 50, false},
		{"exact", 1, limit, limit, false},
		{"near", 2, limit / 2, limit - 1, false},
		{"large-2", 2, limit/2 + 1, 0, true},
		{"large-3", 3, limit/3 + 1, 0, true},
	} {
		t.Run(tc.key, func(t *testing.T) {
			res, err := ctrl.Create(ctx, api.CreateOrderRequest{
				UserID: "u1", ItemID: "sku-1", Quantity: tc.quantity,
				UnitPriceCents: tc.price, IdempotencyKey: tc.key,
			})
			if tc.rejected {
				if !errors.Is(err, model.ErrInvalidInput) {
					t.Fatalf("want invalid input, got total=%v err=%v", res.TotalCents, err)
				}
			} else if err != nil || res.TotalCents != tc.want {
				t.Fatalf("want total=%v, got total=%v err=%v", tc.want, res.TotalCents, err)
			}
		})
	}
	list, err := ctrl.List(ctx, api.ListOrdersRequest{UserID: "u1", SortOrder: "asc"})
	if err != nil || list.Page.Total != 3 {
		t.Fatalf("want exactly three stored orders, got total=%d err=%v", list.Page.Total, err)
	}
}

func TestOrderList_ValidatesSortDirection(t *testing.T) {
	store := dao.NewMemOrderStore()
	ctrl := controller.NewOrderController(logic.NewOrderLogic(store, store, nil, nil))
	ctx := context.Background()
	for _, seed := range []struct {
		key   string
		cents int64
	}{{"a", 400}, {"b", 100}, {"c", 100}} {
		_, err := ctrl.Create(ctx, api.CreateOrderRequest{
			UserID: "u1", ItemID: seed.key, IdempotencyKey: seed.key, Quantity: 1, UnitPriceCents: seed.cents,
		})
		if err != nil {
			t.Fatal(err)
		}
	}
	for _, tc := range []struct{ direction, first string }{{"", ""}, {"asc", "b"}, {"desc", "a"}, {"descending", ""}, {"ASC", ""}, {" desc ", ""}} {
		t.Run(tc.direction, func(t *testing.T) {
			got, err := ctrl.List(ctx, api.ListOrdersRequest{UserID: "u1", SortBy: "total_cents", SortOrder: tc.direction, PageSize: 1})
			if tc.first == "" {
				if !errors.Is(err, model.ErrInvalidInput) {
					t.Fatalf("want invalid sort direction, got result=%#v err=%v", got, err)
				}
			} else if err != nil || len(got.Items) != 1 || got.Items[0].ItemID != tc.first || got.Page.Total != 3 {
				t.Fatalf("want first item %q and total 3, got result=%#v err=%v", tc.first, got, err)
			}
		})
	}
}

func TestOrderList_ReturnsEmptyForUnreachablePage(t *testing.T) {
	store := dao.NewMemOrderStore()
	ctrl := controller.NewOrderController(logic.NewOrderLogic(store, store, nil, nil))
	ctx := context.Background()
	for _, id := range []string{"a", "b", "c", "d", "e"} {
		if _, err := ctrl.Create(ctx, api.CreateOrderRequest{UserID: "u1", ItemID: id, IdempotencyKey: id, Quantity: 1, UnitPriceCents: 25}); err != nil {
			t.Fatal(err)
		}
	}
	maxInt := int(^uint(0) >> 1)
	for _, tc := range []struct {
		name, user                      string
		page, size, items, total, pages int
	}{
		{"first", "u1", 1, 4, 4, 5, 2},
		{"last", "u1", 2, 4, 1, 5, 2},
		{"past", "u1", 3, 4, 0, 5, 2},
		{"large", "u1", maxInt/2 + 2, 4, 0, 5, 2},
		{"empty", "absent", maxInt/2 + 2, 4, 0, 0, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, err := ctrl.List(ctx, api.ListOrdersRequest{UserID: tc.user, Page: tc.page, PageSize: tc.size, SortOrder: "asc"})
			if err != nil || got.Items == nil || len(got.Items) != tc.items || got.Page.Page != tc.page ||
				got.Page.PageSize != tc.size || got.Page.Total != tc.total || got.Page.TotalPages != tc.pages {
				t.Fatalf("unexpected list result: %#v, err=%v", got, err)
			}
		})
	}
}

func TestTransact_CancelBeforeCommitDiscardsStagedOrderAndKey(t *testing.T) {
	for _, tc := range []struct {
		name               string
		cancelBeforeCommit bool
	}{
		{"cancel-before-commit", true},
		{"cancel-after-commit", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			store := dao.NewMemOrderStore()
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			now := time.Date(2026, 12, 18, 8, 0, 0, 0, time.UTC)
			order := model.Order{
				UserID: "shop", ItemID: "notebook", IdempotencyKey: "draft",
				Quantity: 1, UnitPriceCents: 250, TotalCents: 250,
				CreatedAt: now, IdemExpiresAt: now.Add(time.Hour),
			}
			err := store.Transact(ctx, func(inner context.Context) error {
				if err := store.Insert(inner, &order); err != nil {
					return err
				}
				if tc.cancelBeforeCommit {
					cancel()
				}
				return nil
			})
			cancel()
			svc := logic.NewOrderLogic(store, store, nil, func() time.Time { return now })
			list, listErr := svc.List(context.Background(), api.ListOrdersRequest{UserID: "shop", SortOrder: "asc"})
			record, keyErr := store.FindByIdempotencyKey(context.Background(), "shop", "draft", now)
			if listErr != nil {
				t.Fatalf("read after transaction: %v", listErr)
			}
			if tc.cancelBeforeCommit {
				if !errors.Is(err, context.Canceled) || len(list.Items) != 0 || !errors.Is(keyErr, model.ErrNotFound) || store.Rollbacks != 1 {
					t.Fatalf("canceled before commit: err=%v items=%d keyErr=%v rollbacks=%d", err, len(list.Items), keyErr, store.Rollbacks)
				}
				req := api.CreateOrderRequest{UserID: "shop", ItemID: "notebook", IdempotencyKey: "draft", Quantity: 1, UnitPriceCents: 250}
				if _, retryErr := svc.Create(context.Background(), req); retryErr != nil {
					t.Fatalf("canceled transaction must not leave a key behind: %v", retryErr)
				}
			} else if err != nil || len(list.Items) != 1 || keyErr != nil || record.ID != order.ID || store.Rollbacks != 0 {
				t.Fatalf("canceled after commit: err=%v items=%d keyErr=%v rollbacks=%d", err, len(list.Items), keyErr, store.Rollbacks)
			}
		})
	}
}

func TestOrderCreate_NoDelimiterCollision(t *testing.T) {
	store := dao.NewMemOrderStore()
	now := time.Date(2026, 12, 22, 8, 0, 0, 0, time.UTC)
	svc := logic.NewOrderLogic(store, store, nil, func() time.Time { return now })
	ctx := context.Background()

	// scopeKey 碰撞回归：("a:b", "c") 与 ("a", "b:c") 必须各自成单
	first, err := svc.Create(ctx, api.CreateOrderRequest{
		UserID: "a:b", ItemID: "sku-1", Quantity: 1, UnitPriceCents: 100, IdempotencyKey: "c",
	})
	if err != nil {
		t.Fatalf("create (a:b, c): %v", err)
	}
	second, err := svc.Create(ctx, api.CreateOrderRequest{
		UserID: "a", ItemID: "sku-1", Quantity: 1, UnitPriceCents: 100, IdempotencyKey: "b:c",
	})
	if err != nil {
		t.Fatalf("create (a, b:c): %v", err)
	}
	if first.ID == second.ID {
		t.Fatalf("scopeKey collided between (a:b, c) and (a, b:c): %s", first.ID)
	}

	// payloadHash 碰撞回归：含 "|" 的 itemId/couponCode 在旧格式下同串，必须判冲突
	if _, err := svc.Create(ctx, api.CreateOrderRequest{
		UserID: "u1", ItemID: "a", Quantity: 1, UnitPriceCents: 100,
		CouponCode: "1|q=1|p=100|c=x", IdempotencyKey: "k-delim",
	}); err != nil {
		t.Fatalf("seed delim order: %v", err)
	}
	_, err = svc.Create(ctx, api.CreateOrderRequest{
		UserID: "u1", ItemID: "a|q=1|p=100|c=1", Quantity: 1, UnitPriceCents: 100,
		CouponCode: "x", IdempotencyKey: "k-delim",
	})
	if !errors.Is(err, model.ErrConflict) {
		t.Fatalf("expected ErrConflict for delimiter-crafted payload mismatch, got %v", err)
	}
}
