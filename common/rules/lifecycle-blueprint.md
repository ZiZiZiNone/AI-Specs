# 全链路产品开发总纲（从 0 到工业级）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本页是**思想体系与按需路由总图**：把「0→1 验证 → 1→10 商业 → 10→100 工业级」与现代全链路 7 步闭环串成一条线，不复制各子规范正文。日常任务只按命中阶段跳读对应文件，禁全量通读。

## 1. 成熟度三阶（拒绝早熟重装，也拒绝爆单草台）

| 阶段 | 核心目标 | 必须守住 | 暂缓项（无真实消费点不预建） |
|---|---|---|---|
| **0→1 验证期**（原型 / MVP） | 证明有人要、核心闭环跑通 | `COM-013` 安全底线、基础输入校验、核心单测、Git 保护、报错监控 | K8s、微服务拆分、多云双活、内部开发者平台 |
| **1→10 商业期** | 长期可用、能收钱、可迭代 | 设计令牌、CI 自动化安检、容器/IaC、Feature Flag + 灰度、SLO、埋点与 A/B | Service Mesh、跨洲主动多活 |
| **10→100 工业级** | 高并发、容灾、多人长期接手 | GitOps、多可用区容灾演练、IDP 自助环境、供应链 SBOM/签名、严格合规审计 | — |

## 2. 现代 7 步闭环路由（新旧体系对照）

| 阶段 | ❌ 淘汰旧体系 | ✅ 现代成熟体系 | 按需读取 |
|---|---|---|---|
| **1. 定需求与契约** | 百页 Word + 半年瀑布流 | 双轨敏捷、铁三角对齐、Spec-Driven + 轻量 ADR | `common/rules/product-and-analytics.md`、`common/protocol/requirement-completeness.md` |
| **2. 设计与组件** | 静态切图 + 肉眼对齐 | 组件化设计系统 + 三层 Design Tokens + 无障碍状态矩阵 | `frontend/rules/design-system.md`、`frontend/rules/accessibility.md` |
| **3. 架构与编码** | 乱炖或盲拆微服务、手敲样板 | 模块化单体起步 + 严格类型 + AI 协同工程（人定契约与审查） | `common/principles.md`、`frontend/README.md`、`backend/README.md` |
| **4. 质量左移** | 开发完丢 Excel 手点 | 单元/集成/契约/关键 E2E 自动门禁 + CI 拦合入 | `common/rules/test.md`、`common/protocol/final-gate.md` |
| **5. 交付与发布** | 周五停机手动传包 | 不可变构建 + IaC/GitOps + Feature Flag + 金丝雀 1 秒回滚 | `common/rules/delivery-and-ops.md` |
| **6. 观测、安全与 SRE** | 用户骂上门才翻日志 | OpenTelemetry（日志/指标/链路）、SLO 错误预算、零信任 DevSecOps | `common/rules/observability.md`、`common/rules/security.md`、`backend/patterns/observability.md` |
| **7. 数据与进化** | 上线即完工、靠拍脑袋改 | Event Taxonomy 埋点、A/B 实验护栏、功能退场做减法 | `common/rules/product-and-analytics.md` |
| **附加：AI 原生能力** | 硬编码 prompt 赌不胡说 | 模型网关、Prompt 版本化、RAG 权限预过滤、Eval 回归与 HITL | `common/rules/ai-app-engineering.md`、`common/rules/ai-safety.md` |

## 3. 架构演进四条铁律

- **模块化单体优先**：新业务默认按**模块化单体**起步——单一部署单元，内部按业务域严格划定目录与接口边界（`common/principles.md`），跨模块禁直接读对方私有表或内部实现。
- **按证据拆分微服务**：仅当出现真实消费点（独立扩缩容瓶颈、强故障隔离、显著不同的发布节奏，或团队规模导致单仓协作失稳）时，再沿稳定业务边界拆出服务，严禁为“显得工业级”提前拆分。
- **多租户隔离默认严格**：SaaS/平台系统按合规与成本选行级 `tenant_id`、独立 Schema 或独立库；所有数据库查询、缓存键、对象存储路径与向量检索必须显式带租户边界（`BE-105`），禁靠前端传参或事后过滤兜底。
- **反腐层（ACL）隔离外部系统**：对接第三方支付、物流、ERP 或遗留接口时，在适配层把外部字段与错误语义翻译为内部领域模型，防止外部契约变动污染核心业务。

## 检查清单

- [ ] 已声明项目当前处于 0→1、1→10 还是 10→100，并按表裁剪重装备
- [ ] 新系统默认模块化单体起步，拆分决定留有 1 页 ADR 依据
- [ ] 多租户与外部对接均具备显式隔离边界与反腐层
- [ ] 命中的阶段文档已按需读取，交付前已过 `common/protocol/final-gate.md`
