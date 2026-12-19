# TypeScript 后端错误处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 统一继承 `DomainError`（携带 `errorCode` 与 `httpStatus`），在全局错误处理中间件归一为 `common/rules/api-contract.md` 信封（`data: null`）；严禁未处理的 `unhandledRejection`。

## 清理失败不能盖过主要错误

如果业务操作失败后仍要执行可能失败的异步清理（例如删除本次导入的临时文件），不要直接用 `.finally(cleanup)` 假定调用方还能收到业务错误。回调抛出或返回被拒绝的 Promise 时，`.finally()` 返回的 Promise 会以清理错误拒绝，即使原操作已经失败。

分别处理两步：业务成功而必做清理失败时，按约定报告清理失败；仅业务失败时保留原错误；两步都失败时保留业务错误作为主要原因，并保留清理错误供诊断。例如内部可用 `AggregateError([primary, cleanup], message, { cause: primary })`，前提是边界仍按原业务错误映射，不把内部细节直接返回给调用者。如果边界必须收到原异常对象，就在内部记录第二个错误，再抛原错误。清理无需成功才能交付时，按已有合同处理，不自动升级成业务失败。

通过真实读写入口覆盖两步皆成功、仅业务失败、仅清理失败、两步皆失败，并核对零值不会丢失、异常映射没有变、清理只执行一次。参见 [ECMAScript Promise.prototype.finally](https://tc39.es/ecma262/multipage/control-abstraction-objects.html#sec-promise.prototype.finally)。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
