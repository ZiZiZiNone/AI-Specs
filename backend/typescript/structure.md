# TypeScript 后端目录结构（BE-101 / BE-102）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 采用 `src/{controller,service,repository,model,middleware}` 单向分层；统一使用 ESM（`"type": "module"`），依赖通过构造函数注入，不在模块顶层连接数据库。

## 在启动边界解析环境变量的布尔开关

如果启动选项约定只接受 `true` 或 `false`，就在启动边界精确比对这两个字符串，再把实际布尔值传给业务逻辑。`process.env` 中存在的值是字符串；`Boolean("false")` 和条件语句里的 `"false"` 都会开启开关。变量未设时才用已经约定的默认值，或按必填配置报错；显式空串和拼错的值不要悄悄回退。若兼容合同明确允许 `1` / `0` 或忽略大小写，逐项列出接受形式，不用真假判断替代解析。

通过真实启动入口验收未设、两种合法值、空串、大小写和多余空白；核对显式关闭不会执行可选动作，错误值在启动工作前失败。错误指出变量名及允许格式，不回显配置原值。参见 [Node.js 环境变量](https://nodejs.org/api/environment_variables.html#processenv)。

## 导出字节视图时保留边界与内容

Node.js 接收 `Uint8Array` 子视图（包括 `Buffer`）并需要保存调用时的字节时，用 `Buffer.from(view)` 复制该视图，且在排队或首次让出执行权前复制。`Buffer.from(view.buffer)` 读取整个底层数组，不能代表截取后的字节范围。只在消费者读完前能保证源字节不变、且明确要共享内存时，才保留视图。用 `Buffer.from(view.buffer, view.byteOffset, view.byteLength)`、`buf.subarray(start, end)` 或 `buf.slice(start, end)` 都不会复制；不能把普通 `Uint8Array.slice()` 的复制语义套到实际对象是 `Buffer` 的调用上。

以上复制方式针对每元素一字节的视图，不把其他 TypedArray 的元素转换当成原始字节复制。通过实际文件输出核对非零起点、完整视图、空视图和排队后复用原缓冲区；比对输出的字节和长度，不只查写入成功。参见 [Node.js Buffer.from(ArrayBuffer)](https://nodejs.org/docs/latest-v24.x/api/buffer.html#static-method-bufferfromarraybuffer-byteoffset-length) 、[Buffer.from(Buffer)](https://nodejs.org/docs/latest-v24.x/api/buffer.html#static-method-bufferfrombuffer) 与 [Buffer 和 TypedArray 的差异](https://nodejs.org/docs/latest-v24.x/api/buffer.html#buffers-and-typedarrays)。

### 拼接字节时不要把声明长度当作校验

在 Node.js 中原样拼接一组有界字节块时，直接用 `Buffer.concat(parts)`。外部声明的总长度若是合同的一部分，先逐块核对实际字节数和上限，再检查声明是允许范围内的整数并与实际总长一致。不要直接把声明值传给 `Buffer.concat(parts, totalLength)` 来验长度：较小可能截掉尾部，较大可能补零，两种都可能返回成功。只有文件格式明确要求截短或补齐，才按格式有意做相应转换。大输入按合同流式处理，不为拼接把无上限数据全部留在内存。

通过实际文件出口逐字节验收：声明缺省（允许时）、正确、过小、过大、空批和超过上限；包含真实零字节、空块以及非零起点的视图。合同要求整份有效才发布时，核对声明错误后旧结果不变。参见 [Node.js Buffer.concat](https://nodejs.org/docs/latest-v24.x/api/buffer.html#static-method-bufferconcatlist-totallength)。

### 低层文件读取时区分短读和残缺记录

普通有界文件优先用 `readFile`，大文件优先用合适的流式解析器。需要按位置读取稳定文件中的固定宽度记录、且用 Node.js `FileHandle.read` 时，按返回的 `bytesRead` 推进缓冲区偏移和显式文件位置（或始终用 `position: null` 让同一顺序读取器维护当前位置）。正值可能小于请求长度；继续读满一条才解析。读到 0 时，如果还没开始下一条，就是正常结束；已读到该条的一部分则是截断，不能补零或丢掉。读取异常单独报告，不当成结束。该规则不承诺并发修改文件时可得到一致快照。

从实际文件入口核对空记录区、恰好完整结束、非零起点、真实零字节、数次短读、残缺末条及读取失败；要求整份成功时确认失败不替换旧结果。可以限制适配器每次真正请求的字节数来稳定重现多次短读。参见 [Node.js FileHandle.read](https://nodejs.org/docs/latest-v24.x/api/fs.html#filehandlereadbuffer-offset-length-position) 与 [fs.read 的短读说明](https://nodejs.org/docs/latest-v24.x/api/fs.html#fsreadfd-buffer-offset-length-position-callback)。

### 低层文件写入时按实际写入字节推进

在 Node.js 中要把一整段数据写入新文件，优先用并等待 `writeFile`；流式生产数据时，用符合本项目生命周期约定的可写流。只有位置或分段控制需要低层 `FileHandle.write` 时，才自己处理返回的 `bytesWritten`。一次调用成功不代表整段完成：尚有数据时按实际写入的量更新缓冲区偏移和文件位置，依次等待后续写入；没有任何进展则失败，不无限重试。显式位置的写法不用于追加模式：在 Linux 上，追加模式可能忽略写入的位置参数。

要求失败不覆盖旧文件时，先写候选文件，写完并按合同关闭成功后再发布。验收从实际文件出口核对字节，覆盖完整写入、多次短写、零字节无进展、已写一部分后失败及合法空内容。短写测试可以限制写入适配器每次真正写入的字节数；不必等待磁盘自然发生短写。参见 [Node.js FileHandle.write 与 writeFile](https://nodejs.org/api/fs.html#class-filehandle)。

## UTF-8 流要求严格解码时，按整条流校验

Node.js 导入 UTF-8 文件或字节流且合同禁止损坏内容时，用同一个 `TextDecoder("utf-8", { fatal: true })` 处理整条流。每次收到字节块调用 `decode(chunk, { stream: true })`，收到正常流尾再调用无参 `decode()` 并取其返回内容。前者保留跨块的字符字节，后者会检查是否有截断的末尾。逐块 `Buffer.toString("utf8")` 可能把合法的跨块字符写成替换字符；只设 `fatal` 而不收尾也可能漏掉截断。

按合同处理文件开头的 BOM：默认解码会去掉开头的 UTF-8 BOM；如果必须保留开头的 U+FEFF，设置 `ignoreBOM: true`。需要拒绝 BOM 的格式则单独验证，不能把 `fatal` 当作 BOM 检查。必须无损复制原始文件时直接保存字节，不先解码。

整份必须有效才发布时，确认输入正常结束并完成收尾解码后再替换输出；大输入先写可丢弃的临时结果。用实际输入和文件出口核对中文、表情和换行在不同分块下不变，验收合法 U+FFFD、空输入、BOM 及中间非法字节和截断的末尾。非法时确认旧输出保留。参见 [Node.js TextDecoder](https://nodejs.org/api/util.html#class-utiltextdecoder)。

## 逐行读取文本时不让分块时机改变 CRLF

在 Node.js 中逐行读取普通文本，且合同将相邻的 CR 和 LF 视为一个换行时，使用 `readline.createInterface({ input, crlfDelay: Infinity })`。默认设置下，如果 CR 与 LF 分两次到达且间隔超过阈值，可能多读一条空行。此选项只处理换行配对，不保留原始行尾，也不验证「只准 LF 或 CRLF」；要求原字节、严格分隔符或 CSV 引号内换行时，用符合该格式的读取器。

用实际导入入口验收同块和跨块的 CRLF、两半之间的延迟、真实空行、纯 LF、无终止换行的最后一行和空输入；核对整组记录，包括空行的位置和数量。参见 [Node.js readline.createInterface](https://nodejs.org/docs/latest-v24.x/api/readline.html#readlinecreateinterfaceoptions)。

## 精确整数在 JSON 边界显式转为十进制字符串

领域层用 `bigint` 计算，且 JSON 合同需要与普通 JavaScript 等客户端无损交换大整数时，在响应 DTO 中把指定字段映射为十进制字符串，例如 `{ totalUnits: result.totalUnits.toString(10) }`。默认 `JSON.stringify` 不序列化 `bigint`；先转成 `number` 则可能成功响应却改掉数值。只转换合同明确指定的字段，不改全局序列化行为。仅用于识别、不参与运算的编号可以始终用字符串。

接收方以字符串读取；要计算时，先按合同检查十进制格式和长度，再转换为 `bigint` 并检查业务范围。若既有合同用 JSON 数字且有安全整数限制，保留数字并检查限制；不能单方把数字改成字符串，也不能从已经舍入的 `number` 恢复原位数。参见 [ECMAScript JSON 序列化](https://tc39.es/ecma262/multipage/structured-data.html#sec-serializejsonproperty) 和 [RFC 8259 数值互操作范围](https://www.rfc-editor.org/rfc/rfc8259#section-6)。

从实际响应或导出入口比较字段类型和完整数字文本，至少覆盖零、合同允许的负数、`9007199254740993` 以及业务上界。通过普通客户端解析，确认没有抛序列化异常，也没有近似成相邻整数。

## JSON 数值不能把无效计算伪装成缺测

接口用 `null` 表示缺测、其余值必须是有限数字时，在构造响应或导出之前分别处理两种情况：只有明确缺测才填 `null`；已有计算结果用 `Number.isFinite(result)` 校验，失败按合同报错。仅检查输入不够，例如两个有限数字相除也可能得到无穷。默认 `JSON.stringify` 会把 `NaN` 和正负无穷写成 `null`，不能用序列化是否成功代替业务检查。不要全局替换所有 `null` 或悄悄改成 0。

从实际响应或文件入口检查合法零、真缺测、除零、无效比值、超范围结果和正常小数。整批必须成功才发布时，有一个非有限结果就不覆盖旧数据。参见 [ECMAScript JSON 数值序列化](https://tc39.es/ecma262/multipage/structured-data.html#sec-serializejsonproperty) 和 [Number.isFinite](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-number.isfinite)。

### JSON 时间点同样不把无效日期写成 null

若合同只允许已知缺测为 `null`，其余字段要求 ISO UTC 时间点，在构造 DTO 时显式保留真正的 `null`，对内部 `Date` 用 `Number.isFinite(value.getTime())` 确认是有效时间，再用 `value.toISOString()` 写出文本。无效 `Date` 应按合同返回错误，不交给 `JSON.stringify` 隐式处理：`Date.prototype.toJSON()` 会把无效时间写成 `null`。这不代替入口对原始日期文本的格式与日历校验，不把纯日历日期改成时间点。

从实际输出核对有效时间、Unix 纪元零毫秒及真正缺测；用越界或其他路径产生无效 `Date`，确认不会写出 `null` 掩盖错误，且整批发布时旧结果仍在。参见 [ECMAScript Date.prototype.toJSON](https://tc39.es/ecma262/multipage/numbers-and-dates.html#sec-date.prototype.tojson)。

## 检查清单
- [ ] 通过 `tsc --noEmit` 与自动化单元测试
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-020`
