# TypeScript 后端并发与事件循环规范（BE-107）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 不在请求处理的事件循环执行同步加密、大 JSON 解析或同步文件 I/O 等长耗时操作；先判断实际负载，避免同一进程内其他请求被阻塞。
- 批处理先定允许同时运行的任务数，优先使用项目已有的限流器或有界队列；不需要并发时顺序执行，不额外引入依赖。
- **限制并发不等于取消。** 取消时，已排队未开始的任务不能再启动，且已经返回给调用方的 Promise 必须结束。对正在执行的 I/O，把同一个 `AbortSignal` 交给明确支持取消的客户端；仅传参数、清队列或让等待超时，不代表运行中的操作已停。
- 用 `p-limit` 时先查项目锁定版本。例如 7.3.3 可用 `rejectOnClear: true`，让 `clearQueue()` 拒绝未开始任务的 Promise；默认行为可能使它们一直待定。清队列不会停止已开始的任务。没有该选项时，用现有支持取消的有界队列，或让待执行回调在开始前检查取消并正常拒绝，不把仍有人等待的任务直接从队列丢掉。见 [p-limit 队列说明](https://github.com/sindresorhus/p-limit/tree/v7.3.3#limitclearqueue)。
- 多实例写库遵循 `backend/patterns/concurrency-locking.md`，不以进程内队列替代数据库并发控制。

### 调用方取消与本地时限都要传给底层

当读取既要响应调用方取消，也要遵守本次时限，在 Node.js 22+ LTS（内建 `AbortSignal.any`；历史最低支持线 18.17+ / 20.3+ 已 EOL，新服务不再采用）用 `AbortSignal.any([callerSignal, deadlineSignal])`，把合成信号交给明确支持它的 I/O。不用其中一个覆盖另一个，也不只用超时 Promise 让调用方先返回。需要创建本地时限时，可用校验过的剩余毫秒调用 `AbortSignal.timeout(ms)`。保留父任务已有的截止信号，不因重试重新获得一整段预算。

采用合成信号的 `reason` 区分首次触发的取消或超时；若组合时已有多个取消的输入，按列表中第一个已取消信号取原因，不猜哪一项最早发生。其他 I/O 错误仍按原合同处理。测试实际入口：已有取消、取消与时限各自触发、两者都触发、正常完成、真实读取失败；确认失败没有发布候选结果。底层接受信号不代表已经发出的系统调用可被撤回。参见 [Node.js AbortSignal.any](https://nodejs.org/api/globals.html#static-method-abortsignalanysignals) 与 [fsPromises.readFile](https://nodejs.org/api/fs.html#fspromisesreadfilepath-options)。

## 等待批处理，不等待 forEach 的返回值

数组 `forEach` 不收集回调的返回值，也不等待异步回调；即使写成 `await items.forEach(async item => ...)`，也不能据此报告批处理完成。任务要按序或共享状态时，用 `for...of` 逐项等待；任务独立且数量已满足并发上限时，可对 `map` 返回的 Promise 使用 `Promise.all`。需要收齐所有成功与失败再汇总时，使用有界执行配合 `Promise.allSettled` 等等待方式，并检查每个结果。已有任务不会因其中一个失败自动停止；需要全部写入成功或回滚时另定事务或补偿。

验收让一个任务可控地保持未完成，确认外层不能提前报告成功；再让一个任务拒绝，核对调用方的失败或部分成功结果。另测空批和正常批。参见 [ECMAScript Array.prototype.forEach](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.foreach)。

## 并发读取等价来源时，先验收再选首个成功

只有多个只读来源能提供同等可接受的结果，且值得并发读取时，才用 `Promise.any` 等首个成功。把解析、数据结构和目标版本等合同校验放进每个读取任务；不合格就拒绝该任务，不把错误值当成功。不要先用 `Promise.any` 选出第一份读完的数据再校验，也不要用 `Promise.race` 代替：它会在第一个读取失败时就拒绝，即使另一个来源随后能交付正确数据。

没有候选来源时按合同返回明确错误；所有候选都失败时，处理 `AggregateError`，在内部保留可诊断的原因，并按对外合同返回失败。不覆盖上一份有效结果。只在选出合格结果后发布一次。胜出不等于其他读取已停止；限制并发和单次读取时限，需要停止剩余工作时使用客户端实际支持的取消机制。若必须按来源优先级取值，或结果之间并不等价，不用完成顺序来决定。

实测先失败或先读完但数据无效、随后另一来源返回合格结果；另测最先合格、所有来源失败和没有候选。检查调用结果和实际发布内容，不能只看 Promise 已结束。参见 [ECMAScript Promise.any](https://tc39.es/ecma262/2025/multipage/control-abstraction-objects.html#sec-promise.any) 和 [Promise.race](https://tc39.es/ecma262/2025/multipage/control-abstraction-objects.html#sec-promise.race)。

## Node.js 定时器先检查延迟范围

Node.js 的 `setTimeout` 接收毫秒。延迟大于 2,147,483,647、低于 1 或为 `NaN` 时，会按 1 毫秒处理；非整数会被截去小数部分。安排稍后才可执行的任务时，如果合同要求单次定时器使用整数毫秒，就在调用前检查为整数且在 1 到 2,147,483,647 之间。不把不合法的数调小后继续，也不把 Node 警告当作任务已经阻止。

如果合同允许更长时间，按实际目标时间选可靠的调度方式；需要跨进程重启的任务要保存到期时间并在恢复后检查，不依赖单个内存定时器。即使延迟合法，也不以计时器触发代表精确到点。验收合法短延迟、上界、超过上界、单位换算及无效值；错误参数应当在注册前被拒绝，不应执行原计划动作。测试长期范围可核对进入注册器的精确毫秒值，不需要实际等待。参见 [Node.js setTimeout](https://nodejs.org/api/timers.html#settimeoutcallback-delay-args)。

## Node.js 等待多个事件时先注册再启动

一次操作需要收到不同名称的多个事件，各事件可能在同一轮发出时，先用 `events.once(emitter, name, { signal })` 为每个事件建立等待，再用 `Promise.all` 收集结果，最后才启动能触发事件的操作。不要逐个 `await once(...)`：`EventEmitter` 同步通知监听器，前一个 `await` 恢复前，后一个事件可能已发出且不会重发。

需要处理缺失事件或取消时，按合同设超时或接收调用方取消，用同一个可取消信号清理剩余等待；操作启动失败时也要收尾并处理拒绝。等待取消不代表生产者已经停止。若要接收同名事件的多次触发或检查真实发出顺序，提前注册持续监听并按合同收集，不用多个同名 `once` 计数，也不以 `Promise.all` 的数组顺序当作发出顺序。

走实际入口验收同步连续发出、下一轮才发出、生产者报错、取消及缺少一个事件。比较各事件的值，失败时确认没有发布半份结果，且剩余监听已清理。参见 [Node.js 等待多个事件](https://nodejs.org/api/events.html#caveats-when-awaiting-multiple-events) 和 [events.once](https://nodejs.org/api/events.html#eventsonceemitter-name-options)。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试；取消用例至少包含一个已开始任务和一个排队任务，分别验证是否停止、是否启动、两个 Promise 是否都结束
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
