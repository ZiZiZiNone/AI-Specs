# React Native / Expo 现代工程规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

衔接 `frontend/frameworks/mobile-cross-platform/README.md`、`frontend/rules/core-principles.md`（`FE-101` 至 `FE-104`）、`frontend/rules/design-system.md` 与 `common/protocol/final-gate.md`。

**范围说明**：本库尚未内置可运行的 React Native / Expo 测试切片；以下验收命令须在目标业务项目内实跑，缺工具或未覆盖平台按 `common/protocol/final-gate.md` 如实声明。

## 1. 架构、路由与分层边界

- **默认托管工作流**：新项目优先 Expo（New Architecture / Fabric / JSI + Hermes）+ TypeScript 严格模式 + [Expo Router](https://docs.expo.dev/router/introduction/) 文件路由，减少手工维护 `ios/` 与 `android/` 工程；仅确需自定义底层原生能力时改用 Config Plugin 或 Development Build。
- **薄 Screen 与纯逻辑分离**：Screen 仅负责布局组装、路由参数解析与调用 Hook；纯业务规则、金额/日期计算与校验抽入无 React Native 依赖的 `logic/` 目录（可直接用 Jest/Node 单测）；服务端状态由查询缓存库统一收口，UI 瞬态留组件局部或轻量 Store。

## 2. 安全存储：`AsyncStorage` vs `expo-secure-store`

- **`AsyncStorage` 是未加密沙盒存储**：只用于非敏感偏好（语言、主题、引导页已读），严禁存储访问令牌、刷新令牌、密码或 PII。
- **`expo-secure-store` 走系统安全区**：Android 使用 Keystore 加密存储（卸载会清除）；iOS 使用 Keychain（**默认在同 Bundle ID 卸载重装后仍保留！**），因此首装启动须检查非 Keychain 首次启动标记并清理残留凭证。另注意 SecureStore 适合保存小体量键值（Token/密钥），不要把整页接口缓存或大 JSON 塞入。

```ts
// ❌ 反例：把登录凭证明文写入未加密的 AsyncStorage
import AsyncStorage from '@react-native-async-storage/async-storage';

export async function saveSession(accessToken: string, refreshToken: string) {
  await AsyncStorage.setItem('accessToken', accessToken);
  await AsyncStorage.setItem('refreshToken', refreshToken);
}
```

```ts
// ✅ 正例：敏感令牌写入 expo-secure-store，并在首次启动清理 iOS Keychain 残留
import * as SecureStore from 'expo-secure-store';
import AsyncStorage from '@react-native-async-storage/async-storage';

const LAUNCH_KEY = 'app.hasLaunchedBefore';
const TOKEN_KEY = 'auth.accessToken';

export async function clearStaleKeychainOnFreshInstall() {
  const launched = await AsyncStorage.getItem(LAUNCH_KEY);
  if (!launched) {
    await SecureStore.deleteItemAsync(TOKEN_KEY);
    await AsyncStorage.setItem(LAUNCH_KEY, '1');
  }
}

export async function saveAccessToken(token: string) {
  await SecureStore.setItemAsync(TOKEN_KEY, token);
}
```

官方参考：
- [`expo-secure-store`](https://docs.expo.dev/versions/latest/sdk/securestore/)
- [React Native Security](https://reactnative.dev/docs/security)

## 3. 长列表虚拟化与性能剖析

- **严禁用 `ScrollView` + `.map()` 渲染大列表**：`ScrollView` 会一次性挂载全部子节点，易引起 JS 线程卡顿与低端机 OOM。
- **使用虚拟化列表**：常规列表用 [`FlatList`](https://reactnative.dev/docs/flatlist) 并配稳定业务 `keyExtractor`（禁数组索引）、`React.memo` 行组件与固定高度时的 `getItemLayout`；按视口调优 `initialNumToRender`、`maxToRenderPerBatch` 与 `windowSize`（见 [Optimizing FlatList Configuration](https://reactnative.dev/docs/optimizing-flatlist-configuration)）。条目数量极大或布局复杂时优先评估 [FlashList](https://shopify.github.io/flash-list/)。
- **动画与性能验证**：手势与连续动画尽量驱动 UI 线程（如 Reanimated）；性能测算必须在 **Release 构建**下进行（`__DEV__ === true` 会叠加检查与警告开销），并清理生产环境 `console.log`（见 [React Native Performance](https://reactnative.dev/docs/performance)）。

```tsx
// ❌ 反例：ScrollView 一次性挂载全部条目，且用数组索引做 key
<ScrollView>
  {orders.map((order, idx) => (
    <OrderCard key={idx} order={order} />
  ))}
</ScrollView>
```

```tsx
// ✅ 正例：FlatList 虚拟化 + 稳定业务 keyExtractor + 固定高度 getItemLayout + memo 行组件
const OrderRow = React.memo(function OrderRow({ item }: { item: Order }) {
  return <OrderCard order={item} />;
});

const renderItem = useCallback(({ item }: { item: Order }) => <OrderRow item={item} />, []);

<FlatList
  data={orders}
  keyExtractor={(item) => item.id}
  renderItem={renderItem}
  getItemLayout={(_data, index) => ({
    length: ROW_HEIGHT,
    offset: ROW_HEIGHT * index,
    index,
  })}
  initialNumToRender={10}
  windowSize={7}
/>;
```

## 4. 安全区（SafeArea）与键盘处理

- **不要再使用 `react-native` 核心包中已弃用的 `SafeAreaView`**：核心 `SafeAreaView` 主要面向 iOS 且跨端行为与间距控制受限（见 [`SafeAreaView` (deprecated)](https://reactnative.dev/docs/safeareaview)）。统一使用 [`react-native-safe-area-context`](https://docs.expo.dev/versions/latest/sdk/safe-area-context/) 提供的 `SafeAreaProvider`、`SafeAreaView` 或 `useSafeAreaInsets()`（见 [Expo Safe Areas](https://docs.expo.dev/develop/user-interface/safe-areas/)）。
- **键盘遮挡双端差异**：iOS 通常给 `KeyboardAvoidingView` 传 `behavior="padding"` 并结合导航头高度设置 `keyboardVerticalOffset`；Android 在现代 edge-to-edge 布局下默认窗口缩放行为与旧版不同，表单复杂且需双端一致动画时评估 `react-native-keyboard-controller`（见 [Expo Keyboard Handling](https://docs.expo.dev/guides/keyboard-handling/)）。触控热区不小于平台无障碍最小尺寸。

```tsx
// ❌ 反例：从 react-native 引入已弃用的 SafeAreaView，未区分 iOS/Android 键盘行为
import { SafeAreaView, KeyboardAvoidingView } from 'react-native';

export function FormScreen() {
  return (
    <SafeAreaView style={{ flex: 1 }}>
      <KeyboardAvoidingView style={{ flex: 1 }}>{/* ... */}</KeyboardAvoidingView>
    </SafeAreaView>
  );
}
```

```tsx
// ✅ 正例：react-native-safe-area-context + 按平台显式处理 KeyboardAvoidingView
import { Platform, KeyboardAvoidingView } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

export function FormScreen({ headerHeight }: { headerHeight: number }) {
  return (
    <SafeAreaView style={{ flex: 1 }} edges={['top', 'bottom']}>
      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        keyboardVerticalOffset={Platform.OS === 'ios' ? headerHeight : 0}
      >
        {/* 表单内容 */}
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
```

## 5. OTA 热更新边界与 `runtimeVersion`

- **双层心智模型**：App 由“原生层（原生模块、权限、Expo SDK、构建配置）”与“更新层（JS/TS、图片、样式）”构成。[`expo-updates`](https://docs.expo.dev/versions/latest/sdk/updates/) / EAS Update 只替换更新层；新增原生依赖或升级 SDK **必须**更新 [`runtimeVersion`](https://docs.expo.dev/eas-update/runtime-versions/) 并走商店重发原生二进制。
- **商店合规**：OTA 仅限兼容当前原生层且不改变应用核心用途的修复（详见 `frontend/frameworks/mobile-cross-platform/README.md`）。严禁绕过审核或向旧 `runtimeVersion` 下发引用了未编译原生模块的 JS 包（否则启动即崩）。

```json
// ❌ 反例：手动固定 runtimeVersion 长期不变，加了新原生插件后仍直接发 OTA
{
  "expo": {
    "runtimeVersion": "1.0.0"
  }
}
```

```json
// ✅ 正例：使用策略自动联动原生指纹/版本变化（或每次改原生层显式递增），分通道灰度
{
  "expo": {
    "runtimeVersion": {
      "policy": "appVersion"
    }
  }
}
```

注：使用 `appVersion` 策略时，**任何原生变更都必须同步递增 `version`**；若需自动捕获全部原生改动，可评估 Expo 文档中的 `fingerprint` 策略，并在 CI 区分 `preview` / `staging` / `production` 通道。

## 6. iOS / Android 双端差异与必验清单

禁止只在一端模拟器跑通就宣布“双端可用”；改动涉及下列任一项时必须双端独立验证（缺设备须如实声明未验证端）：

| 维度 | iOS 注意点 | Android 注意点 |
| --- | --- | --- |
| 返回与手势 | 侧滑返回与手势取消 | 物理返回键 / 预测性返回手势 |
| 安全区与键盘 | 刘海 / 灵动岛、`padding` 偏移 | edge-to-edge 状态栏/导航栏、软键盘遮挡 |
| 凭证与存储 | Keychain 卸载后默认保留 | Keystore 卸载后清除、自动备份配置 |
| 网络与传输 | ATS 默认拦截明文 HTTP | Network Security Config 与 `cleartext` 限制 |
| 视觉与字体 | `shadow*` 属性、Dynamic Type | `elevation` 阴影、系统字体缩放与截断 |
| 权限与后台 | `Info.plist` 用途文案、Face ID 权限 | 运行时权限分组、低内存后台回收重建 |

## 7. 测试层次与验收命令

参照 [React Native Testing Overview](https://reactnative.dev/docs/testing-overview) 与 [React Native Testing Library](https://callstack.github.io/react-native-testing-library/) 组织测试：
1. **类型检查**：`npx tsc --noEmit`（严格模式零报错）。
2. **纯逻辑与组件测试**：Jest（`logic/` 无 RN 依赖可直接跑）+ React Native Testing Library（断言用户可见行为、错误/空态/拒权降级，避免动辄盲目更新的大体积 Snapshot）。
3. **端到端冒烟**：在真机或模拟器（优先 Release 配置）用项目既有工具（如 Maestro / Detox）跑通登录、核心写操作、弱网/离线、登出清场与合法/非法深链。

检查清单：
- [ ] TypeScript 严格模式开启，Screen 无直连网络请求，纯逻辑与 UI 解耦
- [ ] 敏感 Token 存 `expo-secure-store`（已处理 iOS 卸载残留），`AsyncStorage` 无凭证/PII
- [ ] 长列表已虚拟化（`FlatList` / `FlashList`）且带稳定 `keyExtractor`
- [ ] 已弃用的核心 `SafeAreaView` 已替换为 `react-native-safe-area-context`，键盘遮挡双端已验证
- [ ] `runtimeVersion` 与原生层变更联动，OTA 仅下发兼容且符合商店政策的 JS/资源修复
- [ ] 已在业务项目实跑 `npx tsc --noEmit` 与 Jest/RNTL 测试，双端差异验证结果与未测端已如实记录
