# React 状态归属规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 列表筛选/分页归 URL SearchParams；服务端缓存归 TanStack Query（不手写同步到全局 Store）；客户端跨页状态（如主题、当前会话）归轻量化 Zustand，登出时显式 `reset()`。

## 下一值依赖上一值时使用更新函数

同一个事件内可能多次追加、累加或切换同一份状态时，按上一值计算，例如 `setItems(prev => [...prev, item])`。当前渲染中的 `items` 是快照；多次用它计算替换值，后一次可能覆盖此前排队的改动。更新函数只计算下一值，不修改旧对象，也不在里面发送请求或写外部状态。

一次交互已经拿到完整批次时，也可以一次合入，例如 `setItems(prev => [...prev, ...newItems])`。清空、载入指定快照等明确替换操作仍直接传新值。用真实组件事件验收一次加入多项后顺序和重复项都保留、分开点击能累积、重置能清空。参见 [React 批量状态更新](https://react.dev/learn/queueing-a-series-of-state-updates)。

## 检查清单
- [ ] 严格遵守 `FE-101` 至 `FE-104`、`COM-013` 至 `COM-018`
- [ ] 可运行参考切片见 `frontend/frameworks/react/test/`
