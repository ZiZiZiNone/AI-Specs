# 现代交付、发布与平台运维规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本文件覆盖从代码合入到生产稳态运行的交付基线，与 `common/rules/compatibility.md`（数据与接口演进）、`common/rules/observability.md`（日志/指标/脱敏）、`common/rules/security.md`（安全与密钥红线）、`common/rules/test.md`（测试分层）正交互补，不重复其正文。

## 按体量裁剪（拒绝过度设计）

| 阶段 | 必配基线 | 暂缓项（无真实消费点不预建） |
|---|---|---|
| **0→1 验证期（1–3 人）** | 分支保护 + CI 门禁、托管云/PaaS、基础报错监控、自动回滚 | 自建 K8s、多地域双活、独立平台团队 |
| **1→10 商业期** | 不可变容器镜像、IaC、Feature Flag + 灰度、SLO 燃烧率告警、SBOM | Service Mesh、跨洲主动多活 |
| **10→100 工业级** | GitOps 声明式闭环、多可用区容灾演练、SLSA 溯源签名、IDP 自助环境 | — |

交付效能以 [DORA Four Keys](https://dora.dev/) 跟踪系统瓶颈（变更前置时间、部署频率、变更失败率、服务恢复时间），不作为个人绩效指标。

## 1. CI/CD 自动化流水线与主干开发

- **实战失败模式**：长期特性分支合并冲突失控；为测试与生产分别编译导致“预发好好的线上炸”；在 CI 存放长期云密钥或引用可变 Action 标签（如 `@main` / `@v4`）引发供应链投毒。
- **核心规则**：
  - **一次构建，多环境晋级**：按内容摘要（`@sha256:<digest>`）或 Commit SHA 不可变标记制品；测试、预发、生产跑同一份制品，仅注入环境配置。
  - **合并前门禁必跑**：PR 自动串联 Lint、类型检查、依赖安全扫描、单元与关键 E2E 测试（分层见 `common/rules/test.md`）；禁止 `--no-verify` 或跳过门禁（`COM-020`）。
  - **主干开发**：采用短生命周期分支（小时至数天），未完成功能藏在 Feature Flag 后合入（参考 [Trunk Based Development](https://trunkbaseddevelopment.com/)）。
  - **最小权限 + OIDC 联合凭证**：默认 `permissions: contents: read`，仅在需要签发的 Job 授予 `id-token: write` 换取短期云凭证（参考 [GitHub Actions OIDC 安全加固](https://docs.github.com/en/actions/deployment/security-hardening-your-deployments/about-security-hardening-with-openid-connect)）；第三方 Action 固定完整 40 位 Commit SHA。

```yaml
# ❌ 反例：全局写权限 + 可变标签 + 长期静态云密钥
permissions: write-all
steps:
  - uses: actions/checkout@main
  - run: aws s3 cp dist/ s3://prod-bucket
    env:
      AWS_ACCESS_KEY_ID: ${{ secrets.STATIC_PROD_KEY_ID }}

# ✅ 正例：只读默认权限 + 完整 SHA 固定 + Job 级 OIDC 临时凭证
permissions:
  contents: read
jobs:
  deploy:
    permissions:
      contents: read
      id-token: write
    steps:
      - uses: actions/checkout@<FULL_40_CHAR_COMMIT_SHA> # 替换为经核验的发布提交
      - uses: <cloud-auth-action>@<FULL_40_CHAR_COMMIT_SHA>
        with:
          role-to-assume: ${{ vars.DEPLOY_ROLE_ARN }}
```

- **验收方式**：核对预发与生产运行镜像 Digest 完全一致；CI 配置零静态长期云私钥；分支保护策略阻止未过门禁的 PR 合入。

## 2. 容器安全、Kubernetes 探针与 IaC / GitOps

- **实战失败模式**：生产镜像带编译器且以 `root` 运行；基础镜像用可变 `:latest`；`livenessProbe` 探测数据库，导致 DB 抖动瞬间触发全集群 Pod 重启雪崩；滚动发布未处理 `SIGTERM` 优雅退场，每次发版产生 502 毛刺；手工点控制台制造配置漂移。
- **最小安全容器**（参考 [Docker Build Best Practices](https://docs.docker.com/build/building/best-practices/)）：多阶段构建剔除编译器与构建缓存、锁定基础镜像摘要、非 `root` 用户运行、监听非特权端口（`> 1024`）、`COPY --chown` 赋权、启用只读根文件系统（仅挂载必要临时目录）。

```dockerfile
# ❌ 反例：单阶段 + latest + root 运行 + 泄露构建依赖
FROM node:latest
WORKDIR /app
COPY . .
RUN npm install && npm run build
CMD ["node", "dist/index.js"]

# ✅ 正例：多阶段 + 摘要锁定 + 冻结安装 + 非 root 运行
FROM node:<supported-lts>-alpine@sha256:<digest> AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build && npm prune --omit=dev

FROM node:<supported-lts>-alpine@sha256:<digest> AS runner
WORKDIR /app
COPY --from=builder --chown=node:node /app/node_modules ./node_modules
COPY --from=builder --chown=node:node /app/dist ./dist
USER node
EXPOSE 3000
CMD ["node", "dist/index.js"]
```

- **Kubernetes 探针与优雅停机**（参考 [K8s 探针文档](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/) 与 [Pod 生命周期](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/)）：

| 机制 | 职责 | 关键避坑 |
|---|---|---|
| `startupProbe` | 保护慢启动容器，成功前暂停其它探针 | 避免启动慢被 `livenessProbe` 提前误杀 |
| `livenessProbe` | 仅检测进程自身是否死锁/失活 | **禁止探测外部 DB/Redis**，否则下游抖动放大为重启风暴 |
| `readinessProbe` | 判断实例能否接流量，失败仅摘除 Service 端点 | 可检查关键本地就绪状态，不触发重启 |
| `preStop` + `SIGTERM` | 滚动下线先等端点摘除（如 `sleep`），再捕获 `SIGTERM` 排空在途请求 | `terminationGracePeriodSeconds` 须大于 `preStop` + 最大请求排空时长 |

- **IaC 与 GitOps**：网络、权限、数据库与告警规则一律声明式入库（如 [OpenTofu](https://opentofu.org/)），禁手工点控制台；应急止血须同日反写回代码。GitOps 遵守 [OpenGitOps](https://opengitops.dev/) 四原则：声明式（Declarative）、版本化不可变（Versioned and Immutable）、自动拉取（Pulled Automatically）、持续调谐（Continuously Reconciled），回滚以 `git revert` 为主入口。
- **验收方式**：校验运行时 UID 非 `0`（`id -u`）且 `--read-only` 可正常启动；滚动更新压测无非预期 5xx 断连；IaC `plan` 输出零未登记漂移。

## 3. 渐进式发布、Feature Flag 与回滚

- **实战失败模式**：部署（Deploy）等同全量可见（Release）；开关配置中心超时时默认落到高危新路径；实验或灰度完成后开关分支永久僵死，形成组合爆炸技术债；未提前兼容旧 Schema 导致代码回滚后读新数据崩溃。
- **核心约束**：
  - 有状态变更必须先过 `common/rules/compatibility.md`「1. Expand-Contract（先扩后缩）双阶段策略」，确保新旧实例共存窗口可无损回滚。
  - Feature Flag 设计参考 [Feature Toggles](https://martinfowler.com/articles/feature-toggles)，跨语言接入优先采用厂商中立标准 [OpenFeature Specification](https://openfeature.dev/docs/specification)（统一 Evaluation API、Provider、Evaluation Context 与 Hooks）。

| 开关类型 | 用途 | 预期寿命 | 清理/治理要求 |
|---|---|---|---|
| Release Toggle | 隐藏未完成功能，支撑主干集成 | 天至数周 | 稳定全量后立即按 `FE-005` 删净分支与旧路径 |
| Experiment Toggle | A/B 实验分流 | 数周 | 见 `common/rules/product-and-analytics.md`，结论固化后删除 |
| Ops Toggle（Kill Switch） | 高负载/故障一键降级或熔断 | 长期或永久 | 必须登记负责人、安全默认行为与周期演练 |
| Permission Toggle | 内测白名单/套餐权限 | 长期 | 与服务端授权模型整合，禁散落硬编码判断 |

```ts
// ❌ 反例：无类型兜底、无归属/过期契约、默认落入新逻辑
if (rawFlags["new_checkout_v2"] !== false) {
  return runNewCheckout(); // 配置异常时静默放大故障面
}

// ✅ 正例：经 OpenFeature 强类型求值 + 安全默认回退 + 生命周期元数据
// 元数据登记于 flag 清单：{ owner: "team-checkout", kind: "release", expiresOn: "YYYY-MM-DD" }
const enabled = await flagClient.getBooleanValue("checkout_v2_enabled", false, evalContext);
return enabled ? runNewCheckout() : runLegacyCheckout();
```

- **灰度放量与止损**：高风险变更按 `内部 → 1% → 10% → 50% → 100%` 递增；监控错误率、P95 延迟与核心业务转化率，越阈自动暂停并回滚。
- **验收方式**：故障演练切断 Flag 服务时确认自动回退安全默认路径；演练 Kill Switch 秒级摘流不重发版；CI 检查无超期未清理临时 Flag。

## 4. 供应链安全与制品溯源

基础密钥与漏洞扫描要求见 `common/rules/security.md`，此处仅补交付供应链闭环：

- **锁文件冻结安装**：提交严格锁文件（`package-lock.json` / `pnpm-lock.yaml` / `go.sum` / `uv.lock` / `Cargo.lock`），CI 一律冻结安装（如 `npm ci`、`cargo build --locked`）。
- **构建完整性与 SBOM 签名**：按 [SLSA Specification](https://slsa.dev/spec) 提升构建溯源等级（托管构建平台 + 签名 provenance）；生产制品生成 [OWASP CycloneDX](https://cyclonedx.org/) SBOM，并用 [Sigstore Cosign](https://docs.sigstore.dev/) 以证明（attestation）形式绑定镜像摘要。依据 [Cosign SBOM Spec](https://github.com/sigstore/cosign/blob/main/specs/SBOM_SPEC.md)，优先使用 `cosign attest` 而非已弃用的 `cosign attach sbom`：

```bash
# 生成 CycloneDX SBOM 并绑定镜像摘要做无密钥（OIDC）证明与校验
trivy image --format cyclonedx -o sbom.cdx.json "<registry>/<app>@sha256:<digest>"
cosign attest --type cyclonedx --predicate sbom.cdx.json "<registry>/<app>@sha256:<digest>"
cosign verify-attestation --type cyclonedx \
  --certificate-identity "<workflow-identity-uri>" \
  --certificate-issuer "https://token.actions.githubusercontent.com" \
  "<registry>/<app>@sha256:<digest>"
```

- **验收方式**：发布流水线产出可校验的 SBOM attestation；部署准入策略拒绝未签名或 Digest 不匹配的镜像。

## 5. SLO、多窗口燃烧率告警与无指责复盘

日志结构、脱敏红线、4xx 禁打 `ERROR` 与 Metrics 基数约束见 `common/rules/observability.md` 与 `backend/patterns/observability.md`。

- **实战失败模式**：凌晨用 CPU > 80% 或单分钟 5xx 毛刺叫醒值班造成告警疲劳；同时漏掉缓慢持续的劣化；故障复盘止步于“提醒开发下次注意”。
- **SLO 与错误预算**（参考 [Implementing SLOs](https://sre.google/workbook/implementing-slos/) 与 [Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)）：以用户感知定义 SLI/SLO（如“30 天内 99.9% 的核心下单请求在 500ms 内成功”），拒绝无意义的 100% 目标。预算充足时正常迭代；预算耗尽期间冻结非紧急功能发布，优先修复可靠性根因。
- **多窗口多燃烧率告警**（示例：99.9% / 30 天 SLO，允许错误率 `0.001`）：

| 告警级别 | 燃烧率（Burn Rate） | 预算消耗速度 | 长窗口 & 短窗口（双条件同时成立） |
|---|---|---|---|
| **Page（紧急叫醒）** | 14.4x | 1 小时烧掉 2% | `1h` 与 `5m` 同时超阈 |
| **Page（次紧急叫醒）** | 6x | 6 小时烧掉 5% | `6h` 与 `30m` 同时超阈 |
| **Ticket（工作时间跟进）** | 3x / 1x | 缓慢吞噬预算 | 更长周期窗口（如 `3d` / `6h`） |

```promql
# 长窗确保消耗具有统计意义，短窗确认故障仍在持续且恢复后自动消警
(
  job:slo_errors_per_request:ratio_rate1h{job="order-api"} > (14.4 * 0.001)
  and
  job:slo_errors_per_request:ratio_rate5m{job="order-api"} > (14.4 * 0.001)
)
or
(
  job:slo_errors_per_request:ratio_rate6h{job="order-api"} > (6 * 0.001)
  and
  job:slo_errors_per_request:ratio_rate30m{job="order-api"} > (6 * 0.001)
)
```

- **无指责复盘**（参考 [Postmortem Culture](https://sre.google/workbook/postmortem-culture/)）：重大故障闭环必须记录时间线、影响面、触发与根因、以及**可自动化验收的防复发行动项**（责任人与截止日），追问流程与系统缺口而非指责个人。
- **验收方式**：用历史或合成流量回放校验告警规则（确认毛刺不误报、持续劣化可触发、恢复后自动解除）；每次严重故障产出含自动化防复发项的复盘记录。

## 6. 备份与灾备恢复演练（RPO / RTO / PITR）

- **明确 RPO / RTO 目标**：按业务关键度书面定义可容忍最大数据丢失窗口（RPO）与最大恢复时长（RTO），禁止只写“已开自动备份”却无量化目标与责任人。
- **PITR 与异地不可变副本**：生产有状态数据库开启自动全量备份与连续 WAL/Binlog 归档以支持时间点恢复（PITR）；保留异地/不可变副本（防勒索与误删波及主备），备份静态加密且按最小权限控制访问（见 `common/rules/security.md`）。
- **定期恢复演练**：未实际恢复校验过的备份视为不可用；按周期（工业级至少季度，核心库架构变更后加演）在隔离环境演练还原至指定时间点，核验关键表一致性与实际 RPO/RTO，差距纳入无指责复盘闭环。

## 7. 权威参考

- DORA Metrics：https://dora.dev/
- Trunk Based Development：https://trunkbaseddevelopment.com/
- GitHub Actions OIDC：https://docs.github.com/en/actions/deployment/security-hardening-your-deployments/about-security-hardening-with-openid-connect
- Docker Build Best Practices：https://docs.docker.com/build/building/best-practices/
- Kubernetes Probes：https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/
- Kubernetes Pod Lifecycle：https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
- OpenTofu：https://opentofu.org/ · OpenGitOps：https://opengitops.dev/
- OpenFeature Specification：https://openfeature.dev/docs/specification · Feature Toggles：https://martinfowler.com/articles/feature-toggles
- SLSA：https://slsa.dev/spec · CycloneDX：https://cyclonedx.org/ · Sigstore：https://docs.sigstore.dev/ · Cosign SBOM Spec：https://github.com/sigstore/cosign/blob/main/specs/SBOM_SPEC.md
- Google SRE Workbook：[Implementing SLOs](https://sre.google/workbook/implementing-slos/) · [Alerting on SLOs](https://sre.google/workbook/alerting-on-slos/) · [Postmortem Culture](https://sre.google/workbook/postmortem-culture/)

## 检查清单

- [ ] CI 流水线为默认只读权限、Action 固定完整 SHA、云认证使用 OIDC 且制品 Digest 跨环境不可变
- [ ] 容器镜像为多阶段构建、非 `root`、摘要锁定，并配置了职责分离的探针与 `SIGTERM` 优雅排空
- [ ] 基础设施与变更以 IaC/GitOps 声明式入库，无未反写的手工控制台漂移
- [ ] 高风险变更具备类型化 Feature Flag（含安全默认与过期日期）及兼容前置的回滚方案
- [ ] 锁文件冻结安装，生产发布生成并校验 CycloneDX SBOM attestation
- [ ] 核心服务已配置用户视角 SLO 与多窗口燃烧率告警；重大故障均完成无指责复盘
- [ ] 生产有状态存储已量化 RPO/RTO、开启 PITR 与异地加密备份，并完成隔离环境恢复演练
