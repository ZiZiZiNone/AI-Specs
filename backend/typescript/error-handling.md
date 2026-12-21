# TypeScript 后端错误处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 统一继承 `DomainError`（携带 `errorCode` 与 `httpStatus`），在全局错误处理中间件归一为 `common/rules/api-contract.md` 信封（`data: null`）；严禁未处理的 `unhandledRejection`。

## 清理失败不能盖过主要错误

如果业务操作失败后仍要执行可能失败的异步清理（例如删除本次导入的临时文件），不要直接用 `.finally(cleanup)` 假定调用方还能收到业务错误。回调抛出或返回被拒绝的 Promise 时，`.finally()` 返回的 Promise 会以清理错误拒绝，即使原操作已经失败。

分别处理两步：业务成功而必做清理失败时，按约定报告清理失败；仅业务失败时保留原错误；两步都失败时保留业务错误作为主要原因，并保留清理错误供诊断。例如内部可用 `AggregateError([primary, cleanup], message, { cause: primary })`，前提是边界仍按原业务错误映射，不把内部细节直接返回给调用者。如果边界必须收到原异常对象，就在内部记录第二个错误，再抛原错误。清理无需成功才能交付时，按已有合同处理，不自动升级成业务失败。

通过真实读写入口覆盖两步皆成功、仅业务失败、仅清理失败、两步皆失败，并核对零值不会丢失、异常映射没有变、清理只执行一次。参见 [ECMAScript Promise.prototype.finally](https://tc39.es/ecma262/multipage/control-abstraction-objects.html#sec-promise.prototype.finally)。

## Node.js 命令行先完成输出，再自然退出

普通命令结束时，用 `process.exitCode` 设置约定的退出码，随后结束入口逻辑，不在写完一条 `stdout.write` 或 `stderr.write` 后立刻调用 `process.exit()`。这两个流并非对所有目标都同步；尤其在 POSIX 上写入管道时，强制退出会丢弃尚未完成的写入，可能得到退出码为 0 的残缺 JSON，或不完整的错误信息。重定向到普通文件成功不能证明管道也正常。

入口仍要结束自己启动的工作、等待必需的清理并处理写入失败；设置退出码不会替你关闭资源或确认下游已收到。按 `common/rules/command-shell.md` 的机器可读输出约定区分两路内容。用实际子进程验收：让消费者分别读取标准输出和标准错误，覆盖超过管道容量的结果和诊断、小结果、普通文件重定向及非零退出；核对完整字节与退出码。参见 [Node.js process.exit](https://nodejs.org/download/release/latest-v24.x/docs/api/process.html#processexitcode) 与 [进程输入输出说明](https://nodejs.org/download/release/latest-v24.x/docs/api/process.html#a-note-on-process-io)。

## 读取子进程完整输出时等待管道收尾

调用方用 `spawn` 启动命令并收集标准输出或标准错误时，从启动起消费两路管道；进程的 `exit` 只表示直接子进程已退出，管道仍可能有后续内容。等 `close` 和调用方负责的写出完成后，再按退出码、信号与读取或写入错误决定是否发布。监听 `error` 处理启动失败，确保只完成一次；不能因看到 `close` 就把先前的失败当成成功，也不能据此证明其他进程成功。只关心进程退出状态、不消费输出的调用不必套用完整输出合同。

先定输出大小边界，不为无界输出全部驻留内存；只需收集有界的小输出时，也可用 `execFile` 的完成回调并处理 `maxBuffer` 错误。通过真实命令验收正常、空输出、非零退出、信号、启动失败，以及直接子进程退出后仍有管道尾段；从发布文件核对完整字节，失败时保留旧结果。参见 [Node.js ChildProcess 的 close 和 exit](https://nodejs.org/api/child_process.html#event-close)。

## 需要本层捕获异步失败或随后释放资源时，先等待操作

当前函数在 `try/catch` 中负责映射异步错误，或在 `finally` 中关闭异步操作仍要使用的资源时，在 `try` 内用 `return await work()`，也可先 `await` 保存结果再返回。直接 `return work()` 只返回 Promise，本层 `catch` 不会捕获其后续拒绝，`finally` 也会在该操作结算前开始。比如读文件句柄要等读取完成后再关闭。没有本地错误处理或资源顺序要求，只需要把 Promise 交给调用方时，不强制添加这次等待。

通过实际读写入口控制一次异步操作尚未完成的时刻，确认资源仍可用；再验正常结果、异步拒绝的映射、清理恰好一次、失败时旧结果保留。若清理也可能失败，沿用本页「清理失败不能盖过主要错误」。参见 [ECMAScript Await](https://tc39.es/ecma262/multipage/control-abstraction-objects.html#await) 和 [try 语句](https://tc39.es/ecma262/multipage/ecmascript-language-statements-and-declarations.html#sec-try-statement)。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
