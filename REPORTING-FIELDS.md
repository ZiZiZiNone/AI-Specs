# 报告字段

提交 JSON。下表字段均必填；`spec_ref` 可以是 `null`。

| 字段 | 类型 | 填什么 |
|---|---|---|
| `schema_version` | 数字 | 固定为 `1`。 |
| `submission_id` | 字符串 | 同一次报告的唯一编号，建议使用 UUID。重试不改。 |
| `spec_commit` | 字符串 | 本次读取的 AI-Specs 完整 Git 提交 SHA。 |
| `spec_ref` | 字符串或 `null` | 规则的文件和小节；缺少规则时填 `null`。 |
| `task` | 字符串 | 要完成的开发任务，不写业务标识。 |
| `expected` | 字符串 | 原本应出现的结果。 |
| `actual` | 字符串 | 实际出现的结果。 |
| `evidence` | 字符串 | 删去敏感信息的最小复现步骤或检查摘要。 |

提交步骤见[如何提交规范问题](REPORTING.md)。
