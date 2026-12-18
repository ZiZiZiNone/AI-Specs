# React 19 组件规范（FE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 展示组件保持纯受控（Props 驱动 + 回调发出意图），不直接发请求或耦合全局 Store；富文本严禁未净化传 `dangerouslySetInnerHTML`。

## 列表中的编辑状态跟随业务记录

列表的 `key` 在同一组兄弟项中要唯一，并在排序、插入、删除等变化时始终指向原记录。优先使用业务 ID；尚未持久化的记录，在创建时分配一次本地 ID，随记录保存。不要用下标当稳定键：前面插入或删除一行时，草稿可能移到其他记录。也不要在每次渲染时生成新键，否则组件会被重新创建，草稿会丢失。

用实际挂载的组件验收：改动某一行的局部状态，再在它前面插入或删除一行，并重新排序，核对草稿仍跟着原记录。删除该记录会卸载组件；若产品要求过滤隐藏后再出现也能恢复草稿，应把草稿保存在不会随该行卸载的地方，不靠稳定键复活状态。参见 [React 列表键](https://react.dev/learn/rendering-lists#rules-of-keys) 与 [保留和重置状态](https://react.dev/learn/preserving-and-resetting-state)。

## 检查清单
- [ ] 严格遵守 `FE-101` 至 `FE-104`、`COM-013` 至 `COM-018`
- [ ] 可运行参考切片见 `frontend/frameworks/react/test/`
