# 产品发现、Spec 契约与数据实验规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本文件衔接 `common/protocol/task-analysis.md` 与 `common/protocol/requirement-completeness.md`「阻塞项与非阻塞项判定」，补齐「怎么验证值得做」「关键架构取舍怎么留痕」「上线后怎么靠因果证据进化与做减法」闭环，不重复 `common/rules/observability.md` 与 `common/rules/api-contract.md` 正文。

## 1. 双轨产品发现与小步验证

- **实战失败模式**：未验证痛点就闭关按重型流程开发数月；需求文档写死后“扔过墙”给设计和研发；打着 MVP 旗号跳过鉴权、输入校验与可测边界。
- **核心约束**：
  - **发现与交付并行**：高不确定方向先走低成本验证轨（访谈、可点击原型、假门测试、内部试用），有真实行为证据后再切入正式交付轨。
  - **产品铁三角协同**：重要需求由产品（价值与范围）、设计（体验与无障碍）、工程（可行性、故障模式与成本）同步对齐。
  - **MVP 只砍功能，不砍底座**：最小化的是功能范围，而非 `COM-013` 安全红线、输入校验与可测试边界（`common/principles.md`）。
- **验收方式**：进入交付轨前，存在一句可证伪的价值假设、目标人群与放弃/继续判据。

## 2. Spec-Driven 验收契约与轻量 ADR（MADR）

- **实战失败模式**：需求只写愿景口号、缺少 Explicit Non-Goals 与可验证判据，迫使研发或 AI 靠猜测补全（违反 `COM-007`）；重大选型只留在聊天记录里，半年后无人知道当时的约束与何时该推翻重评。
- **轻量 Spec 契约模板**（复杂需求、跨端契约或 AI 协同开发前固化）：

```markdown
## Spec: <功能名>
- **目标用户与问题**：<谁在什么场景下遇到什么阻塞>
- **成功指标**：<可量化主指标与基线，非“提升体验”>
- **非目标（Explicit Non-Goals）**：<本期明确不做的事项，防止范围外扩>
- **契约与边界**：<引用的接口契约/数据模型，遵守 common/rules/api-contract.md 与 compatibility.md>
- **可自动验收判据**：Given <前置> / When <动作> / Then <可断言结果与异常表现>
- **上线护栏与回退**：<Feature Flag、告警阈值、回滚条件>
```

- **轻量 ADR（架构决策记录）**：采用 [MADR](https://adr.github.io/) 结构（官方仓库：[adr/madr](https://github.com/adr/madr)），随代码库版本化管理（如 `docs/adr/NNNN-short-title.md`）。需要留 ADR 的场景：数据库/存储选型、单体 vs 拆分、认证/租户模型、跨端架构、关键三方供应商替换；局部函数重命名或无取舍细节无需写 ADR（`COM-012`）。

```markdown
# <NNNN> <决策短标题>
- Status: proposed | accepted | rejected | superseded by <MMMM>
- Date: YYYY-MM-DD

## Context and Problem Statement
<当前约束、痛点与必须现在做决定的原因>

## Decision Drivers
- <驱动因素 1：如合规、延迟预算、团队技能、迁移成本>

## Considered Options
1. <方案 A（含“保持现状”）>
2. <方案 B>

## Decision Outcome
选定 **<方案 X>**，依据：<同输入/同成功标准下的对比结论，见 common/rules/reusability.md「选用当前受支持的成熟方案」>。

### Consequences
- 正面：<收益>
- 代价与风险：<引入的维护成本或限制>

### Revisit Trigger（重评触发条件）
<具体指标或事件，例如：单库写入持续超过 X 或出现合规独立驻留要求时重评>
```

- **验收方式**：重大选型均可在代码仓内检索到对应 ADR；决策演进通过新增 ADR 并标记旧 ADR 为 `superseded`，不静默覆盖历史依据。

## 3. 事件埋点契约（Event Taxonomy）

脱敏与 PII 红线以 `common/rules/observability.md`「3. PII 与凭证强制脱敏（红线）」为准，此处定义分析事件契约。

- **实战失败模式**：代码里自由拼字符串（`clickBtn`、`orderSubmit`、`OrderSubmitted` 并存）；同名字段类型混杂（金额一会儿元字符串、一会儿分整数）；无幂等键导致重复上报虚增转化；把明文邮箱/手机号/完整 URL Token 塞进第三方分析平台。
- **命名与语义规则**：
  - 统一采用小写 `snake_case` 的 `<object>_<action>` 命名（如 `checkout_submitted`）；事件信封顶层字段用 `camelCase`（如 `eventName`、`eventId`、`schemaVersion`、`occurredAt`、`amountMinor`），导出为 OpenTelemetry 属性时按 [OpenTelemetry Semantic Conventions](https://opentelemetry.io/docs/specs/otel/semantic-conventions/) 使用 `snake_case`（如 `gen_ai.operation.name`），映射层显式转换。
  - 埋点表纳入 Git 版本管理并使用 [JSON Schema](https://json-schema.org/specification)（draft `2020-12`）强校验。
  - 强制携带 `eventId`（去重）、`schemaVersion`（兼容演进）、`occurredAt`（ISO-8601 UTC）；单币种内部业务字段沿用 `common/rules/naming.md` 的 `*Cents` 约定，多币种分析事件或跨币种结算使用最小货币整数单位 `amountMinor` + ISO-4217 `currency`（避免将非“分”币种误标为 `Cents`）；禁止写入任何明文 PII、凭证或自由输入原文。
  - 涉及跨站点跟踪或个性化画像时，必须先过目标法域的知情同意门禁与退出机制；未授权前仅采集必要匿名运行状态。

```json
// ❌ 反例：自由命名、字符串金额、混入 PII、无去重与版本
{
  "event": "BuySuccess",
  "price": "19.90",
  "phone": "13800138000",
  "rawRemark": "请放在门口密码1234"
}

// ✅ 正例：符合 JSON Schema 契约的强类型事件定义（配合 producer 校验）
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["eventName", "eventId", "schemaVersion", "occurredAt", "amountMinor", "currency"],
  "additionalProperties": false,
  "properties": {
    "eventName": { "const": "checkout_submitted" },
    "eventId": { "type": "string", "minLength": 16 },
    "schemaVersion": { "type": "integer", "minimum": 1 },
    "occurredAt": { "type": "string", "format": "date-time" },
    "amountMinor": { "type": "integer", "minimum": 0 },
    "currency": { "type": "string", "pattern": "^[A-Z]{3}$" },
    "experimentKey": { "type": "string" },
    "variant": { "type": "string" }
  }
}
```

- **验收方式**：CI 中用 Schema 校验埋点样本/契约文件，拒绝 `additionalProperties` 偷塞未知字段；禁用字段扫描确认无 `phone`/`email`/`idCard`/`token`/`password` 等敏感键进入分析链路。

## 4. A/B 实验、护栏指标与 SRM 排查

- **实战失败模式**：
  - **偷看效应（Peeking）**：每天看一次显著性、刚过 `p < 0.05` 就提前关实验，假阳性率飙升。
  - **客户端闪烁与幸存者偏差**：渲染后 `Math.random()` 随机切变体，只统计点击而不记录曝光（Exposure）。
  - **无护栏发布**：主指标微涨却没盯崩溃率、P95 延迟或退单率。
  - **忽略 SRM（样本比例失衡）**：配置 50/50 实际跑出 48.7/51.3，却照常宣布“实验胜出”。
- **实验登记契约**（启动前锁定，禁中途修改口径）：

| 必填项 | 说明 |
|---|---|
| 假设与主指标（OEC） | 改动预期改善哪个唯一核心指标（避免多重检验挑最好看的宣布） |
| 最小可检测效应（MDE）与周期 | 预先估算样本量与固定运行周期（至少覆盖完整周循环） |
| 护栏指标（Guardrails） | 崩溃率、P95 延迟、错误率、投诉/退款率；任一恶化立即止损 |
| 确定性分流单元与盐值 | 基于 `userId` / 匿名设备 ID + 实验盐值在服务端或首屏前稳定哈希分流 |
| 曝光口径 | 记录实际触达分流分支的 `experiment_exposed`（含对照组镜像曝光） |

```ts
// ❌ 反例：渲染后随机分配 + 无盐值 + 仅在点击时上报
const variant = Math.random() < 0.5 ? "treatment" : "control";

// ✅ 正例：确定性哈希分流 + 首屏前/服务端决策 + 立即记录变体曝光
const variant = assignBucket({ unitId: user.id, experimentKey: "checkout_v2", salt: exp.salt });
analytics.trackExposure({ experimentKey: "checkout_v2", variant, unitId: user.id });
```

- **SRM（Sample Ratio Mismatch）硬门禁**：依据实验科学经典研究 *Diagnosing Sample Ratio Mismatch in Online Controlled Experiments: A Taxonomy and Rules of Thumb for Practitioners*（Microsoft ExP 等）：
  - 用卡方拟合优度检验（Chi-Square goodness-of-fit）比较实际与预期分流比例；因多实验持续监测，建议采用更严格阈值（如 `p < 0.001`）。
  - **铁律：一旦检出 SRM，立刻停止解读所有业务指标**，严禁“差不多先上线”。按四阶段排查：
    1. **Assignment（分流）**：哈希函数、盐值、缓存/Cookie 重置或跨端 ID 同步异常；
    2. **Execution（执行）**：实验组 JS 报错、崩溃或加载更慢导致用户在打曝光前跳出；
    3. **Log Processing（日志清洗）**：丢包、ETL 关联丢失或反作弊把某一组误判为机器人过滤；
    4. **Analysis（分析口径）**：触发过滤条件错误或缺少对照组镜像（counterfactual）记录。
  - **快速定位法**：先查**未触发（untriggered）总体**——若总体无 SRM 而仅触发子集有 SRM，根因通常在触发条件与对照组记录失真，而非底层分流器。
- **验收方式**：平台通过 A/A 测试校准假阳性率；每份实验结论必须附预期/实际流量比、SRM 检验 `p` 值、主指标置信区间与护栏指标变化。

## 5. 持续做减法（功能退场协议）

长期零消费或已被替代的功能是安全与认知负债。按五步退场，不搞“悄无声息硬删”：

| 步骤 | 动作 | 验收判据 |
|---|---|---|
| **1. 证据盘点** | 拉取近周期真实调用/曝光、成本与替代方案 | 明确无活跃关键客户或已有平滑替代 |
| **2. 公告与迁移** | 通知受影响方，提供替代入口与停用日期 | 迁移窗口期留痕 |
| **3. 停写归档** | 关闭新写入/新建入口，必要历史数据只读保留或导出 | 新流量为零，归档可查 |
| **4. 开关观察** | 经 Feature Flag 摘流观察一个完整业务周期 | 监控无异常 404/投诉/报错回潮 |
| **5. 物理删净** | 按 `FE-005` 删净代码、路由、Flag 与过期文档；不可逆删表走 `common/rules/compatibility.md` | 全仓检索零残留引用，构建测试通过 |

## 6. 权威参考

- MADR（Markdown Architectural Decision Records）：https://adr.github.io/ · https://github.com/adr/madr
- OpenTelemetry Semantic Conventions：https://opentelemetry.io/docs/specs/otel/semantic-conventions/
- JSON Schema Specification：https://json-schema.org/specification
- SRM 诊断研究（论文）：*Diagnosing Sample Ratio Mismatch in Online Controlled Experiments: A Taxonomy and Rules of Thumb for Practitioners*（Microsoft ExP 等）

## 检查清单

- [ ] 高不确定需求已完成低成本发现验证，MVP 仅裁剪功能而未牺牲安全与可测底座
- [ ] 复杂需求已写 Spec 契约（含 Explicit Non-Goals 与可断言 Given/When/Then 判据）
- [ ] 重大架构取舍已按 MADR 留存 ADR，包含候选对比与量化 Revisit Trigger
- [ ] 埋点事件遵循 `<object>_<action>` 与 JSON Schema 强校验，零明文 PII 且满足知情同意门禁
- [ ] A/B 实验已预锁定主指标/周期/护栏、采用确定性分流并记录曝光，结论前已过 SRM 检验
- [ ] 淘汰功能与过期实验开关已排期执行五步退场并按 `FE-005` 删净
