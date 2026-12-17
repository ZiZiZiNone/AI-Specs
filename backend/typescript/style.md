# TypeScript 后端风格与强类型规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 开启 `strict: true`、`noUncheckedIndexedAccess: true`；严禁 `any` 与裸类型断言；所有外部 HTTP/MQ 入参必须经 Zod/Valibot/TypeBox 运行时解析；单函数 ≤ 50 行、参数 ≤ 4 个。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`

## 数值副本排序

需要把每项均为有限数值的密集数组按升序排列并保留输入顺序时，必须同时提供数值比较函数并生成新数组。例如 `[...values].sort((a, b) => a - b)`；只有目标运行时和 TypeScript 库声明都支持时，才可用 `values.toSorted((a, b) => a - b)`。省略比较函数会按字符串比较；直接调用 `values.sort(...)` 会改动原数组。如果调用方明确要求原地更新，则不必为此复制。

验收同时断言结果顺序、原数组内容和两个数组不是同一个对象；覆盖 `2` 与 `10`、负值、小数、重复值及空数组。若输入还允许缺失值、`NaN` 或无穷值，先定义这些值的处理规则，不能套用上述有限数值前提。参见 [ECMAScript 的 sort](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.sort) 与 [toSorted](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.tosorted)。

## 数组中的可变元素要分别创建

如果各槽位的对象或数组要独立修改，不用 `Array(n).fill(object)`：它会把同一个值写进每个槽位，填入对象时不会复制对象。用工厂逐个构造，例如 `Array.from({ length: n }, () => ({ values: [] }))`；每个槽位要独立的嵌套对象也在工厂内创建。填同一个数字、字符串等原始值时仍可用 `fill`；刻意共享对象时应明确这一约定。

验收修改一个槽位里的可变值，确认其他槽位不变，并覆盖空数组和单槽位。参见 [ECMAScript Array.prototype.fill](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.fill) 与 [Array.from](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.from)。
