# React Native / Expo 现代工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

衔接 `frontend/frameworks/mobile-cross-platform/README.md`、`frontend/rules/core-principles.md`（`FE-101` 至 `FE-104`）与 `frontend/rules/design-system.md`。

## 1. 架构与选型

- **默认托管工作流**：新项目优先 Expo（New Architecture / Hermes）+ TypeScript 严格模式 + 文件路由（Expo Router），减少手工维护 `ios/` 与 `android/` 原生工程；仅确需自定义底层原生能力时用 Config Plugin 或 Development Build。
- **分层边界**：Screen 只负责布局组合、导航参数解析与调用 Hook；纯业务规则与校验抽入无 RN 依赖的 `logic/`（直接用 Node/Jest 跑单测）；服务端状态用查询缓存库收口，UI 瞬态留组件局部或轻量 Store。

## 2. 性能、布局与跨平台一致性

- **长列表与动画**：大列表使用虚拟化高性能组件（如 `FlashList` 或严格调优 `FlatList` + 稳定 `keyExtractor`），动画/手势尽量驱动原生/UI 线程（如 Reanimated），避免 JS 线程逐帧阻塞。
- **安全区与键盘**：全屏页面统一处理 `SafeArea`、刘海/底部手势条与 `KeyboardAvoiding`；触控目标不小于平台无障碍最小热区。
- **多端行为校验**：明确区分 iOS / Android 的返回手势、权限弹窗时机、阴影、字体缩放与后台回收差异，禁止只在一端验证就宣布“双端可用”。

## 3. 安全、构建与 OTA 合规

- **存储隔离**：Token 与密钥只存系统安全存储（如 `expo-secure-store` / Keychain / Keystore），`AsyncStorage` 仅存非敏感偏好设置。
- **CI 出包与热更新边界**：使用 EAS Build / Fastlane 自动化签名并上传 TestFlight / Play Internal Testing；OTA 更新（如 `expo-updates`）仅限兼容当前原生 Runtime 的 JS/资源修复，严禁绕过商店审核或热更破坏性原生变更。
- **测试层次**：`tsc --noEmit` + 纯逻辑/组件测试（Jest + React Native Testing Library）+ 关键登录/支付/离线流端到端冒烟（Maestro / Detox 等项目既有工具）。

## 检查清单

- [ ] TypeScript 开启严格模式，Screen 无直连网络请求与敏感明文存储
- [ ] 长列表虚拟化且带稳定 `keyExtractor`，已覆盖安全区与键盘遮挡
- [ ] 双端权限、返回手势与构建配置均独立验证或显式披露单端未验证项
- [ ] OTA 严格绑定 `runtimeVersion`，不越界下发原生不兼容变更
