# TypeScript 后端安全规范（BE-105 / BE-106 / COM-013）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- **注入与运行时安全**：防原型污染（拒绝 `__proto__`/`constructor`/`prototype` 键，使用 `Object.create(null)` 或 `Map`）；防 ReDoS 正则回溯；禁止 `eval`/`new Function`；CI 运行 `npm audit --audit-level=high`。
- **密码、令牌与常量时间比对（`BE-106`）**：密码使用 Argon2id（`argon2`）或 `bcrypt`（或 `node:crypto` `scrypt`）哈希；API Token / Refresh Token 落库仅存单向 `sha256` 哈希；签名比对使用 `crypto.timingSafeEqual`。
- **出向 SSRF 与超时**：出向请求显式设置 `AbortSignal.timeout()`，并校验主机解析 IP（阻断内网与云元数据网段）。
- **结构化日志与 PII 脱敏**：使用 Pino（配置 `redact` 屏蔽 `authorization`、`cookie`、`password`、`*.token` 与完整 PII）输出结构化日志并挂载 `requestId`（`COM-017`）。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
