# Rust 安全规范（BE-105 / BE-106 / COM-013）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- **内存安全与依赖审计**：业务代码默认 `#![forbid(unsafe_code)]`，确需 `unsafe` 须隔离在独立小模块并写明 `// SAFETY:` 不变量；CI 运行 `cargo audit` 与 `cargo deny`。
- **密码、令牌与常量时间比对（`BE-106`）**：密码使用 `argon2` 或 `bcrypt` crate 哈希；API Token / Refresh Token 落库仅存单向 `SHA-256` 哈希（如 `sha2`）；签名比对使用 `subtle::ConstantTimeEq`。
- **出向 SSRF 与超时**：HTTP 客户端（如 `reqwest`）必须显式配置超时，并在连接解析层拒绝内网与云元数据 IP。
- **结构化日志与 PII 脱敏**：使用 `tracing`（搭配显式字段省略或脱敏包装类型）避免记录 `password`、`token`、`authorization` 与完整 PII，并关联 `request_id`（`COM-017`）。

## 检查清单
- [ ] 生产路径零 `.unwrap()` / `.expect()`，零 `unsafe`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
