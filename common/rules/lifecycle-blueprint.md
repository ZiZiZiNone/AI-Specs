# 全链路产品开发总纲（从 0 到工业级）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本页是**成熟度裁剪与按需路由总纲**：把「0→1 验证 → 1→10 商业 → 10→100 工业级」与现代全链路闭环串成索引，不复制各子规范正文。日常任务只按命中阶段跳读目标文件，禁全量通读。

## 1. 成熟度三阶（拒绝早熟重装，也拒绝爆单草台）

| 阶段（典型信号） | 核心目标 | 必须守住（最小可验收基线） | 暂缓项（无消费点不预建） | 升阶触发信号 |
|---|---|---|---|---|
| **0→1 验证期**（原型 / MVP，1–3 人） | 证明需求存在、核心闭环跑通 | `COM-013` 安全底线、入口校验、核心纯逻辑单测、Git 分支保护 + 基础 CI、报错告警与一键回滚 | 自建 K8s、微服务拆分、Service Mesh、多地域双活、IDP 平台 | 出现持续付费/留存客户，故障已直接影响收入或口碑 |
| **1→10 商业期**（多团队并行迭代） | 稳定交付、可观测、可灰度、可度量 | Design Tokens、不可变容器构建 + IaC、Feature Flag + 灰度发布、SLO 告警、SBOM、埋点契约与 A/B 护栏 | 跨洲主动多活、自研底层调度/服务网格 | 合规审计硬要求、跨区域低延迟、单仓或单集群成为真实瓶颈 |
| **10→100 工业级**（高并发 / 强合规） | 容灾、可审计、自助化协作 | GitOps 声明式交付、多可用区容灾演练、SLSA 构建溯源与制品签名、IDP 自助环境、周期性退场清账 | 无证据支撑的过度抽象 | — |

衡量交付健康度优先参考 [DORA Four Keys](https://dora.dev/)（部署频率 DF、变更前置时间 LTC、变更失败率 CFR、服务恢复时间 TTRS）作为**系统级**改进信号；吞吐与稳定性互补，严禁拆作个人 KPI 考核。

## 2. 现代 7 步闭环路由（含 AI 原生附轨）

| 阶段 | ❌ 旧模式与实战失败原因 | ✅ 现代基线 | 按需读取（唯一权威入口） | 出口验收物 |
|---|---|---|---|---|
| **1. 定需求与契约** | 百页 Word 瀑布流；缺非目标导致返工与猜测 | 双轨发现、产品铁三角、Spec 契约 + 轻量 ADR | `common/rules/product-and-analytics.md`、`common/protocol/requirement-completeness.md` | 验收判据、Explicit Non-Goals、ADR |
| **2. 设计与组件** | 静态切图肉眼对齐；漏加载/空/错/禁用态 | 组件化设计系统 + 三层 Design Tokens + 无障碍矩阵 | `frontend/rules/design-system.md`、`frontend/rules/accessibility.md`、`frontend/rules/ui-states.md` | 状态矩阵与键盘/语义可达 |
| **3. 架构与编码** | 大泥球或盲拆微服务；契约失配 | 模块化单体 + 单向依赖 + 统一 API 契约 | `common/principles.md`、`common/rules/api-contract.md`、`frontend/README.md`、`backend/README.md` | 边界检查通过、纯逻辑脱离宿主可测 |
| **4. 质量左移** | 开发完丢表格手点；上线才发现回滚损坏 | 单元/集成/契约/关键 E2E + CI 自动门禁 | `common/rules/test.md`、`common/protocol/final-gate.md`、`common/rules/compatibility.md` | 实跑命令与退出码记录 |
| **5. 交付与发布** | 周五停机手动传包； staging/prod 产物不一致 | 不可变构建 + IaC/GitOps + Feature Flag + 自动止损 | `common/rules/delivery-and-ops.md` | 可复现制品摘要与回滚演练记录 |
| **6. 观测、安全与 SRE** | 用户投诉才翻日志；CPU 告警误报风暴 | OpenTelemetry、SLO 多窗口燃烧率告警、零信任安全 | `common/rules/observability.md`、`common/rules/security.md`、`backend/patterns/observability.md` | 脱敏日志链路、SLO 与无指责复盘 |
| **7. 数据与进化** | 上线即完工；拍脑袋改版、僵尸功能堆积 | Event Taxonomy Schema、A/B 护栏与 SRM、定期退场 | `common/rules/product-and-analytics.md` | Schema 校验、SRM 检查与退场计划 |
| **附轨：AI 原生能力** | 硬编码 prompt 赌不幻觉；RAG 先全库召回再防泄露 | 模型网关、Prompt 版本化、权限预过滤、Eval 回归与 HITL | `common/rules/ai-app-engineering.md`、`common/rules/ai-safety.md` | 黄金评测集基线对比与预算上限 |

## 3. 架构演进四条铁律

### 3.1 模块化单体优先（Monolith First）

- **实战失败模式**：新系统过早拆微服务，把进程内函数调用变成分布式超时、部分失败与多仓发版协调（所谓的“微服务溢价”）；另一极端是无边界“大泥球”单体，跨模块直连私有表，后期完全拆不动。参考 [Monolith First](https://martinfowler.com/bliki/MonolithFirst)。
- **硬约束**：新业务默认按**模块化单体**起步——单一部署单元，内部按业务域划分边界，跨模块只经公开接口/DTO 或领域事件（可靠投递见 `backend/patterns/outbox-async.md`）通信，严禁直读对方私有仓储或跨模块 `JOIN` 私有表。

```text
# ❌ 大泥球耦合：orders 直接依赖 billing 内部实现与私有表
orders/service.ts -> imports billing/internal/invoiceRepo.ts
SQL: SELECT * FROM orders JOIN billing_invoices ON ...

# ✅ 模块化单体边界：只消费对方公开契约与异步事件
orders/service.ts -> imports billing/contracts/BillingPort (接口/DTO)
events: orders 发布 order.paid -> billing 订阅并更新自家账单表
```

- **拆分证据判据**：仅当出现真实消费点（独立扩缩容瓶颈、强故障隔离、显著不同的发布节奏，或单仓协作已反复阻断交付）时，才沿稳定边界留 1 页 ADR 后拆分；存量遗留系统改造优先走 [Strangler Fig Application](https://martinfowler.com/bliki/StranglerFigApplication) 边缘拦截渐进迁移，禁无保护“大爆炸重写”。
- **验收方式**：启用依赖边界检查（如 import 规则或架构单测），确认跨模块 `internal/` 零引用；每次拆服务可指认对应 ADR 与量化瓶颈证据。

### 3.2 多租户隔离默认严格

- **实战失败模式**：只在控制器校验一次 `tenantId`、却把租户条件漏在缓存键、对象存储前缀、异步队列任务或向量检索过滤中，直接引发跨租户越权泄露（鉴权三层权责见 `BE-105` 与 `backend/patterns/authz-security.md`）。
- **隔离模型选型**：

| 模型 | 适用场景 | 权衡 |
|---|---|---|
| 行级 `tenant_id`（共享表） | 大多数 B2B SaaS、0→1 与 1→10 | 成本最低、迁移快；必须强制中间件/Repository/RLS 默认带租户条件 |
| 独立 Schema | 中等租户数、需按租户备份/隔离迁移 | 隔离更强；连接池与 Schema 迁移扇出成本上升 |
| 独立数据库 | 强合规大客户、物理隔离/数据驻留要求 | 隔离最强；运维与成本最高，仅按合同触发 |

```text
# ❌ 租户边界依赖前端参数且缓存/存储漏隔离
cache.get("order:" + orderId)
storage.put("invoices/" + orderId + ".pdf")
SELECT * FROM orders WHERE id = $1

# ✅ 租户边界取自已认证上下文并贯通全存储层
cache.get("t:" + actor.tenantId + ":order:" + orderId)
storage.put("tenants/" + actor.tenantId + "/invoices/" + orderId + ".pdf")
SELECT * FROM orders WHERE tenant_id = $1 AND id = $2
```

- **验收方式**：必写越权反向集成测试——租户 A 凭据访问租户 B 的 DB 记录、缓存键、对象路径与异步查询，必须统一被拒（返回 `404` 或 `403`）。

### 3.3 反腐层（ACL）隔离外部系统

- **实战失败模式**：把第三方支付、物流、ERP 或遗留 API 的字段名、状态码、枚举值直接渗透到领域模型和前端视图里；三方升级一次字段或换供应商，全仓库联动炸裂。
- **硬约束**：在适配层 `adapters/<vendor>/` 内完成外部模型 ↔ 内部领域模型翻译、错误码归一化与超时熔断（弹性模式见 `backend/patterns/resilience.md`）；核心领域层禁止导入第三方 SDK 类型。

```text
# ❌ 外部契约渗透进核心业务
domain/order.ts -> imports StripePaymentIntent, 直接判断 status === "requires_capture"

# ✅ 经反腐层翻译为稳定内部语义
adapters/stripe/paymentAdapter.ts -> 将 Stripe 状态映射为内部 PaymentStatus.Authorized
domain/order.ts -> 仅依赖 PaymentGateway 接口与内部领域枚举
```

- **验收方式**：在核心领域目录检索三方 SDK 包名结果为零；模拟三方字段重命名/新错误码时，改动范围收敛于对应 `adapters/<vendor>/` 及适配单测。

### 3.4 演进纪律与反腐化

- **兼容与抽象克制**：破坏性演进必须走 `common/rules/compatibility.md`「1. Expand-Contract（先扩后缩）双阶段策略」；公共抽象遵守 `common/rules/reusability.md`「抽象决策」，不为想象中的未来预造层（`common/protocol/task-boundary.md`「消费者判据（四问）」）。
- **持续清账**：功能下线、临时开关与废弃接口按 `common/rules/product-and-analytics.md` 有序退场并按 `FE-005` 删净，保持架构随业务简化而非单向膨胀。

## 4. 权威参考

- DORA 软件交付指标（Four Keys）：https://dora.dev/
- Monolith First（Martin Fowler）：https://martinfowler.com/bliki/MonolithFirst
- Strangler Fig Application（Martin Fowler）：https://martinfowler.com/bliki/StranglerFigApplication

## 检查清单

- [ ] 已声明项目当前成熟度阶段（0→1 / 1→10 / 10→100），暂缓项未提前重装
- [ ] 新系统默认模块化单体起步，跨模块无 `internal/` 或私有表直连
- [ ] 任何微服务拆分均留有量化瓶颈依据与 1 页 ADR
- [ ] 多租户边界取自认证上下文，且已贯通 DB、缓存、对象存储、异步任务与向量检索并经反向越权测试
- [ ] 第三方对接均经反腐层翻译，核心领域层零三方 SDK 依赖
- [ ] 命中的阶段规范已按需读取，交付前已过 `common/protocol/final-gate.md`
