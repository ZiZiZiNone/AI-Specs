# API 协议与流式/直传模式（OpenAPI / WebSocket / SSE / 预签名上传）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

通用 HTTP/JSON 契约见 `common/rules/api-contract.md`；GraphQL / gRPC / tRPC 暂未单列规范，遵循 `common/` 通用规则及各自 Schema 契约校验。

## 1. OpenAPI Contract-First 工作流

适用：前后端分离、跨团队或对外暴露的 REST API（参考 [OpenAPI Specification v3.1.1](https://spec.openapis.org/oas/v3.1.1.html)，对齐 JSON Schema Draft 2020-12，支持顶层 `webhooks` 描述回调）。

1. **契约先于实现**：先变更并评审 OpenAPI 文档（路径、方法、状态码、错误码、必填与可空语义），再生成客户端/服务端类型或校验代码。
2. **单一事实源**：手写 DTO 与 OpenAPI 不得各自演化；CI 校验契约语法、示例合法性与相对基线的破坏性变更（字段删除、类型收窄、新增必填须按 `common/rules/compatibility.md` 走版本兼容）。
3. **契约测试闭环**：用实际路由输出对照 OpenAPI Schema 做自动校验，覆盖成功信封与 `4xx`/`5xx` 错误信封（`data: null`）。

## 2. WebSocket 安全与协议

适用：双向低延迟实时通信（参考 [RFC 6455](https://www.rfc-editor.org/rfc/rfc6455)）。

- **握手认证与授权**：在 HTTP Upgrade 握手阶段校验凭证（短期 Token 或会话 Cookie），并将不可变 `Actor` 绑定到连接上下文；敏感资源订阅须在 Service 层复核归属权限（`BE-105`），避免只在建连时鉴权而忽略后续订阅越权。
- **强制 `Origin` 校验（防 CSWSH）**：浏览器会随 Upgrade 请求发送 `Origin`，服务端须按白名单精确匹配并拒绝未授权来源（返回 HTTP `403 Forbidden`，不升级为 `101`）；非浏览器客户端按独立凭证鉴权。
- **心跳、空闲超时与帧限额**：周期发送 Ping/Pong 心跳与读超时，及时清理半开连接；限制单消息最大字节数、并发连接数与消息速率，防慢速连接/内存耗尽攻击。
- **序号与断线重连**：关键事件携带单调递增 `seq` 或 `eventId`，客户端重连后提交最后确认位置请求补拉或快照同步；重连使用带随机抖动的指数退避（对齐 `backend/patterns/resilience.md`）。

## 3. SSE（Server-Sent Events）流式输出与取消

适用：服务端向客户端单向推送事件流、长任务进度或 AI 流式文本（参考 [WHATWG HTML Standard — Server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)）。

- **响应格式与代理缓冲**：返回 `Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache`；经反向代理转发时禁用响应缓冲（如 Nginx `X-Accel-Buffering: no`），按 UTF-8 输出 `id`/`event`/`data` 帧。
- **断点续传**：可重放流为每条消息分配稳定 `id`，客户端断线自动重连时会携带 `Last-Event-ID`；服务端按该游标补发或明确返回流已过期信号，禁止静默跳过或无限回放。
- **取消传递与资源释放**：将请求取消信号（如 Go `r.Context()` / Node `AbortSignal` / 连接断开事件）透传至上游推理、DB 游标或订阅 Channel；下游断开后立即停止生产并关闭句柄，避免孤儿协程/连接泄漏（`BE-107`）。
- **认证与超时**：需要自定义 `Authorization` 请求头时，优先使用 `fetch` 流式读取而非原生无头 `EventSource`；避免把长期密钥放进 URL Query（防止写入网关访问日志）。

## 4. 对象存储预签名上传（Presigned Upload）

适用：大文件或媒体直传对象存储，降低应用服务器带宽与内存压力（参考 [Amazon S3 — Uploading objects with presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html)）。

- **最小权限与短 TTL**：签发身份仅授予目标 Bucket 与限定前缀的写入权限，不复用宽权限密钥；预签名 URL 仅在 HTTPS 下传输，有效期取满足上传所需的最小值（如 5–15 分钟）。
- **对象键前缀隔离与防覆盖**：对象键由服务端按 `{tenantId}/{domain}/{uuid}` 生成并绑定用户归属，禁止信任前端直传路径以防路径穿越或覆盖他人文件（`PUT` 预签名默认会覆盖同名键）。
- **大小、MIME 与完整性约束**：在签发策略（POST Policy 或签名参数）中锁定允许的 `Content-Type`、文件大小上限与校验和（如 Signature V4 SHA-256/CRC32）；浏览器直传需为目标 Bucket 配置收窄来源的 CORS。
- **完成确认与服务端复核**：客户端上传完成后回调服务端确认接口，服务端须核验对象实际存在、字节大小、对象前缀归属及文件头 Magic Bytes（必要时异步病毒扫描）后，再将文件元数据置为正式可用状态。

## 检查清单

- [ ] OpenAPI 变更先于实现评审，CI 覆盖 Schema 校验与破坏性变更检查
- [ ] WebSocket 握手校验认证与 `Origin` 白名单（防 CSWSH），并具备心跳、帧大小上限与 `seq` 断线恢复
- [ ] SSE 流禁用中间缓冲、透传取消信号并在断连后即时释放上游资源，关键流支持 `Last-Event-ID`
- [ ] 预签名上传使用最小权限与短 TTL，服务端生成隔离对象键，锁定大小/MIME/校验和并在确认阶段复核 Magic Bytes
