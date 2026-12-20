# 前端接口消费与契约迁移规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

通用接口契约见 `common/rules/api-contract.md`。本文件规定前端 Service 层落地细则，并承接存量接口的契约迁移追踪表。

## 前端强制规则

参数校验、响应数据转换、错误归一统一在 Service 内处理。


1. **双层成功判定**：`httpClient` 必须先检查 HTTP 状态码，对要求信封的接口再检查 `payload.code === 0`；HTTP 200 但 `code !== 0` 一律映射为标准业务错误对象返回，严禁当作成功。
2. **统一分页载荷**：新接口一律消费 `data.items` + `data.page.{page, pageSize, total, totalPages}`；严禁在页面或 Hook 层直接适配后端历史字段（如 `list`/`rows`），存量旧接口适配必须收敛在对应 Service 适配器内并在下表登记。
3. **单出口错误处理**：所有 `try/catch`、超时控制、可中断退避重试收敛在 `httpClient` / Service 层，Service 层**严禁直接弹窗或 Toast**（仅返回标准化错误对象，见 `frontend/rules/error-handling.md`）。
4. **可运行参考实现**：见 `frontend/frameworks/vue3/test/src/services/httpClient.mjs` 与 `frontend/frameworks/miniprogram/test/miniprogram/services/request.mjs`。

## JSON 信封无法解析时

HTTP 响应已经到达但信封不是有效 JSON，不是网络断开。非成功状态先保留实际状态码，解析失败时使用通用错误提示，并仍按该状态判断是否允许退避重试。例如 GET 收到 HTML 格式的 403，不得重试；502 是否重试仍按项目策略。按契约应带信封的 2xx 若为空或无法解析，应报告响应格式错误，不能当作成功或套用网络重试。这个规则不改变已登记的无信封接口，也不把主动取消或读取超时当作格式错误。

## 已登记的 204 无正文接口

仅当存量接口的契约明确写明用 HTTP `204 No Content` 表示成功，且已列入下方迁移清单时，在该接口对应的 Service 适配器内按状态接受 `204`，不读取 JSON。先处理非成功状态；未约定的 2xx 不作成功。需要信封的接口收到 `204`，仍按缺信封处理。新业务接口继续遵循通用信封契约；`200` 与 JSON 中的 `data: null` 不等于无正文。

用实际请求入口分别验收已登记的 `204`、要求信封时的 `204`、空 `200`、合法 `200` 信封及非成功状态。确认已完成的写操作不会因试读空正文被报为失败。参见 [RFC 9110：204 No Content](https://www.rfc-editor.org/rfc/rfc9110.html#name-204-no-content)。

## 接口地址有部署前缀时保留目录

如果项目配置的接口基址包含部署前缀（例如 `https://example.test/portal/api`），在 Service 层把这个**已知基址**按目录处理：只在 `URL.pathname` 末尾缺少斜杠时补一个，再用已知、无前导斜杠的接口名，例如 `new URL("tickets", base)`。传 `"/tickets"` 会从站点根开始；基址为 `/portal/api` 且没补尾斜杠时，`"tickets"` 会替换末段 `api`。这两种情况都可能在根路径测试通过，却向部署后的错误路径发请求。

如果契约确实指定站点根路径，就明确使用根相对地址，不保留前缀。这里处理的是受项目控制的接口名和不带查询、片段的基址，不把外部提供的 URL 当作接口名。查询值用 `searchParams` 单独传。用实际请求入口核对服务端收到的路径与查询，覆盖根部署、带前缀且基址有或没有尾斜杠，以及需要编码的查询值。参见 [URL Standard：相对路径解析](https://url.spec.whatwg.org/#relative-state)。

## 重复查询键按多值契约读写

如果列表合同用同名查询键表示多值，例如 `tag=a&tag=b`，用 `URLSearchParams.append` 添加各值，用 `getAll` 读取全组；更新已有 URL 的一组值时，先删除这一键再按合同追加新值，保留其他查询键。`set` 会替换同名值，`get` 只读第一个。若接口约定逗号分隔或指定数组语法，则沿用该契约，不换成重复键。

使用 `URLSearchParams` 添加查询值时传原始文本，由它负责序列化；读到的 `get` 或 `getAll` 结果也是已解码文本。不要先用 `encodeURIComponent` 再添加，也不要读出后再用 `decodeURIComponent`。把原值直接拼到查询字符串里同样不正确：例如原文的 `+` 在解析查询字符串时会变成空格。路径段和整个 URL 使用各自的构造方式，不套用查询值规则。

验收从最终 URL 重新打开，核对同名多值、重复值、缺省与空串、原文中的加号、百分号及非 ASCII 字符，同时确认其他键没有被改动。只有合同明确时才去重、排序或把空串视为缺省。参见 [URL Standard：URLSearchParams](https://url.spec.whatwg.org/#urlsearchparams)。

## 分页数字按整个查询值校验

URL 中的分页值若约定为正十进制整数，先验证解码后的完整字符串非空且只含约定数字，再转为 `number` 并检查 `Number.isSafeInteger` 和正数范围。这类字段不能用 `parseInt` 直接验收：它会把 `12x` 和 `12.5` 都读成 12；仅转为 `number` 也会接受指数或空白，不等于校验十进制拼写。超出安全整数范围的值不能先舍入再限幅。

缺省值、非法值是否回默认值或提示错误、合法的大页长是否限幅，均按具体接口或页面约定，不视作同一状态。验收从最终 URL 重新打开，核对合法整数、带后缀、小数、空值、换行和超出安全范围的值；若允许页长限幅，额外验证合法超限不会与非法值混为一谈。参见 [ECMAScript：parseInt](https://tc39.es/ecma262/multipage/global-object.html#sec-parseint-string-radix) 与 [Number.isSafeInteger](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-number.issafeinteger)。

## 前端存量接口迁移清单

存量接口暂不符合 `common/rules/api-contract.md` 信封或分页结构时，须在此登记并在 Service 层做单点适配（未登记的偏离在 Review 时按违规计）：

| 接口路径 | 当前偏离项 | Service 适配位置 | 计划迁齐日期 / 责任人 |
|---|---|---|---|
| （暂无存量偏离；新接口严格按 `common/rules/api-contract.md` 实现） | — | — | — |
