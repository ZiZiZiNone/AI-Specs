# Java 17/21+ 风格与复杂度规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 优先使用 `record`、`sealed interface`、`Optional`（仅作返回值不作字段/入参）；金额用 `long`（约定的最小单位）或 `BigDecimal`（禁 `double`/`float`）；单方法 ≤ 50 行、参数 ≤ 4 个。

## 金额与小数位

- 接口约定用整数表示时，按声明的最小单位读写；用 `BigDecimal` 时，从已校验的十进制文本或整数最小单位构造，不先经过 `double` 再转回十进制。
- 输入只允许固定小数位且不准舍入时，用 `setScale(scale, RoundingMode.UNNECESSARY)` 核对数值是否能精确表示。它允许去掉多余的零；如果接口也限制原始文字有几位小数，还要单独校验文字。业务确实允许舍入时，在约定的计算步骤显式指定规则，验收恰好一半的值和输出小数位。见 [Java BigDecimal](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html)。

### 判断十进制数值相等时不比较小数位表示

合同只关心数值时，用 `a.compareTo(b) == 0` 比较两个非空 `BigDecimal`；缺值先按合同处理。`2.0` 和 `2.00` 数值相同，但 `equals` 还比较小数位，只用于同样要求小数位相同的合同。若要求原始文字一致，比较经过校验的原文；不转成 `double` 再比较，以免不同精确数值变成同一个近似值。

按数值去重不能把原对象直接交给默认哈希集合。合同固定小数位时按约定精确标准化键；允许不定小数位且只比较数值时，可用 `stripTrailingZeros()` 生成键。不靠舍入合并不同数值；去零后的键可能带负小数位（例如 `600.0` 变为 `6E2`），不替代原文或输出格式。用实际对账或导入核对同值不同小数位、零、负值、恰好不等和大整数，并确认比较或去重不会改写应保留的格式。参见 [Java BigDecimal.compareTo](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html#compareTo(java.math.BigDecimal)) 与 [equals](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html#equals(java.lang.Object))。

### 固定小数位的文本输出不要带指数

如果 CSV 等机器可读文本约定固定小数位且不接收指数，先按合同用 `setScale` 确定小数位和舍入行为，再用 `toPlainString()` 输出。只固定小数位还不够：`toString()` 仍可能把八位小数的零写成 `0E-8`、把 `0.00000001` 写成 `1E-8`。不先调用 `stripTrailingZeros()` 破坏约定的尾随零。允许指数的消费者按自身格式，不强制套用此写法。

按入口合同限制数值范围及输出小数位，不让任意规模的数值展开为无界文本。用实际导出结果核对零、正负微小值、普通值和补零，禁止舍入时还要测额外位非零而被拒绝；要求全部成功才发布时，失败不得覆盖旧结果。参见 [Java BigDecimal.toPlainString](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html#toPlainString())。

### 十进制除法的输出小数位不能由输入碰巧决定

如果一个结果在约定阶段须舍入到固定小数位，直接使用 `amount.divide(divisor, scale, roundingMode)`，例如按合同用两位小数和 `HALF_EVEN`。只传 `RoundingMode` 的重载沿用被除数的 `scale()`，因此 `1` 与 `1.00` 除以同一个数可能得到不同结果。只传除数会要求精确商；商是无限循环十进制时会报错，不能当作固定小数位的舍入方法。若合同要求精确值、有效数字或其他阶段才舍入，则按其要求选择，不提前舍入。

用真实报表入口验收同值不同输入小数位、循环小数、正负中点、零和除数为零，核对输出值及小数位；失败不替换上一份结果。参见 [Java BigDecimal.divide](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html#divide(java.math.BigDecimal,int,java.math.RoundingMode))。

## 有符号偏移分桶时按约定选择取整方向

若合同把整数偏移按**正宽度**分到连续的半开区间，并让原点前一格属于上一桶，用 `Math.floorDiv(offset, width)` 算桶号，用 `Math.floorMod(offset, width)` 算桶内非负位置。例如宽度为 60 时，偏移 `-1` 属于桶 `-1`，桶内位置是 59；整数 `/` 和 `%` 则得到 0 和 -1。只有合同确实要求向零截断时才沿用普通整数除法；不要改用浮点数再取整来处理大整数。

先验证宽度大于零，偏移与宽度在目标类型内；如果偏移由两个坐标相减得到，需另检查减法是否溢出。桶号可表示不等于用桶号乘宽度就能安全重建边界。走实际导出比较桶号和桶内位置，覆盖原点前一格、两侧整边界、原点、极小的合法整数和非法宽度，失败不得覆盖旧结果。参见 [Java Math.floorDiv](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Math.html#floorDiv(long,long)) 与 [Math.floorMod](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Math.html#floorMod(long,long))。

## 全部满足不代表至少有一项

`Stream.allMatch` 对空流返回 `true`。若业务规则是「至少有一条记录，且每条都符合」，对同一批待判定记录分别判断非空与全部匹配，例如 `!items.isEmpty() && items.stream().allMatch(predicate)`。如果记录先经过过滤，不要用过滤前的集合大小替代非空判断。若业务允许空集合通过，不额外禁止。

验收分别覆盖空集合、全部匹配及至少一条不匹配。若先筛选记录，再加一例「原集合非空，但过滤后没有留下任何待判定记录」。见 [Java Stream.allMatch](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/stream/Stream.html#allMatch(java.util.function.Predicate))。

## 解析日历日期时拒绝无效日期

若业务要求日期无效就拒绝，不要让自定义 `DateTimeFormatter.ofPattern(...)` 的默认解析方式把超出当月的日子修正到月末。对于不带时区或时刻的日期，用 `LocalDate` 和严格解析；已有 ISO 日期合同可用 `DateTimeFormatter.ISO_LOCAL_DATE`，自定义年月日模式可用 `DateTimeFormatter.ofPattern("uuuu-MM-dd", Locale.ROOT).withResolverStyle(ResolverStyle.STRICT)`。无纪元字段的合同使用 `uuuu`（连续年份）；`yyyy` 是纪元内年份，直接换成严格模式可能连合法日期也无法解析。

验收同时覆盖合法闰日、非闰年的同一天、只到 30 日的月份以及格式错误。若合同还限制年份范围或固定的文本字符数，另按合同校验，不把日历合法当成文本格式已验证。参见 [Java DateTimeFormatter](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/DateTimeFormatter.html) 和 [ResolverStyle](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/format/ResolverStyle.html)。

## 需要调整集合时取得可变列表

`Stream.toList()` 返回不可修改的列表。`Arrays.asList(array)` 对对象数组返回固定长度的列表视图：不能执行改变列表长度的新增或删除，替换成员、重排会写回原数组，原数组的成员替换也会反映到列表。不要求与原数组隔离且不改长度时可直接使用这个视图。

若调用方需要独立新增、删除或重排，在掌握所有权的调用层取得可变列表：从流收集用 `collect(Collectors.toCollection(ArrayList::new))`，已有列表用 `new ArrayList<>(list)`，对象数组用 `new ArrayList<>(Arrays.asList(array))`。不要把 `Collectors.toList()` 当成可变性保证；只读流结果仍可直接用 `Stream.toList()`。复制只隔离成员与顺序，不复制可变元素本身。

验收从实际消费者新增、删除、替换成员及重排，并核对来源列表或数组未变化；再修改源数组某个成员，确认独立结果不变。覆盖空、单项、重复项及合同允许的空元素。参见 [Java Stream.toList](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/stream/Stream.html#toList())、[Collectors.toCollection](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/stream/Collectors.html#toCollection(java.util.function.Supplier)) 和 [Arrays.asList](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Arrays.html#asList(T...))。

### 整数列表按值删除时不要把值传成索引

在可修改的 `List<Integer>` 中按业务编号删除第一条匹配记录时，用 `items.remove(Integer.valueOf(id))` 并检查是否找到。传入原始类型 `int` 会选中 `remove(int index)`，删除同下标的一项或越界，不是按值删除。若合同要求删除指定位置，就保留索引重载；需要删除所有出现项时，用按值判断的 `removeIf` 等方式，不把「首次删除成功」当成全部删完。

走实际更新入口验收合法 0、编号刚好也是有效索引但对应其他记录、重复编号、编号大于列表长度及未找到。核对删除结果、剩余内容和顺序；没有目标时不修改原记录。参见 [Java List.remove(int)](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/List.html#remove(int)) 和 [List.remove(Object)](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/List.html#remove(java.lang.Object))。

## 保留列表分段时复制，不把视图当快照

`list.subList(from, to)` 返回原列表的视图。结果若要保存、排队或交给后续调用而保持分段时的成员及顺序，就在原列表稳定时复制。例如不允许空元素且结果只读时用 `List.copyOf(list.subList(from, to))`；若允许空元素或结果需要独立编辑，先用 `new ArrayList<>(list.subList(from, to))`，再按合同决定是否限制修改。只在需要共享原列表的视图且原列表的后续用法符合视图约定时保留 `subList`。

复制只隔离列表结构，不会复制可变元素；若还要保留创建时的字段值，应把元素转成业务快照。验收应在生成分段后修改原列表的元素或长度，再走消费者核对分段结果；覆盖空区间、只读或可编辑约定，以及合同允许的空元素。参见 [Java List.subList](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/List.html#subList(int,int)) 和 [List.copyOf](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/List.html#copyOf(java.util.Collection))。

## 协议标记不随机器语言大小写转换

如果接口合同允许 ASCII 标记大小写不敏感（例如导出格式代号 `INVOICE`），先验证允许的字符范围，再用 `toLowerCase(Locale.ROOT)` 或 `toUpperCase(Locale.ROOT)` 获得统一标记并检查允许值。无参数的大小写转换使用默认地区；同一个输入在英语和土耳其语环境可能被转换成不同值。若合同要求区分大小写，不转换；人名和本地化展示继续按实际语言处理，不套用协议标记规则。

用目标 Java 启动独立进程，至少在英语和土耳其语默认地区（如 `-Duser.language=tr`）运行相同入口，核对大小写混用的合法标记、未知值、空值，以及合同只允许 ASCII 时的非 ASCII 输入。见 [Java String.toLowerCase](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/String.html#toLowerCase())。

## 严格布尔文本先校验允许值

配置或导入字段如果只接受文本 `true` 和 `false`，在输入边界分别识别两个合法值，其他值按合同报错。不要单用 `Boolean.parseBoolean` 或 `Boolean.valueOf(String)` 校验：它们忽略大小写识别 `true`，而把 `false`、拼错、空串和 `null` 都判为假。对区分大小写的合同，用 `"true".equals(value)` 和 `"false".equals(value)` 分支，剩余分支拒绝。若合同允许大小写变化、去空格或缺省，分别按合同处理，不让非法非空文本触发缺省。布尔类型已经由解析器严格校验时，不转回字符串重验。

从实际配置加载或导入入口验证两个合法值、缺字段、空串、未知值及合同规定的大小写和空白。整份配置或批次必须全部合法时，验证拒绝不会覆盖旧结果。参见 [Java Boolean.parseBoolean](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Boolean.html#parseBoolean(java.lang.String))。

## 只有缺值才执行后备操作

`Optional` 已有值时，若要避免读取文件、查询或重新计算等后备动作，用 `value.orElseGet(() -> loadFallback())`。调用 `value.orElse(loadFallback())` 会先求参数值，即使已有结果也会执行后备动作；后备读取失败甚至会让本来可以成功的路径报错。已有常量或已计算好的默认值仍可用 `orElse(defaultValue)`。非空的空字符串如属于合法值，不为触发回退而改成 `Optional.empty()`。

验收走实际读取入口，核对有值时后备调用零次，缺值时执行一次，并分别测后备资源正常和不可用。只有缺值分支需要后备资源；其失败按业务合同处理，不悄悄吞掉。参见 [Java Optional.orElseGet](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Optional.html#orElseGet(java.util.function.Supplier))。

## 整数排序键不用相减比较

比较两个 `int` 或 `long` 排序键时，用 `Integer.compare`、`Long.compare`，或为对象用 `Comparator.comparingInt`、`comparingLong`。不要返回 `left - right`，也不要先相减再取符号：两端值都合法，差仍可能越界并把顺序反过来。

有并列规则时用 `thenComparingInt` 等明确下一排序键。若只让主键降序，把 `reversed()` 接在主比较器上，再附加次比较器。用实际列表或优先队列入口核对最小值、最大值、零、并列和完整输出顺序。参见 [Java Comparator](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Comparator.html)。

## 精确计算两个 int 的差值时先转 long

如果业务需要两个有符号 `int` 的实际差值（例如两次校准读数的偏差），在减法之前把任一操作数转成 `long`：`long delta = (long) before - after`。若只关心偏差大小，再用 `Math.abs(delta)`。不要写 `(long) (before - after)`：减法已在 `int` 中溢出，事后无法恢复。也不要直接 `Math.abs(int差值)`：传入 `Integer.MIN_VALUE` 时仍返回负值。

两个 `int` 的差一定能放进 `long`；这不适用于两个任意 `long`。输出必须是 `int` 时，在结果边界按合同处理超范围，不直接强转。只判断大小顺序时用上一节的比较方法，不另算差值。验收从实际输入核对零、负值、同值、最小与最大值组合，以及结果因超出 `int` 范围仍应输出或拒绝的路径。见 [Java Math.abs(int)](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Math.html#abs(int))。

## 分隔记录不要吞掉末尾空字段

解析不支持引号和转义、按固定非空分隔符拆字段的记录时，如果空字段与缺列含义不同，用 `line.split(Pattern.quote(delimiter), -1)` 保留末尾空字段；单参数 `split` 会丢弃它们。分隔符确实是正则时不使用 `Pattern.quote`。拆分后先按合同核对字段数量，再验证字段值；不要补空字段掩盖缺列，也不要用正数上限把多余字段藏到最后一列。

验收从实际导入入口覆盖首、中、末空字段，以及缺列、多列和空行。若允许分隔符出现在引号或转义内容内，应使用符合该格式的解析器，不套用此写法。参见 [Java String.split](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/String.html#split(java.lang.String,int))。

## 必须执行的校验不要放在 Stream 的中间操作里

如果导入要求每条记录在发布前都经过校验，不用 `rows.stream().peek(this::validate).count()`。如果 `count()` 能由集合大小直接计算，可能不遍历记录，坏数据也会得到正常计数。不要换成 `map` 或添加无意义的 `filter` 来阻止优化。对已选定的列表先用普通循环逐条验证，再取大小并发布。如果匹配条件本来就是查询的一部分，可用无副作用的 `filter` 计算符合条件的条数；这不等于验证或处理全部输入。

通过实际导入入口验收空批次、全合法、坏记录出现在前中后等情形。拒绝时检查旧结果保持不变；不能只断言返回的条数。参见 [Java Stream.count 的 API 说明](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/stream/Stream.html#count())。

## 判断文件是否变化要比较内容

如果导出程序只在文件**字节内容**变化时才替换旧文件，而且两份文件在比较期间不会改写，在 Java 17 及以上可用 `Files.mismatch(oldFile, candidate) == -1L`。长度相同不代表内容相同。`Files.mismatch` 返回首个不同字节的位置；一份是另一份的前缀时返回较短长度；仅内容相同时返回 `-1L`。

先完成并关闭候选文件，再比较两份不同的文件。如果两份内容已经是内存中的 `byte[]`，可直接用 `Arrays.equals`，无需为比较额外写文件。读取失败按合同处理，不报告为「内容相同」，也不把比较当作原子发布。若只需要比较解析后的数据而不关心编码、换行等变化，按解析后的字段比较，不能套用字节相等。用实际导出入口验收完全相同、等长但内容不同、长短不同、空文件和无法读取，核对最终文件内容以及是否触发替换。参见 [Java Files.mismatch](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html#mismatch(java.nio.file.Path,java.nio.file.Path))。

## 按实际时刻比较时使用时间线语义

两条带偏移的时间可以表示同一时刻。Java 中，判断这一点可用 `OffsetDateTime.isEqual`，按时刻去重可用 `toInstant()` 作为键；如果合同还包含设备、站点等身份字段，则把它们一起放进键。不要按 `OffsetDateTime.equals` 或本地钟表时间去重：前者保留偏移差异，后者可能把不同时刻合并。需要输出原始偏移时保留原值，不必把展示字段全部改为 UTC。

仅按实际时刻排序时，用 `OffsetDateTime.timeLineOrder()` 或按 `toInstant()` 比较。`compareTo` 会进一步比较同一时刻的本地时间；合同要求相同时刻保持输入次序时，用稳定的 `List.sort`，把上述比较器用于每条记录的时间字段，不让偏移代替次序。合同明确按本地日期时间或偏移分组时，不套用时刻规则。用实际导入与输出核对同一时刻的不同偏移、同一钟表时间的不同时刻、纳秒差、逆输入与非法日期；确认去重保留合同指定的记录。参见 [Java OffsetDateTime](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/time/OffsetDateTime.html)。

## 仅缺键时使用默认值，保留显式 null

在允许 null 值的 `Map` 中，如果合同约定缺键表示继承默认值，显式 null 表示清除，用 `settings.getOrDefault(key, defaultValue)` 读取已经准备好的默认值。直接用 `get(key) == null` 或 `Optional.ofNullable(settings.get(key))` 会把这两种状态合并。需要按需计算默认值时，先用 `containsKey(key)` 分流，不把有副作用的计算直接作为实参；这条做法面向普通读法或受控快照，不代替并发更新的原子操作。

若容器不允许 null，改用明确的清除状态；如果合同本来就把 null 当缺失，则不要保留一个多余状态。走实际配置读入和输出入口验收：缺键使用默认值、显式 null 清除、合法空字符串及零不丢、普通值读回不变。参见 [Java Map.getOrDefault](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Map.html#getOrDefault(java.lang.Object,V)) 与 [Optional.ofNullable](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Optional.html#ofNullable(T))。

### 一对一映射允许 null 时按键是否存在查重

导入合同要求每个非空业务键唯一、值可为 `null` 时，验证当前行后，先用 `containsKey(key)` 查重，再向允许空值的映射 `put(key, value)`。若要保留输入顺序，选 `LinkedHashMap`。不要用 `get(key) != null` 或 `putIfAbsent` 的返回值证明键没出现：已有的空值会被当作未填。OpenJDK 21 的 `Collectors.toMap` 不接收空值，不能把合法空值抛出的异常当作重复键错误。若值本来禁止为 null，则在写入前按合同拒绝；有意允许同键合并则按合并合同实现。

走实际导入验收首次空值、空值之后的同键记录、同键普通值、合法空串和零、输入顺序与空批；拒绝整批时核对旧结果保留。参见 [Java Map](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Map.html)、[LinkedHashMap](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/LinkedHashMap.html) 与 [OpenJDK 21 Collectors](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/util/stream/Collectors.java)。

### 批次内复用查无结果，不能把查询失败缓存为空

同一个有界批次内，若相同键允许复用查询结果，用批次内的局部 `Map<K, Optional<V>>` 区分「尚未查询」「查到值」和「确认查无结果」。例如在串行处理中用 `cache.computeIfAbsent(key, loader)`，让加载器返回 `Optional.empty()` 表示明确查无。直接让加载器返回 `null` 不会保存该键；下一次仍会查询。合法的零、空字符串等业务值按合同保留在 `Optional` 中。

读取或解析失败不是查无，不捕获后返回空值。如需传递受检异常，可在批次编排中显式读取、仅成功后写入缓存，保留原错误。这是批次内且允许复用同一视图的做法，不用于要求每次重新读取或跨请求共享的缓存。走实际查询入口核对重复查有、重复查无、合法空或零、先出错后恢复；同时断言结果、失败类型和实际读取次数。参见 [Java Map.computeIfAbsent](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Map.html#computeIfAbsent(K,java.util.function.Function))。

## 文本转 UTF-8 字节时不要静默替换非法输入

如果入口已有完整 Java 字符串，输出合同要求转换为 UTF-8 字节且禁止替换，用 `StandardCharsets.UTF_8.newEncoder()` 并在编码失败时拒绝发布；可显式设置 `onMalformedInput(CodingErrorAction.REPORT)` 和 `onUnmappableCharacter(CodingErrorAction.REPORT)`。不要把 `text.getBytes(StandardCharsets.UTF_8)` 当作严格校验：遇到无法编码的输入（例如未配对的 UTF-16 代理项）会使用替换字节，可能写出看似有效却已变样的文字。

小而有界的内容可以先完整编码成功，再交给现有的发布步骤；流式大文件用受控临时输出，不把未经完整校验的字节当成品。合同允许替换时明确替换规则，不用这条来拒绝。验收用实际输出比对空字符串、中文和补充平面字符的准确字节；再验证未配对的高、低代理项会失败，失败不覆盖旧文件。参见 [Java String.getBytes](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/String.html#getBytes(java.nio.charset.Charset)) 与 [CharsetEncoder](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/charset/CharsetEncoder.html)。

## 只需要排序时，不用 TreeSet 代替列表

Java 的 `TreeSet` 会把比较器返回 0 的元素当成同一个集合元素，即使两条业务记录的其他字段不同。报表要保留每一条记录时，在列表上按业务规则排序；不要把列表先装进只按日期或优先级比较的 `TreeSet`。有明确并列次序时，在比较器中加合同约定的次键。需要保留并列输入顺序时，可用稳定的 `List.sort`。这些排序方式不会因此删除重复记录。

如果合同确实要求去重，先定义业务身份及冲突时保留哪条；只有在有序集合的比较等价关系与去重合同一致时，才用集合比较器兼任去重。验收实际输出中的主排序键并列且次键不同、相同键但不同记录、合法重复及无记录；同时检查行数和顺序。参见 [Java TreeSet](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/TreeSet.html) 与 [List.sort](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/List.html#sort(java.util.Comparator))。

## 检查清单
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
