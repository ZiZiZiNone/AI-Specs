# Java 安全规范（BE-105 / BE-106 / COM-013）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- **反序列化与 SQL 安全**：严禁使用原生 `ObjectInputStream` 反序列化不可信字节流；MyBatis 严禁 `${}` 拼接用户输入（必用 `#{}`）；排序字段经 `Set.of(...)` 白名单校验；CI 运行 OWASP Dependency-Check。
- **密码、令牌与常量时间比对（`BE-106`）**：密码使用 Spring Security `Argon2PasswordEncoder` 或 `BCryptPasswordEncoder`；API Token / Refresh Token 落库仅存单向 `SHA-256` 哈希；签名比对使用 `MessageDigest.isEqual`。
- **出向 SSRF 与超时**：HTTP 客户端必须显式配置连接/读取超时，并校验解析后 IP（阻断内网与云元数据网段）。
- **结构化日志与 PII 脱敏**：使用 SLF4J + Logback（结构化编码器 + 敏感字段脱敏规则）屏蔽 `password`、`token`、`Authorization` 与完整 PII，日志上下文透传 `requestId`（`COM-017`）。

## 检查清单
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
