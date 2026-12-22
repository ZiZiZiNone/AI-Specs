# FastAPI + Pydantic v2 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本页仅记录 FastAPI 与 Pydantic v2 引入的框架差异、生产故障陷阱与验收口径；通用后端红线见 `backend/rules/core-principles.md`（`BE-101` 至 `BE-108`），Python 通用规则见 `backend/python/structure.md`、`backend/python/concurrency.md`、`backend/python/transaction.md` 与 `backend/python/testing.md`。

## 1. 生命周期：`lifespan` 与 `Depends`（`yield`）

- **启动/关闭唯一入口**：使用 `@asynccontextmanager async def lifespan(app: FastAPI)` 并传入 `FastAPI(lifespan=lifespan)` 初始化和优雅关闭连接池、HTTP 客户端等长生命周期资源；禁止使用已弃用的 `@app.on_event("startup" / "shutdown")`。
- **应用级依赖复用**：新版本 FastAPI 支持 `Depends(factory, scope="lifespan")` 在应用启动时执行一次并在关闭时清理；无论采用 `lifespan` 还是 `scope="lifespan"`，资源清理必须放在 `yield` 后的 `try ... finally` 中。
- **请求级依赖边界**：通过 `Depends` 注入认证 `Actor`、Service 与 `Session`，禁止在路由函数内直接新建 DB 连接或写 SQL（`BE-101`）。带 `yield` 的依赖在响应发送后才执行 `finally` 清理；不要在 `yield` 后吞掉异常或假设依赖清理阶段还能修改 HTTP 响应码。

```python
# ❌ 已弃用钩子 + 清理分散 + 路由内直建客户端
@app.on_event("startup")
async def startup():
    app.state.pool = await create_pool()

# ✅ lifespan 集中托管启动与优雅释放
@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = await create_pool()
    app.state.pool = pool
    try:
        yield
    finally:
        await pool.close()

app = FastAPI(lifespan=lifespan)
```

参考：[FastAPI Lifespan Events](https://fastapi.tiangolo.com/advanced/events/) · [Dependencies with yield](https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/) · [Depends 参考](https://fastapi.tiangolo.com/reference/dependencies/)。

## 2. 事件循环陷阱：`async def` vs 普通 `def`

- **`async def` 直跑主事件循环**：仅当全链路使用真异步驱动（如 `asyncpg`、`httpx.AsyncClient`、`aiofiles`）时才写 `async def` 路由或依赖；在 `async def` 内调用同步 ORM、同步 SDK（如 `requests`）、阻塞文件 I/O 或重计算会冻住整个进程的事件循环，拖垮所有并发请求。
- **普通 `def` 自动进线程池**：调用同步驱动或同步 SDK 的路由与依赖必须声明为普通 `def`，交由 FastAPI 外部线程池执行。注意线程池有上限，高并发同步 I/O 仍须配显式超时与连接池上限（`BE-107`）。

```python
# ❌ async def 内调用阻塞 I/O，直接卡死事件循环
@app.get("/orders/{order_id}")
async def get_order(order_id: str, db: SyncSession = Depends(get_sync_db)):
    return requests.get(f"{UPSTREAM}/{order_id}", timeout=3).json()

# ✅ 同步驱动用普通 def（进线程池），或全链路改真异步驱动
@app.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: str, svc: OrderService = Depends(get_order_service)):
    return svc.get_order(order_id)
```

参考：[FastAPI Concurrency and async / await](https://fastapi.tiangolo.com/async/)。

## 3. Pydantic v2：入参拒绝未知字段与出参隔离

- **入参与出参严格分离**：入参 DTO 配置 `model_config = ConfigDict(extra="forbid")`，拒绝客户端注入未声明字段（触发 `extra_forbidden`）；出参 DTO 显式经路由 `response_model=...`（或返回类型注解）裁剪序列化，禁止直接返回 ORM 模型或 `dict` 泄露密码哈希、内部状态、租户元数据等列（`COM-013`）。
- **高频组合陷阱**：同时设置 `extra="forbid"` 与 `from_attributes=True` 时，用 `Model.model_validate(orm_obj)` 解析任意对象**不会**因 ORM 多余属性而抛 `extra_forbidden`（Pydantic 会忽略源对象上的额外属性），但 `dict` / 关键字参数构造仍会拒绝未知字段。因此不要把同一模型混作入参与 ORM 出参，应拆为 `CreateIn`（`extra="forbid"`）与 `ItemOut`（`from_attributes=True`）。

```python
# ❌ 同一模型兼作入参与出参，直接返回 ORM 易泄露敏感列
class UserSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str

# ✅ 读写分离：入参 forbid 未知字段，出参经 response_model 裁剪
class UserCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr

class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
```

参考：[Pydantic v2 ConfigDict](https://docs.pydantic.dev/latest/api/config/) · [FastAPI Response Model](https://fastapi.tiangolo.com/tutorial/response-model/)。

## 4. `BackgroundTasks` 持久化边界与异常信封

- **`BackgroundTasks` 不是可靠队列**：`BackgroundTasks.add_task(...)` 在进程内响应发送后执行（`def` 进线程池、`async def` 跑事件循环）。若路由在返回前抛 `HTTPException`，已添加任务**不会执行**；若进程崩溃、重启或 OOM，待执行任务**永久丢失**。仅用于可容忍丢失的轻量动作；不可丢失业务事件必须走 Transactional Outbox + 独立 Worker（见 `backend/patterns/outbox-async.md`）。
- **全局异常归一**：注册处理器接管领域异常、`StarletteHTTPException` 与 `RequestValidationError`，统一输出 `common/rules/api-contract.md`「响应信封」（`code`、`message`、`data: null`、`requestId`）。**脱敏要点**：`RequestValidationError.errors()` 默认会在 `input` 字段回显客户端原始载荷（可能含密码/令牌），生产响应必须剔除敏感原文与内部堆栈（`COM-017`）。

```python
# ❌ 把扣款通知/发 MQ 塞进 BackgroundTasks，重启即丢
@app.post("/orders", status_code=201, response_model=OrderOut)
async def create_order(body: OrderCreateIn, bg: BackgroundTasks, svc: OrderService = Depends(get_order_service)):
    order = await svc.create(body)
    bg.add_task(publish_order_created, order.id)
    return order

# ✅ 同事务写 outbox_events，由独立 Relay 投递；异常处理器脱敏 input 原文
@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", "")
    # 仅记录 loc/type/msg，剔除默认回显的 input 原文防泄露密码/令牌
    fields = [{"loc": list(e["loc"]), "type": e["type"], "msg": e["msg"]} for e in exc.errors()]
    logger.warning("validation_failed request_id=%s fields=%s", request_id, fields)
    return JSONResponse(
        status_code=422,
        content={"code": 42201, "message": "validation failed", "data": None, "requestId": request_id},
        headers={"X-Request-Id": request_id},
    )
```

参考：[FastAPI Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/) · [FastAPI Handling Errors](https://fastapi.tiangolo.com/tutorial/handling-errors/)。

## 5. 数据库迁移与 ASGI 测试验收

- **Alembic 迁移**：Schema 变更走 Alembic 版本化 Expand-Contract 迁移（`BE-108`、`backend/patterns/migration-online-ddl.md`）；`autogenerate` 产出必须人工审查锁表与可回滚性。若测试或本地兼容 SQLite，在 `env.py` 启用 `render_as_batch=True` 并使用 `op.batch_alter_table`，切勿让 SQLite 语义替代目标 PostgreSQL/MySQL 验证。
- **HTTPX >= 0.28 测试陷阱**：`httpx.AsyncClient(app=app)` 参数已于 HTTPX 0.28 **移除**，异步 ASGI 测试必须显式传入 `transport=ASGITransport(app=app)`，搭配 `pytest`（`anyio` / `pytest-asyncio`）覆盖 `401`/`403`/`409`/`422`、未知字段拒绝与响应信封。

```python
# ❌ HTTPX >= 0.28 已移除 app= 参数，直接报错
async with AsyncClient(app=app, base_url="http://test") as ac: ...

# ✅ 显式使用 ASGITransport
@pytest.mark.anyio
async def test_rejects_unknown_field():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.post("/api/v1/users", json={"email": "a@b.com", "role": "admin"})
    assert resp.status_code == 422
    assert resp.json()["data"] is None
```

验证命令（按业务项目实际依赖选择并实跑）：

```bash
ruff check . && mypy .
alembic upgrade head && alembic downgrade -1 && alembic upgrade head
pytest -q
```

参考：[FastAPI Async Tests](https://fastapi.tiangolo.com/advanced/async-tests/) · [Alembic Tutorial](https://alembic.sqlalchemy.org/en/latest/tutorial.html) · [Alembic Batch Operations](https://alembic.sqlalchemy.org/en/latest/batch.html)。

## 检查清单

- [ ] 无 `@app.on_event`，连接池/客户端均经 `lifespan` 或 `scope="lifespan"` 托管并 `finally` 释放
- [ ] 无在 `async def` 路由/依赖内调用阻塞式同步 I/O 或重计算
- [ ] 入参 DTO 开启 `extra="forbid"`，未与 `from_attributes=True` 出参混用，出参经 `response_model` 裁剪
- [ ] `RequestValidationError` 未回显敏感 `input` 原文，失败响应 `data` 固定为 `null`
- [ ] 不可丢失异步事件未误用进程内 `BackgroundTasks`（已按 `backend/patterns/outbox-async.md` 落地）
- [ ] 异步测试使用 `ASGITransport(app=app)`，Alembic 迁移已验证可升降级；符合 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
