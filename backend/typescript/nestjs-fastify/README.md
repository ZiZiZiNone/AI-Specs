# NestJS / Fastify 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本页仅记录 Fastify 与 NestJS 引入的框架差异、生产故障陷阱与验收口径；通用后端红线见 `backend/rules/core-principles.md`（`BE-101` 至 `BE-108`），TypeScript 通用规则见 `backend/typescript/structure.md`、`backend/typescript/security.md`、`backend/typescript/transaction.md` 与 `backend/typescript/testing.md`。

## 1. Fastify：Schema、安全、脱敏与优雅停机

- **Schema 唯一来源**：Fastify 基于 Ajv v8 校验请求（`body`、`querystring`、`params`、`headers`，注意校验仅在 `Content-Type: application/json` 时对 JSON body 生效），并用 `fast-json-stringify` 按 `response` Schema 序列化并裁剪多余字段。用 JSON Schema / TypeBox / Zod type provider 统一驱动校验、序列化裁剪与 OpenAPI，禁手工双写两套类型。
- **安全与优雅停机**：注册 `@fastify/helmet`、`@fastify/cors`（显式 `origin` 白名单，禁在携带凭证时通配 `*`）与限流插件。监听 `SIGTERM`/`SIGINT` 调用 `await fastify.close()`：执行 `preClose` → 按 `forceCloseConnections`（推荐 `'idle'` 关空闲保活连接、放行在途请求）排空连接 → 执行插件 `onClose` 钩子释放 DB/Redis。
- **Pino 日志脱敏**：启用 Pino `redact` 屏蔽 `req.headers.authorization`、`req.headers.cookie`、`body.password`、`*.token` 等敏感路径，并在请求日志中透传 `requestId`（`COM-017`）。

```ts
// ❌ 缺少脱敏、通配 CORS、SIGKILL 式直退
const app = Fastify({ logger: true });
await app.register(cors, { origin: true, credentials: true });

// ✅ Pino redact + 白名单 CORS + Helmet + close 排空
const app = Fastify({
  forceCloseConnections: 'idle',
  logger: {
    redact: ['req.headers.authorization', 'req.headers.cookie', 'body.password', '*.token'],
  },
});
await app.register(helmet);
await app.register(cors, { origin: ['https://app.example.com'], credentials: true });

for (const sig of ['SIGTERM', 'SIGINT'] as const) {
  process.once(sig, async () => {
    try {
      await app.close();
      process.exit(0);
    } catch (err) {
      app.log.error({ err }, 'graceful shutdown failed');
      process.exit(1);
    }
  });
}
```

参考：[Fastify Validation and Serialization](https://fastify.dev/docs/latest/Reference/Validation-and-Serialization/) · [Fastify Logging](https://fastify.dev/docs/latest/Reference/Logging/) · [Fastify Factory](https://fastify.dev/docs/latest/Reference/Factory/) · [@fastify/helmet](https://github.com/fastify/fastify-helmet) · [@fastify/cors](https://github.com/fastify/fastify-cors)。

## 2. NestJS：模块边界、鉴权分层、Pipe 与 Fastify 适配器陷阱

- **模块边界**：按业务域划分 `@Module()`，仅 `exports` 必要的 Service，严禁循环依赖（`common/principles.md`、`backend/typescript/structure.md`）。全局 `ValidationPipe` / `ExceptionFilter` 如需注入 DI 服务（如日志/配置），通过根模块 `APP_PIPE` / `APP_FILTER` token 注册。
- **Guard vs Service 权责（`BE-105`）**：NestJS 中 `Guard` 在中间件之后、拦截器与 `ValidationPipe` **之前**执行，仅用于认证与粗粒度 RBAC；细粒度资源归属校验（ABAC / 防 IDOR）必须在 Service 层结合真实资源记录执行（见 `backend/patterns/authz-security.md`）。
- **`ValidationPipe` 标准配置**：基于 `class-validator` / `class-transformer` 全局启用 `whitelist: true`（剥离未装饰字段）、`forbidNonWhitelisted: true`（含未知字段直接拒）与 `transform: true`（自动转型为 DTO 实例）。注意未加任何校验装饰器的属性会被 `whitelist` 静默剥离，切勿用无装饰器 `interface` 当入参 DTO。
- **`ExceptionFilter` 的 Fastify 适配器陷阱**：使用 `@nestjs/platform-fastify` 时，`host.switchToHttp().getResponse<FastifyReply>()` **没有** Express 的 `.json()` 方法，必须调用 `.status(status).send(payload)`，并按 `common/rules/api-contract.md`「响应信封」固定输出 `code`、`message`、`data: null`、`requestId`（剥离内部堆栈与原始 SQL 错误）。

```ts
// ❌ 沿用 Express 的 .json()，切到 FastifyAdapter 直接 TypeError，且泄露堆栈
res.status(status).json({ statusCode: status, stack: exception.stack });

// ✅ FastifyReply 用 .send() + 统一契约信封（data: null，隐藏堆栈）
@Catch()
export class ApiExceptionFilter implements ExceptionFilter {
  catch(exception: unknown, host: ArgumentsHost) {
    const ctx = host.switchToHttp();
    const reply = ctx.getResponse<FastifyReply>();
    const req = ctx.getRequest<FastifyRequest>();
    const status = exception instanceof HttpException ? exception.getStatus() : 500;
    const rawRequestId = req.headers['x-request-id'];
    const requestId =
      typeof rawRequestId === 'string' && /^[A-Za-z0-9._-]{1,64}$/.test(rawRequestId)
        ? rawRequestId
        : req.id;
    reply.header('x-request-id', requestId).status(status).send({
      code: status * 100 + 1,
      message: status >= 500 ? 'internal server error' : 'request rejected',
      data: null,
      requestId,
    });
  }
}
```

参考：[NestJS Modules](https://docs.nestjs.com/modules) · [NestJS Guards](https://docs.nestjs.com/guards) · [NestJS Validation](https://docs.nestjs.com/techniques/validation) · [NestJS Exception Filters](https://docs.nestjs.com/exception-filters) · [NestJS Fastify Adapter](https://docs.nestjs.com/techniques/performance)。

## 3. Prisma / Drizzle：参数化查询与生产迁移

- **Prisma**：原生 SQL 必须使用带标签模板字面量 `$queryRaw` / `$executeRaw`（自动参数化防注入）；`$queryRawUnsafe` 仅在确实需要动态表/列名且已过严格服务端白名单映射时使用，禁止拼接用户输入。CI/CD 与生产环境仅执行 `prisma migrate deploy`（只应用未执行迁移，不做 drift 校验、不删库、不需要 shadow DB）；严禁在生产跑 `migrate dev` 或 `db push`。
- **Drizzle ORM**：原生表达式使用 `sql` 标签模板（自动将值转占位符、将 schema 对象转表/列名）；严禁把用户输入传入 `sql.raw()`。Schema 变更通过 `drizzle-kit generate`（数据回填用 `--custom`）产出 SQL 文件并审阅锁表风险，生产使用 `drizzle-kit migrate` 或启动前独立 Migrator 作业执行（`BE-108`、`backend/patterns/migration-online-ddl.md`）。

```ts
// ❌ 拼接原始 SQL，存在注入风险
await prisma.$queryRawUnsafe(`SELECT id FROM "User" WHERE email = '${email}'`);
await db.execute(sql.raw(`SELECT id FROM users WHERE email = '${email}'`));

// ✅ 标签模板自动参数化绑定
await prisma.$queryRaw`SELECT id FROM "User" WHERE email = ${email}`;
await db.execute(sql`SELECT id FROM ${users} WHERE ${users.email} = ${email}`);
```

参考：[Prisma Raw Queries](https://www.prisma.io/docs/orm/prisma-client/using-raw-sql/raw-queries) · [Prisma Migrate Workflows](https://www.prisma.io/docs/orm/prisma-migrate/workflows/production-and-development) · [Drizzle SQL](https://orm.drizzle.team/docs/sql) · [Drizzle Kit](https://orm.drizzle.team/docs/kit-overview)。

## 验收与验证

```bash
# 类型检查、代码检查与单元测试（按项目实际 package.json 脚本替换）
npx tsc --noEmit
npm test
# 生产迁移检查（二选一）
npx prisma migrate deploy
npx drizzle-kit migrate
```

测试需至少覆盖：未授权/越权（`401`/`403`/`404`）、未知字段被 `forbidNonWhitelisted` 或 Schema 拒绝（`400`/`422`）、异常信封 `data: null` 且不含堆栈/SQL，以及 `SIGTERM` 下 `close()` 正常排空在途请求。

## 检查清单

- [ ] Fastify 已启用 JSON Schema / TypeBox / Zod 唯一来源校验与响应序列化裁剪
- [ ] 已配置 `@fastify/helmet`、显式 CORS 白名单、Pino `redact` 与 `close()` 优雅停机
- [ ] NestJS `Guard` 仅做认证与粗粒度 RBAC，ABAC/防 IDOR 在 Service 层完成
- [ ] 全局启用 `ValidationPipe({ whitelist: true, forbidNonWhitelisted: true, transform: true })`
- [ ] Fastify 适配器下 `ExceptionFilter` 使用 `.status().send()`，输出统一信封且脱敏
- [ ] Prisma/Drizzle 无拼接原始 SQL，生产迁移走 `migrate deploy` / `drizzle-kit migrate`；符合 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
