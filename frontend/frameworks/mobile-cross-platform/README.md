# 跨端移动应用（Flutter / React Native / Expo）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本目录定义 Flutter 与 React Native / Expo 共享的移动工程基线，直接对齐 `common/principles.md`、`frontend/rules/core-principles.md`（`FE-101` 至 `FE-104`）、`common/rules/api-contract.md`、`common/rules/compatibility.md`、`common/rules/security.md` 与 `common/rules/observability.md`。

**范围说明**：当前本库尚未内置本机可运行的 Flutter / React Native 参考测试切片；业务项目验收必须执行该项目自己的静态分析、类型检查、测试与真机/模拟器构建命令，未运行项按 `common/protocol/final-gate.md` 如实声明。

**框架细则（命中才读）**：
- Flutter：[Flutter 现代工程规范](flutter.md)
- React Native / Expo：[React Native / Expo 现代工程规范](react-native.md)

## 1. 选型边界与原生桥接

默认优先跨端框架共享业务规则与设计令牌，避免 iOS / Android 双端逻辑漂移；仅在受限能力处采用“薄原生模块 / Plugin 桥接”，不要轻易全量拆双端重写。

| 场景 | 推荐做法 | 边界约束 |
| --- | --- | --- |
| 常规内容、表单、电商、工具、SaaS | Flutter 或 React Native / Expo | 核心校验与状态计算沉淀为无 UI 依赖的纯逻辑模块 |
| 重度系统级图形 / AR / 自定义渲染管线 | 原生页面或原生视图桥接 | 跨端层只传受控配置与回调，不复制业务规则 |
| 极低延迟音视频采集、编解码、DSP | 原生模块 / Plugin | 严格管理前台服务、中断恢复与内存释放 |
| 系统小组件、Live Activities、特殊后台保活 | 原生扩展目标 + 共享数据组 | 遵守各商店后台保活与能耗政策 |
| 厂商专有 SDK 无可靠跨端封装 | 封装单一薄接口 Plugin | 隔离 SDK 变化并纳入依赖供应链与隐私合规审计 |

## 2. 分层、离线韧性与账号隔离

- **对齐薄入口与单向依赖**：`Screen/Page → Controller/Hook → Pure Logic / Repository`。Screen 只做布局组装与派发意图；表单校验、价格/状态跃迁与分页规则放入无 UI 依赖的纯逻辑层，可脱离模拟器跑单测；网络与本地持久化收口于 Repository / Service。
- **弱网重试与幂等**：非幂等写操作携带作用域隔离的 `Idempotency-Key`（对齐 `common/rules/api-contract.md`「幂等与重试契约」）。仅对幂等方法（`GET` / `PUT` / `DELETE`）或带 `Idempotency-Key` 的写请求在超时、`429`、`502`、`503`、`504` 下做有限次指数退避 + 随机抖动重试；`400` / `401` / `403` / `422` 严禁盲目重试。
- **离线可读与缓存过期**：本地缓存必须附带时间戳、TTL 与 `(tenantId, userId)` 作用域；UI 明确区分“在线最新”“离线缓存（含更新时间）”“同步失败可重试”。
- **退出登录与 401 强制清场**：登出或会话失效时必须按固定清单清理全部账号态数据（安全区 Token、查询缓存、内存 Store、本地数据库账号表、待提交离线队列、推送 Token 绑定），防止下一账号登录发生跨账号脏读。

```ts
// ❌ 反例：只删 Token，保留查询缓存与本地持久化，换号登录直接串读旧用户订单
export async function logout(secureStore: SecureStore) {
  await secureStore.delete('access_token');
}
```

```ts
// ✅ 正例：集中式登出清场，覆盖凭证、内存缓存、本地账号库与离线队列
export async function logout(deps: LogoutDeps) {
  await deps.abortInFlightRequests();
  await Promise.all([
    deps.secureStore.clearSessionTokens(),
    deps.queryCache.clear(),
    deps.localDb.wipeUserScopedTables(),
    deps.offlineQueue.clear(),
    deps.pushService.unbindCurrentDevice(),
  ]);
  deps.sessionStore.reset();
}
```

## 3. 安全存储、权限与网络红线

- **系统安全区存储**：Token、刷新凭证与敏感密钥仅存 iOS Keychain / Android Keystore（如 `expo-secure-store` 或受维护的安全存储插件），严禁明文写入 `AsyncStorage`、`SharedPreferences` 或日志。
- **iOS Keychain 卸载残留陷阱**：iOS Keychain 条目默认在卸载重装（同一 Bundle ID）后仍会保留，而 Android Keystore 通常随卸载清除。首装启动应通过非 Keychain 标记位（如普通偏好项 `hasLaunchedBefore`）识别全新安装并主动清理遗留凭证，避免重装后静默恢复旧账号。
- **权限按需申请**：仅在用户触发对应功能那一刻申请最小权限（相机、定位、相册、通知等），先解释用途再弹系统框；被永久拒绝时渲染降级态并提供跳转系统设置按钮，严禁冷启动连环弹窗或因拒权崩溃。
- **传输与环境隔离**：生产环境强制 HTTPS / TLS，严禁关闭证书校验（`COM-013` / `COM-020`）；`dev` / `staging` / `prod` 使用独立 `applicationId` / Bundle ID、应用名称/角标与后端地址，防止测试包覆盖生产包或误连生产库。

## 4. 自动化构建、合规热更新（OTA）与版本兼容

- **CI 流水线出包**：使用 Fastlane / EAS Build / GitHub Actions 统一管理签名证书、版本号递增、内测分发（TestFlight / Google Play Internal Testing）与商店提审，告别开发机手工点 Xcode / Android Studio 出包。
- **商店合规 OTA 边界**：热更新只能用于兼容当前原生二进制的解释型脚本与资源修复，禁止绕过商店审核或热更原生二进制/权限/重大功能变化：
  - **Apple App Store**：依据 [App Store Review Guidelines](https://developer.apple.com/app-store/review/guidelines/)（Guideline 2.5.2），应用不得下载、安装或执行引入/改变核心功能的原生代码；按开发者协议例外仅允许在不改变审核用途、不绕过沙盒与代码签名的前提下下发解释型脚本（如 JS）。
  - **Google Play**：依据 [Device and Network Abuse 政策](https://support.google.com/googleplay/android-developer/answer/9888379) 与 [Developer Policy Center](https://play.google/developer-content-policy/)，禁止通过 Play 以外途径自更新或下载 `.dex` / `.jar` / `.so` / APK 等可执行代码；运行时解释型代码仍须遵守全部 Play 政策，且开发者对所有第三方 SDK 行为负全责。
- **原生变更走发版 + 强更/软更控制**：涉及原生权限、新原生模块、SDK 升级或底层行为变化必须走商店发版，并配套服务端下发最低兼容版本（软更提示 / 强更拦截）。
- **向后兼容历史客户端**：旧版 App 会在线上长期共存；后端接口与字段演进严守 `common/rules/compatibility.md`（Expand-Contract、只增可选字段、未知字段宽容）。

## 5. 深链校验、性能预算与崩溃符号化

- **Universal Links / App Links 域名与参数校验**：
  - iOS 配置 Associated Domains 与无 `.json` 后缀的 HTTPS `apple-app-site-association`（避免重定向），详见 [Supporting universal links in your app](https://developer.apple.com/documentation/xcode/supporting-universal-links-in-your-app)。
  - Android 配置 `autoVerify` 与 `.well-known/assetlinks.json`（核对真实签名证书 SHA-256 指纹，注意 Play App Signing 使用的是商店签名密钥），详见 [About App Links](https://developer.android.com/training/app-links) 与 [Verify App Links](https://developer.android.com/training/app-links/verify-site-associations)。
  - 运行态只允许路径白名单并严格校验参数类型/格式；私有路由先过认证闸门；非法或已失效链接安全回退到首页或降级提示，禁崩溃或开放重定向。

```ts
// ❌ 反例：盲目按外部深链 path/query 跳转，易导致任意路由注入、空参崩溃或越权直达
function handleDeepLink(rawUrl: string, navigate: (path: string) => void) {
  const url = new URL(rawUrl);
  navigate(url.pathname + url.search);
}
```

```ts
// ✅ 正例：白名单路由 + 参数格式校验 + 认证前置 + 安全兜底
const ORDER_ID_RE = /^[0-9a-f-]{36}$/i;

function handleDeepLink(rawUrl: string, ctx: { isAuthed: boolean; go: (r: string) => void }) {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return ctx.go('/');
  }
  if (url.protocol !== 'https:' || url.hostname !== 'app.example.com') return ctx.go('/');

  const match = /^\/orders\/([^/]+)$/.exec(url.pathname);
  if (!match || !ORDER_ID_RE.test(match[1])) return ctx.go('/');
  if (!ctx.isAuthed) return ctx.go('/login');

  return ctx.go(`/orders/${match[1]}`);
}
```

- **性能预算**：冷启动首帧避免同步重计算与阻塞式第三方 SDK 初始化；长列表虚拟化；图片按展示尺寸解码并缓存；页面卸载时释放监听器与订阅。
- **崩溃符号化归档**：每次发版按“版本 + 构建号”成对归档并上传符号表（iOS `dSYM`、Android R8/ProGuard `mapping.txt`、Flutter `--split-debug-info` `.symbols`、RN / Hermes JS Source Map），否则线上堆栈无法还原；上报载荷严格执行 PII 脱敏（`common/rules/observability.md`）。

## 6. 验收与检查清单

因本库暂无内置 Flutter / React Native 可运行切片，业务项目交付前须按对应框架细则实跑下列闭环，并如实记录未验证端或设备：

- 静态分析 / 类型检查 + 无 UI 依赖的纯逻辑单测通过
- 双端（iOS + Android）真机或模拟器构建与关键链路冒烟（登录、核心写操作、弱网/离线重试、登出清场、权限拒权、深链合法/非法路径）
- 确认崩溃符号表已随 CI 发版归档并可还原一次测试异常堆栈

检查清单：
- [ ] 仅受限系统能力桥接原生模块，Screen/Page 无直接网络调用，纯逻辑可脱离模拟器单测
- [ ] Token 存 Keychain / Keystore，已处理 iOS 卸载残留，登出同步清理全部账号态缓存与离线队列
- [ ] 权限按需申请且拒权有降级与设置引导，生产强制 TLS 且多环境包名/端点隔离
- [ ] 热更新符合 Apple / Google Play 政策与原生版本边界，原生变更走商店发版并配版本兼容策略
- [ ] Universal Links / App Links 通过关联验证且运行态做路径白名单与参数校验
- [ ] CI 自动打包签名并归档匹配构建号的符号表（`dSYM` / `mapping.txt` / `.symbols` / Source Map）
- [ ] 后端变更兼容线上存活历史 App 版本；未运行端/设备已按 `common/protocol/final-gate.md` 声明
