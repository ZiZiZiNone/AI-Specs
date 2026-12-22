# Rust 风格与零 Panic 红线

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 提交前必过 `cargo fmt --check` 与 `cargo clippy -- -D warnings`；**生产路径严禁 `.unwrap()` / `.expect()` / 裸数组下标越界**（全部通过 `?` 与 `Result`/`Option` 显式处理）；单函数 ≤ 50 行、参数 ≤ 4 个。

## 成对数据不要让 zip 隐式截断

`Iterator::zip` 会在任一侧先结束时停止产生配对。若合同允许只处理共同前缀，直接用 `zip`；若两侧必须一一对应，对切片、数组等已知长度的输入先比较长度，再配对。若记录凭标识关联，长度相等也不能证明顺序或标识一致；保证输入已按同一标识对齐，或直接按键关联并检查缺失和重复。对长度未知的流，显式验证两侧都结束；不能在 `zip` 结束后假定另一侧也没有剩余。

不允许部分交付时，在对外写入前完成验收，或借助能完整回滚的事务。测试两侧等长、左短、右短及空输入；按标识配对时另测等长但顺序不同，确认失败时没有发布部分结果。参考 [Rust Iterator::zip](https://doc.rust-lang.org/std/iter/trait.Iterator.html#method.zip)。

## 只在缺值时执行备用动作

`Option::unwrap_or(fallback())` 会先求出参数，即使选项已有值也会调用 `fallback()`。如果备选路径要查询、分配或产生其他副作用，且合同要求只在缺值时执行，用 `unwrap_or_else(|| fallback())`，把动作本身放进闭包。备选已经算好或只是廉价常量时，直接用 `unwrap_or(value)` 即可。若备用动作可能失败并且错误需要传给调用方，用显式分支处理返回结果，不把失败改成普通默认值。

验收分别输入有值与缺值，断言业务结果，同时核对备用动作分别执行零次和一次；合法的 0 等已有值不能触发备用动作。参见 [Rust Option::unwrap_or](https://doc.rust-lang.org/std/option/enum.Option.html#method.unwrap_or) 和 [unwrap_or_else](https://doc.rust-lang.org/std/option/enum.Option.html#method.unwrap_or_else)。

## 保留同一业务编号首次出现的记录

如果条目必须按原顺序输出，同一编号只保留第一次出现的完整记录，用 `HashSet` 记录已见编号，并按列表原顺序保留新编号。例如编号是可复制的整数时：`let mut seen = HashSet::new(); rows.retain(|row| seen.insert(row.id));`。集合只用于判断是否见过，不从集合枚举输出。对已确认同键相邻的输入，可直接用 `dedup_by_key`；它不能去掉相隔的重复项。若不要求保留全局原顺序，也可按键排序后去重，仍须保证选中的是合同要求保留的记录。

通过实际消费或导出结果验收相邻重复、隔项重复、唯一项、空输入和首末同键但字段不同；比较完整记录及输出顺序。合同若要求拒绝重复或保留最后一条，不能套用首条优先。参见 [Rust Vec::retain](https://doc.rust-lang.org/std/vec/struct.Vec.html#method.retain)、[dedup_by_key](https://doc.rust-lang.org/std/vec/struct.Vec.html#method.dedup_by_key) 与 [HashSet::insert](https://doc.rust-lang.org/std/collections/struct.HashSet.html#method.insert)。

### 拒绝同键写入时，在修改映射前判断是否已存在

如果同键的新记录应报告冲突并保留原值，用 `map.entry(key)`：`Entry::Vacant(slot)` 才调用 `slot.insert(value)`，`Entry::Occupied(_)` 只报告冲突。不要先执行 `map.insert(key, value)` 再看返回的 `Some(old)`；这时新值已经覆盖原值。只需要采用旧值、不必报告冲突时才考虑 `or_insert`；合同明确以新值覆盖旧值时，可直接用 `insert`。

以实际导入后的结果与冲突回执验收新键、旧值为零、同键同值、同键不同值和重复三次。若合同要求整批成功，在临时状态建立索引，任何冲突都不发布；只允许单项失败时保留该项原值，同时报告成功和冲突项。参见 [Rust HashMap::insert](https://doc.rust-lang.org/std/collections/struct.HashMap.html#method.insert) 和 [Entry](https://doc.rust-lang.org/std/collections/hash_map/enum.Entry.html)。

## UTF-8 文本按字节截短时先找合法边界

合同允许截短、且上限按 UTF-8 字节计时，返回不超过上限的最长完整字符前缀。先把上限限制到 `text.len()`，再从该位置向前退到 `text.is_char_boundary(end)` 为真；到 0 一定是边界。确认边界后再取 `&text[..end]`。直接按字节切字符串或在字符中间调用 `String::truncate` 会触发 panic；切字节后再用替换字符解码则可能改写正文，并让输出重新超出限制。

这只保留完整的 Unicode 码点，不保证组合音标或连起来的 emoji 仍是一个可见字符。合同要求按可见字符截断时按字素簇分段；要求原文完整时超限就拒绝，不静默截短。由文件读取时先按合同处理非法 UTF-8。通过实际输出验收 0 字节、原文刚好达限、上限大于原文、边界落在中文或 emoji 中间，以及需要拒绝的非法输入；核对精确内容和字节数。参见 [Rust str::is_char_boundary](https://doc.rust-lang.org/std/primitive.str.html#method.is_char_boundary) 与 [String::truncate](https://doc.rust-lang.org/std/string/struct.String.html#method.truncate)。

## 写入窄整数前先确认能精确表示

Rust 的整数 `as` 转型不验证业务范围。把较宽或有符号整数写入较窄的字段时，如果合同要求无损，使用 `目标类型::try_from(value)` 并处理错误。例如 `256_i32 as u8` 得到 0，`-1_i32 as u8` 得到 255；它们不能冒充本来合法的 0 和 255。合同范围若比目标类型更窄，还要做业务范围校验。确实需要取低位、取模或饱和的格式，应明确写出该语义，不套用无损转换规则。

从真实输出核对合法 0、上界、负数、上界加一及超界出现在批次后部的情况。整批必须成功时，先验证全部字段再发布，失败时旧结果不变；同时在目标构建模式验收。参见 [Rust 整数转型](https://doc.rust-lang.org/reference/expressions/operator-expr.html#numeric-cast) 与 [TryFrom](https://doc.rust-lang.org/std/convert/trait.TryFrom.html)。

## 检查清单
- [ ] 生产路径零 `.unwrap()` / `.expect()`，零 `unsafe`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
