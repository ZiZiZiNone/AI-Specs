# NestJS / Fastify 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 1. Fastify 约束

- **Schema 唯一来源**：使用 JSON Schema / TypeBox / Zod 统一驱动请求校验、响应序列化裁剪与 OpenAPI 文档生成，严禁手工双写两套类型与校验。
- **安全与优雅停机**：启用 `@fastify/helmet`、显式 CORS 白名单与限流；注册 `SIGTERM`/`SIGINT` 钩子执行 `fastify.close()` 优雅排空在途请求与关闭 DB/Redis 连接。
- **日志脱敏**：Pino 启用 `redact` 规则屏蔽 `authorization`、`cookie`、`password`、`token`（`COM-017`），请求链路透传 `requestId`。

## 2. NestJS 约束

- **模块边界与鉴权分层**：按业务域拆 Module，仅 `exports` 必要 Service，禁循环依赖（`common/principles.md`）；`Guard` 仅做认证与粗粒度 RBAC，细粒度资源归属校验（防 IDOR）必须在 Service 层执行（`BE-105`）。
- **校验与异常归一**：全局启用 `ValidationPipe({ whitelist: true, forbidNonWhitelisted: true, transform: true })`；统一 `ExceptionFilter` 输出 `common/rules/api-contract.md` 信封，屏蔽内部堆栈。
- **ORM 与迁移**：Prisma/Drizzle 严禁拼接原始 SQL；大表迁移按 `BE-108` 走版本化 Expand-Contract。

## 检查清单

- [ ] 通过 `tsc --noEmit` 与自动化单元测试（覆盖鉴权拒绝、白名单过滤与异常信封）
- [ ] 已配置优雅停机与 Pino 敏感字段脱敏，未留开发期通配 CORS `*`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
