# backend — 后端工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

后端规范以 `backend/rules/core-principles.md`（`BE-101` 至 `BE-108`）为强制红线，各语言的入口见下表；只在任务涉及框架差异时读框架规范。

## 必读入口与按需加载顺序

1. 先读完根目录必读四件（见 `<SPEC_ROOT>/README.md`「加载策略」）
2. 必读后端核心红线：`backend/rules/core-principles.md`（`BE-101` 至 `BE-108`）
3. 按「现有子目录与技术栈覆盖矩阵」进入对应语言。不要读无关语言。
4. 按场景取用：
   - 决策点：`backend/protocol/decision-trees.md`
   - 读写与生产模式：`backend/patterns/README.md`（列表、幂等写、事务更新、API 协议、鉴权安全、并发锁、缓存、韧性、在线 DDL、可观测、异步 Outbox）
   - 反模式警戒：`backend/anti-patterns/README.md`
   - 拿不准写法时看 `backend/examples/golden/service-slice.md`，或按下表找本语言的验证步骤。
   - 任务模板与自检：`backend/tasks/README.md`、`backend/checklists/self-check.md`、`backend/checklists/detailed-check.md`

## 分层原则（PHP / Go 共用）

（Python / TypeScript / Java / Rust 同理复用下列三层边界；各语言具体目录命名见对应子树 `structure.md`。）

- **入口层（Controller / Handler）**：协议解析、基础格式校验、读取中间件注入的 `Actor` 身份、调用 Service、输出统一信封；不开事务、不含业务规则、不直接调 DAO（`BE-101`）。
- **服务层（Service / Logic）**：承载业务规则、状态机、细粒度资源归属鉴权（`BE-105`）、事务边界编排（`BE-103`）与幂等控制（`BE-104`）；通过接口注入仓储与外部依赖（`BE-102`）。
- **数据层（Repository / DAO）**：专注参数化 SQL/存储访问与模型映射，不承载业务规则，不私自开启跨仓储事务，不执行隐藏重试（`BE-106`）。

## 现有子目录与技术栈覆盖矩阵

未收录对应技术栈时，只用通用规范，不套用其他技术栈的规则。验证业务项目要用本项目的命令；命中必跑，缺工具就标为阻塞。

| 项目使用 | 规范入口 | 框架差异（命中才读） | 验证入口 |
| --- | --- | --- | --- |
| Go | [Go](go/README.md) | [GoFrame](go/goframe/README.md) | [Go 验证](go/test/README.md) |
| PHP | [PHP](php/README.md) | [Laravel](php/laravel/README.md) | [PHP 验证](php/test/README.md) |
| Python | [Python](python/README.md) | [FastAPI](python/fastapi/README.md) | [Python 验证](python/test/README.md) |
| TypeScript / Node.js | [TypeScript / Node.js](typescript/README.md) | [NestJS / Fastify](typescript/nestjs-fastify/README.md) | [TypeScript / Node.js 验证](typescript/test/README.md) |
| Java | [Java](java/README.md) | [Spring Boot](java/spring-boot/README.md) · [Quarkus](java/quarkus/README.md) | [Java 验证](java/test/README.md) |
| Rust | [Rust](rust/README.md) | [Axum](rust/axum/README.md) | [Rust 验证](rust/test/README.md) |
| C# / .NET（单目标 `net10.0` / Debug / 进程内 MSTest） | [C# / .NET](dotnet/README.md) | 不适用 | [业务项目验收](dotnet/README.md#怎样验证) |
| C++（CMake / CTest 窄范围） | [C++](cpp/README.md) | 不适用 | [构建与行为验收](cpp/README.md#怎样确认) |
| C（CMake / CTest 窄范围） | [C](c/README.md) | 不适用 | [行为验收](c/README.md#怎样确认) |
| Kotlin/JVM（直接 JUnit 4 窄范围） | [Kotlin/JVM](kotlin/README.md) | 不适用 | [行为验收](kotlin/README.md#怎样确认) |
| Zig（Linux 单模块内联测试） | [Zig](zig/README.md) | 不适用 | [行为验收](zig/README.md#怎样确认) |
| Dart（Linux 独立 VM 套件） | [Dart](dart/README.md) | 不适用 | [行为验收](dart/README.md#怎样确认) |
| Ruby（Linux 独立 Minitest 窄范围） | [Ruby](ruby/README.md) | 不适用 | [行为验收](ruby/README.md#怎样确认) |
| Swift（Linux SwiftPM / Swift Testing 窄范围） | [Swift](swift/README.md) | 不适用 | [行为验收](swift/README.md#怎样确认) |

全部后端语言与并发模型（Go 协程、PHP 多进程 / Octane、Python asyncio / 多进程、Node.js 事件循环、Java 线程、Rust 异步任务）均须遵循 `BE-107`，不能跳过检查。GraphQL / gRPC / tRPC 暂未单列规范，遵循 `common/` 通用规则及各自 Schema 契约校验。
