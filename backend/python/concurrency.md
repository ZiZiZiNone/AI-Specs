# Python 并发与异步规范（BE-107）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则
1. **不要阻塞事件循环**：在 `async def` 中用项目已有的异步客户端、异步驱动或 `asyncio.sleep`，不要直接调用同步阻塞 I/O。现有依赖只有同步接口时，可用 `asyncio.to_thread` 把 I/O 移出事件循环；先确认驱动可跨线程使用，并设置自身的超时。
2. **区分取消等待与停止工作**：取消等待 `asyncio.to_thread` 的协程，不会停止已经开始的线程，也不会撤销它已产生的副作用。工作需要可中止时，优先用支持取消的异步接口；只能用同步接口时，靠驱动超时或工作函数支持的协作退出信号，不把外层 `asyncio.timeout` 当作线程的停止保证。
3. **结构化并发**：使用 `asyncio.TaskGroup` 与 `asyncio.timeout(...)` 管理子任务生命周期与超时，禁止“发后即忘”的裸 `asyncio.create_task` 不存引用（可能被 GC 静默回收）。
4. **跨进程并发写安全**：多 Worker（Uvicorn/Gunicorn）同样受 `backend/patterns/concurrency-locking.md` 约束，禁止进程内锁替代数据库行锁/原子更新。

## 取消验收

等工作确实开始后取消调用：分别核对调用方是否收到取消、底层工作是否结束、资源是否释放。只看到超时返回不能证明底层已停。参考 [Python asyncio 任务与线程](https://docs.python.org/3.12/library/asyncio-task.html#running-in-threads) 和 [Future 取消条件](https://docs.python.org/3.12/library/concurrent.futures.html#concurrent.futures.Future.cancel)。
