# Python 风格、类型与复杂度规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则
1. **强制全量类型注解**：启用 `mypy --strict`（或 Pyright strict），禁止无类型 `dict[str, Any]` 四处透传核心业务载荷；DTO 使用 `@dataclass(frozen=True, slots=True)` 或 Pydantic v2 `BaseModel`。
2. **格式化与静态检查**：统一使用 `ruff check` 与 `ruff format --check`；单函数 ≤ 50 行、参数 ≤ 4 个（超出封装为不可变 dataclass）。
3. **禁止可变默认参数**：严禁 `def f(items: list[str] = []):`（必须 `items: list[str] | None = None`）。

## 冻结 DTO 的快照边界

仅当业务要求 DTO 保留创建时的值（例如已确认订单或审计快照），才在构造边界转换其中可变的数据。普通 `frozen=True` 阻止字段重新赋值，不阻止修改字段所指向的列表、字典或对象；外层 `tuple(...)` 也不会冻结里面的元素。

按字段把需独立保存的数据转换为不可变值。例如 `list[list[str]]` 转为 `tuple(tuple(row) for row in rows)`；遇到可变对象，提取快照合同需要的值，不默认对任意对象深拷贝。有意共享的可变数据不应被称为快照。

通过实际构造和读取快照的入口验收：分别改动原容器、原嵌套元素，确认旧快照仍返回原值；还要确认消费者不能通过快照字段改动它所需保护的值。参见 [Python 官方文档：Frozen instances](https://docs.python.org/3/library/dataclasses.html#frozen-instances)。

### 函数缓存不直接返回供调用方修改的内部值

若用 `functools.lru_cache` 复用按参数计算的结果，要记住缓存命中会返回保存的对象，不会复制它。调用方需要独立编辑时，不把返回可变对象的函数直接加缓存；确实值得缓存的，缓存不可变的中间值，例如由整数构成的嵌套元组，再为每次调用构造合同允许编辑的容器。只复制最外层列表不能隔离嵌套列表。

缓存键必须表示影响结果的输入。仅用路径作为键不能区分同一文件改写前后的内容；没有可靠的内容或版本标识时不缓存。按业务需要设缓存容量，不为没有复用价值的操作引入缓存。用两个实际调用者读取相同输入：先让一方改动嵌套元素，再确认后一次缓存命中仍返回原值；还要覆盖输入变化、空结果和失败不发布。参见 [Python functools.lru_cache](https://docs.python.org/3.13/library/functools.html#functools.lru_cache)。

## 字典的每个键需要独立可变值时分别创建

如果已知键都必须出现在结果里，但每个键有自己的可变明细，用推导式分别创建，例如 `{key: [] for key in keys}`。不要用 `dict.fromkeys(keys, [])`：所有键会指向同一个列表，往一个键追加也会改变其他键的结果。如果只保留实际出现的键，可用 `defaultdict(list)` 在写入时创建。所有键共享不可变初值且后续只替换、不原地修改时，`dict.fromkeys` 仍适用。

用实际导入与导出核对相邻两键中仅一键有记录时另一键仍为空，再测交错记录、重复值、合法空值及没有输入的情况；逐键比较明细，不只比总数。参见 [Python dict.fromkeys](https://docs.python.org/3.13/library/stdtypes.html#dict.fromkeys)。

## 去掉固定前缀或后缀

合同要求「有这个完整前缀或后缀才移除一次」时，用 `removeprefix()` 或 `removesuffix()`。不要用 `lstrip(chars)`、`rstrip(chars)` 或 `strip(chars)` 替代：它们把参数当成要删除的字符集合，不按完整字符串匹配。只在合同确实允许剥去一组任意字符或空白时使用这些方法。

验收覆盖没有标记、部分匹配、标记重复及只剩标记；应原样保留非匹配文本，有重复标记时只删一份。如果合同要求缺少标记时报错，先验证匹配，再移除，不把原样返回当作通过。参见 [Python 字符串方法](https://docs.python.org/3/library/stdtypes.html#str.removeprefix)。

### 复合文件后缀按完整标记替换

文件命名约定把 `.csv.gz` 当作一个完整后缀时，先检查 `path.name` 是否以它结尾，并确认移除后仍有名称；用 `removesuffix(".csv.gz")` 只移除一次，再拼目标后缀。若在原目录生成结果，用 `path.with_name(new_name)` 保留父目录；若输出到指定目录，用 `output_dir / new_name`。不要用 `with_suffix(".json")` 替换复合后缀：它只替换最后一段，把 `report.v2.csv.gz` 变成 `report.v2.csv.json`，而不是 `report.v2.json`。合同只要求替换最后一段时，仍用 `with_suffix()`。

从真实导出入口核对普通文件名、带版本号的名称、重复复合后缀只去一份、父目录含点，以及缺少完整后缀或移除后无名称时拒绝。核对写入的确切文件名和内容，拒绝时不动上次结果。参见 [Python pathlib.PurePath.with_suffix](https://docs.python.org/3.13/library/pathlib.html#pathlib.PurePath.with_suffix)。

### 键和值之间只拆第一个固定分隔符

格式约定「非空键 + 第一个固定分隔符 + 原样值」时，用 `key, found, value = text.partition(sep)`，其中 `sep` 必须非空；先检查 `found` 和键，再按合同处理值。没有分隔符与分隔符后值为空不是同一情况；后续出现的分隔符属于值。也可用 `split(sep, 1)` 并检查恰有两项。不要对不带次数限制的 `split(sep)` 只取前两项，也不默认去除值两端的空白。

通过实际输入和输出核对只有一个分隔符、值中有多个分隔符、合法空值和空白、缺分隔符、空键及空配置。若允许引号、转义或限制外层行格式，单独按对应格式解析，不让 `partition` 负责这些校验。参见 [Python str.partition](https://docs.python.org/3.13/library/stdtypes.html#str.partition) 与 [str.split](https://docs.python.org/3.13/library/stdtypes.html#str.split)。

## 合同承认 Unicode 规范等价时用同一比较键

如果名称搜索约定「预组字符和对应的组合字符应匹配」，用 `unicodedata.normalize("NFC", text)` 对保存的名称与搜索词生成同一种比较键，在该键上比较；返回或展示时仍取原文本。不能只转换一侧。不要为此改用 `NFKC`、去掉重音或忽略大小写：这些转换会扩大相等范围，应分别由合同决定。要求字节或码点精确相等的字段不套用此做法。

搜索若允许多个记录拥有同一比较键，用列表保留匹配项，不把后一个记录静默覆盖前一个。走实际搜索入口验收双向组合形式、没有重音的近似项、大小写、全角与半角（只在合同要求时视为等价）、重复等价名称，并核对结果仍带原文。参见 [Python unicodedata.normalize](https://docs.python.org/3.13/library/unicodedata.html#unicodedata.normalize)。

## 校验整个字段用 fullmatch

若字段必须整体符合正则格式，使用 `re.fullmatch` 或已编译模式的 `fullmatch`。`match` 只约束匹配从开头开始，`search` 允许匹配任意片段；在 Python 中，常见的 `^` 与 `$` 组合仍可能接受末尾一个换行。是否先去掉空白或按行拆分由字段合同决定，不为了让校验通过而静默改写输入。

验收同时覆盖完整合法值、合法值前后附加字符、末尾换行及空值；只允许 ASCII 数字的字段还要区分 `[0-9]` 与可匹配其他十进制数字的 `\d`。确实只验证前缀或提取片段时，仍按任务使用 `match` 或 `search`。参见 [Python re.fullmatch](https://docs.python.org/3/library/re.html#re.fullmatch)。

### 转换整数不等于校验原文

文件字段若只接受 ASCII 十进制数字，先按合同检查整段原文的字符和位数，再用 `int(text, 10)` 转换并核对值域。例如合同允许 1 到 4 位数字、允许前导零时，先用 `re.fullmatch(r"[0-9]{1,4}", text)`。单用 `int` 会接受多种合同可能禁止的写法，例如 `+12`、`1_2`、两端空白及全角数字。合同允许符号或限定前导零时，修改原文规则；没有文本格式要求的内部数值不用套这条规则。

从实际导入入口验收合法零、约定的前导零、最大值和越界值，另测空值、下划线、全角数字、尾随换行及超出位数。整批必须成功时，确认无效字段出现在后续行也不覆盖上一份结果。参见 [Python int 的文本转换规则](https://docs.python.org/3.13/library/functions.html#int)。

## 正则匹配后原样写入替换文本

如果匹配位置由正则决定，但替换值是必须原样输出的数据，用回调返回该值，例如 `pattern.sub(lambda _: replacement, text)`。直接把字符串作为替换参数时，反斜杠转义与分组引用会被解释，例如原文中的 `\n` 可能变成换行，`\1` 可能变成第一个分组。`re.escape` 用于构造匹配模式，不用于转义替换值。若匹配目标本身就是固定文本，直接用 `text.replace(old, replacement)`；确实需要引用匹配分组时，保留明确的替换模板或在回调中读取分组。

走实际导出入口逐字比较结果，覆盖两处命中、不命中、空替换、普通标点、字面反斜杠与分组标记、替换文本自身包含匹配标记；不会对插入的文本再替换一次。若同时支持有意引用分组的模板，另测分组确实展开。参见 [Python re.sub](https://docs.python.org/3.13/library/re.html#re.sub) 和 [re.escape](https://docs.python.org/3.13/library/re.html#re.escape)。

## 循环创建的延迟回调要绑定当前参数

循环中创建回调，若它会在本轮结束后执行且必须使用当前记录，创建时就把参数绑定给回调。例如用 `functools.partial(write_row, row_id, source)` 保留本次编号和来源，留给调用者传其余参数。直接写 `lambda: write_row(row_id, source)` 会在调用时读取循环变量；回调可能全用最后一组值。用工厂函数也可以做独立绑定。若确实要读取调用时的最新值，不作快照。

绑定保留的是对象引用，不是可变对象的内容；需要创建时的内容就先取出不可变值或按合同复制。用实际消费者在循环结束后执行回调，覆盖不同记录、重复编号但不同载荷、只有一条、空批，以及早期记录读取失败不能被后来成功项掩盖的场景。核对每个输出的编号、内容与顺序。参见 [Python 循环定义回调的说明](https://docs.python.org/3.13/faq/programming.html#why-do-lambdas-defined-in-a-loop-with-different-values-all-return-the-same-result) 与 [functools.partial](https://docs.python.org/3.13/library/functools.html#functools.partial)。

## 合并已排序分片时核对每个输入的顺序

若按同一规则排序的多个文件要合成一个有序报表，可用 `heapq.merge(*streams, key=key)` 逐条合并。它假定每个输入已经按相同的键和方向排好，不替输入排序。业务键有并列顺序时，供给方、逐行校验和合并都用同一组完整键，例如 `(时间, 记录编号)`；降序时所有输入都按降序，合并设 `reverse=True`。

如果分片合同规定乱序即报错，在读每个分片时用前一条的键逐条检查，遇到逆序报出分片和行号。全量成功才发布的报表先写临时结果，所有分片读完后才替换旧文件。若合同本来允许乱序输入，且总量可控，直接对合并后的记录排序；不要拿有序归并代替排序。

验收从实际分片文件走到最终报表，比较每条记录及顺序：交错、同键重复、空分片、第一排序键相等却第二排序键逆序、某分片末行逆序。最后两种情况不得覆盖上次结果。参见 [Python heapq.merge](https://docs.python.org/3.13/library/heapq.html#heapq.merge)。

## 单次迭代输入不要先遍历校验再复用

当记录来自生成器、打开的行流或其他单次迭代器时，不要先用 `all(is_valid(row) for row in rows)` 校验，再对同一个 `rows` 汇总。遍历已经消费记录；后续可能得到空列表或零值，而不是原来的输入。只需汇总时，在同一个循环里验证每条记录，再更新尚未发布的汇总。需要多次遍历且输入大小可控时，可先存成列表，再分别校验和计算。不把无上限数据流整体装入内存。

整批必须成功才发布时，遍历和校验全部完成后再替换旧结果；不把循环中已累计的部分当成成品。通过文件或实际流入口覆盖多条合法记录、空输入、合法零值和最后一条无效；核对最终内容及拒绝时旧结果未变。参见 [Python 迭代器术语](https://docs.python.org/3.13/glossary.html#term-iterator)。

## 无序输入按键汇总，不按相邻段分组

每个业务键只输出一行汇总、且同键记录可能不相邻时，直接按键累加。例如用 `defaultdict(int)` 汇总整数件数；如果要求输出按键排序，只对汇总结果排序，不改动输入顺序。只需要汇总值时，不为每个键保留全部原始记录；不同键数量也超出内存预算时，改用受控外部排序或数据库聚合。

`itertools.groupby` 只合并连续的同键记录，输入 `A, B, A` 会分成三段。只有输入已按同一键成组，或任务本来要统计连续段时，才直接使用它；需要先排序时，排序和分组要使用同一个键，并确认允许重排。验收从输入到最终报表核对交错重复键、相邻重复键、空输入和合法零值，比较每键行数与汇总结果，不只比较全表总和。见 [Python itertools.groupby](https://docs.python.org/3/library/itertools.html#itertools.groupby)。

### 连续分组需要稍后读取时，先保存本组内容

用 `itertools.groupby` 处理已经成组的输入或连续段时，在外层循环进入下一组之前读完当前组。各组都是共享同一输入的迭代器；不能把 `list(groupby(...))` 当作已保存的分组明细，推进外层循环会让先前的组失效。只需一组的统计量时当场计算；确实要稍后读取完整组且组大小受控时，在当前循环中用 `list(group)` 或所需字段的列表保存。数据无上限时，按合同逐组处理或写入临时结果，不把全部组强制留在内存。

走实际报表入口验收多组、单组、多条同值记录和空输入，比较每组内容，不只核对组名。若业务统计的是连续段，还要验证相隔的同键记录仍是两段。参见 [Python itertools.groupby 的迭代器说明](https://docs.python.org/3.13/library/itertools.html#itertools.groupby)。

### 对账差值需要保留负数和零时不要用 Counter 减号

如果合同要求输出每个已知键的「实际数减预期数」，并保留赤字和相等项，先将实际计数复制到 `Counter(actual)`，再调用 `delta.subtract(expected)`。它保留零和负数，并会处理只在预期中出现的键。不要写 `Counter(actual) - Counter(expected)` 来做这种对账：多重集合的减法只保留正结果。只求多出来的项时，这种减法才符合合同。若缺失不等于零，先验证键是否存在，不让 `Counter` 的默认零把缺失和明确零混在一起。

从两份输入文件走到对账结果，覆盖实际多、实际少、相等、明确零和键只出现于一侧，比较返回的键和值；不要只比总差额。参见 [Python Counter](https://docs.python.org/3.13/library/collections.html#collections.Counter)。

## 从十进制原文构造 Decimal

金额或费率由十进制文本提供且需精确处理时，先按字段合同校验格式、范围与小数位，再用 `Decimal(text)`。不要先转 `float` 再构造：`Decimal(float(text))` 保留的是二进制浮点数的实际值，而不是原始十进制值；`Decimal(str(float_value))` 也不能恢复已丢失的原文精度。若接口已经提供最小货币单位整数，直接按整数合同处理，不额外往返转换。

只在合同规定的计算阶段舍入。如果合同要求拒绝多余小数位，就直接校验拒绝，而不是自动舍入。可被其他模块调用、且不应受调用方精度、舍入或异常设置影响的逻辑，用此操作专用的 `Context`，不修改调用方的当前上下文。例如输入至多三位整数、输出保留两位小数、允许舍入进位到 `1000.00` 时，可用 `Context(prec=6, rounding=ROUND_HALF_UP, traps=[InvalidOperation])`，再调用 `amount.quantize(Decimal("0.01"), context=ctx)`。这里允许有效输入丢掉多余小数位，不将 `Inexact` 设为异常；超出输出精度则报错，而不是写入 `NaN`。例中的六位不是通用精度。需要先做加减乘除时，也要为中间运算明确上下文，并按中间结果上界设置精度。

从导入到结算或导出验证正负临界值、零、金额上界和不合法输入，直接比较最终金额。需要精确到分但接收更细精度时，至少验证一个二进制近似会改变舍入结果的中点，如 `2.675`。验收还要由不同精度和异常设置的调用方分别执行，覆盖进位增加整数位、无效输入不替换旧结果，确认调用方上下文不被业务操作改写。参见 [Python Decimal 构造](https://docs.python.org/3.13/library/decimal.html#decimal.Decimal) 、[quantize](https://docs.python.org/3.13/library/decimal.html#decimal.Decimal.quantize) 与 [Context](https://docs.python.org/3.13/library/decimal.html#decimal.Context)。

## 日期必须是固定格式时校验原文

如果接口或导入文件只接受 `YYYY-MM-DD` 形式的日历日期，先确认输入是字符串，再用 `date.fromisoformat(text)` 校验日期，并要求 `parsed.isoformat() == text`。单靠解析成功不够：Python 3.11 起它也接受 `YYYYMMDD` 和 ISO 周日期；这些是有效日期表示，却不符合这个接口的固定格式。若业务允许多种日期表示，按原合同解析或规范化，不加这一限制。含时刻或时区的字段属于不同合同，不能按日期截断。

从实际保存或导入入口验收合法闰日、无效日历日、紧凑日期、ISO 周日期和带时刻的文本；拒绝时不得把输入悄悄改成另一种表示后写入。参见 [Python date.fromisoformat](https://docs.python.org/3.13/library/datetime.html#datetime.date.fromisoformat) 与 [date.isoformat](https://docs.python.org/3.13/library/datetime.html#datetime.date.isoformat)。

### 导出固定四位年份的日期用 date.isoformat

固定格式的机器接口或文件需要写出 `YYYY-MM-DD` 时，对已经校验的日历日期调用 `date.isoformat()`。不要用 `strftime("%Y-%m-%d")` 保证年份宽度：格式化依赖系统 C 库，某些环境会把 `0001-01-01` 写成 `1-01-01`。仅用于人阅读的本地化日期仍按展示合同格式化；含时间或偏移的字段另按其合同处理，不在此处截断。

从真实导出入口逐字核对输出。合同允许早期年份时至少测 `0001`、`0999`、`1000`，并将输出交给实际读回逻辑核对同一日期；另测合法闰日与无效日期的拒绝。参见 [date.isoformat](https://docs.python.org/3.13/library/datetime.html#datetime.date.isoformat) 和 [strftime 的平台差异](https://docs.python.org/3.13/library/datetime.html#strftime-and-strptime-behavior)。

### 接收日期对象时不要把时刻当作日期

如果函数约定接收 Python 日期对象且不接受时刻，`isinstance(value, date)` 还不够：`datetime` 继承自 `date`，即使时刻恰好是午夜也会通过。只接受标准 `date` 对象时，用 `type(value) is date`；若合同允许其他 `date` 子类，用 `isinstance(value, date) and not isinstance(value, datetime)`，并核对允许的子类遵守日期输出格式。不要默默调用 `value.date()`；若业务主动从带时区的时刻求日历日期，先转换到约定的业务时区，再取日期。

通过实际写入或导出验收普通日期、合法边界、允许的子类、午夜、带时区与不带时区的时刻。拒绝一条无效输入时，按整批合同核对旧文件未被覆盖。参见 [Python 日期和时间类型的继承关系](https://docs.python.org/3.13/library/datetime.html#available-types)。

## 混合升降序时逐键稳定排序

在内存中需要「主键降序、次键升序」时，先按次键升序，再按主键降序。例如派工表按优先级从高到低，同级按约定到达时间从早到晚：

```python
by_arrival = sorted(jobs, key=lambda job: job.arrival)
ordered = sorted(by_arrival, key=lambda job: job.priority, reverse=True)
```

Python 的稳定排序保留本轮同键记录的相对顺序，`reverse=True` 也一样。多于两键时从最低优先级开始；所有键同方向时可直接用元组键。不要对元组键整体加 `reverse=True` 来实现混合方向，它会反转每个键。所有排序键都相等时仍保留输入顺序；若输入顺序不固定而结果必须可重现，按合同增加确定的末级键。数据库分页应在查询中完成全量排序，不对单页结果补排。参见 [Python 稳定排序](https://docs.python.org/3.13/howto/sorting.html#sort-stability-and-complex-sorts)。

用真实列表或报表入口比较完整输出顺序，覆盖主键不等、主键相等但次键不等、全键相等且输入互换，以及空列表。调用方仍使用原列表时，也检查原顺序没有变化。

### 优先队列并列按到达顺序时加入序号

在 Python 中逐步入队、按优先级出队，且同优先级要先到先出时，用 `heapq` 保存 `(priority, sequence, payload)`。在装入同一队列时为每条记录分配唯一且递增的序号，例如使用队列自己的 `itertools.count()`。直接保存 `(priority, payload)` 会在优先级相同时比较数据：对象不支持排序会报错，字符串等可排序值则会按数据排序，而不是按到达顺序。最小堆先取较小优先级值；业务优先方向不同时，先明确主排序键。

既有业务若指定另一个并列键，就用该键，并在仍可能并列时明确最终顺序；若只是一次性排序整批数据，不需要为此引入堆。进程内计数不定义跨进程或重启后的顺序。验收走队列消费者，覆盖对象不能排序、字符串字典序与到达顺序相反、交错入队与出队、相同记录、合法零和空队列，核对每次取出的完整顺序。见 [Python heapq 优先队列说明](https://docs.python.org/3.13/library/heapq.html#priority-queue-implementation-notes)。

## 字典缺键才加载后备值

已经有缓存值就不应读后备来源时，用显式缺键判断，例如 `cache[key] if key in cache else load(key)`。不要写 `cache.get(key, load(key))`：调用前会先求值所有参数，命中也会调用 `load`，后备来源故障甚至会让命中失败。`setdefault(key, build())` 也会先运行 `build`。默认值若已经准备好、无副作用，直接用 `get(key, default)` 即可。

是否缺失按业务合同判断；若允许 `0`、`False` 或 `None` 作为现有值，不用真假判断代替缺键判断。后备调用的异常按正常规则处理；如用 `try/except KeyError`，只包字典读取，不把后备调用内部的同名异常误判为缺键。这是普通字典的串行读法，不保证并发请求只加载一次。

在实际读取入口同时检查返回值和后备调用次数：命中正常值、合法零值或明确空值时不读后备；缺键只按约定读取，后备失败不冒充已命中。参见 [Python 调用参数求值](https://docs.python.org/3.13/reference/expressions.html#calls) 和 [字典方法](https://docs.python.org/3.13/library/stdtypes.html#mapping-types-dict)。
