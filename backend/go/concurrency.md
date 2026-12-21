# Go 并发规范（BE-107）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则

1. **所有 goroutine 必须有明确退出条件**：启动 goroutine 前必须确定其退出信号（`ctx.Done()` 或关闭 channel），严禁“发后即忘（fire-and-forget）”导致 goroutine 泄漏。
2. **并发编排优先 `errgroup.WithContext`**：多路并发查询/聚合使用 `errgroup`，并通过 `g.SetLimit(n)` 限制最大并发度，防止瞬时扇出打垮下游。
3. **显式超时与上下文传递**：`context.Context` 永远作为函数第一参数（不存入 struct），跨层与跨 I/O 完整透传；进入长耗时操作前检查 `ctx.Err()`，但这不能取消已开始的等待。调用 I/O 时使用接受该上下文的接口；自己等待 channel 时，在同一个 `select` 中监听结果与 `ctx.Done()`，取消分支返回 `ctx.Err()`。结果与取消同时就绪时，Go 不保证先选取消；若业务要求取消与提交严格互斥，须另定义并实测提交边界，不能把 `select` 当成提交保证（见 [Go select 规范](https://go.dev/ref/spec#Select_statements)）。
4. **共享状态和同键去重是两件事**：跨 goroutine 读写普通 map 时，用同一把锁保护所有读写，或让一个 goroutine 独占它。默认用 `sync.Mutex`；只有同负载实测表明读锁并行有收益，再用 `sync.RWMutex`。保护 map 的锁内不执行网络或磁盘 I/O。若只需合并进行中的同键加载，可在锁外用 `singleflight.Group`（见 [Go API](https://pkg.go.dev/golang.org/x/sync/singleflight)）；不同键仍可同时执行，完成后它不缓存结果，不能替代 map 的锁。
5. **跨请求数据竞争防护**：进程内锁不能替代数据库并发控制；多实例并发写同一业务记录必须遵循 `backend/patterns/concurrency-locking.md`（行锁/原子更新/乐观锁）。
6. **竞态检测必过**：核心并发包提交前必须通过 `go test -race ./...`。

## errgroup 的上下文只用于当前任务组

用 `errgroup.WithContext(parent)` 并行读取数据时，把派生的上下文传给组内工作。先处理 `g.Wait()` 的错误；任务组即使全部成功，`Wait` 返回时也会取消该派生上下文。若还有合同明确要求的下一阶段（例如保存汇总），在 `Wait` 成功后用仍受调用方控制的 `parent`，或从它派生该阶段的超时。沿用已取消的组上下文会把成功任务当失败；改用 `context.Background()` 又会丢失调用方的取消与限时。

通过实际读写入口验收：组成功后能发布、组失败时不发布且保留原因、调用方在后续阶段前已经取消时仍不发布。这里处理阶段间的上下文寿命，不替代对写入过程中取消和提交边界的约定。参见 [Go errgroup.WithContext](https://pkg.go.dev/golang.org/x/sync/errgroup#WithContext)。

## 停止 Ticker 不等于退出定时任务

`time.Ticker.Stop()` 停止产生新节拍，不关闭 `ticker.C`。如果工作协程只写 `for range ticker.C`，关闭服务时可能一直等在通道。让定时任务在同一个 `select` 等待节拍和明确的停止信号（例如 `ctx.Done()`）；由拥有者停止 ticker 并按合同等待协程退出。若每次任务内还有阻塞 I/O，仍须把上下文传给该操作，不能把 ticker 停止当成撤销在途工作。

走实际启动和停止入口验收：还没触发、已经完成一次、启动前已取消。确认停止后协程真的返回，在合同规定的关闭步骤完成后没有新发布；只看不再触发，无从判断协程是否退出。参见 [Go time.Ticker.Stop](https://pkg.go.dev/time#Ticker.Stop)。

## 收到零值不代表通道已经结束

接收的数据中允许 `0`、空字符串或 `nil` 时，不能拿它们作通道关闭标记。通道关闭后，单值接收会先取完已缓冲的真实数据，再不断返回元素类型的零值。只需消费这个通道直到关闭时，直接用 `for value := range in`。还要同时响应取消或其他通道时，在 `select` 里用 `value, ok := <-in`：只有 `ok == false` 才退出接收或把该分支从后续等待中移除。不要持续选择已经关闭的通道。

关闭只说明不会再收到该通道的新值，并不证明生产者成功；需要区分完成和失败时，另按合同传递结果。通过实际消费出口验收空通道关闭、在关闭前缓冲的合法零值、零值之后仍有数据、正常非零与重复零。比较完整输出序列，既不提前结束，也不把关闭后的零值写成记录。参见 [Go 接收运算符](https://go.dev/ref/spec#Receive_operator) 与 [range 循环](https://go.dev/ref/spec#For_range)。

## 检查清单

- [ ] 每个新启 goroutine 都有可验证的退出路径；测试正常返回，以及已进入等待且结果未就绪时取消，不只测试开始前已取消。
- [ ] 并发扇出有上限（`SetLimit` / Worker Pool），无无界开协程
- [ ] 共享 map 用同键和不同键并发读写验证结果，并通过 `go test -race ./...`；如用了同键去重，另验重叠请求只加载一次、完成后的新请求仍能加载
