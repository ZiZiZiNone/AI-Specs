# Java 17/21+ 风格与复杂度规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 优先使用 `record`、`sealed interface`、`Optional`（仅作返回值不作字段/入参）；金额用 `long`（约定的最小单位）或 `BigDecimal`（禁 `double`/`float`）；单方法 ≤ 50 行、参数 ≤ 4 个。

## 金额与小数位

- 接口约定用整数表示时，按声明的最小单位读写；用 `BigDecimal` 时，从已校验的十进制文本或整数最小单位构造，不先经过 `double` 再转回十进制。
- 判断金额数值是否相等用 `a.compareTo(b) == 0`。只有小数位数也属于契约时才用 `equals`；例如 `1.2` 与 `1.20` 数值相等，但 `equals` 和默认哈希键会区分。若业务要求把等值金额作为同一个键，先按约定的小数位标准化，不要偷偷舍入来消除差异。
- 输入只允许固定小数位且不准舍入时，用 `setScale(scale, RoundingMode.UNNECESSARY)` 核对数值是否能精确表示。它允许去掉多余的零；如果接口也限制原始文字有几位小数，还要单独校验文字。业务确实允许舍入时，在约定的计算步骤显式指定规则，验收恰好一半的值和输出小数位。见 [Java BigDecimal](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html)。

## 全部满足不代表至少有一项

`Stream.allMatch` 对空流返回 `true`。若业务规则是「至少有一条记录，且每条都符合」，对同一批待判定记录分别判断非空与全部匹配，例如 `!items.isEmpty() && items.stream().allMatch(predicate)`。如果记录先经过过滤，不要用过滤前的集合大小替代非空判断。若业务允许空集合通过，不额外禁止。

验收分别覆盖空集合、全部匹配及至少一条不匹配。若先筛选记录，再加一例「原集合非空，但过滤后没有留下任何待判定记录」。见 [Java Stream.allMatch](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/stream/Stream.html#allMatch(java.util.function.Predicate))。

## 检查清单
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
