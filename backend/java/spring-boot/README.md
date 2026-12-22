# Spring Boot 3/4 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

**版本支持提示（截至 2026-12）**：Spring Boot 3.5 的开源免费支持（OSS）已于 `2026-06-30` 结束；Spring Boot 4.0 的 OSS 支持将于 `2026-12-31` 结束。新建服务推荐直接采用 **Spring Boot 4.x 最新受支持次版本**；本页保留 Spring Boot 3.x 迁移与依赖拆分提示供存量系统参照。

本页仅记录 Spring Boot（附 JDK 24 虚拟线程变更与 Boot 3 → Boot 4 依赖拆分提示）引入的框架差异、生产故障陷阱与验收口径；通用后端红线见 `backend/rules/core-principles.md`（`BE-101` 至 `BE-108`），Java 通用规则见 `backend/java/structure.md`、`backend/java/error-handling.md`、`backend/java/concurrency.md`、`backend/java/transaction.md` 与 `backend/java/testing.md`。

## 1. OSIV、Actuator 暴露面与强类型配置

- **关闭 Open Session in View**：Spring Boot 默认开启 `spring.jpa.open-in-view`（启动日志会告警），使 Hibernate `Session` 与 DB 连接贯穿整个 HTTP 请求至 JSON 序列化结束，极易在 Controller/序列化期触发隐式 N+1 查询并长时间占满连接池。生产必须显式设为 `spring.jpa.open-in-view=false`，列表与聚合查询改用 DTO Projection / `@EntityGraph`，禁把 JPA Entity 直出为响应体（`COM-013`）。
- **收紧 Actuator 端点**：开启 `management.endpoint.health.probes.enabled=true` 后，公网/入口层仅放行 `/actuator/health/liveness`（只检查进程内部状态，禁绑外部 DB/MQ 防止雪崩重启）与 `/actuator/health/readiness`（检查服务是否可接流量）。严禁公网暴露 `/actuator/env`、`/beans`、`/heapdump`、`/mappings`；指标端点走独立管理端口或内网鉴权采集。
- **强类型配置快速失败**：使用 `@ConfigurationProperties`（优先不可变 `record` 构造器绑定）+ `@Validated` 与 Jakarta Bean Validation 约束（`@NotBlank`、`@Min` 等），缺失或非法配置必须在启动期直接失败。

```yaml
spring:
  jpa:
    open-in-view: false
management:
  endpoint:
    health:
      probes:
        enabled: true
  endpoints:
    web:
      exposure:
        include: health
```

```java
@Validated
@ConfigurationProperties(prefix = "app.payment")
public record PaymentProperties(@NotBlank String endpoint, @Positive int timeoutMs) {}
```

参考：[Actuator Endpoints](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html) · [Health & Probes](https://docs.spring.io/spring-boot/reference/actuator/endpoints.html#actuator.endpoints.health) · [Externalized Configuration](https://docs.spring.io/spring-boot/reference/features/external-config.html) · [Common Application Properties](https://docs.spring.io/spring-boot/appendix/application-properties/index.html)。

## 2. 异常处理、`@Transactional` 代理陷阱与提交后钩子

- **统一异常信封**：用 `@RestControllerAdvice` 集中把领域异常与校验异常映射为 `common/rules/api-contract.md`「响应信封」（`data: null`，隐藏堆栈、SQL 与表结构）。
- **受检异常默认不回滚**：`@Transactional` 默认**仅**在 `RuntimeException` 与 `Error` 上回滚，受检异常（如 `IOException` 或自定义 checked 业务异常）不会自动回滚；需要回滚时显式声明 `@Transactional(rollbackFor = Exception.class)`（或精确指定异常类）。
- **同对象自调用失效**：Spring 默认基于 AOP 代理驱动声明式事务。在同一个 Bean 内部通过 `this.innerTx()` 调用标注 `@Transactional` 的方法会绕过代理，`TransactionInterceptor` 不会触发（新事务、隔离级别与回滚规则全部失效）。修复方式：拆分到独立 Bean 经构造器注入跨 Bean 调用；避免为规避自调用引入 AspectJ 编织复杂度。
- **提交后动作与 Outbox**：仅在确实处于活动事务时（先检查 `TransactionSynchronizationManager.isActualTransactionActive()`）注册 `TransactionSynchronization#afterCommit`（或使用 `@TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)`）。但提交后钩子无法抵抗进程崩溃，跨系统不可丢失事件必须走 Transactional Outbox（`backend/patterns/outbox-async.md`）。

```java
// ❌ 同对象自调用绕过 AOP 代理，@Transactional(rollbackFor=...) 完全失效
@Service
public class OrderService {
    public void submit(Cmd cmd) { this.saveWithTx(cmd); }
    @Transactional(rollbackFor = Exception.class)
    public void saveWithTx(Cmd cmd) { /* ... */ }
}

// ✅ 拆分独立 Bean 经代理调用，提交后钩子先判定活动事务
@Service
public class OrderTxService {
    @Transactional(rollbackFor = Exception.class)
    public void saveWithTx(Cmd cmd) {
        orderRepo.save(cmd.toEntity());
        if (TransactionSynchronizationManager.isActualTransactionActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override public void afterCommit() { cacheInvalidator.evict(cmd.orderId()); }
            });
        }
    }
}
```

参考：[Declarative Transaction Management](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative.html) · [Rolling Back a Declarative Transaction](https://docs.spring.io/spring-framework/reference/data-access/transaction/declarative/rolling-back.html) · [TransactionSynchronizationManager Javadoc](https://docs.spring.io/spring-framework/docs/current/javadoc-api/org/springframework/transaction/support/TransactionSynchronizationManager.html)。

## 3. 虚拟线程（JDK 21 vs JDK 24 JEP 491）与连接池上限

- **JDK 21 Pinning 风险**：启用 `spring.threads.virtual.enabled=true` 后，在 JDK 21 下虚拟线程进入 `synchronized` 块/方法并执行阻塞 I/O 或锁等待时，会钉住（pin）底层载体平台线程，高并发下引发吞吐崩塌；须排查热点依赖并优先用 `ReentrantLock` 或升级 JDK。
- **JDK 24+ 演进（JEP 491）**：JDK 24 引入 **JEP 491（Synchronize Virtual Threads without Pinning）**（随 JDK 25 LTS 延续），重新设计 monitor 后，`synchronized` 内阻塞不再钉住载体线程；但 **native/JNI 调用**与部分类加载/静态初始化仍可能产生 pinning，仍需压测验证。
- **连接池成为首要瓶颈**：虚拟线程取消线程数天花板后，海量并发请求会瞬间打爆数据库。必须显式收敛 HikariCP `maximum-pool-size`、`connection-timeout` 与上游超时（`BE-107`）。同时注意：`TransactionSynchronizationManager` 依赖 `ThreadLocal`，在 `@Transactional` 方法内自行派生子虚拟线程时，**事务上下文不会自动传播到子线程**。

参考：[OpenJDK JEP 491](https://openjdk.org/jeps/491) · [HikariCP About Pool Sizing](https://github.com/brettwooldridge/HikariCP/wiki/About-Pool-Sizing)。

## 4. 数据库迁移与 Testcontainers 验收

- **版本化迁移**：Schema 演进走 Flyway 或 Liquibase（`BE-108`、`backend/patterns/migration-online-ddl.md`），禁用生产 `spring.jpa.hibernate.ddl-auto=update`。依赖提示：Spring Boot 3 使用 `flyway-core` / `liquibase-core`（若升级至 Boot 4，需注意模块拆分为独立 starter）。
- **真库集成测试**：关键持久化、锁竞争、唯一约束冲突与事务回滚使用 `spring-boot-testcontainers` + `@ServiceConnection` 拉起真实 PostgreSQL/MySQL 容器运行 Flyway/Liquibase 迁移，禁以 H2 内存库替代目标数据库方言与锁语义。

```java
@SpringBootTest
@Testcontainers
class OrderRepositoryIT {
    @Container
    @ServiceConnection
    static PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:16-alpine");

    @Test
    void rollsBackOnCheckedException() { /* 验证真实 DB 未落库 */ }
}
```

验收命令（按 Maven / Gradle 实际配置执行）：

```bash
./mvnw test verify        # 或 ./gradlew check
# 重点核验：Testcontainers 目标库迁移通过、无 LazyInitializationException、无自调用漏事务
```

参考：[Spring Boot Testcontainers](https://docs.spring.io/spring-boot/reference/testing/testcontainers.html) · [Flyway Documentation](https://docs.red-gate.com/fd/) · [Liquibase Documentation](https://docs.liquibase.com/)。

## 检查清单

- [ ] `spring.jpa.open-in-view=false`，查询采用 DTO Projection / `@EntityGraph`，JPA Entity 未直出接口
- [ ] Actuator 仅暴露必要健康探针（`liveness`/`readiness`），敏感端点已关闭或隔离鉴权
- [ ] 配置类使用 `@ConfigurationProperties` + `@Validated`，启动期缺失项快速失败
- [ ] 无同对象自调用 `@Transactional` 陷阱，受检异常回滚已显式声明 `rollbackFor`
- [ ] 启用虚拟线程时已按实际 JDK 版本（21 vs 24+ JEP 491）排查 pinning，并收敛 HikariCP 上限与超时
- [ ] 迁移与事务/锁行为已在 Testcontainers 真库验证；符合 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
