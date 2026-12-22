# Flutter 现代工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

衔接 `frontend/frameworks/mobile-cross-platform/README.md`、`common/principles.md`、`frontend/rules/design-system.md` 与 `common/protocol/final-gate.md`。

**范围说明**：本库尚未内置可运行的 Flutter 测试切片；以下验收命令须在目标 Flutter 业务项目内实跑，缺工具或未运行项按 `common/protocol/final-gate.md` 如实披露。

## 1. 分层、空安全与 `build()` 纯度

- **三层单向依赖**：`Presentation（Widget / Screen） → Application（Controller / Notifier / Bloc） → Domain/Data（纯 Dart 规则与 Repository 接口）`。沿用项目既有单一状态方案（Riverpod / Bloc / 显式 `ChangeNotifier`），禁止混用多套全局状态库。
- **严禁在 `build()` 产生副作用**：`build()` 会因动画、键盘、主题与父级重建频繁触发，禁止在其中发起网络请求、创建未缓存的 `Future`、读写持久化或执行重计算。
- **空安全与不可变模型**：启用严格 `analysis_options.yaml`（参见 [Dart Static Analysis](https://dart.dev/tools/analysis)），禁止对外部 JSON 数据滥用 `!` 强解包；跨层 DTO 与状态对象优先不可变结构（`final` 字段 + 显式反序列化校验，或项目既有的 `freezed`）。

```dart
// ❌ 反例：build() 内直接发请求，每次重建都会重复调用接口且重置状态
@override
Widget build(BuildContext context) {
  return FutureBuilder<Profile>(
    future: api.fetchProfile(widget.userId), // 副作用放进 build()
    builder: (context, snapshot) => Text(snapshot.data?.name ?? '...'),
  );
}
```

```dart
// ✅ 正例：在 initState 缓存 Future（或交由 Controller/Provider 持有）并随 userId 变更更新
late Future<Profile> _profileFuture;

@override
void initState() {
  super.initState();
  _profileFuture = widget.repository.fetchProfile(widget.userId);
}

@override
void didUpdateWidget(covariant ProfileView oldWidget) {
  super.didUpdateWidget(oldWidget);
  if (oldWidget.userId != widget.userId) {
    _profileFuture = widget.repository.fetchProfile(widget.userId);
  }
}
```

## 2. 异步生命周期与资源释放

- **跨 `await` 必须校验 `mounted` / `context.mounted`**：开启 [`use_build_context_synchronously`](https://dart.dev/tools/linter-rules/use_build_context_synchronously) Lint 规则。`State` 类内更新状态前检查 `mounted`，使用传入的 `BuildContext`（如 `Navigator.of(context)` / `ScaffoldMessenger.of(context)`）前检查 `context.mounted`，防止页面已销毁后触发运行时异常。
- **控制器与订阅成对释放**：在 `State.dispose()` 中释放 `ScrollController`、`TextEditingController`、`AnimationController`、`FocusNode` 与 `StreamSubscription`，防止内存泄漏与已销毁对象回调崩溃。

```dart
// ❌ 反例：await 后直接使用 context 且未释放控制器
final _nameController = TextEditingController();

Future<void> _submit() async {
  await widget.repository.saveName(_nameController.text);
  Navigator.of(context).pop(); // 页面若已关闭将报错或操作错误路由
}
```

```dart
// ✅ 正例：dispose 成对释放 + await 后先校验 mounted / context.mounted
final _nameController = TextEditingController();

@override
void dispose() {
  _nameController.dispose();
  super.dispose();
}

Future<void> _submit() async {
  await widget.repository.saveName(_nameController.text.trim());
  if (!mounted) return;
  Navigator.of(context).pop();
}
```

## 3. 列表虚拟化、`Key` 与并发隔离

- **懒构建 + 稳定 `Key` + `const`**：长列表或不确定长度集合一律使用 `ListView.builder` / `SliverList`，禁止用 `ListView(children: items.map(...).toList())` 或 `Column` 一次构建全部节点。需要保留滚动/展开/输入状态或支持重排删除的列表项，配稳定业务 `ValueKey(item.id)`（禁无 Key 或用列表索引）；不变子树加 `const` 短路重建。
- **避免昂贵渲染操作**：控制 `build()` 开销，尽量下沉 `setState` 到最小叶节点；慎用 `IntrinsicWidth` / `IntrinsicHeight`、大面积 `Opacity` 与频繁 `saveLayer()`。
- **重计算离主 Isolate**：大 JSON 解析、图像压缩、加密或复杂过滤等耗时同步任务放进 [`Isolate.run`](https://api.dart.dev/dart-isolate/Isolate/run.html)（或 Flutter `compute` 封装），避免阻塞 60/120fps UI 线程导致掉帧。传入闭包严禁捕获 `BuildContext` 或不可跨 Isolate 发送的对象。

```dart
// ❌ 反例：一次性构建全部元素且无稳定 Key；主 Isolate 同步解析大 JSON
Widget buildList(List<OrderItem> items) {
  return ListView(children: items.map((e) => OrderRow(item: e)).toList());
}
List<dynamic> parseOrders(String raw) => jsonDecode(raw) as List<dynamic>;
```

```dart
// ✅ 正例：懒构建 + 业务 ValueKey；耗时解析移至后台 Isolate
Widget buildList(List<OrderItem> items) {
  return ListView.builder(
    itemCount: items.length,
    itemBuilder: (context, index) {
      final item = items[index];
      return OrderRow(key: ValueKey(item.id), item: item);
    },
  );
}

Future<List<OrderItem>> parseOrdersAsync(String raw) {
  return Isolate.run(() {
    final decoded = jsonDecode(raw) as List<dynamic>;
    return decoded.map((e) => OrderItem.fromJson(e as Map<String, dynamic>)).toList();
  });
}
```

官方参考：
- [Performance best practices](https://docs.flutter.dev/perf/best-practices)
- [Concurrency and isolates](https://docs.flutter.dev/perf/isolates)

## 4. 多环境配置、混淆符号与 `ThemeExtension` 令牌

- **Flavors + `--dart-define-from-file`**：使用 [Flavors](https://docs.flutter.dev/deployment/flavors) 隔离 `dev` / `staging` / `prod` 的包名、图标与应用名；用 `--dart-define-from-file=config/prod.json` 注入编译期环境参数，并在 Dart 侧通过 `const String.fromEnvironment('API_BASE_URL')` 读取。
- **安全红线提醒**：`--dart-define-from-file` 注入的值会**编译进客户端二进制**，且 `--obfuscate` **不是加密**（仅重命名符号提升逆向成本）。严禁把服务端私钥、第三方管理秘钥或数据库凭证塞进 `--dart-define-from-file`（`COM-013`）。
- **混淆与符号归档**：Release 构建同时开启 `--obfuscate --split-debug-info=./symbols/`（两者必须成对使用，详见 [Obfuscate Dart code](https://docs.flutter.dev/deployment/obfuscate)），并将对应版本的符号文件安全归档，用于线上崩溃 `flutter symbolize` 还原。

```bash
flutter build appbundle --release \
  --flavor prod \
  --dart-define-from-file=config/prod.json \
  --obfuscate \
  --split-debug-info=./symbols/android-prod
```

- **语义主题令牌（`ThemeExtension`）**：品牌色、语义状态色与间距令牌通过 [`ThemeExtension`](https://api.flutter.dev/flutter/material/ThemeExtension-class.html) 扩展到 `ThemeData`，实现 `copyWith` 与 `lerp` 以支持深浅色平滑过渡，禁止在业务 Widget 中散落硬编码 `Color(0xFF...)`。

```dart
// ❌ 反例：业务组件硬编码色值，无法响应深浅色切换与品牌换肤
Container(color: const Color(0xFF1677FF), child: const Text('已通过'));
```

```dart
// ✅ 正例：自定义 ThemeExtension 并实现 copyWith 与 lerp
@immutable
class AppSemanticColors extends ThemeExtension<AppSemanticColors> {
  const AppSemanticColors({required this.brandAccent, required this.statusOk});
  final Color brandAccent;
  final Color statusOk;

  @override
  AppSemanticColors copyWith({Color? brandAccent, Color? statusOk}) => AppSemanticColors(
        brandAccent: brandAccent ?? this.brandAccent,
        statusOk: statusOk ?? this.statusOk,
      );

  @override
  AppSemanticColors lerp(covariant ThemeExtension<AppSemanticColors>? other, double t) {
    if (other is! AppSemanticColors) return this;
    return AppSemanticColors(
      brandAccent: Color.lerp(brandAccent, other.brandAccent, t) ?? brandAccent,
      statusOk: Color.lerp(statusOk, other.statusOk, t) ?? statusOk,
    );
  }
}

// 消费处：
// final colors = Theme.of(context).extension<AppSemanticColors>()!;
// Container(color: colors.brandAccent, child: const Text('已通过'));
```

## 5. 分层测试与交付验证

参照 [Testing Flutter apps](https://docs.flutter.dev/testing/overview) 组织三层测试：
1. **纯逻辑单元测试**：覆盖输入校验、状态机、金钱/日期精度与 DTO 异常反序列化，不依赖 UI 渲染。
2. **Widget 测试**：覆盖关键交互、加载/空态/错误态与权限被拒降级界面。
3. **集成测试（`integration_test`）**：在真机或模拟器上跑通登录、核心写操作、离线重试与登出清场等端到端链路。

业务项目交付前实跑（并按实际环境记录结果）：

```bash
flutter analyze
flutter test
# 若改动涉及环境配置、原生插件或发布参数，额外验证目标平台 Release 构建：
# flutter build appbundle --release --dart-define-from-file=config/prod.json --obfuscate --split-debug-info=./symbols/
# flutter build ipa --release --dart-define-from-file=config/prod.json --obfuscate --split-debug-info=./symbols/
```

## 检查清单

- [ ] Widget `build()` 无网络/存储副作用与重计算，无滥用 `!` 强解包
- [ ] 已开启 `use_build_context_synchronously`，所有异步后 UI/导航操作均校验 `mounted` / `context.mounted`
- [ ] 所有 Controller / FocusNode / StreamSubscription 均在 `dispose()` 释放
- [ ] 长列表使用 `ListView.builder` / `SliverList` 并配业务 `ValueKey`，重计算已移入 `Isolate.run` / `compute`
- [ ] 多环境通过 Flavors 与 `--dart-define-from-file` 隔离且未注入服务端私钥；色值/间距走 `ThemeExtension`
- [ ] Release 构建已配 `--obfuscate --split-debug-info` 并归档对应版本符号表
- [ ] 已在业务项目实跑 `flutter analyze` 与 `flutter test`（未跑端或设备已按 `common/protocol/final-gate.md` 声明）
