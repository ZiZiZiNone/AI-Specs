# Next.js App Router 与 Server Actions 专属规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

衔接 `frontend/frameworks/react/README.md`、`common/rules/security.md` 与 `common/rules/api-contract.md`。

## 1. Server / Client 边界与环境变量

- **默认 Server Component**：仅把依赖浏览器 API、本地事件或交互状态的叶节点标 `'use client'`，防止整棵子树膨胀 Client Bundle。
- **严防密钥泄漏**：服务端密钥与 DB 客户端仅可在 Server 侧使用（建议引入 `server-only` 防误导入）；仅明确可公开的配置允许使用 `NEXT_PUBLIC_` 前缀，禁在 Client 侧读取敏感环境变量。

## 2. Server Actions 与 Route Handlers 安全

- **把每个 `'use server'` 当公开 HTTP 端点**：函数入口独立校验认证、细粒度资源归属（`BE-105`）与严格 Schema 入参校验（如 Zod），禁依赖“按钮隐藏了”或仅靠 `middleware` 放行。
- **CSRF 与响应裁剪**：返回前显式裁剪 DTO 字段（禁整条 ORM 对象直出）；对外开放的 Route Handler 遵循统一信封（`common/rules/api-contract.md`）与合理速率限制。

## 3. 缓存、流式渲染与故障隔离

- **显式缓存策略**：动态私有数据显式禁用跨用户共享缓存；写操作后精确调用 `revalidatePath` / `revalidateTag`，避免用户改完仍看到旧值。
- **边界完备**：异步数据区配合 `loading.tsx` / `Suspense` 与 `error.tsx` / `not-found.tsx`，避免单点慢查询拖白整页；生产错误边界脱敏显示（`COM-017`）。

## 4. 验收与检查清单

- [ ] 无服务端密钥或 DB 客户端泄漏进 Client Bundle
- [ ] 每个 Server Action 与私有 Route Handler 独立执行认证、归属鉴权与 Schema 校验
- [ ] 写操作后精确失效缓存，且已核对跨用户私有数据不被缓存复用
- [ ] 实跑 `tsc --noEmit`、项目单测与 `next build`；可运行参考切片见 `frontend/frameworks/react/test/`
