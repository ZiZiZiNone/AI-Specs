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

## CSV 文件读写边界

任务要导入或导出 CSV 时，在文件读写层用标准库 `csv.reader` / `csv.writer`；不要用 `split(",")` 分列，也不要先用不保留行尾的 `splitlines()` 切文本。一个带引号的字段可以包含逗号、双引号或换行，物理行不一定是一条记录。

- 用 `open(..., encoding=..., newline="")` 打开读、写文件，把换行交给 `csv` 模块。编码和分隔符按文件契约指定；例如输入明确允许 UTF-8 文件开头有或没有 BOM 时，读取用 `encoding="utf-8-sig"`。是否在导出文件中写 BOM 由导出契约决定，不随导入选项改变。
- 走实际文件入口验收：同一字段含逗号、转义双引号和换行，读回来应仍是一个字段；另测空字段、约定允许的 BOM、文件应使用的行尾。若合同要求保留字段中的原始换行，分别检查 LF 与 CRLF，不只核对记录数；导出同时核对文件字节和重新读入结果。

- 导入合同若固定表头和列数，解析后还要检查表头与每条记录的列数。使用已约定的方言；不允许引号等语法错误时，使用 `strict=True` 并处理 `csv.Error`，但这不会替你检查列数或表头。显式空字段是一列，少传一列不是空字段。使用 `DictReader` 时不能靠是否抛异常判断行宽：多余列可能放入 `restkey`，缺失列用 `restval` 补齐。
- 记录可跨物理行，错误位置应说明是记录起始行还是已读行；`reader.line_num` 是已读的行数，不是记录序号。若整批必须成功才发布，用有坏行的真实文件确认旧结果不被覆盖，另测合法空字段、少列、多列、表头错误和未闭合引号。

参见 [Python 标准库 csv 文档](https://docs.python.org/3.13/library/csv.html)。

## 跨语言 JSON 的对象和数值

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

这是时间点的计算规则，不适用于按当地钟表排班或按日历日收费。未确定偏移的当地时间要先按业务规则解析跳过或重复时刻；不默认套用服务器时区。验收覆盖普通时段、春季跳时、秋季回拨（相同钟表读数属于两个不同时间点），以及起终点相同；若接口接收无偏移值，还应核实按合同拒绝或显式解析。

按已确定的时间点排序、检查区间或按时间去重时，也先统一转 UTC。直接比较共用同一个 `tzinfo` 的重复时刻会忽略 `fold`，两个时间点可能在字典或集合里被当成一个；重复时刻与表示同一时间点的 UTC 值直接比较，也可能不相等。若业务键还包括设备或记录 ID，保留这些字段。用回拨前后相同钟表读数、同一时间点的两种偏移表示，以及区间端点，验证排序、去重或筛选结果。

参见 [Python datetime 运算](https://docs.python.org/3.13/library/datetime.html#datetime-objects) 与 [zoneinfo 的 fold](https://docs.python.org/3.13/library/zoneinfo.html#using-zoneinfo)。

## 分块文本输入跨块保留解码状态

如果输入是流，读取到的一块字节不一定以字符结束。普通文本文件优先用指定编码的文本模式读取；必须自行处理字节块时，为整条流保留一个增量解码器，例如 `codecs.getincrementaldecoder("utf-8")(errors="strict")`。非末块使用 `decode(chunk, final=False)`；确认流结束后再用 `decode(b"", final=True)` 终结，检查是否缺失了最后几个字节。不要对每块单独 `decode()`；同一个合法字符跨块就可能报错或被替换。

合同要求无损或拒绝损坏内容时，不使用 `errors="replace"` 静默改数据；允许替换的显示场景也要按合同处理。严格解码在流尾仍可能失败，若业务要求整份输入必须全部成功，不在确认解码完成前提交已读部分。用实际入口验收：同一份中文、表情和换行按多种字节块大小读取，结果一致；空输入、非法字节和截断的末尾分别符合合同。参见 [Python 增量解码器](https://docs.python.org/3.13/library/codecs.html#codecs.IncrementalDecoder) 与 [文本 I/O](https://docs.python.org/3.13/library/io.html#io.TextIOWrapper)。
