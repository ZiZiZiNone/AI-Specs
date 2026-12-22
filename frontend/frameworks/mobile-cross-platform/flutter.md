# Flutter 现代工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

衔接 `frontend/frameworks/mobile-cross-platform/README.md`、`common/principles.md` 与 `frontend/rules/design-system.md`。

## 1. 分层与状态管理

- **三层边界**：`Presentation（Widget/Screen） → Application（状态/Controller） → Domain/Data（纯 Dart 规则与 Repository 接口）`；Widget `build()` 内禁发网络请求、禁读写持久化、禁复杂业务计算。
- **推荐状态模式**：沿用项目既有方案（如 Riverpod / Bloc / 显式 ChangeNotifier）；禁止在同一项目混用多套全局状态库，状态尽量下沉到最小消费子树。
- **空安全与不可变模型**：启用严格 `analysis_options.yaml`；禁止对外部数据滥用 `!` 强解包；跨层 DTO 与状态对象优先不可变结构（如 `freezed` 或显式 `final` 字段 + 显式反序列化校验）。

## 2. 渲染性能与并发

- **控制重建范围**：可常量化组件标 `const`，列表一律用 `ListView.builder` / `SliverList` 懒构建并配稳定 `Key`（防重排状态错乱）。
- **重计算离主线程**：大 JSON 解析、图像处理、加密等耗时任务放入 `Isolate.run` / `compute`，避免掉帧卡顿。
- **资源释放**：在 `dispose` 释放 `ScrollController`、`TextEditingController`、`AnimationController` 与 `StreamSubscription`；异步回调更新状态前核对 `mounted` / `context.mounted`。

## 3. 多环境、主题与测试

- **环境与令牌**：通过 `--dart-define-from-file` 与 Flavors 区分 `dev/staging/prod` 包名与端点；颜色/字号/间距走 `ThemeExtension` 语义令牌，禁止散落硬编码 `Color(0x...)`。
- **测试层次**：纯逻辑单测（`dart test`）覆盖校验/状态机/金钱精度 → Widget 测试覆盖关键交互/错误/空态/拒权 → 关键路径集成测试（`integration_test`）。
- **交付检查**：业务项目须实跑 `flutter analyze` 与 `flutter test`（暂无本库内置切片时按 `common/protocol/final-gate.md` 如实披露未跑项）。

## 检查清单

- [ ] Widget 无直接网络/存储调用，无滥用 `!` 强解包
- [ ] 长列表懒构建、控制器在 `dispose` 释放、异步后校验 `mounted`
- [ ] 环境通过 Flavors / `--dart-define-from-file` 隔离，无硬编码生产密钥
- [ ] 业务项目已实跑 `flutter analyze` 与 `flutter test`
