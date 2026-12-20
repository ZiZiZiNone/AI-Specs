# Java 目录结构与构造注入（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 强制使用**构造函数注入**（禁止字段 `@Autowired`）；按 `controller → service → repository → domain` 单向分层，DTO 全部采用不可变 `record`。

## DTO 作为快照时，不直接保存可变组件

`record` 固定的是组件引用，不会冻结引用的列表或元素。DTO 会入队、缓存或交给后续导出，且合同要求保留创建时的数据时，在构造时把可变元素转换成不可变值；对于不允许空元素的列表，用 `List.copyOf(items)` 保存列表的成员与顺序。只用 `Collections.unmodifiableList(items)` 会禁止通过该视图修改，但原列表之后的变化仍能传进 DTO。若合同允许空元素，可复制到新的列表后再包只读视图，不把可修改副本暴露出去。

列表复制不会冻结元素。若组件仍是数组或其他可变对象，优先改为不可变表示；必须保留可变类型时，在接收和返回时都隔离副本，并核对合同期望的相等性。通过实际消费者验收：构造后增删或替换源列表的成员、修改源元素、尝试修改访问器的返回值；另测空列表、顺序与合同允许或禁止的空元素。参见 [Java Record](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Record.html) 与 [List.copyOf](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/List.html#copyOf(java.util.Collection))。

## 检查清单
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
