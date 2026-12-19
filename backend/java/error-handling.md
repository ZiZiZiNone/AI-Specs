# Java 异常处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 何时读
改动业务拒绝、异常、需要关闭的资源或 HTTP 错误响应时读这页。

## 怎么做
- 领域异常携带稳定业务码，例如 `DomainException`；不要让业务逻辑依赖 HTTP 或具体框架。
- HTTP 入口集中把异常转成状态码和 `common/rules/api-contract.md` 的响应格式。失败时 `data` 为 `null`，不返回内部堆栈或存储细节。不用空 `catch` 吞异常，不调用 `e.printStackTrace()`。
- 从实际 HTTP 入口发一次应被拒绝的请求，核对状态码、业务码、`data` 和请求编号。只看到 Java 抛异常不算接口验收。

## 同时发生操作失败和关闭失败时，保留两者

当前方法拥有的资源实现了 `AutoCloseable` 时，优先用 try-with-resources。业务块先抛出异常、关闭随后也失败时，业务异常仍是主异常，关闭异常保存在 `getSuppressed()` 中。直接在 `finally` 中调用可能抛出异常的 `close()`，反而可能用关闭异常替换原原因。业务块成功而关闭失败时，关闭异常就是本次失败；不要把成功报告或依赖完整写出的文件发布放在资源块结束前。

诊断保留主异常和关闭异常，不把异常内容直接暴露给 HTTP 调用方。当前方法只借用资源时，不自行接管关闭。用实际导出或读写入口可控地触发仅操作失败、仅关闭失败、两者都失败及两者都成功；同时核对返回原因、关闭次数和旧输出是否被替换。通过这类测试不能推断断电持久性。参见 [Java 语言规范：try-with-resources](https://docs.oracle.com/javase/specs/jls/se21/html/jls-14.html#jls-14.20.3) 和 [Throwable.getSuppressed](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Throwable.html#getSuppressed())。
