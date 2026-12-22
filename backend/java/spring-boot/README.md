# Spring Boot 3 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 1. 配置、暴露面与数据访问

- **关掉隐式懒加载**：开启 `spring.jpa.open-in-view=false`，防止 Controller/序列化层触发隐式 N+1 查询；列表与聚合查询显式使用 Projection / DTO 或 `@EntityGraph`，禁把 JPA Entity 直接作为 API 响应体。
- **收紧 Actuator**：生产仅暴露 `/actuator/health/liveness` 与 `/readiness`（内部指标经内网/鉴权采集），严禁公网敞开 `/env`、`/beans`、`/heapdump`。
- **强类型配置校验**：配置类统一使用 `@ConfigurationProperties` + `@Validated`（构造器绑定），启动期缺失必填项快速失败。

## 2. 异常、事务与并发

- 用 `@RestControllerAdvice` 集中映射业务异常为 `common/rules/api-contract.md` 信封（脱敏内部堆栈）。
- 需要受检异常回滚时配置 `@Transactional(rollbackFor = Exception.class)`。默认代理模式下不要靠同对象自调用开启新事务；从实际调用入口验证边界。
- 提交成功后执行动作可用 `TransactionSynchronizationManager` 注册 `afterCommit`；跨系统可靠投递按 `backend/patterns/outbox-async.md`。
- **JDK 21 虚拟线程注意**：启用虚拟线程时排查长时间持有 `synchronized` 锁执行阻塞 I/O（防载体线程 pinning）及无界线程池假并发打爆数据库连接池（须配合理连接池上限）。

## 3. 迁移与测试

- Schema 变更走 Flyway / Liquibase 版本化迁移（`BE-108`）；关键持久化、事务回滚与锁行为优先用 Testcontainers 实跑目标数据库，不靠 H2 冒充 PostgreSQL/MySQL 语义。

## 检查清单

- [ ] `open-in-view=false` 且 Actuator 敏感端点已关闭
- [ ] 无同对象自调用 `@Transactional` 陷阱，JPA Entity 未直出接口
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
