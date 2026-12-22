# 示例：服务切片

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析，首段为 `common/`、`frontend/` 或 `backend/`。见 `<SPEC_ROOT>/README.md`「路径基准」。本示例节选与 `backend/go/test/` 实际文件同名同签名，可运行形态见该目录（以实际运行 `go test -race ./...` 为准）。

对应 [事务规则](../../patterns/update-transactional.md#规则)、[创建幂等](../../patterns/write-idempotent.md#规则)与[接口重试契约](../../../common/rules/api-contract.md#幂等与重试契约)。本示例不自动重试创建；其他接口是否允许重试，由实际契约决定。

## 1. 控制器只做组装与转发

**解决的问题**：过滤、权限、事务散落入口后，换一个入口就要复制一遍，根因定位要在多个控制器之间跳。

来源：`backend/go/test/internal/controller/order.go`

```go
type OrderController struct {
	svc service.OrderService
}

func NewOrderController(svc service.OrderService) *OrderController {
	return &OrderController{svc: svc}
}

func (c *OrderController) Create(ctx context.Context, req api.CreateOrderRequest) (api.OrderResponse, error) {
	return c.svc.Create(ctx, req)
}

func (c *OrderController) List(ctx context.Context, req api.ListOrdersRequest) (api.ListOrdersResponse, error) {
	return c.svc.List(ctx, req)
}
```

仅持有 `service.OrderService` 抽象接口并做转发，无业务分支、无 SQL、无事务语句。

PHP 落点：控制器方法只做表单请求校验、调服务、返资源；业务存在性与权限校验归服务。

## 2. 服务承载规则与事务边界

**解决的问题**：去重判定与写入分属两次调用时，重复送达会产生第二个订单；全局查键会把其他作用域的记录混进来；同键异载荷若不比对 `PayloadHash` 会静默复用旧单。

来源：`backend/go/test/internal/logic/order.go`

```go
func NewOrderLogic(repo dao.OrderRepo, tx dao.TxManager, logger dao.Logger, nowFn func() time.Time) *OrderLogic {
	if logger == nil {
		logger = nopLogger{}
	}
	if nowFn == nil {
		nowFn = time.Now
	}
	return &OrderLogic{repo: repo, tx: tx, logger: logger, nowFn: nowFn, ttl: DefaultIdempotencyTTL}
}

func (l *OrderLogic) createWithinTx(txCtx context.Context, req api.CreateOrderRequest, totalCents int64, now time.Time) (model.Order, error) {
	payloadHash := model.ComputePayloadHash(model.PayloadInput{
		UserID: req.UserID, ItemID: req.ItemID, Quantity: req.Quantity,
		UnitPriceCents: req.UnitPriceCents, CouponCode: req.CouponCode,
	})
	existing, findErr := l.repo.FindByIdempotencyKey(txCtx, req.UserID, req.IdempotencyKey, now)
	if findErr == nil {
		if existing.PayloadHash != payloadHash {
			l.logger.Warn(txCtx, "order.create.idempotency_mismatch", map[string]any{
				"requestId": dao.RequestIDFromContext(txCtx), "userId": req.UserID,
			})
			return model.Order{}, fmt.Errorf("idempotency key payload mismatch: %w", model.ErrConflict)
		}
		return *existing, nil
	}
	if !errors.Is(findErr, model.ErrNotFound) {
		return model.Order{}, fmt.Errorf("lookup idempotency key: %w", findErr)
	}

	ord := &model.Order{
		UserID: req.UserID, ItemID: req.ItemID, Quantity: req.Quantity,
		UnitPriceCents: req.UnitPriceCents, TotalCents: totalCents,
		CouponCode: req.CouponCode, Status: "created", IdempotencyKey: req.IdempotencyKey,
		PayloadHash: payloadHash, IdemExpiresAt: now.Add(l.ttl), CreatedAt: now,
	}
	if insErr := l.repo.Insert(txCtx, ord); insErr != nil {
		return model.Order{}, fmt.Errorf("insert order: %w", insErr)
	}
	return *ord, nil
}

func (l *OrderLogic) Create(ctx context.Context, req api.CreateOrderRequest) (api.OrderResponse, error) {
	if err := validateCreateReq(req); err != nil {
		return api.OrderResponse{}, err
	}
	quantity := int64(req.Quantity)
	if req.UnitPriceCents > math.MaxInt64/quantity {
		return api.OrderResponse{}, fmt.Errorf("order total exceeds integer range: %w", model.ErrInvalidInput)
	}
	totalCents := quantity * req.UnitPriceCents
	now := l.nowFn().UTC()
	var result model.Order
	err := l.tx.Transact(ctx, func(txCtx context.Context) error {
		ord, txErr := l.createWithinTx(txCtx, req, totalCents, now)
		if txErr != nil {
			return txErr
		}
		result = ord
		return nil
	})
	if err != nil {
		return api.OrderResponse{}, err
	}
	l.logger.Info(ctx, "order.create.ok", map[string]any{
		"requestId": dao.RequestIDFromContext(ctx), "orderId": result.ID,
	})
	return toOrderResponse(result), nil
}
```

关键说明：
- 构造函数注入 `dao.OrderRepo`、`dao.TxManager`、`dao.Logger` 与可控时钟 `nowFn`，脱离 HTTP 宿主与真实库即可单测（`BE-102`）。
- 入口契约层面按 `common/rules/api-contract.md`「幂等与重试契约」使用完整四元组 `(tenantId/userId, method, path, idempotencyKey)`；本参考切片专注单一创建用例，`OrderRepo` 已限定在该操作下，因此签名收敛为 `userID, key` 并传入 `now` 判定 TTL。
- 生产存储与哈希实现中，作用域键和 `ComputePayloadHash` 必须使用无歧义编码（如长度前缀或结构化序列化），避免直接拼接分隔符产生键碰撞。
- `backend/go/test/` 的内存实现通过串行互斥锁演示事务与重放；接入真实数据库时，须对作用域和幂等键建立联合唯一约束，仅识别该约束冲突，并在退出失败事务后通过主库新读路径回读核对 `PayloadHash`（见 `backend/patterns/write-idempotent.md`「结构落点」）。

PHP 落点：服务用事务闭包包裹多仓储调用；仓储默认靠框架绑定执行，不收事务参数；同键异载荷抛 `ConflictException`。可运行形态见 `backend/php/test/`。

## 3. 仓储收敛查询实现

**解决的问题**：同一查询在服务与仓储各写一遍后，结果偶发不一致，且服务层出现 SQL 字符串。

来源：`backend/go/test/internal/dao/dao.go`（接口），内存实现见 `backend/go/test/internal/dao/mem.go`

```go
type Logger interface {
	Info(ctx context.Context, event string, kv map[string]any)
	Warn(ctx context.Context, event string, kv map[string]any)
}

type OrderRepo interface {
	Insert(ctx context.Context, o *model.Order) error
	FindByIdempotencyKey(ctx context.Context, userID, key string, now time.Time) (*model.Order, error)
	List(ctx context.Context, filter model.OrderFilter) (model.PageResult, error)
}

type TxManager interface {
	Transact(ctx context.Context, fn func(ctx context.Context) error) error
}
```

仓储接口只收业务模型/过滤结构与 `context.Context`，只返模型/分页结果与错误；排序字段白名单在仓储收敛（`backend/patterns/list-query.md`「规则」），业务规则与事务边界一律留在 `OrderLogic`。

PHP 落点：仓储封装全部查询实现，服务禁止直调模型查询构造器。

## 4. 配套断言覆盖行为与回滚

**解决的问题**：无断言的事务边界只是宣称；按用户作用域隔离、同键异载荷冲突、TTL 过期、分页截断与异常回滚必须有可复现的证据。

来源：`backend/go/test/internal/logic/order_test.go`（使用 `dao.NewMemOrderStore()` 内存替身，不起服务、不连真实库）

```go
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
	r2, err := ctrl.Create(ctx, api.CreateOrderRequest{
		UserID: "u2", ItemID: "sku-1", Quantity: 1, UnitPriceCents: 500, IdempotencyKey: "same-key",
	})
	if err != nil {
		t.Fatalf("u2 create with same key should succeed: %v", err)
	}
	if r1.ID == r2.ID {
		t.Fatalf("expected distinct order IDs for different users, got %s", r1.ID)
	}
	r1Replay, err := ctrl.Create(ctx, api.CreateOrderRequest{
		UserID: "u1", ItemID: "sku-1", Quantity: 2, UnitPriceCents: 500, IdempotencyKey: "same-key",
	})
	if err != nil || r1Replay.ID != r1.ID {
		t.Fatalf("expected idempotent replay %s, got %s err=%v", r1.ID, r1Replay.ID, err)
	}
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
```

同文件还包含 `TestOrderList_ClampsPageSizeToMaxAndRejectsUnknownSort`、`TestOrderCreate_RejectsOutOfRangeTotalBeforeWrite`、`TestOrderList_ValidatesSortDirection`、`TestOrderList_ReturnsEmptyForUnreachablePage`、`TestTransact_CancelBeforeCommitDiscardsStagedOrderAndKey` 与 `TestOrderCreate_NoDelimiterCollision`，覆盖分页上限截断、排序白名单、整数溢出防护、空页语义、提交前取消回滚与无歧义键/哈希防碰撞。

可运行形态见 `backend/go/test/`（参考实现使用内存 Fake，不可替代真实数据库的联合唯一约束、并发争用与提交期冲突回读验收）。PHP 落点见 `backend/php/test/`。
