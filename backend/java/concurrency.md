# Java 并发与虚拟线程规范（BE-107）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 禁止使用无界队列 `Executors.newFixedThreadPool`；Java 21 虚拟线程中避免在 `synchronized` 块内执行网络/DB I/O（改用 `ReentrantLock` 防 Carrier Thread Pinning）；写竞争遵循 `backend/patterns/concurrency-locking.md`。

## 区分取消结果和停止工作

`CompletableFuture.cancel(true)` 会取消这个 Future 的完成结果，但不会因此中断正在运行的 `supplyAsync` 任务。即使调用方收到 `CancellationException`，也不能据此宣称任务已停止或副作用已撤销。

如果业务需要让已经启动的工作停下来，要保留能控制该任务的入口。例如，由本服务通过 `ExecutorService.submit` 提交并独占的任务，可用返回的 `Future.cancel(true)` 请求中断。任务仍须配合退出：使用支持中断或取消的等待接口，按需要把取消传给 I/O，并在退出时释放资源。对共享任务或不支持中断的调用，不因一个调用方取消就假设底层工作结束。取消与业务提交是否能互斥要另行设计，并验证已完成的副作用如何处理。

验收用明确的启动信号证明任务已进入等待，再取消；分别断言调用方结果、底层任务是否退出、资源是否释放，以及未取消时的正常结果。不能只看 `isCancelled()`。参见 [Java CompletableFuture.cancel](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/CompletableFuture.html#cancel(boolean)) 和 [Future.cancel](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/Future.html#cancel(boolean))。

## 进程内超时用单调时钟量耗时

同一 JVM 内判断已经等待多久（如几秒内等待工作完成），用 `System.nanoTime()` 两次读数的差值，与已验证为非负且能用 `long` 纳秒表示的预算比较：`System.nanoTime() - startedAt >= budgetNanos`。不要拿系统日历时间做此类倒计时，也不要计算 `startedAt + budgetNanos` 后再用两个读数直接比大小：前者会受校时影响，后者可能跨越数值边界。差值只用于能表示为 `long` 纳秒的短期耗时。

不要把单调读数持久化、当成日期，或拿不同 JVM 的读数相减。跨进程或重启后仍要生效的有效期用明确的业务时刻和时钟策略，不把这个进程内计时方案套过去。验收通过可控制的时钟进入等待判定，覆盖墙钟前跳和回拨、尚未到期、恰好到期、超过预算及读数跨整数边界；不靠真实改系统时间或长时间睡眠。参见 [Java System.nanoTime](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/System.html#nanoTime())。

## 检查清单
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
