# Spring Boot 3 框架差异规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 开启 `spring.jpa.open-in-view=false` 防 View 层隐式懒加载 N+1；关闭生产 `/actuator` 敏感端点仅暴露 `/actuator/health/liveness` 与 `/readiness`；配置类使用 `@ConfigurationProperties` + `@Validated`。

## 异常与事务
- 用 `@RestControllerAdvice` 集中映射业务异常。
- 需要受检异常回滚时配置 `@Transactional(rollbackFor = ...)`。默认代理模式下不要靠同对象自调用开启新事务；从实际调用入口验证边界。
- 提交成功后执行动作可用 Spring 的 `TransactionSynchronizationManager` 注册 `afterCommit`；跨系统可靠投递按通用事务规则。

## 检查清单
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
