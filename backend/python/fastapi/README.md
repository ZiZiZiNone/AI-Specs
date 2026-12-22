# FastAPI + Pydantic v2 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## FastAPI 专属约束

1. **生命周期用 `lifespan`**：使用 `@asynccontextmanager async def lifespan(app)` 初始化与优雅关闭连接池/HTTP 客户端（弃用旧版 `@app.on_event`）。
2. **`Depends` 装配依赖**：通过 `Depends` 注入认证 `Actor`、Service 与 `Session`，禁止在路由函数内实例化 DB 连接或直接写 SQL。
3. **同步路由 vs 异步路由**：仅当全链路使用真异步驱动时写 `async def` 路由；调用同步 ORM/SDK 的路由声明为普通 `def` 由线程池执行，防事件循环卡死。
4. **Pydantic v2 校验与响应裁剪**：入参 Schema 与出参 `response_model` 严格分离，开启 `model_config = ConfigDict(extra="forbid")` 防未知字段污染，严禁直接返回 ORM 模型泄露内部列。
5. **异常归一与 OpenAPI 一致性**：注册全局异常处理器把领域异常与 `RequestValidationError` 映射为 `common/rules/api-contract.md` 统一信封（隐藏内部堆栈与字段敏感原文）。
6. **后台任务边界**：`BackgroundTasks` 仅用于可容忍进程重启丢失的轻量通知；不可丢失业务事件必须走 Transactional Outbox + 独立 Worker（`backend/patterns/outbox-async.md`）。
7. **数据库迁移与测试**：Schema 演进走 Alembic 版本化 Expand-Contract 迁移（`BE-108`）；路由/鉴权/事务测试使用 `pytest` + `httpx.AsyncClient`（ASGI 传输）+ 独立事务回滚或临时数据库，覆盖 401/403/409/422。

## 检查清单

- [ ] 无 `@app.on_event`，无在 `async def` 路由内调用阻塞式同步 I/O
- [ ] 入参 `extra="forbid"`，出参显式经 `response_model` 裁剪
- [ ] 不可丢失异步任务未误用进程内 `BackgroundTasks`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
