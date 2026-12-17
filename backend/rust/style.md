# Rust 风格与零 Panic 红线

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 提交前必过 `cargo fmt --check` 与 `cargo clippy -- -D warnings`；**生产路径严禁 `.unwrap()` / `.expect()` / 裸数组下标越界**（全部通过 `?` 与 `Result`/`Option` 显式处理）；单函数 ≤ 50 行、参数 ≤ 4 个。

## 成对数据不要让 zip 隐式截断

`Iterator::zip` 会在任一侧先结束时停止产生配对。若合同允许只处理共同前缀，直接用 `zip`；若两侧必须一一对应，对切片、数组等已知长度的输入先比较长度，再配对。若记录凭标识关联，长度相等也不能证明顺序或标识一致；保证输入已按同一标识对齐，或直接按键关联并检查缺失和重复。对长度未知的流，显式验证两侧都结束；不能在 `zip` 结束后假定另一侧也没有剩余。

不允许部分交付时，在对外写入前完成验收，或借助能完整回滚的事务。测试两侧等长、左短、右短及空输入；按标识配对时另测等长但顺序不同，确认失败时没有发布部分结果。参考 [Rust Iterator::zip](https://doc.rust-lang.org/std/iter/trait.Iterator.html#method.zip)。

## 检查清单
- [ ] 生产路径零 `.unwrap()` / `.expect()`，零 `unsafe`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
