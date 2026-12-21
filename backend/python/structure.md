# Python 目录结构与依赖倒置（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 标准布局
```text
app/
├── api/          # FastAPI Router / DTO（只做格式校验与响应映射）
├── service/      # 领域服务、状态机、细粒度鉴权（BE-105）与事务编排
├── repository/   # typing.Protocol 仓储协议与 SQLAlchemy/内存实现
└── domain/       # frozen dataclass 实体、错误层级与纯业务函数
```
- 依赖方向严格单向：`api → service → repository.Protocol ← concrete_repo`；禁止在模块顶层创建全局数据库连接并在 import 时产生副作用。

## 必需配置文件打开失败不能按缺省值继续

用 `ConfigParser` 叠加 INI 配置时，把必需层和可选层分开。必需层使用带明确编码的 `with path.open(...)` 和 `parser.read_file(handle)`；打不开或解析失败就中止。不能把必需层放入 `parser.read([base, override])` 后不检查：`read()` 会跳过它打不开的文件，且即使没有一份成功打开也可能返回空列表。在合同确实允许跳过任何打不开的可选层时，才对那些层用 `read()`。

若可选层只允许文件不存在，显式打开并只在该打开操作上捕获 `FileNotFoundError`；打开了目录、权限不足或语法错误都要报告。加载和业务检查全部通过后才发布新配置，不把刚读到一半的对象交给消费者。从实际入口验收必需层丢失、可选层缺失和不可读、错误语法、有效覆盖，以及失败时上一份配置仍有效。参见 [Python ConfigParser.read](https://docs.python.org/3.13/library/configparser.html#configparser.ConfigParser.read) 与 [read_file](https://docs.python.org/3.13/library/configparser.html#configparser.ConfigParser.read_file)。

## CSV 文件读写边界

任务要导入或导出 CSV 时，在文件读写层用标准库 `csv.reader` / `csv.writer`；按字段名读写可用 `DictReader` / `DictWriter`。不要用 `split(",")` 分列，也不要先用不保留行尾的 `splitlines()` 切文本。一个带引号的字段可以包含逗号、双引号或换行，物理行不一定是一条记录。

- 用 `open(..., encoding=..., newline="")` 打开读、写文件，把换行交给 `csv` 模块。编码和分隔符按文件契约指定；例如输入明确允许 UTF-8 文件开头有或没有 BOM 时，读取用 `encoding="utf-8-sig"`。是否在导出文件中写 BOM 由导出契约决定，不随导入选项改变。
- 文件格式已经约定时，显式配置分隔符、引号和字段起始空格的处理，并按合同决定是否读取表头。不要让 `csv.Sniffer.sniff()` 改写已知格式，也不依据 `has_header()` 跳过首条记录：猜测可能选错分隔符、去掉有效空格，或把无表头文件的第一条数据当作标题。格式未知且允许多种选项时，可把猜测当作建议，但仍需按允许的格式及字段验证；无法唯一确认时拒绝或让操作者选择。通过实际导入测只有一条的无表头文件、有效的前导空格、错误分隔符和意外表头；要求整批成功时确认失败保留旧结果。参见 [Python csv.Sniffer](https://docs.python.org/3.13/library/csv.html#csv.Sniffer)。
- 走实际文件入口验收：同一字段含逗号、转义双引号和换行，读回来应仍是一个字段；另测空字段、约定允许的 BOM、文件应使用的行尾。若合同要求保留字段中的原始换行，分别检查 LF 与 CRLF，不只核对记录数；导出同时核对文件字节和重新读入结果。

- 导入合同若固定表头和列数，解析后还要检查表头与每条记录的列数。使用已约定的方言；不允许引号等语法错误时，使用 `strict=True` 并处理 `csv.Error`，但这不会替你检查列数或表头。显式空字段是一列，少传一列不是空字段。使用 `DictReader` 时不能靠是否抛异常判断行宽：多余列可能放入 `restkey`，缺失列用 `restval` 补齐。
- 如果合同不允许零列空记录，直接用 `csv.reader`（保留约定的方言和语法检查），逐条先验列数，再按已校验的表头映射。`DictReader` 会跳过表头后的零列空记录，`strict=True` 也不会把它当语法错误。不要预先删物理空行：空行可能在带引号的字段内。实际文件至少对照中间和末尾的空记录、含空行的引号字段，以及合法的显式空字段；如果合同允许忽略零列空记录，则不用改变已有的跳过行为。参见 [CPython 3.13 DictReader 实现](https://github.com/python/cpython/blob/3.13/Lib/csv.py#L160-L171)。
- 按列名导入且合同要求列名唯一时，先读取并校验 `DictReader.fieldnames`，在迭代数据行前拒绝重名，并指出冲突列的位置。否则同名列映射到同一个字典键，后列会覆盖前列；只比允许列名集合、检查行宽或启用 `strict=True` 都不能证明表头唯一。合同明确忽略大小写或允许别名时，按合同转换成实际映射键后查重；没有这种约定就保留原名。按列位置读取且明确允许重复标题的合同不适用。验收至少覆盖合法重排列、相同值的重名列、只有表头的重名文件，以及合同约定的转换后重名；整批失败时验证旧结果未被覆盖。
- 记录可跨物理行，错误位置应说明是记录起始行还是已读行；`reader.line_num` 是已读的行数，不是记录序号。若整批必须成功才发布，用有坏行的真实文件确认旧结果不被覆盖，另测合法空字段、少列、多列、表头错误和未闭合引号。

- 用 `DictWriter` 导出固定列时，以合同规定的列顺序设置 `fieldnames`。逐行检查每个必填键是否存在，再调用 `writerow`；缺键时报告记录序号与字段名。默认 `extrasaction="raise"` 只拦多余键，缺键仍会以 `restval`（默认空字符串）写出。只允许在约定的可选列使用缺省值；值是否允许空由合同另行判断，不用真值检查代替键是否存在，例如合法的 0 不能当作缺键。验收用实际导出文件核对列序、合法的空值与 0、可选键缺失、意外键和后续记录缺必填键；整批必须成功时确认旧文件不被覆盖。

参见 [Python 标准库 csv 文档](https://docs.python.org/3.13/library/csv.html)。

### CSV 要区分空字符串和空值时，先约定不同表示

默认的 CSV 写法会把 `None` 写成空字段，与合法的空字符串混在一起。如果合同要求读回后区分两者，不能直接把 `None` 交给默认写入器。优先沿用读写两端已经支持的可区分方言或编码；如果合同明确保留一个专用标记，例如 `\N`，只把 `None` 编成标记，读回时按同一合同还原。标记字面值若不允许出现在普通字段，写出前拒绝冲突，不能靠 CSV 加引号消除，因为普通读取器会去除引号。

如果普通文本允许任意值且不能保留标记，和消费者约定转义、额外的空值标志列，或采用能保留 null 的格式，不悄悄选择一个可能冲突的字符串。走实际导出、读回验收 `None`、空字符串、文本零、带引号或换行的内容和专用标记冲突；要求整批成功时验证冲突不覆盖旧文件。参见 [Python csv.writer](https://docs.python.org/3.13/library/csv.html#csv.writer)。

使用 `csv.QUOTE_NOTNULL` 前，必须用实际消费者版本读回验收。CPython 3.12 虽然提供该常量，标准读取器仍不能用它区分未加引号的空字段（`None`）和加引号的空字符串；CPython 3.13 修复了该读取行为。只升级写出端或只检查文件里有没有引号不够。仍有不支持该方言的消费者时，使用双方已验证的不同表示，例如合同保留且校验冲突的空值标记。参见 [Python 3.12 csv 的兼容说明](https://docs.python.org/3.12/library/csv.html#csv.QUOTE_NOTNULL) 和 [Python 3.13 csv.QUOTE_NOTNULL](https://docs.python.org/3.13/library/csv.html#csv.QUOTE_NOTNULL)。

## 跨语言 JSON 的对象和数值

### 文件合同只接受 UTF-8 时，先固定解码方式

若导入合同只接受无 BOM 的 UTF-8 JSON，通过 `open(path, encoding="utf-8", errors="strict")` 以文本方式打开，再交给 `json.load`。不要把二进制文件直接交给 `json.load`，也不要把原始字节交给 `json.loads` 来验证 UTF-8：这些入口也能识别 UTF-16、UTF-32，且可能接受带 UTF-8 BOM 的输入。合同明确允许 UTF-8 BOM 时可用 `utf-8-sig`，这不等于允许其他编码。

区分解码失败（`UnicodeDecodeError`）和解码后的 JSON 解析失败（`JSONDecodeError`）；禁止用替换字符或猜测编码把不合合同的文件继续导入。通过真实文件入口验收中文及 emoji、UTF-8 BOM（按合同）、UTF-16、UTF-32、坏 UTF-8 和截断 JSON。整批合同要求成功才发布时，确认拒绝输入不会覆盖旧结果。参见 [Python json.load / json.loads](https://docs.python.org/3.13/library/json.html#json.load) 与 [RFC 8259 字符编码](https://www.rfc-editor.org/rfc/rfc8259#section-8.1)。

### 不发送非有限数值

接口使用标准 JSON 时，Python 标准库输出用 `json.dumps(..., allow_nan=False)`，让 `NaN` 和正负无穷报错，而不是输出其他语言的标准解析器可能拒绝的记号。若业务允许缺测，只有接口约定明确时才将该状态编码为 `null`；不要悄悄改成 0 或抹掉异常。

读取标准 JSON 时，可给 `json.loads` 传入会抛出异常的 `parse_constant`，拒绝这些非标准记号。它不会处理语法合法却超出运行时浮点范围的数字，例如 `1e400`。如果字段约定为有限数值，解析后仍按字段合同检查类型与范围，并对浮点值确认有限。验收写出的正文能被目标消费者解析；另测合法 0、缺测、非标准记号和超出范围的有限文本。参见 [Python json 标准库](https://docs.python.org/3/library/json.html) 与 [JSON 数字语法](https://www.rfc-editor.org/rfc/rfc8259#section-6)。

### 导出前明确对象键如何表示

JSON 对象的键（字段名）都是字符串。将业务字典导出为 JSON 对象时，按接口合同构造字符串键，并在发布前拒绝合同不允许的键，包括列表里的嵌套对象。不要依赖 `json.dumps` 自动转换：整数键 `42` 和字符串键 `"42"` 会变成同一个名字，读取方可能只保留一个值。`skipkeys=True` 不会拦住这个冲突，还会跳过不支持的键。

固定字段优先直接构造输出字典。动态 ID 如果按合同转成字符串，逐项转换并在写入新字典**之前**检查是否重名；不能先用字典推导式转完再检查。合同需要区分数字 ID 和文本 ID 时，用保留 ID 值与类型的记录数组，不把两者压成同名的对象键。通过真实导出入口检查合法字符串键正常往返、嵌套的转换冲突不发布，也检查整份导出失败时旧结果保留（如果合同要求）。参见 [Python json 的键转换说明](https://docs.python.org/3.13/library/json.html#json.dump)。

### 导入要求对象字段名唯一时在解析时拒绝重复

Python 标准库默认接受同一 JSON 对象中的重复字段名，并保留最后一个值。文件合同若要求名称唯一，例如导入整批库存数据时不允许同一条记录给出两个数量，在 `json.load` 或 `json.loads` 传入 `object_pairs_hook`。回调接收该对象按顺序排列的键值对：逐对写入新字典，写入前用 `name in result` 检查，重复则抛出明确的导入错误。回调会处理嵌套对象；普通字典已覆盖早先的值，事后不能查出重复。

只比较同一个对象内解析后的字段名，不把不同记录使用同名字段算作重复。整批必须成功时，解析失败不覆盖旧结果。通过实际文件入口验收顶层、嵌套、转义后同名、重复且值相同，以及不同对象中合法的同名字段。不要把唯一性约束当成 JSON 语法检查的替代品。参见 [Python json 重复名称](https://docs.python.org/3/library/json.html#repeated-names-within-an-object) 与 [RFC 8259 对象](https://www.rfc-editor.org/rfc/rfc8259#section-4)。

## 按位置一一配对时核对长度

两路输入按位置配对且合同要求等长时，使用 `zip(left, right, strict=True)`。默认 `zip` 在较短输入结束时停止，会丢弃较长输入的剩余项。严格模式在迭代到长度不一致时才抛出 `ValueError`；仅构造迭代器或只读前几项，不能证明等长。若配对依据是业务键而不是位置，先按键校验并配对，等长不能证明对齐。

若合同要求整批成功才写入，先完整验证再提交：小批量可先在内存物化；大批量可写入可丢弃的临时结果，或使用能回滚整个批次的事务。不能在循环中逐项提交，再依赖严格模式撤回已生效的写入。用实际入口验收等长、左边多一项、右边多一项，以及允许的空批次；不等长时确认旧结果不变。参见 [Python 标准库 zip 文档](https://docs.python.org/3/library/functions.html#zip)。

## 按两个时间点计算实际经过时间

当合同要计算两个已确定时间点之间的实际经过时间（如停机时长），Python 应先确认两个 `datetime` 都有可用的时区偏移，再用 `astimezone(timezone.utc)` 分别转为 UTC 后相减。若两个带时区对象共用同一个 `tzinfo`，直接相减会按当地钟表字段计算，可能忽略夏令时切换或重复时刻的 `fold` 差异。用 `replace(tzinfo=timezone.utc)` 改标签不是时区转换。

把结果输出为秒时，如果合同接受浮点精度，用 `delta.total_seconds()`，不要用 `delta.seconds`：后者只是规范化后一天内的秒分量，丢掉整天、微秒，负值也可能显示成正数。合同需要精确的有符号整数微秒时，用 `delta // timedelta(microseconds=1)`，不先乘浮点秒再取整。其他输出单位若需要舍入，按合同明确舍入方向；不把取整当作精确转换。验收从实际报表或接口核对跨日、负时长、零和小数秒；要求精确微秒时，再测最大支持跨度的末位。

这是时间点的计算规则，不适用于按当地钟表排班或按日历日收费。未确定偏移的当地时间要先按业务规则解析跳过或重复时刻；不默认套用服务器时区。验收覆盖普通时段、春季跳时、秋季回拨（相同钟表读数属于两个不同时间点），以及起终点相同；若接口接收无偏移值，还应核实按合同拒绝或显式解析。

按已确定的时间点排序、检查区间或按时间去重时，也先统一转 UTC。直接比较共用同一个 `tzinfo` 的重复时刻会忽略 `fold`，两个时间点可能在字典或集合里被当成一个；重复时刻与表示同一时间点的 UTC 值直接比较，也可能不相等。若业务键还包括设备或记录 ID，保留这些字段。用回拨前后相同钟表读数、同一时间点的两种偏移表示，以及区间端点，验证排序、去重或筛选结果。

参见 [Python datetime 运算](https://docs.python.org/3.13/library/datetime.html#datetime-objects) 与 [zoneinfo 的 fold](https://docs.python.org/3.13/library/zoneinfo.html#using-zoneinfo)。

## 行式文件只按合同定义的分隔符切记录

如果合同只允许 LF 与 CRLF 分隔记录、其他字符保留在字段中，不用 `str.splitlines()` 切记录。它也会在独立 CR、垂直制表符和 U+2028 等字符处分行。默认文本模式还会把独立 CR 当换行处理，使读取后无法辨认它是不是原始分隔符。

对上述合同，可用 `open(..., encoding=..., newline="\n")` 按 LF 迭代；每条有 CRLF 结尾时只去掉这两个字符，否则只去一个 LF。没有结束符的最后一条按合同决定是否接受。不要用 `strip()` 或 `rstrip("\r\n")` 代替精确去除。若合同禁止独立 CR，应另行校验并报错；CSV 等允许字段内换行的格式应由格式解析器负责。

从实际文件入口核对空文件、真正的空记录、混用行尾、末行无结束符及合同允许作为内容的 CR 或 Unicode 分隔字符。核对最终记录数和每条原文。参见 [Python open 的 newline 参数](https://docs.python.org/3.13/library/functions.html#open) 与 [str.splitlines](https://docs.python.org/3.13/library/stdtypes.html#str.splitlines)。

## 比较文件内容时不以元数据代替逐字节检查

发布流程若要求判断两份普通文件当前是否逐字节相同，对本次比较期间保持稳定的文件，用二进制方式打开并按相同大小逐块比较，直到出现差异或两份都到结尾。不要用默认 `filecmp.cmp()` 作内容证明：文件类型、大小和修改时间相同就可能返回相等。即便加 `shallow=False`，结果也可能来自旧缓存；同长度重写后若修改时间没变，缓存不会据此失效。

这条规则不保证其他进程同时改写时能读到一致的内容；此时先取得稳定快照或按项目约定协调写入。如果合同只要求元数据层面的快速对照，默认浅比较可以满足那种较弱需求。输入打不开或比较中读取失败时，不当成「内容不同」成功发布。走实际入口验收空文件、相同字节、等长同修改时间但末块不同、先相同后重写、先不同后恢复、缺文件和目录输入；确认失败保留旧结果。参见 [Python filecmp 文档](https://docs.python.org/3.13/library/filecmp.html#filecmp.cmp)。

## 验证文件头后要复制整份文件

`shutil.copyfileobj(source, target)` 从源流的当前位置复制到末尾。若先读取文件头验证格式，直接复制会漏掉文件头；只交付正文的合同则可以从当前位置继续。当整份字节必须保留时，在支持定位的同一个二进制源流上调用 `source.seek(0)`，成功后再复制；不支持定位的流先把已读取并保留的有界前缀按原样写入目标，再用同一个源流复制余下字节。

不把复制函数正常返回当成目标已关闭。必须保留旧成品时，先写候选，读取、写入与必要的关闭均成功后再发布。用实际文件入口逐字节核对只有文件头、头后有空字节或换行及跨缓冲区的正文；支持不可定位的输入时另走真实流入口，错误或截断文件头应保留旧结果。参见 [Python shutil.copyfileobj](https://docs.python.org/3.13/library/shutil.html#shutil.copyfileobj)。

## 要求完整 gzip 输入时读到正常结束再发布

有些导入任务只用压缩文件的头几行生成索引，但合同要求整份 gzip 能正常读完。可用 `gzip.open(path, "rb")` 读取；即使已取得所需字段，也按约定上限分块继续读到正常结束并处理解压异常。关闭只读文件释放资源，不等于验证未读部分。不要把提前读出的可用数据当作整份通过，也不要只验文件扩展名。合同要求至少一个 gzip 成员时，先明确拒绝零字节的原始输入；它不同于读完后解压内容为空的有效 gzip。若需求本来只读取预览，允许提前停止，但不把结果标为整份已验证。

如果合同规定全部成功才替换输出，在结束前只保留候选内容或写可丢弃文件。用真实压缩文件验收原始文件零字节、合法空内容、合法多段 gzip（仅合同允许时）、尾部截断、后续段损坏以及累计解压字节超限；检查旧输出保留。正常结束不等于只有一个压缩成员，也不代表内部业务字段有效；需要这些限制时另验。参见 [Python gzip 标准库](https://docs.python.org/3.13/library/gzip.html#gzip.BadGzipFile)。

## 分块文本输入跨块保留解码状态

如果输入是流，读取到的一块字节不一定以字符结束。普通文本文件优先用指定编码的文本模式读取；必须自行处理字节块时，为整条流保留一个增量解码器，例如 `codecs.getincrementaldecoder("utf-8")(errors="strict")`。非末块使用 `decode(chunk, final=False)`；确认流结束后再用 `decode(b"", final=True)` 终结，检查是否缺失了最后几个字节。不要对每块单独 `decode()`；同一个合法字符跨块就可能报错或被替换。

合同要求无损或拒绝损坏内容时，不使用 `errors="replace"` 静默改数据；允许替换的显示场景也要按合同处理。严格解码在流尾仍可能失败，若业务要求整份输入必须全部成功，不在确认解码完成前提交已读部分。用实际入口验收：同一份中文、表情和换行按多种字节块大小读取，结果一致；空输入、非法字节和截断的末尾分别符合合同。参见 [Python 增量解码器](https://docs.python.org/3.13/library/codecs.html#codecs.IncrementalDecoder) 与 [文本 I/O](https://docs.python.org/3.13/library/io.html#io.TextIOWrapper)。
