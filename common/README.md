# common — 通用工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本目录存放**端无关、语言无关、框架无关**的通用工程宪法、原则、规则与协作协议。
前端专属规范进 `frontend/`，后端专属规范进 `backend/`；凡涉及具体语言/框架语法的细则，一律下沉到对应端或语言子树。

## 必读四件对齐说明

任何任务开工前按序读完的四件是：
1. `<SPEC_ROOT>/README.md`
2. `common/rules/constitution.md`
3. `common/principles.md`
4. `common/protocol/task-boundary.md`

本文件（`common/README.md`）是目录导航索引，不属于必读四件，按需查阅即可。启用 Hooks 时，适配器会在核心必读 4 件之外额外注入基础协作 **4 件**（`common/protocol/task-analysis.md`、`common/rules/communication.md`、`common/protocol/final-gate.md`、`common/rules/command-shell.md`，合计 8 件 `BASE_RULES`）。

## 目录索引

### 核心总纲
- `common/principles.md`：极致解耦总纲与四条通用原则（薄入口、模块解耦、逻辑解耦、单向依赖）

### 通用规则（`common/rules/`）
- `common/rules/communication.md`：许愿式编程（COM-019：用户给目标，AI 负责落地、报进度、给可操作的交付）
- `common/rules/constitution.md`：宪法条款（`COM-007` 至 `COM-020`）与引用验伪细则
- `common/rules/api-contract.md`：前后端接口契约（REST、信封、状态码矩阵、分页、幂等、版本化）
- `common/rules/security.md`：通用安全基线（鉴权默认拒绝、输入校验、密钥治理、防越权）
- `common/rules/observability.md`：可观测性与隐私脱敏（结构化日志、`requestId`/`traceId`、PII 脱敏）
- `common/rules/ai-safety.md`：AI 辅助开发防线（防 API/依赖幻觉、供应链核验、防提示词注入）
- `common/rules/ai-app-engineering.md`：AI 原生应用与智能体工程（模型网关、Prompt 版本化、RAG 权限与引证、Eval 回归门禁、HITL 安全）
- `common/rules/ai-execution-discipline.md`：AI 执行纪律与反 72+5 宗罪（SIN-01~SIN-77）不可绕过红线（COM-020：6 条硬不变量 × 72 宗罪 + 实战新增 5 条，根治偷懒、假完成、噪音墙/黑话、半截停工挤牙膏、防御性甩锅、复杂化、造轮子与老旧伪方法论）
- `common/rules/lifecycle-blueprint.md`：全链路产品开发总纲（0→1→10→100 成熟度裁剪、7 步现代闭环、模块化单体、多租户与 ACL）
- `common/rules/product-and-analytics.md`：产品发现、Spec-Driven 验收契约、ADR、Event Taxonomy 埋点与 A/B 实验规范
- `common/rules/delivery-and-ops.md`：现代交付与平台运维（CI/CD、容器/IaC、GitOps、Feature Flag/灰度发布、1 秒回滚、SBOM、SLO/错误预算）
- `common/rules/command-shell.md`：命令 Shell 精简核心与 Windows/管道/机器输出约定
- `common/rules/command-shell-reference.md`：命令 Shell 复杂脚本与批处理细则详册（按需查阅）
- `common/rules/compatibility.md`：向后兼容与数据演进（Expand-Contract、滚动发布兼容、回滚预案）
- `common/rules/test.md`：跨语言行为测试原则、边界/互逆断言与 Mock 标注纪律
- `common/rules/naming.md`：跨语言语义命名原则与单位/时间/金额后缀约定
- `common/rules/business-rule.md`：业务规则建模边界（展示格式化 vs 领域规则、状态机、金额精度）
- `common/rules/comment.md`：契约注释 vs 实现注释、`TODO` 追踪格式与禁留死代码
- `common/rules/performance.md`：性能优化基线测量要求与通用性能红线
- `common/rules/refactor.md`：安全重构协议（特征测试前置、提交隔离、并行演进）
- `common/rules/reusability.md`：现役方案选型、成熟实现复用、根因修复与抽象时机
- `common/rules/readme.md`：业务项目根 `README.md` 必载项与禁令

### 协作协议（`common/protocol/`）
- `common/protocol/task-boundary.md`：任务授权面（只读 / 定向写 / 开放写）与消费者判据
- `common/protocol/task-analysis.md`：任务类型判定（Feature / Bugfix / Refactor / Review / Hotfix / Migration / Docs / Spike）与启动流程
- `common/protocol/requirement-completeness.md`：需求完整性检查与阻塞项/非阻塞项判定标准
- `common/protocol/final-gate.md`：交付前最终门禁与未验证项声明模板

## 端落地映射

| 通用规范 | 前端落地 | 后端落地 |
|---|---|---|
| `common/principles.md` | `frontend/rules/core-principles.md`（`FE-101`~`FE-104`） | `backend/rules/core-principles.md`（`BE-101`~`BE-108`） |
| `common/rules/naming.md` | `frontend/rules/style.md`、`frontend/rules/typescript.md` | `backend/go/naming.md`、`backend/php/naming.md`、`backend/{python,typescript,java,rust}/style.md` |
| `common/rules/security.md` | `frontend/rules/security.md` | `backend/patterns/authz-security.md`、`backend/{go,php,python,typescript,java,rust}/security.md` |
| `common/rules/observability.md` | `frontend/rules/error-handling.md` | `backend/patterns/observability.md`、`backend/go/logging.md`、`backend/php/logging.md` |
| `common/rules/performance.md` | `frontend/rules/performance.md` | `backend/go/performance.md`、`backend/php/performance.md`、`backend/patterns/caching.md` |
| `common/rules/test.md` | `frontend/frameworks/{vue3,react,miniprogram}/testing.md` | `backend/{go,php,python,typescript,java,rust}/testing.md` |
| 目录结构落地 | `frontend/rules/architecture.md`、`frontend/frameworks/mobile-cross-platform/README.md` | `backend/{go,php,python,typescript,java,rust}/structure.md` |
