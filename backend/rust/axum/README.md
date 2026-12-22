# Axum 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 1. 状态、错误与路由

- 共享状态通过 `State<Arc<AppState>>` 显式注入，禁用全局可变单例；为领域错误实现 `IntoResponse` 统一输出 `common/rules/api-contract.md` 信封（失败 `data: null`，隐藏内部 DB/依赖细节）。
- 入参 Extractor 校验与路径/请求体上限（`DefaultBodyLimit`）显式配置，防超大载荷耗尽内存。

## 2. Tokio 异步安全与可观测

- **禁阻塞异步运行时**：CPU 密集计算或同步文件/SDK 调用一律交给 `tokio::task::spawn_blocking`，防止阻塞 worker 线程饿死其他请求。
- **超时、限流与优雅停机**：挂接 `tower_http::timeout::TimeoutLayer`、`TraceLayer`（透传 `requestId`）与 `with_graceful_shutdown`（响应 `SIGTERM`/`Ctrl-C` 排空连接）。
- **数据库安全**：SQLx 等查询优先参数绑定与编译期校验（`query_as!`）；事务通过显式传递执行器并在异常提前返回时依赖未提交自动回滚。

## 检查清单

- [ ] 生产路径零 `.unwrap()` / `.expect()` / `todo!()`，零无依据 `unsafe`
- [ ] 无在 `async fn` 内直接执行同步阻塞 I/O 或 CPU 重计算
- [ ] 已配置请求体大小上限、超时层、`TraceLayer` 与优雅停机
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
