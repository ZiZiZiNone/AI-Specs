# PHP 代码风格与静态分析规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则

1. **严格类型与现代语法**：PHP 源文件先写 `<?php`，第一条 PHP 语句必须是 `declare(strict_types=1);`；使用 PHP 8.3+ 基线（注：PHP 8.2 安全支持将于 `2026-12-31` 结束）下的 `readonly` DTO、构造器属性提升与明确参数/返回类型，禁止无类型混用数组充当核心业务 DTO。
2. **编码标准与格式化**：严格遵守 PER Coding Style 2.0 / PSR-12，使用 Laravel Pint（`vendor/bin/pint --test`）或 PHP-CS-Fixer 统一校验。
3. **静态分析门槛**：CI 必须通过 PHPStan（推荐 Level 8，存量项目不低于 Level 6）或 Psalm，禁止无理由添加 `@phpstan-ignore-next-line`。
4. **函数复杂度量化上限**：单个方法建议 ≤ 50 行、圈复杂度 ≤ 10、参数 ≤ 4 个（超出封装为 `readonly` DTO）。
5. **禁止 `global` 与魔法变量**：严禁在业务与测试代码中使用 `global $xxx` 或可变变量 `$$name`。

业务项目的实际校验步骤见 [PHP 测试规范](testing.md#规则)。

## foreach 按引用迭代后的解绑

遍历中要更新数组元素时，优先按键写回明确的元素，不让循环变量持有引用。若确实需要 `foreach ($items as &$item)`，在退出循环后用 `unset($item)` 解除引用再复用变量；否则它仍指向最后绑定的数组元素，后续同名赋值或按值遍历可能覆盖该元素。若循环内的异常处理可能继续使用该变量，同样要保证解绑。

验收连续运行一次更新遍历和一次复用同名变量的只读遍历，核对只读结果及原数组内容；覆盖空数组、单项和尾部值不同的多项输入。参见 [PHP foreach 手册](https://www.php.net/manual/en/control-structures.foreach.php)。

## 固定类型的枚举做严格成员比较

当合同限定标识类型和值时（例如文本货位码，或整数状态号），使用 `in_array($value, $allowed, true)`。默认的宽松比较会把不同类型或不同表示的数字值视为相同；`declare(strict_types=1)` 不会改变 `in_array` 的默认行为。若接口允许将数字文本转为整数，先按接口格式和范围验证、显式转换，再做严格比较；不要以关闭严格模式替代转换规则。

验收覆盖有效值与相邻无效值、`0` 与 `"0"`、有前导零的码及不允许的类型。保留合同指定的类型，不一律转为整数或字符串。参见 [PHP in_array](https://www.php.net/manual/en/function.in-array.php)。

只判断是否存在，用 `in_array`；需要得到匹配键时，用 `array_search($value, $items, true)`。只在返回值严格等于 `false` 时视为未找到；不能用 `if ($key)` 或 `== false`，因为合法的键可能是 `0` 或空字符串。它只返回第一个匹配键；若合同要处理全部匹配，不能只处理一次搜索结果。

从实际更新或删除入口验收首项（键 `0`）、合同允许的空字符串键、找不到时不改原数组、同值多项及同形不同类型的值。参见 [PHP array_search](https://www.php.net/manual/en/function.array-search.php)。

### 差集需要区分值类型时用严格成员判断

如果合同把整数编号 `8` 和字符串编号 `"8"` 当作不同项，批量排除时不要用 `array_diff`：它比较各值转成字符串后的内容，删除其中一种会连另一种一起删。先验证两边都属于允许的类型；对规模可控的列表，用 `!in_array($id, $excluded, true)` 逐项保留。数据量大时，可为已验证的整数和字符串分别加不同类型前缀后建索引；不能用未加区分的原值直接作 PHP 数组键。若业务本来把两种编号视为同一项，应先按合同规范化，不强制保留类型差异。

验收用真实输出比较值、类型和顺序，包含数字与数字字符串、零、允许的空串、原列表的重复项、删空和无匹配。若结果合同是 JSON 列表，按已定义的列表边界连续重编号，不把它当作需保留键的映射。参见 [PHP array_diff 的比较规则](https://www.php.net/manual/en/function.array-diff.php) 与 [in_array 的严格模式](https://www.php.net/manual/en/function.in-array.php)。

### 文本编号按字节排序时用字符串比较

若编号必须保留原文，且导出合同明确按文本字节顺序排序，先验证编号是字符串，再在行比较器里用 `strcmp($a['code'], $b['code'])`。不要用 `$a['code'] <=> $b['code']`：两项都是数字字符串时会按数值比较，例如 `"2"` 会排在 `"10"` 前，`"08"` 和 `"8"` 还会被判等。只使用 `strcmp` 返回值的正负和零，不依赖具体数值。真正要求数值大小或按语言习惯排序时，改用相应的数值或本地化比较。

从实际导出入口比较完整记录顺序，覆盖 `"0"`、前导零、大小不同的数字文本、相等编号与空列表。相等时，若需保留输入顺序，PHP 8 及以上的 `usort` 可保序；若跨次导出也要顺序一致且输入顺序不固定，则按合同补唯一的次级排序键。参见 [PHP 比较运算符](https://www.php.net/manual/en/language.operators.comparison.php)、[strcmp](https://www.php.net/manual/en/function.strcmp.php) 与 [usort](https://www.php.net/manual/en/function.usort.php)。

### 查找子串要区分开头位置与未找到

在 PHP 8 及以上，只需要判断是否包含区分大小写的固定子串时，用 `str_contains($text, $needle)`。需要位置时用 `strpos($text, $needle)` 并以 `$offset === false` 判断未找到。返回 `0` 表示从开头匹配，不能用 `if (!$offset)` 判未找到。位置是字节偏移；如果消费者需要字符位置，先确定编码并使用相应的多字节 API，不把字节下标交给字符索引。

空搜索串本身会匹配。如果字段合同要求非空，在调用前明确拒绝 `$needle === ''`，不把合法的 `"0"` 当空值。走实际检索入口验收开头、中间、未找到、空文本、合同规定的空搜索串行为；输出位置时另测匹配前有多字节字符。参见 PHP 手册的 [str_contains](https://www.php.net/manual/en/function.str-contains.php) 与 [strpos](https://www.php.net/manual/en/function.strpos.php)。

## 一次填入多个纯文本占位符

合同要求只替换原模板中的占位符、不给替换结果再套一轮时，用双参数 `strtr($template, $valuesByMarker)`，其中键是模板约定的非空标记，值是已验证的文本。它优先匹配更长的键，也不会再次查找新写入的值。数组形式的 `str_replace` 会按顺序在上一步结果上继续替换，某个值恰好含后续标记时会改变原值。确需分步转换时则明确执行顺序，不用单次替换代替；这两种做法都不替代 HTML 等输出编码。

从实际导出入口比较字面结果，覆盖重复标记、无匹配、合同允许的空值、替换值含另一个标记；若允许标记重叠，再测长短键。参见 [PHP strtr](https://www.php.net/manual/en/function.strtr.php) 和 [str_replace](https://www.php.net/manual/en/function.str-replace.php)。

### 匹配由正则决定时，原样替换用回调

固定占位符仍按上一节处理。匹配位置确实需要正则，而替换文本只能按原样插入时，用 `preg_replace_callback($pattern, static fn (): string => $text, $subject)`。不要把这段文本直接传给 `preg_replace` 的替换参数：例如 `$1`、`${1}` 或 `\1` 会被当成分组引用。只有替换合同明确使用分组引用时，才传入固定的替换模板。

返回值严格等于 `null` 才按正则错误处理；空字符串和无匹配时返回原文不是错误。整份必须成功时，失败不能覆盖旧文件。走实际导出验收字面的分组标记、重复命中、无匹配、合法空结果、用 `u` 模式处理损坏 UTF-8 的失败；按原样比对输出。参见 [PHP preg_replace_callback](https://www.php.net/manual/en/function.preg-replace-callback.php) 和 [preg_replace](https://www.php.net/manual/en/function.preg-replace.php)。

## 记录字段与函数参数要显式对应

PHP 8.0 及以上把字符串键的解包参数当作命名参数，例如 `render(...$fields)` 不会忽略记录里的元数据键；不对应的名字会报错。`call_user_func_array` 也按字符串键提供命名参数。若输入是导入记录或配置，而不是为这个函数准备的参数表，先按数据合同验证，再在调用处按字段显式传参。例如字段提供时调用 `render(start: $row['start'], end: $row['end'])`；若合同允许省略 end 并沿用函数默认值，省略时调用 `render(start: $row['start'])`。

不要先用 `array_values` 抹掉业务字段名再按位置转发；字段顺序一变，值就可能进错参数。只有调用方本来提供的是位置参数列表，才按列表顺序转发；确实以命名参数表为合同的接口则按目标签名验证名字和值。走实际输入和输出路径验收字段顺序互换、含允许的元数据、缺可选字段、合法的 `"0"` 或空值、以及非法值；整次导出失败时确认旧文件不被覆盖。参见 [PHP 函数参数](https://www.php.net/manual/en/functions.arguments.php) 与 [call_user_func_array](https://www.php.net/manual/en/function.call-user-func-array.php)。

## 固定日期字段先检验格式和日历值

接口只接受四位年份的 `YYYY-MM-DD` 日历日期时，先要求字符串，再检查完整的 ASCII 数字格式和分隔符。例如用 `\A([0-9]{4})-([0-9]{2})-([0-9]{2})\z` 取得年、月、日，然后按月、日、年的次序调用 `checkdate`。若业务还限制年份或日期区间，在保存前单独校验；如果仅需日历日期，通过后保留原值，不引入当前时刻或时区。

不要只看 `DateTimeImmutable::createFromFormat` 是否返回对象：有些无效日期会溢出成下一月的有效日期。实际需要日期对象时，按所需格式解析并检查错误、警告和格式回写；不要把溢出后的结果当作原始日期已通过。用实际保存入口验收合法闰日、非法闰日、零月或零日、尾部换行及未补零字段；拒绝不得改变旧数据。参见 [PHP checkdate](https://www.php.net/manual/en/function.checkdate.php) 与 [DateTimeImmutable::createFromFormat](https://www.php.net/manual/en/datetimeimmutable.createfromformat.php)。

## 按月重复时保留原始日号

如果合同规定每月用原始日号、当月没有该日则用月末，从已校验的原日期取得日号。例如原日期是 1 月 31 日，2 月用 28 或 29 日，3 月恢复 31 日。不要在 31 日直接执行 `modify('+1 month')`，PHP 会把超出的天数进位到再下一个月；也不要用上一次缩短后的日号推算下一次。

计算第 N 期时，先把原日期移到原月 1 日，再增加 N 个月，取得目标年月；以原日号与目标月天数（`format('t')`）的较小值作为目标日。这里是日历日期，假定 N 已按合同检查；固定天数间隔或遇假期推迟另按合同处理。验收实际读取生成的多期结果，覆盖 28/29/30 天的月份、跨年和短月后恢复原日号。参见 [PHP DateTimeImmutable::modify](https://www.php.net/manual/en/datetimeimmutable.modify.php) 与 [DateTimeInterface::format](https://www.php.net/manual/en/datetime.format.php)。

### 生成重复日程时明确结束点是否包含

以开始、间隔和结束构造 `DatePeriod` 时，默认起点包含、终点不包含。合同要求在恰好到达结束点时也生成该期，PHP 8.3+ 可显式传 `DatePeriod::INCLUDE_END_DATE`（自 PHP 8.2 引入，8.2 安全支持将于 `2026-12-31` 结束）；它不会在间隔没有落到结束点时额外补一期。相邻窗口的合同若是「前一段不含结束点」，保留默认，不使用包含两端来拼接窗口。不支持该选项的版本，可按已校验的正向间隔枚举并显式比较边界。

先统一端点的业务时区，按合同校验区间和期数上限，再实际读取日程输出。验收恰好达到终点、未落在终点、起止相同、反向区间，以及当地时间跨夏令时的情况；遇非法输入时不改旧日程。此规则不改变「按月重复时保留原始日号」的业务算法。参见 [PHP DatePeriod 构造函数](https://www.php.net/manual/en/dateperiod.construct.php)。

## 检查清单

- [ ] 单方法无超长嵌套，无 `global` 变量
