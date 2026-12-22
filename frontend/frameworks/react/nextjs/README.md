# Next.js App Router 与 Server Actions 专属规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

衔接 `frontend/frameworks/react/README.md`、`common/rules/security.md`、`common/rules/api-contract.md` 与 `common/rules/observability.md`。本文以 Next.js App Router 当前稳定语义（含 Next.js 16 的 `proxy.ts`、`use cache` 与 `updateTag` / `revalidateTag` 变更）为准；接入存量 Next.js 13–15 项目前先核对项目 `package.json` 版本与锁文件（`COM-014`）。

## 1. Server / Client 边界、`server-only` 与 DAL

- **默认 Server Component**：仅把依赖事件监听、React 状态/生命周期 Hook 或浏览器 API 的叶节点标 `'use client'`。需要包裹服务端内容时用 `children` 插槽传入，禁止在 Client Component 中直接 `import` Server Component 或服务端模块。
- **异步请求 API**：在当前 App Router 中，`params`、`searchParams`、`cookies()` 与 `headers()` 均为异步接口，读取前必须 `await`。
- **Data Access Layer（DAL）+ `server-only`**：数据库驱动、ORM、内部凭证与字段裁剪集中在独立的 DAL 模块，文件顶部加 `import 'server-only'`，让误导入到 Client Bundle 在构建阶段直接报错。
- **防序列化泄漏与环境变量**：传入 Client Component 的 props 会经 RSC 载荷下发到浏览器，禁止透传整条 ORM 记录、`process.env` 或未裁剪对象。仅允许明确可公开的配置使用 `NEXT_PUBLIC_` 前缀。需要纵深防御时，可在 `next.config.ts` 开启 `experimental.taint` 并配合 React `experimental_taintObjectReference` / `experimental_taintUniqueValue`（开启后 Next.js 会自动对 `process.env` 做 taint 保护）。

```tsx
// ❌ 反例：无 server-only 保护、无鉴权、整条 ORM 记录直传 Client Component
import { db } from '@/lib/db';

export default async function ProfilePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const user = await db.user.findUnique({ where: { id } });
  return <ProfileCard user={user} />; // 可能把 passwordHash / 内部标记序列化进浏览器
}
```

```ts
// ✅ 正例：DAL 强制 server-only + 鉴权 + 最小 DTO 裁剪（lib/dal/user.ts）
import 'server-only';
import { db } from '@/lib/db';
import { getCurrentUser } from '@/lib/auth';

export async function getUserProfileDTO(targetUserId: string) {
  const viewer = await getCurrentUser();
  if (!viewer) return null;

  const row = await db.user.findUnique({
    where: { id: targetUserId },
    select: { id: true, displayName: true, email: true },
  });
  if (!row) return null;

  const canViewEmail = viewer.id === row.id || viewer.role === 'admin';
  return { id: row.id, displayName: row.displayName, email: canViewEmail ? row.email : null };
}
```

官方参考：
- [Server and Client Components](https://nextjs.org/docs/app/getting-started/server-and-client-components)
- [Data Security Guide（DAL / `server-only` / taint）](https://nextjs.org/docs/app/guides/data-security)

## 2. Server Actions 与 Route Handlers 安全

- **每个 `'use server'` 函数都是公开 `POST` 端点**：任何客户端都能直接调用其动作 ID。严禁依赖“按钮已隐藏”或仅靠 `proxy.ts` / `middleware.ts` 放行；函数入口必须独立校验认证、资源归属/角色权限（`BE-105`）与严格 Schema（如 Zod `safeParse`）。
- **可预期错误不抛异常**：校验失败、无权限、业务规则拒绝等可预期结果，返回结构化结果对象（配合 `useActionState` 展示），不要把数据库错误或堆栈直接 `throw` 给客户端（`COM-017`）。
- **CSRF 与反向代理 `Origin` 校验**：Next.js 默认比对请求 `Origin` 与 `x-forwarded-host`（缺失时取 `host`）。多域名或反向代理导致主机不一致时，在 `next.config.ts` 的 `experimental.serverActions.allowedOrigins` 中显式声明可信域名（含非默认端口；`*` 匹配单级标签，`**` 匹配多级标签）。注意无 `Origin` 头的请求会跳过该比对，因此不能替代认证与鉴权。
- **多实例闭包密钥**：Server Action 捕获的闭包变量会加密传输；滚动发布或多副本部署须配置一致的 `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY`，防止副本切换时动作解密失败。
- **Route Handlers（`route.ts`）**：使用 Web `Request` / `Response` API，禁止与 `page.tsx` 放在同一路由段。对外接口遵循 `common/rules/api-contract.md` 统一响应信封（`code`、`message`、`data`、`requestId`），失败与无内容写操作 `data` 固定为 `null`，并按风险配置限流与超时。

```ts
// ❌ 反例：信任客户端传来的 userId、无鉴权、无入参校验、返回整行记录
'use server';
import { db } from '@/lib/db';

export async function renameProject(projectId: string, userId: string, name: string) {
  return db.project.update({ where: { id: projectId, ownerId: userId }, data: { name } });
}
```

```ts
// ✅ 正例：从服务端会话取身份 + Zod 校验 + 归属约束 + 精确失效 + 裁剪返回
'use server';
import { z } from 'zod';
import { updateTag } from 'next/cache';
import { getCurrentUser } from '@/lib/auth';
import { db } from '@/lib/db';

const RenameSchema = z.object({
  projectId: z.string().uuid(),
  name: z.string().trim().min(1).max(80),
});

export async function renameProject(_prev: unknown, formData: FormData) {
  const viewer = await getCurrentUser();
  if (!viewer) return { ok: false as const, message: '请先登录' };

  const parsed = RenameSchema.safeParse({
    projectId: formData.get('projectId'),
    name: formData.get('name'),
  });
  if (!parsed.success) return { ok: false as const, message: '项目名称或标识不合法' };

  const result = await db.project.updateMany({
    where: { id: parsed.data.projectId, ownerId: viewer.id },
    data: { name: parsed.data.name },
  });
  if (result.count === 0) return { ok: false as const, message: '项目不存在或无权修改' };

  updateTag(`project:${parsed.data.projectId}`);
  return { ok: true as const, message: '已更新' };
}
```

官方参考：
- [Mutating Data（Server Functions / Actions）](https://nextjs.org/docs/app/getting-started/mutating-data)
- [`serverActions` Config Reference](https://nextjs.org/docs/app/api-reference/config/next-config-js/serverActions)
- [Route Handlers](https://nextjs.org/docs/app/getting-started/route-handlers)

## 3. 缓存与失效语义（区分缓存模型）

切勿套用 Next.js 13/14“默认激进缓存 `fetch`”的旧心智模型；先确认项目是否启用 Cache Components，再选择对应写法：

| 场景 / 模式 | 默认行为 | 推荐策略 |
| --- | --- | --- |
| Cache Components（`'use cache'`） | 路由与数据默认动态，按需显式加 `'use cache'` | 对公共只读数据或组件加 `'use cache'` 并配 `cacheLife(...)`；私有数据默认保持动态或将 `userId` / `tenantId` 纳入缓存参数 |
| 未启用 Cache Components 的存量项目 | 依赖 `fetch` 选项、动态 API（`cookies()` / `headers()`）与 `unstable_cache` | 含隐私的请求严禁误设 `force-cache`；使用 `unstable_cache` 时必须在缓存键里显式包含 `userId` / `tenantId` |

写操作后的精确失效语义（严禁混用）：
- **`updateTag(tag)`**：**仅限 Server Actions 内调用**（在 Route Handler 中调用会抛错）。提供立即失效与 read-your-own-writes 语义，下次读取会阻塞等待新数据，适合用户表单提交后必须立刻看到修改结果的场景。
- **`revalidateTag(tag, profile)`**：可用于 Server Actions 与 Route Handlers（如 Webhook）。Next.js 16 签名要求第二个参数 `profile`（推荐 `'max'` 实现 stale-while-revalidate 后台刷新；传 `{ expire: 0 }` 会触发立即过期与阻塞回源）。
- **`revalidatePath(path)`**：按路由段精确清除缓存，适合难以归类到单一标签的页面刷新。

```ts
// ❌ 反例：在 Webhook Route Handler 中误用 updateTag，或跨用户共享私有缓存
import { updateTag } from 'next/cache';

export async function POST() {
  updateTag('catalog'); // 错误：updateTag 仅允许在 Server Actions 内调用
  return Response.json({ code: 0, message: 'ok', data: null, requestId: 'req_placeholder' });
}
```

```ts
// ✅ 正例：Route Handler 使用 revalidateTag(tag, 'max')（Webhook 后台刷新）
import { revalidateTag } from 'next/cache';

export async function POST(request: Request) {
  // 先校验 Webhook 签名，再执行失效（省略签名实现）
  revalidateTag('catalog', 'max');
  const requestId = request.headers.get('x-request-id') ?? crypto.randomUUID();
  return Response.json({ code: 0, message: 'ok', data: null, requestId });
}
```

官方参考：
- [Caching](https://nextjs.org/docs/app/getting-started/caching)
- [Caching without Cache Components](https://nextjs.org/docs/app/guides/caching-without-cache-components)
- [`use cache` Directive](https://nextjs.org/docs/app/api-reference/directives/use-cache) · [`cacheLife`](https://nextjs.org/docs/app/api-reference/functions/cacheLife)
- [`updateTag`](https://nextjs.org/docs/app/api-reference/functions/updateTag) · [`revalidateTag`](https://nextjs.org/docs/app/api-reference/functions/revalidateTag) · [`revalidatePath`](https://nextjs.org/docs/app/api-reference/functions/revalidatePath)

## 4. 流式渲染、错误边界与 `proxy.ts`（原 `middleware.ts`）

- **局部流式降级**：对独立慢查询区块包裹 `<Suspense fallback={...}>` 或提供路由级 `loading.tsx`，避免单个慢依赖拖白整页。
- **防 SSR Hydration 不匹配**：首屏渲染严禁依赖非确定值或仅浏览器环境状态（`Date.now()`、`Math.random()`、`window`/`localStorage`、未固定时区/locale 的日期格式化）；须在服务端传入稳定值，或延后至客户端 `useEffect` 挂载后再渲染。
- **故障与缺失边界**：关键路由配套 `error.tsx`（必须为 `'use client'`，生产态脱敏展示并提供 `reset` 重试，严禁把堆栈或 SQL 透给用户，`COM-017`）与 `not-found.tsx`（资源不存在或归属隔离隐藏）。
- **`proxy.ts` 取代已弃用的 `middleware.ts`**：自 Next.js 16 起，`middleware.ts` 已标记弃用并重命名为 `proxy.ts`（导出函数名 `proxy`）。关键约束：
  - `proxy.ts` 固定运行在 **Node.js runtime**，**禁止**在文件内导出 `runtime` 配置（如 `export const runtime = 'edge'` 会直接触发构建错误）。
  - `'use cache'` 与 `'use server'` 指令在 `proxy.ts` 内无效。
  - 若业务强依赖 Edge runtime，暂保留 `middleware.ts` 并登记迁移待办；无论哪种文件名，都只能做重定向、重写、请求头整形与轻量前置检查，禁止承担重查询或作为唯一鉴权边界。

```ts
// ❌ 反例：在 proxy.ts 中声明 runtime 或把它当唯一权限闸门
export const runtime = 'edge'; // 构建报错：proxy.ts 不支持自定义 runtime

export function proxy() {
  // 禁止在 proxy.ts 里查业务数据库或假定放行后 Server Action 无需再鉴权
}
```

```ts
// ✅ 正例：proxy.ts 仅做轻量跳转/请求头透传；真实鉴权仍在 DAL / Action
import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

export function proxy(request: NextRequest) {
  if (!request.cookies.has('session')) {
    return NextResponse.redirect(new URL('/login', request.url));
  }
  return NextResponse.next();
}

export const config = {
  matcher: ['/dashboard/:path*'],
};
```

官方参考：
- [Error Handling](https://nextjs.org/docs/app/getting-started/error-handling)
- [loading.js](https://nextjs.org/docs/app/api-reference/file-conventions/loading) · [error.js](https://nextjs.org/docs/app/api-reference/file-conventions/error) · [not-found.js](https://nextjs.org/docs/app/api-reference/file-conventions/not-found)
- [`proxy.js` File Convention](https://nextjs.org/docs/app/api-reference/file-conventions/proxy)

## 5. 验收与检查清单

范围说明：本库 `frontend/frameworks/react/test/` 仅提供零依赖 React 参考切片（`tsc --noEmit` + `check-import-path.py` + `node --test`），不包含完整 Next.js 运行时；业务项目验收必须实跑以下检查（未跑项按 `common/protocol/final-gate.md` 如实声明）：

- **类型与单测**：实跑 `npx tsc --noEmit` 与项目测试（覆盖 DAL 权限拒绝、Zod 边界输入、纯逻辑函数）。
- **构建核验**：实跑 `next build`，确认 `import 'server-only'` 无 Client 泄漏、`proxy.ts` 无非法 `runtime` 配置、动态路由 `params` / `searchParams` 已 `await`。
- **运行态核验**：抽查浏览器 RSC 载荷与 Client Bundle 无敏感字段/环境变量；验证写操作后 read-your-own-writes 生效且双账号互不串缓存；验证 `error.tsx` 脱敏显示且 `POST` 越权调用 Server Action 被拒绝。

检查清单：
- [ ] `'use client'` 仅标在交互叶节点，DAL 模块均含 `import 'server-only'` 并只返回最小 DTO
- [ ] 无敏感环境变量进入 `NEXT_PUBLIC_` 或 Client props，无整条 ORM 对象透传
- [ ] 每个 Server Action 与私有 Route Handler 独立执行认证、归属鉴权与 Schema 校验
- [ ] 已核对项目缓存模式，私有数据未被共享缓存；`updateTag` 仅在 Server Actions 调用，`revalidateTag` 显式传入 `profile`
- [ ] 反向代理场景已核对 `experimental.serverActions.allowedOrigins`，多副本已配置 `NEXT_SERVER_ACTIONS_ENCRYPTION_KEY`
- [ ] `proxy.ts` 未声明 `runtime` 且未承担唯一鉴权；`loading.tsx` / `Suspense` / `error.tsx` / `not-found.tsx` 覆盖异步与故障路径
- [ ] 已实跑 `npx tsc --noEmit`、项目测试与 `next build`
