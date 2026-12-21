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

## 四位年份转 UTC 午夜时保留原年

合同要求把公历日期字段转换为 UTC 午夜，且允许四位年份 `0000` 至 `0099` 中的某些值时，不要直接用 `Date.UTC(year, month - 1, day)`：它会将 0 至 99 映射为 1900 至 1999。先按合同校验原文格式、整数分量和允许的年份范围；从 `new Date(0)` 开始用 `setUTCFullYear(year, month - 1, day)` 一次设置三个分量，再对照 `getUTCFullYear()`、`getUTCMonth()`、`getUTCDate()` 核验结果。设置方法仍会自动归一化无效月日，不能凭返回了时间戳就接受。仅需保存民用日期时，保留经校验的日期值，不擅自赋予 UTC 或本地午夜。

从实际导入与导出验证低年份和 0100 分界、合同允许的闰日、无效日期，以及更换进程时区后 UTC 结果不变。合同排除 0000 时单独验证拒绝；若包含则按该合同的年份约定核对。参见 [ECMAScript Date.UTC](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-date.utc) 与 [Date.prototype.setUTCFullYear](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-date.prototype.setutcfullyear)。

## 机器索引排序不依赖进程默认语言

如果导出或索引合同明确按 JavaScript 字符串的 UTF-16 码元顺序排序，先确认键已是字符串，再用比较函数 `a.id < b.id ? -1 : a.id > b.id ? 1 : 0`，按合同处理同键顺序或查重。不要用不指定语言的 `localeCompare` 替代：不同运行环境的默认语言可能改变同一批记录的顺序，且字形看似等价的标识不应被擅自视为同一键。这不保证等同于 Unicode 码点、UTF-8 字节、数据库排序规则或自然数字顺序；跨系统复用排序键时须先对齐合同。

给人阅读的姓名或标题按语言排序是不同需求，可显式指定语言和排序选项。机器顺序验收用实际索引或导出，在两个默认语言不同的进程比较结果，并覆盖大小写、相似但不同的键、颠倒输入顺序和空输入。参见 [ECMAScript 字符串比较](https://tc39.es/ecma262/multipage/abstract-operations.html#sec-islessthan) 与 [ECMAScript Intl 的 localeCompare](https://tc39.es/ecma402/#sup-string.prototype.localecompare)。

## 按业务键删除前区分未找到和首项

需要原地删除一条已匹配记录时，先用 `findIndex` 定位；下标小于 0 时走合同规定的未找到分支，不改集合。只有找到才调用 `splice(index, 1)`。直接把 `-1` 传给 `splice` 会删除非空数组的最后一项；`if (index)` 也不正确，因为首项下标 0 为假而 -1 为真。若合同要求生成新列表并删除所有匹配项，可用 `filter`，但不要把它用于只删除一条且可能有多项匹配的合同。

从实际删除入口验收首、中、末、目标不存在及空列表；查看删后列表，并按合同核对未找到时的状态及旧数据未变。参见 [ECMAScript Array.findIndex](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.findindex) 与 [Array.splice](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.splice)。

## 数组中的可变元素要分别创建

如果各槽位的对象或数组要独立修改，不用 `Array(n).fill(object)`：它会把同一个值写进每个槽位，填入对象时不会复制对象。用工厂逐个构造，例如 `Array.from({ length: n }, () => ({ values: [] }))`；每个槽位要独立的嵌套对象也在工厂内创建。填同一个数字、字符串等原始值时仍可用 `fill`；刻意共享对象时应明确这一约定。

验收修改一个槽位里的可变值，确认其他槽位不变，并覆盖空数组和单槽位。参见 [ECMAScript Array.prototype.fill](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.fill) 与 [Array.from](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.from)。

## 批量过滤时只丢弃真正缺失的值

输入合同只把 `null` 和 `undefined` 当成缺失时，不能用 `filter(Boolean)`：它还会删掉零时长、明确选择的 `false` 和合法空字符串。用显式判断，既保留有效数据，也让类型检查器知道结果不含缺失值：

```typescript
function isPresent<T>(value: T): value is NonNullable<T> {
  return value !== null && value !== undefined;
}

const observedSeconds = rawSeconds.filter(isPresent);
```

若业务还禁止空字符串或非有限数字，先按字段合同验证；「已提供」不等于「合法」。用实际消费结果验收缺失项被排除、合法的 `0` 或 `false` 被保留，以及全部缺失与空输入都得到空数组。参见 [ECMAScript Array.prototype.filter](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.filter) 和 [ToBoolean](https://tc39.es/ecma262/multipage/abstract-operations.html#sec-toboolean)。

选默认值也遵守同一字段合同。对于已经验证的值，只有 `null` 和 `undefined` 都代表缺失时，才用 `value ?? fallback`。如果 `null` 表示用户明确清空，就只对 `undefined` 使用默认值（例如 `value === undefined ? fallback : value`）；如果接口区分键存在与否，在解析入口先保留该区别。不要用 `value || fallback` 覆盖合法的 `0`、`false` 或 `""`，也不要把非法值都改成默认值。

从读取配置或设置的入口验收未提供、显式 `null`、有效的零或空值以及不合法输入；比较消费者实际收到的值。参见 [TypeScript 空值合并](https://www.typescriptlang.org/docs/handbook/release-notes/typescript-3-7.html#nullish-coalescing)。

## 整批校验时区分空槽和元素值

批量接口若要求每个下标都提供一个值，不能只用 `items.every(validate)`：它跳过不存在的下标，甚至会让全是空槽的数组通过。按下标从 `0` 到 `length - 1` 检查，先用 `Object.hasOwn(items, index)` 确认该位置由数组自身提供，再按合同验证该值。显式的 `undefined` 或 `null` 是存在的元素，是否允许由值规则决定；不把原型上继承的值当成已提供的位置。

要求整批成功才保存时，先检查完整批次再写入。走实际保存入口验收：首、中、尾空槽和全空槽按合同拒绝且旧结果不变；另测显式的 `undefined`、`null`、合法的 `0`，以及合同允许的空数组。若任务本来只遍历已有元素，不必强制数组密集。参见 [ECMAScript Array.prototype.every](https://tc39.es/ecma262/multipage/indexed-collections.html#sec-array.prototype.every)。

## 独立校验不要复用带游标的正则

多个请求各自用 `RegExp.test` 检查编号格式时，复用的校验正则不要带 `g` 或 `y`。这两个标志会从对象保存的 `lastIndex` 开始匹配；一次成功会推移游标，以致同一个合法编号下一次被拒绝。比如独立检查三位入库编号可用 `/^IN-[0-9]{3}$/`，不加 `g` 或 `y`。

确实需要逐次扫描**同一段文本**时才使用游标，把正则实例或扫描状态限定在这次扫描里，不和独立校验共用。走实际处理入口连续提交同一合法值、交错提交其他合法值和非法值，断言响应的状态与内容只取决于这次输入。参见 [ECMAScript RegExpBuiltinExec](https://tc39.es/ecma262/multipage/text-processing.html#sec-regexpbuiltinexec)。

## 按原样写入替换文本

把已验证的字符串按原样填入纯文本模板时，用回调返回替换值，例如 `template.replaceAll(marker, () => value)`，其中 `marker` 是模板约定的非空字符串。直接传 `value` 会按替换语法解释 `$$`、`$&` 等，即使查找用的不是正则。只替换首处时用 `replace` 的同类回调；确实需要捕获组或匹配文本展开时，才有意使用字符串替换语法。回调不会给 HTML 等输出上下文做编码。

从实际导出入口比较文本，覆盖多处匹配、无匹配、空值（合同允许时）和含 `$` 的合法文本；断言输出原样保留替换值，而不是只断言替换成功。参见 [ECMAScript 的 replaceAll](https://tc39.es/ecma262/multipage/text-processing.html#sec-string.prototype.replaceall) 与 [GetSubstitution](https://tc39.es/ecma262/multipage/text-processing.html#sec-getsubstitution)。

## 唯一编号批次先查重，再替换索引

导入合同要求一批中每个业务编号只出现一次时，例如重新导入库位名册，在尚未发布的 `Map` 里先用 `has(id)` 查重，再 `set(id, row)`。发现重复就按合同报错；只有整批通过才替换旧索引。直接用 `new Map(pairs)` 或反复调用 `set` 会用后项替换前项，不会报告重复。判断键是否存在用 `has`，不因对应值为空字符串或零而误判。只需要查重、不需要建索引时，用 `Set` 即可。

按业务约定的相等规则取键；只有合同要求忽略大小写、空白等差异时，才先统一表示再查重。如果合同允许同键合并或以后项覆盖，按该约定处理，不套用拒绝规则。数据库批次也必须保持其事务和唯一性约束，内存检查不能代替并发写入约束。参见 [ECMAScript Map.prototype.set](https://tc39.es/ecma262/multipage/keyed-collections.html#sec-map.prototype.set) 和 [Map.prototype.has](https://tc39.es/ecma262/multipage/keyed-collections.html#sec-map.prototype.has)。

通过实际导入入口检查相邻及隔行重复、内容相同的重复、合法空字段和无重复批次；验收拒绝后旧索引未被替换，且合法批次的条数和字段都正确。空批按合同单独验收。

### 多字段编号按字段组成键

如果唯一性取决于两个已校验的字符串字段，查重时可用外层 `Map<string, Set<string>>`：先按第一字段取集合，再按第二字段查询；需要按复合键查记录时用嵌套 `Map` 存值。不要直接用 `first + "|" + second` 作为键，除非字段合同保证分隔符不可能产生歧义；例如 `("A|B", "C")` 和 `("A", "B|C")` 都会得到同一个字符串。若已有无歧义的复合键编码，沿用并核对字段类型、顺序和相等规则。

保留合同允许的空字段与原文，不擅自合并大小写或看起来相同的字符串。用实际导入和输出验收：分隔符出现在任一字段仍不混同，第一或第二字段相同但另一字段不同仍可提交，真正重复的完整键拒绝且保留旧结果。参见 [ECMAScript 的 Map 和 Set](https://tc39.es/ecma262/multipage/keyed-collections.html)。


## 有顺序的业务列表用数组传递

如果返回列表必须保留扫描、登记等输入顺序，直接从有序数组生成响应；同时需要按编号查找且要按录入顺序遍历时，用 `Map` 建索引，再以 `[...index.values()]` 生成响应数组。不要把列表转成以业务编号为键的普通对象，再用 `Object.values` 还原顺序。普通对象会把符合数组索引规则的字符串键先按数值升序枚举。例如按 `"10"`、`"2"`、`"01"` 录入，枚举顺序会变成 `"2"`、`"10"`、`"01"`。

仅需要按编号查询且结果没有顺序约定时，不必替换现有对象接口。用 `Map` 前明确是否允许重复编号；要求唯一时先查重。需要按业务字段排序时明确比较规则，不用录入顺序代替。验收解析实际响应，比较完整条目和顺序；覆盖逆序数字形编号、前导零与字母编号、空列表。参见 [ECMAScript 普通对象键顺序](https://tc39.es/ecma262/multipage/ordinary-and-exotic-objects-behaviours.html#sec-ordinaryownpropertykeys) 与 [Map 值迭代](https://tc39.es/ecma262/multipage/keyed-collections.html#sec-map.prototype.values)。

### 分组键需要保留类型时使用 Map

同一导出若允许数字编号 `0` 和文本编号 `"0"` 表示不同分组，先按合同验证键，再用 `Map` 分组。在目标运行时及 TypeScript 类型库均支持时，可用 `Map.groupBy(rows, row => row.key)`；不支持时用标准 `Map` 循环，按首次遇见的键建组，不需添加依赖。不要用 `Object.groupBy` 或普通对象键替代：数字键会转成字符串，并可能与同形文本合并。只有合同明确把编号统一成字符串时，才先规范化再分组。

合同要求按首次出现顺序且保留键类型时，导出为带 `key` 字段的组数组，不转成 JSON 对象。用实际导出核对数字零和文本零、交错的同组记录、数字外形的文本键、空输入和不合法编号；核对每组键类型、组顺序和组内记录。参见 [ECMAScript Object.groupBy](https://tc39.es/ecma262/multipage/fundamental-objects.html#sec-object.groupby) 和 [Map.groupBy](https://tc39.es/ecma262/multipage/keyed-collections.html#sec-map.groupby)。

### 取交集时按指定列表保留顺序

需要从一个有序列表筛出另一集合也包含的编号时，显式遍历约定的列表，用另一个集合的 `has` 做判断。例如同一个编号只输出一次且按左侧首次出现顺序时，可写 `[...new Set(left)].filter(id => allowed.has(id))`。合同允许重复时直接过滤原数组，不用 `Set` 改变重复次数。

`leftSet.intersection(rightSet)` 能算集合交集，但结果采用较小集合的遍历顺序；大小相等时采用接收者顺序。例如左侧 `b,a,c`，右侧 `a,b`，结果是 `a,b`。只关心成员、目标环境支持时仍可以用它。验收比较实际导出的完整数组，覆盖右侧比左侧小且同项反序、右侧变大而匹配项没变、等长、重复、空输入及无匹配。参见 [ECMAScript Set.prototype.intersection](https://tc39.es/ecma262/multipage/keyed-collections.html#sec-set.prototype.intersection)。
