# Rust 最小可运行参考切片（v3.0）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

零外部 Crate 依赖（纯 `std` + `#![forbid(unsafe_code)]`）。

**条款覆盖范围**：
- 已演示：`BE-102`（核心 `OrderService` 脱离 HTTP/DB 宿主可测）、`BE-104`（元组作用域幂等键 `(user_id, idempotency_key)`、长度前缀载荷哈希与 TTL 过期；演示使用 `DefaultHasher`，生产须换用 `sha2`/`blake3`）、`BE-106`（排序字段白名单，不含真实 SQL/密码哈希）。
- 未演示（须在业务项目补齐）：`BE-101`（省略独立 HTTP Handler/Controller 层）、`BE-103`（内存同步方法，未演示独立事务管理器与回滚守卫）、`BE-105`（认证中间件、RBAC 与 Service 层细粒度资源归属鉴权 / 防 IDOR）、`BE-106`（参数化 SQL、Argon2id/bcrypt 与 Token 哈希、完整日志脱敏）、`BE-107`（真实 DB 行锁/乐观锁/分布式锁与外部 I/O 超时）、`BE-108`（版本化迁移与在线 DDL）。

请求超过末页时保留请求页码并返回空列表。内存切片偏移先做饱和计算再限制到列表长度，避免超大页码溢出后误取前面的订单。

## 运行验证命令
```bash
rustc --test backend/rust/test/src/lib.rs -o /tmp/rust_order_test && /tmp/rust_order_test
```
