# TypeScript 后端并发与事件循环规范（BE-107）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 不在请求处理的事件循环执行同步加密、大 JSON 解析或同步文件 I/O 等长耗时操作；先判断实际负载，避免同一进程内其他请求被阻塞。
- 批处理先定允许同时运行的任务数，优先使用项目已有的限流器或有界队列；不需要并发时顺序执行，不额外引入依赖。
- **限制并发不等于取消。** 取消时，已排队未开始的任务不能再启动，且已经返回给调用方的 Promise 必须结束。对正在执行的 I/O，把同一个 `AbortSignal` 交给明确支持取消的客户端；仅传参数、清队列或让等待超时，不代表运行中的操作已停。
- 用 `p-limit` 时先查项目锁定版本。例如 7.3.3 可用 `rejectOnClear: true`，让 `clearQueue()` 拒绝未开始任务的 Promise；默认行为可能使它们一直待定。清队列不会停止已开始的任务。没有该选项时，用现有支持取消的有界队列，或让待执行回调在开始前检查取消并正常拒绝，不把仍有人等待的任务直接从队列丢掉。见 [p-limit 队列说明](https://github.com/sindresorhus/p-limit/tree/v7.3.3#limitclearqueue)。
- 多实例写库遵循 `backend/patterns/concurrency-locking.md`，不以进程内队列替代数据库并发控制。

## 等待批处理，不等待 forEach 的返回值

数组 `forEach` 不收集回调的返回值，也不等待异步回调；即使写成 `await items.forEach(async item => ...)`，也不能据此报告批处理完成。任务要按序或共享状态时，用 `for...of` 逐项等待；任务独立且数量已满足并发上限时，可对 `map` 返回的 Promise 使用 `Promise.all`。需要收齐所有成功与失败再汇总时，使用有界执行配合 `Promise.allSettled` 等等待方式，并检查每个结果。已有任务不会因其中一个失败自动停止；需要全部写入成功或回滚时另定事务或补偿。

验收让一个任务可控地保持未完成，确认外层不能提前报告成功；再让一个任务拒绝，核对调用方的失败或部分成功结果。另测空批和正常批。参见 [ECMAScript Array.prototype.forEach](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.foreach)。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试；取消用例至少包含一个已开始任务和一个排队任务，分别验证是否停止、是否启动、两个 Promise 是否都结束
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
