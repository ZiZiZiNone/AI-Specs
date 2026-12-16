# Quarkus 框架差异

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

在 Quarkus 项目改接口异常或事务时读这页。行为验收见 `backend/java/error-handling.md` 和 `backend/java/transaction.md`。

- 使用 Quarkus REST 时，可以用 `@ServerExceptionMapper` 把领域异常转为契约要求的响应。不为套用别的框架的注解而增加依赖。
- 使用 Jakarta Transactions 时，按需要为受检异常配置 `jakarta.transaction.Transactional(rollbackOn = ...)`。从实际 CDI 服务入口验证异常是否回滚，不用其他框架的代理规则代替实测。

参考：[Quarkus REST](https://quarkus.io/guides/rest/) · [Quarkus 事务](https://quarkus.io/guides/transaction-guide)。
