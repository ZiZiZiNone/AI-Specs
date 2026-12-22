# Python 安全规范（BE-105 / BE-106 / COM-013）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则
1. **严禁反序列化与代码注入**：绝对禁止对不可信输入使用 `pickle.loads`、`yaml.load`（必用 `yaml.safe_load`）、`eval`、`exec`、`subprocess(..., shell=True)`。
2. **密码、令牌与常量时间比对（`BE-106`）**：密码使用 Argon2id（`argon2-cffi`）或 `bcrypt` 哈希；API Token / Refresh Token 落库仅存单向 `sha256` 哈希；签名比对使用 `hmac.compare_digest`。
3. **SQL 参数化与 SSRF 防护**：全部 SQL 使用绑定参数、动态排序走白名单；出向 HTTP（如 `httpx`）必须设置显式超时，并校验解析后 IP（阻断内网与云元数据网段）。
4. **结构化日志脱敏与依赖扫描**：使用 `structlog`（或标准 `logging` 自定义 Filter）输出结构化日志并剥离 `password`、`token`、`authorization` 与完整 PII（`COM-017`）；CI 运行 `bandit` 与 `pip-audit`。
