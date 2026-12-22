# Java 17/21+ 后端工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

先读 Java 通用规则，只打开和本次改动相关的主题。用 Spring Boot（推荐 4.x 受支持次版本；3.5 OSS 已于 `2026-06-30` 结束，下文保留 3.x 迁移差异）或 Quarkus 时，再读下方对应的框架页；不用某个框架就不要加载它的规则。通用后端条款见 `backend/rules/core-principles.md`（`BE-101` 至 `BE-108`）。

## 目录索引
- `backend/java/structure.md`：包结构与构造器注入
- `backend/java/style.md`：`record` DTO、不可变集合与复杂度红线
- `backend/java/error-handling.md`：业务错误如何变成稳定的接口响应
- `backend/java/concurrency.md`：虚拟线程防 Pinning、线程池有界队列与数据库锁
- `backend/java/security.md`：不可信输入、参数化查询与依赖检查
- `backend/java/transaction.md`：成功提交、失败回滚、提交后才通知
- `backend/java/testing.md`：纯 JUnit 单测与 Testcontainers 集成测试
- `backend/java/spring-boot/README.md`：只在使用 Spring Boot（3.x 维护迁移 / 4.x 新建）时读
- `backend/java/quarkus/README.md`：只在使用 Quarkus 时读
- `backend/java/test/`：零依赖可运行 Java 17+ 参考切片（`javac` + `java`）
