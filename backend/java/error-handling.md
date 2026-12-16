# Java 异常处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 何时读
改动业务拒绝、异常或 HTTP 错误响应时读这页。

## 怎么做
- 领域异常携带稳定业务码，例如 `DomainException`；不要让业务逻辑依赖 HTTP 或具体框架。
- HTTP 入口集中把异常转成状态码和 `common/rules/api-contract.md` 的响应格式。失败时 `data` 为 `null`，不返回内部堆栈或存储细节。不用空 `catch` 吞异常，不调用 `e.printStackTrace()`。
- 从实际 HTTP 入口发一次应被拒绝的请求，核对状态码、业务码、`data` 和请求编号。只看到 Java 抛异常不算接口验收。
