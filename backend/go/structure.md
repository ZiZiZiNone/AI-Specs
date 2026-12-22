# Go 项目目录结构规范（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 标准分层布局

```text
cmd/server/           # 启动装配与依赖注入（唯一组装层）
api/                  # 对外请求/响应 DTO（带 json tag，不含业务逻辑）
internal/
├── controller/       # 薄入口：解析、读 Actor、调 service、映射信封
├── service/          # 服务抽象接口契约
├── logic/            # 核心业务规则、事务编排、细粒度鉴权（脱离宿主可测）
├── dao/              # 仓储接口与参数化存储实现
└── model/            # 领域实体、哨兵错误、过滤器
```

## 依赖方向红线
- 严格单向：`controller → service/logic → dao/model`，`internal/` 防止外部项目耦合内部实现；`dao` 绝不反向依赖 `logic` 或 `api`。

## 查询参数必须完整有效时检查解析错误

如果接口合同要求请求的整个查询串都能解析（例如筛选参数写错时必须提示，而不是按部分条件查），在 HTTP 入口用 `values, err := url.ParseQuery(r.URL.RawQuery)`。有错误时按合同返回请求错误，不使用同时返回的部分值。单用 `r.URL.Query()` 会丢掉无法解析的键值对，可能把有错的筛选变成成功响应，甚至只按剩余条件查询。

解码成功后仍按字段合同验证允许的键、重复项、空值和范围。允许忽略不合要求项的接口按其约定处理，不把严格拒绝套到所有接口。从实际 HTTP 入口验收正常编码、可重复参数、编码后的分隔符、空值、只有坏参数和好坏参数混合；需要整串有效时核对拒绝后没有进入查询逻辑。参见 [Go url.URL.Query](https://pkg.go.dev/net/url#URL.Query) 和 [url.ParseQuery](https://pkg.go.dev/net/url#ParseQuery)。

## JSON 列表：空数组不是 null，也不是字段缺失

当接口承诺列表字段必定返回 JSON 数组时，在组装响应时把 nil 切片映射成非 nil 的空切片，不必为此改变仓储内部的数据表示。Go 标准库 `encoding/json`（v1）默认把 nil 切片编码为 `null`，把非 nil 的空切片编码为 `[]`；列表字段加 `omitempty` 会省略两种空值，不能用它实现“字段一定存在且为空数组”。这里说的是普通列表切片；`[]byte` 不按普通数组编码，自定义序列化也要按实际项目验收。

如果接口允许省略字段或用 `null` 表示其他状态，就保留该契约，不一律转换。验收从真实响应入口读取 JSON，分别检查 nil 输入、非 nil 空切片和有数据三种情况。不能只断言 Go 中 `len(items) == 0`。见 [Go encoding/json.Marshal](https://pkg.go.dev/encoding/json#Marshal)。

### 可选标量区分「没值」和合法零值

响应约定「没有值才省略，明确的 `false`、`0` 或空字符串必须返回」时，不在普通标量上加 `omitempty`；它会省略这些零值。可以在响应 DTO 用 `*bool`、`*int` 或 `*string` 搭配 `omitempty`：nil 表示省略，非 nil 指向的零值仍编码。必填字段则用合同规定的值类型，不加 `omitempty`。若接口还区分显式 `null`，需要额外表达状态；单个指针不能同时表达省略与 `null`。

用 HTTP 入口的实际 JSON（不是 Go 字段赋值）验收缺键、每种合法零值及非零值。见 [Go encoding/json.Marshal](https://pkg.go.dev/encoding/json#Marshal)。

### 未设置的可选时间按接口合同省略

使用标准库 `encoding/json`（v1）时，值类型 `time.Time` 的 `omitempty` 不会省略零时刻，可能把未设置的时间写成 `"0001-01-01T00:00:00Z"`。如果合同以 Go 零时刻代表未设置，且最低运行版本是 Go 1.24，可用 `json:"pickedAt,omitzero"` 让零时刻不出现在响应中。旧版本不识别 `omitzero`；需要兼容时，在响应 DTO 用 `*time.Time` 配合 `omitempty`，只在确实未设置时给 nil。

如果零时刻也可能是调用方明确提供的值，应保留「是否提供」的状态，不按 `IsZero()` 猜测。必填字段或需要输出显式 `null` 的字段也不套用省略规则。从实际 HTTP 响应验证未设置时键缺失、Unix 纪元仍输出、合法非零时间格式不变；如果允许显式零时刻，另测它没有被省略。参见 [Go 1.24 的 omitzero 说明](https://go.dev/doc/go1.24#encodingjsonpkgencodingjson)。

## 保留 CSV 记录时不要共享可复用切片

读取一行后还要保存、排队或异步处理该行时，默认保留 `encoding/csv.Reader.ReuseRecord` 为 `false`，让每次读取得到独立的记录切片。若确实需要启用 `ReuseRecord`，逐行立即消费；要保留一行就必须在下一次 `Read` 前复制切片，例如 Go 1.21+ 的 `slices.Clone(record)`。直接追加到 `[][]string` 只复制切片引用，下一次读取可能把先前颜色、名称等字段改成新一行的值。

从真实文件读入多条字段不同的记录，读完后再核对每条的内容与顺序；另测空文件、单条和不符合列数的记录。先检查 `Read` 的错误：若合同要求整批成功，坏行不能让先读出的部分被发布。不强制启用复用，也不因复用改变字段校验。参见 [Go csv.Reader](https://pkg.go.dev/encoding/csv#Reader)。

### 区分 CSV 字段导入与原件保留

Go 的 `encoding/csv.Reader` 会把 CRLF 规范化为 LF，包括带引号的多行字段，并忽略空行。合同只需要解析字段、接受这些规范化行为时，直接用标准库读取，不自己按行切 CSV。如果合同要求保留原件，从原始字节另行写出或归档；不能用 `Reader` 读完再用 `Writer` 写回来恢复原件，设置输出使用 CRLF 也无法恢复输入中混用的行尾或被忽略的空行。

若合同要求**解析后的字段**也区分内嵌 CRLF 与 LF，仅保留原文件还不够；应选用能保留该区别并通过实际用例的解析器，而不是把所有解出的 LF 改成 CRLF。两个用途都存在时，从同一输入分别验收：解析结果核对带引号字段的值和记录数，原件核对完整字节。用实际文件覆盖纯 LF、纯 CRLF、混用行尾、内嵌换行、空行和合法空字段。参见 [Go encoding/csv Reader](https://pkg.go.dev/encoding/csv#Reader)。

## 缓冲输出刷完并检查错误后再发布

用 `bufio.Writer` 输出时，逐次检查 `Write` 的错误，写完再检查 `Flush()` 返回的错误。小段数据写入成功可能只是进入缓冲；关闭底层文件不会替这个写入器刷新。若业务没有缓冲需求，可直接写文件并处理写入和关闭错误，不额外包一层。

旧成品必须保留时，先写候选文件，写入、刷新和关闭都成功才发布；刷新成功不等于断电后可恢复。通过实际导出入口分别验证小结果只在最后刷新时失败、一部分已写出后失败、空结果和成功文件。检查错误到达调用方、实际输出字节正确、失败时旧成品未被替换。参见 [Go bufio.Writer.Flush](https://pkg.go.dev/bufio#Writer.Flush)。

### CSV 输出刷完缓冲后检查错误

`encoding/csv.Writer` 的 `Flush()` 不返回错误。逐条生成时检查每次 `Write`，完成后调用 `Flush()`，再检查 `Error()`；调用过刷新不代表成功。若记录已在内存中，可直接用 `WriteAll(records)` 并检查返回错误，它会处理最后的刷新。不为使用 `WriteAll` 把大型流整批载入内存。发布与验收沿用本节的缓冲输出规则。参见 [Go CSV Writer](https://pkg.go.dev/encoding/csv#Writer) 与 [WriteAll](https://pkg.go.dev/encoding/csv#Writer.WriteAll)。

## 流式读取同次返回字节和 EOF 时保留字节

自行循环调用 `io.Reader.Read(buf)` 时，先处理 `buf[:n]`（当 `n > 0`），再判断 `err`。合法的 Reader 可以在同一次返回最后一段数据和 `io.EOF`；先因 EOF 退出会丢掉尾段。一次返回 `0, nil` 也不等于 EOF。只需原样复制时，优先用 `io.Copy` 并检查错误，不重复写读取循环。

非 EOF 的读取错误仍要按合同处理。整份必须成功时，已处理的数据只能留在临时候选，不能覆盖旧成品。通过实际入口验证末段随 EOF 返回、下一次才返回 EOF、空输入和带部分字节的读取失败；检查输出内容或计数，不只检查是否退出。参见 [Go io.Reader](https://pkg.go.dev/io#Reader) 和 [io.Copy](https://pkg.go.dev/io#Copy)。

### 固定长度记录读满后再解码

协议规定每条记录固定为正数个字节时，用长度恰好等于一条记录的缓冲和 `io.ReadFull`。一次 `Read` 成功可能只拿到部分字节；不要把缓冲里的未读区域当成记录。只有完整读到一条才解码。如果合同允许恰好在记录边界结束，下一条零字节且返回 `io.EOF` 才是正常结束；`io.ErrUnexpectedEOF` 表示末条被截断。若前面还承诺了记录数，不足时即使未开始读下一条也要报错。其他读取错误不要改成 EOF。

从实际导入入口测试全记录、断成多次读取的完整记录、最后记录同次返回数据与 EOF、空输入、截断末条、真实零字节及读取故障。整批必须成功时，只有确认记录完整且全部通过后才发布，失败则保留上一次结果。参见 [Go io.ReadFull](https://pkg.go.dev/io#ReadFull)。

## 文件超出大小上限时拒绝，不导入截断前缀

小文件导入若要求整份内容不超过 `max` 字节，且该上限适合在内存中读取，先确定 `max` 非负、`max + 1` 不溢出，再用 `io.ReadAll(io.LimitReader(r, max+1))`。读取错误或读到的字节数大于 `max` 就拒绝；通过后才解析完整内容。只读 `max` 字节时，`LimitReader` 到上限即返回 EOF，区分不了文件刚好结束与后面还有字节，截下来的前缀即使能解析也不是完整输入。上限按原始字节数计算，不按字符数或记录数。

此写法针对能受控地读入内存的小文件；流式导入也要验证是否还有超限字节，并在整份成功前不发布半成品，不改成无上限整读。走实际导入路径验收少于上限、正好达到、超过一字节、超过多字节（包括多字节字符），重点检查超限时即使前缀本身合法也不能覆盖旧结果。参见 [Go io.LimitReader](https://pkg.go.dev/io#LimitReader) 与 [io.ReadAll](https://pkg.go.dev/io#ReadAll)。

## 只按第一个分隔符拆分时保留剩余文本

行格式约定「非空键 + 第一个分隔符 + 原样值」时，在支持 Go 1.18 及以上的项目中用 `key, value, found := strings.Cut(line, sep)`，其中 `sep` 是合同固定的非空分隔符。先用 `found` 判断格式，再按合同校验键和值；缺分隔符与有分隔符但值为空不是一回事。若值里还有相同分隔符，它们属于原值。`strings.SplitN(line, sep, 2)` 并检查切片长度也能保留原值；不要对 `strings.Split` 的结果只取前两段。需要转义、引号或多列解析时，按对应格式处理，不套用首分隔符规则。

走实际导入入口验收缺分隔符、空键、合法空值、值含一个或多个分隔符、空格及 Unicode。比较保存后的完整值；被拒绝时验证上一份结果未被改写。参见 [Go strings.Cut](https://pkg.go.dev/strings#Cut) 与 [strings.SplitN](https://pkg.go.dev/strings#SplitN)。

### 只去掉一个固定前缀，不按字符集合裁剪

格式规定记录开头必须有一个固定、非空标记时，在 Go 1.20 及以上用 `value, found := strings.CutPrefix(raw, marker)`。标记缺失就按合同拒绝；确认命中后才处理正文，正文允许为空时不要用空串判失败。旧版本可先 `strings.HasPrefix` 再用 `strings.TrimPrefix`。标记若可配置，先拒绝意外的空配置；`CutPrefix` 会把空前缀视为命中。

不要用 `strings.TrimLeft(raw, marker)`：第二个参数是一组允许删掉的字符，不是一段固定标记。例如用 `"tag:"` 裁剪 `"tag:target"` 会误删正文的 `ta`，得到 `"rget"`。用实际导入验收正文开头与标记部分重叠、重复标记只去掉一次、合法空正文、Unicode、空格换行和缺标记；比较保存的精确字节，失败时保留旧结果。参见 [Go strings.CutPrefix](https://pkg.go.dev/strings#CutPrefix) 和 [strings.TrimLeft](https://pkg.go.dev/strings#TrimLeft)。

## 固定宽度的十进制字段按完整文本和目标位数解析

例如接收规定为 32 位有符号十进制整数的文本字段，用 `strconv.ParseInt(text, 10, 32)`，只有无错误才转换成 `int32`。它检查整个字段，不把 `12kg` 当成 `12`，也不把越界值截成另一个整数。不要用 `fmt.Sscanf(text, "%d", &value)` 的成功次数证明字段已读完；使用 `strconv.Atoi` 后再窄化也不能替代目标范围验证，因为 `int` 的宽度由平台决定。无符号或其他固定宽度合同用对应解析和位数。

是否允许正号、前导零或周围空白由格式决定；如果合同禁止解析器允许的写法，先做对应文字检查，只有明确允许才去除空白。用实际导入核对零、负值、边界和溢出、尾随文字、空白与空字段，确认失败不覆盖旧结果；要兼容不同机器字长时，分别用对应架构验收。参见 [Go strconv.ParseInt](https://pkg.go.dev/strconv#ParseInt)、[Atoi](https://pkg.go.dev/strconv#Atoi) 与 [fmt 的扫描规则](https://pkg.go.dev/fmt#hdr-Scanning)。

## 文件只接受一份 JSON 时验证到结尾

如果文件合同只允许一个 JSON 值，且使用 `json.Decoder` 从文件流读取，第一次 `Decode(&record)` 成功只说明首个值已解析。用同一个 decoder 再解码一次（例如解到 `json.RawMessage`）：只有返回 `io.EOF` 才表示首值后没有别的内容（允许 JSON 空白）；再次成功说明有第二个值，其他错误说明后续内容读取或解析失败。这两种失败都不能发布首条结果。不能直接读原始 reader 检查余量，因为 decoder 可能已缓冲后续字节。多个值本来就是合同的一部分时，按流格式逐条读取，不套用单值规则。

完整单值和字段检查通过后才替换原结果。通过实际文件导入入口覆盖合法零值、尾部空白、第二个对象或 `null`、非法后缀、空文件及首值截断，核对失败时旧数据未被替换。如果输入已完整持有且大小受控，可直接用 `json.Unmarshal` 校验整个字节切片，不需要两次流解码。参见 [Go json.Decoder.Decode](https://pkg.go.dev/encoding/json#Decoder.Decode) 和 [json.Unmarshal](https://pkg.go.dev/encoding/json#Unmarshal)。

### JSON 导入要求拒绝非法 UTF-8 时先验原始字节

Go 标准库 `encoding/json`（v1）会把字符串里的非法 UTF-8 字节替换为 U+FFFD，解码成功也可能已改动内容。合同不允许修复这类数据时，小型、有读取上限的文件先用 `utf8.Valid(raw)` 检查完整原始字节，成功后再解码和校验字段；流式入口要验证完整 UTF-8 序列，不按任意块分别检查。合法的 U+FFFD（包括 JSON 转义）应照常通过，不在解码后搜索这个字符来判坏。

原始字节是合法 UTF-8 不等于整个 JSON 有效，也不能发现通过 ASCII 转义写出的孤立代理项；若合同也拒绝这种转义，另用符合该合同的严格解析。用真实导入验收中文、表情、合法替换字符、字段名或值里的非法字节、截断的多字节字符及 JSON 语法错误，确认失败不替换旧导出。参见 [Go encoding/json.Unmarshal](https://pkg.go.dev/encoding/json#Unmarshal) 与 [Go utf8.Valid](https://pkg.go.dev/unicode/utf8#Valid)。

### 通用 JSON 解码要保留精确整数

JSON 字段固定且合同要求整数时，优先解码到带具体整数类型的结构体，并按合同单独检查缺失和 `null`。确实要用 `map[string]any` 等通用结构、又要精确读取整数时，先在 `json.Decoder` 上调用 `UseNumber()`。从通用值中取得 `json.Number`，再按合同转换并检查错误；只接受原形为有符号十进制整数且范围为 `int64` 时，用 `n.Int64()`。不要先把通用数字读成默认 `float64` 再转整数，因为有效大整数可能已被舍入，小数也可能被截断。合同若允许指数、小数、字符串数字或更大范围，按各自约定处理；`UseNumber()` 不会替你验证字段。

走实际导入入口验收合法零、大于 `2^53` 的可表示整数、目标类型两端和越界、缺失、`null`、数字字符串及小数/指数。整份通过才发布时，核对错误没有覆盖旧结果。参见 [Go Decoder.UseNumber](https://pkg.go.dev/encoding/json#Decoder.UseNumber) 与 [Number.Int64](https://pkg.go.dev/encoding/json#Number.Int64)。

### 完整快照解码到新值，通过后才替换

文件代表完整快照时，把 JSON 解码到每次新建的零值 DTO（如 `var next Snapshot`），字段验证通过后才替换当前快照。不要解码进当前快照或浅复制它来复用里面的 map：`encoding/json` 的 `Unmarshal` 只写匹配的字段，解码到已有 map 时保留输入未提及的键；遇到部分类型错误也可能已经写入其他字段。

这是完整替换的规则，不适用于故意保留未提供字段的局部更新。需要区分缺失和显式 `null` 时，按字段合同记录存在状态，不依赖零值推断。从真实文件入口验证先加载非空旧快照，再载入省略可选字段或包含空 map 的新快照，确认旧字段和旧键不会残留；另测有效零值、必填字段缺失和类型错误，失败时当前快照的标量和 map 均保持原样。参见 [Go json.Unmarshal](https://pkg.go.dev/encoding/json#Unmarshal)。

## 检查清单

- [ ] 依赖装配集中在 `cmd/`，业务包无 `init()` 隐式连接数据库
- [ ] 依赖方向单向无环，可运行示范见 `backend/go/test/`

- 核心红线：controller 只做参数绑定、调 service、写响应，无业务分支。dao 封装全部 SQL，logic 不直接操作数据库连接，不拼 SQL 字符串。
