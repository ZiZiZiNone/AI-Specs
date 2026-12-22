# Axum 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本页仅记录 Axum（0.8+）、Tokio、Tower-HTTP 与 SQLx 组合的框架差异、生产故障陷阱与验收口径；通用后端红线见 `backend/rules/core-principles.md`（`BE-101` 至 `BE-108`），Rust 通用规则见 `backend/rust/structure.md`、`backend/rust/style.md`、`backend/rust/error-handling.md`、`backend/rust/concurrency.md`、`backend/rust/security.md`、`backend/rust/transaction.md` 与 `backend/rust/testing.md`。

## 1. 状态、路由语法、错误信封与请求体上限

- **Axum 0.8 路径语法**：路由参数已从旧版 `/:id`、`/*rest` 切换为 OpenAPI 风格 `/{id}`、`/{*rest}`；服务端启动使用 `axum::serve(listener, app).with_graceful_shutdown(...)`（已取代旧版 `Server::bind`）。
- **显式共享状态**：使用 `State<Arc<AppState>>` 经 `.with_state(state)` 显式注入连接池、配置与领域服务接口，禁用全局可变单例（`OnceLock`/`LazyLock` 仅限只读常量/无状态配置，不塞业务可变态）。
- **统一 `IntoResponse` 错误信封**：为领域错误枚举实现 `IntoResponse`，固定输出 `common/rules/api-contract.md`「响应信封」（`code`、`message`、`data: null`、`requestId`）。内部 `sqlx::Error` 或上游依赖详情仅写结构化 `tracing` 日志，绝不透传给调用方（`COM-017`）。
- **请求体大小上限**：Axum `DefaultBodyLimit` 默认 2 MB；JSON/表单接口显式收敛为业务上限（`DefaultBodyLimit::max(...)`），禁止在公网路由滥用 `DefaultBodyLimit::disable()` 放任超大载荷打爆内存。

```rust
// ❌ 旧路由语法 + unwrap 崩进程 + 内部 DB 错误直出
let app = Router::new().route("/orders/:id", get(handler));

// ✅ Axum 0.8 /{id} + State<Arc<AppState>> + 统一信封 (data: null)
#[derive(Serialize)]
struct ApiEnvelope<T> {
    code: i32,
    message: &'static str,
    data: Option<T>,
    #[serde(rename = "requestId")]
    request_id: String,
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        let (status, code, msg) = match self.kind {
            ErrorKind::NotFound => (StatusCode::NOT_FOUND, 40401, "resource not found"),
            ErrorKind::Conflict => (StatusCode::CONFLICT, 40901, "resource conflict"),
            ErrorKind::Internal => (StatusCode::INTERNAL_SERVER_ERROR, 50001, "internal server error"),
        };
        let body = ApiEnvelope::<()> { code, message: msg, data: None, request_id: self.request_id };
        (status, Json(body)).into_response()
    }
}
```

参考：[Axum Documentation](https://docs.rs/axum/latest/axum/) · [DefaultBodyLimit](https://docs.rs/axum/latest/axum/extract/struct.DefaultBodyLimit.html)。

## 2. Tokio 异步安全、超时层版本差异与取消安全

- **禁阻塞 worker 线程**：CPU 密集计算（哈希、加解密、图像处理）或同步文件/SDK 调用一律交给 `tokio::task::spawn_blocking`，防止饿死异步 worker。**关键陷阱**：一旦阻塞闭包开始执行，丢弃或调用 `.abort()` 于其 `JoinHandle` **不会**强制终止底层 OS 线程；长循环阻塞任务需传入协作取消标记（如原子布尔或通道）定期检查。
- **取消安全（Cancellation Safety）**：在 `tokio::select!` 中，先完成的分支会丢弃其余分支的 Future，若被丢弃分支在 `.await` 点处于“读了一半/改了一半”状态可能丢数据。仅对明确标注 cancel-safe 的操作（如 `&mut JoinHandle` 会保留后台任务输出不丢失）直接放进 `select!`；跨 `.await` 的状态机变更应独立成任务或先完成状态落盘。
- **`TimeoutLayer` 版本陷阱（`tower-http >= 0.6.7`）**：`tower-http` 自 `0.6.7` 起已**弃用** `TimeoutLayer::new(duration)`（它曾隐式返回 `408`）；新代码应显式使用 `TimeoutLayer::with_status_code(StatusCode::REQUEST_TIMEOUT, duration)`（或网关场景用 `GATEWAY_TIMEOUT`）。同时挂接 `TraceLayer` 记录结构化请求指标与 `requestId`。
- **优雅停机**：在 `axum::serve(listener, app)` 上链式挂载 `.with_graceful_shutdown(shutdown_signal())`，同时监听 `Ctrl-C` 与 Unix `SIGTERM`，等待在途请求排空后再退出进程。

```rust
// ❌ tower-http >= 0.6.7 已弃用 TimeoutLayer::new，且阻塞 I/O 卡死异步运行时
let timeout = TimeoutLayer::new(Duration::from_secs(10));

// ✅ 显式 status code + 请求体上限 + TraceLayer + 优雅停机
let app = Router::new()
    .route("/api/v1/orders/{id}", get(get_order))
    .with_state(Arc::new(state))
    .layer(DefaultBodyLimit::max(1024 * 1024))
    .layer(TimeoutLayer::with_status_code(StatusCode::REQUEST_TIMEOUT, Duration::from_secs(10)))
    .layer(TraceLayer::new_for_http());

axum::serve(listener, app)
    .with_graceful_shutdown(shutdown_signal())
    .await?;
```

参考：[tokio::task::spawn_blocking](https://docs.rs/tokio/latest/tokio/task/fn.spawn_blocking.html) · [tower-http](https://docs.rs/tower-http/latest/tower_http/) · [TimeoutLayer](https://docs.rs/tower-http/latest/tower_http/timeout/struct.TimeoutLayer.html) · [WithGracefulShutdown](https://docs.rs/axum/latest/axum/serve/struct.WithGracefulShutdown.html)。

## 3. SQLx 查询安全与事务 Drop 回滚

- **参数化与编译期检查**：查询优先使用 `sqlx::query_as!`（编译期校验 SQL 与列类型）或 `sqlx::query_as(...).bind(...)` 绑定参数；动态 `ORDER BY`/过滤列名必须经服务端白名单枚举映射，严禁 `format!` 拼接外部字符串（`BE-106`）。
- **事务自动回滚语义**：`let mut tx = pool.begin().await?;` 拿到 `sqlx::Transaction` 后，所有查询通过 `&mut *tx` 执行，必须显式调用 `tx.commit().await?` 才会提交；提前 `?` 返回导致 `tx` 被 drop 时，SQLx 会在底层自动排入 `ROLLBACK`（注意因 Rust `Drop` 非异步，实际回滚指令在连接归还池或下次复用时异步执行）。事务内禁同步外部 HTTP/MQ（`BE-103`）。

```rust
pub async fn mark_paid(pool: &PgPool, order_id: i64) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    let affected = sqlx::query(
        "UPDATE orders SET status = 'PAID' WHERE id = $1 AND status = 'PENDING'",
    )
    .bind(order_id)
    .execute(&mut *tx)
    .await?
    .rows_affected();
    if affected == 0 {
        return Err(sqlx::Error::RowNotFound); // tx drop -> 自动回滚
    }
    tx.commit().await?;
    Ok(())
}
```

参考：[SQLx Documentation](https://docs.rs/sqlx/latest/sqlx/)。

## 4. 生产代码红线与验收命令

- **零 panic 路径**：生产请求路径严禁 `.unwrap()`、`.expect()`、`todo!()`、`unimplemented!()` 与无依据 `unsafe`；推荐在 crate 入口配置 `#![deny(clippy::unwrap_used, clippy::expect_used, clippy::todo)]`（测试模块 `#[cfg(test)]` 除外），由 CI 强制拦截。
- **验收步骤**：

```bash
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

集成测试须覆盖：非法/越权访问、超 `DefaultBodyLimit` 载荷拒绝、超时返回预期状态码、错误信封 `data: null` 且不含 DB 内部细节、事务提前返回未落库。若项目依赖 SQLx 离线模式，变更 SQL 后同步更新 `.sqlx/` 缓存并在 CI 校验。

## 检查清单

- [ ] 路由使用 Axum 0.8 `/{id}` 语法，共享状态经 `State<Arc<AppState>>` 注入
- [ ] 错误类型实现 `IntoResponse` 输出统一信封（失败 `data: null`，隐藏内部错误原文）
- [ ] 生产路径零 `.unwrap()` / `.expect()` / `todo!()` 与无依据 `unsafe`
- [ ] 无在 `async fn` 内直接执行同步阻塞 I/O 或 CPU 重计算，已留意 `spawn_blocking` 不可强杀与 `select!` 取消安全
- [ ] 已显式配置 `DefaultBodyLimit`、`TimeoutLayer::with_status_code`（非弃用 `::new`）、`TraceLayer` 与 `with_graceful_shutdown`
- [ ] SQLx 全程参数化绑定且事务未提交自动回滚；符合 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
