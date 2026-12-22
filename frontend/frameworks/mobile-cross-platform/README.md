# 跨端移动应用（Flutter / React Native / Expo）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

本目录覆盖现代主流跨端 App（Flutter、React Native / Expo）的通用移动工程基线，直接对齐 `common/principles.md`、`frontend/rules/core-principles.md`（`FE-101` 至 `FE-104`）与 `frontend/rules/design-system.md`。

**范围说明**：当前本库尚未内置本机可运行的 Flutter / React Native 参考测试切片；实际业务项目验收必须执行该项目自己的分析器、类型检查、测试与真机/模拟器构建命令（未运行项按 `common/protocol/final-gate.md` 声明）。

**框架细则（命中才读）**：
- Flutter：[Flutter 现代工程规范](flutter.md)
- React Native / Expo：[React Native / Expo 现代工程规范](react-native.md)

## 1. 选型边界（跨端 vs 原生）

- **默认优先跨端**：常规内容、表单、电商、工具与 SaaS 移动端优先 Flutter 或 React Native / Expo，共享核心业务规则与设计令牌，避免双端逻辑漂移。
- **何时切回或桥接原生**：重度系统级图形/AR、极低延迟音视频采集、系统小组件/后台特殊保活、厂商专有 SDK 无可靠跨端维护封装时，仅将受限能力通过薄原生模块/Plugin 桥接，不轻易全量拆双端重写。

## 2. 分层与离线韧性

- **对齐薄入口与单向依赖**：Screen/Page 只组装布局与触发 Intent；表单校验、价格/状态计算与分页逻辑沉入无 UI 依赖的纯逻辑层，可脱离模拟器跑纯单测；网络与本地存储收口于 Repository/Service 层。
- **弱网与离线状态**：关键写操作支持幂等重试（`common/rules/api-contract.md`）与明确的网络断开/重试反馈；缓存数据必须带时间戳与过期失效策略，防退出登录后跨账号脏读。

## 3. 安全、权限与隐私

- **敏感凭证存系统安全区**：Token、密钥等存 iOS Keychain / Android Keystore（如 SecureStore），严禁明文存入 AsyncStorage / SharedPreferences 或日志。
- **权限按需申请**：仅在用户触发对应功能那一刻申请相机、定位、相册、通知等最小权限，先说明用途；被拒绝后给出清晰引导至系统设置，禁启动即弹窗轰炸或因拒权崩溃。
- **证书与环境隔离**：生产禁关闭 TLS 校验（`COM-013` / `COM-020`），测试/预发与生产使用独立包名/Bundle ID、图标角标与后端地址。

## 4. 自动化打包签名与合规分发

- **告别手工 Xcode / Android Studio 出包**：通过 CI 自动化流水线（如 Fastlane / EAS / GitHub Actions）管理证书签名、版本号递增、内测轨（TestFlight / Google Play Internal Testing）上传与商店提审。
- **热更新与强更合规**：热更新仅用于符合各应用商店政策的资源/脚本修复；涉及原生权限、重大功能或底层变更必须走商店发版，并配套服务端最低兼容版本控制（强更/软更引导）。
- **深链与向后兼容**：Universal Links / App Links 校验路径白名单与参数类型；旧版 App 在线上仍会长期存活，后端接口变更严守 `common/rules/compatibility.md`。

## 5. 性能与可观测性

- **启动与流畅度预算**：冷启动首帧避免同步重计算与阻塞式初始化；长列表使用虚拟化渲染，图片按显示尺寸解码缓存并释放无用监听器/订阅。
- **崩溃与性能监控**：接入带版本/构建号映射（Source Map / dSYM / ProGuard mapping）的崩溃上报与卡顿追踪，PII 按 `common/rules/observability.md` 脱敏。

## 检查清单

- [ ] 业务校验与状态逻辑已剥离至可纯单测模块，Screen/Page 无直接网络调用
- [ ] Token 存系统安全存储区，权限按需申请且拒权不崩溃
- [ ] 深链参数经白名单校验，无生产关闭 TLS 或硬编码密钥
- [ ] 打包、签名、版本号与内测分发已走 CI 流水线（非本机手工点包）
- [ ] 崩溃符号表已归档映射，接口变更兼容线上历史 App 版本
