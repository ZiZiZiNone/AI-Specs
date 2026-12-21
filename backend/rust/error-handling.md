# Rust 错误处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 库与领域层使用 `thiserror` 定义强类型枚举错误（精确映射 HTTP 状态码与业务码）；`anyhow::Error` 仅允许用于 `main.rs` 或 CLI 顶层入口；响应体屏蔽内部错误细节。

## 读取定长二进制记录

`Read::read` 返回 `Ok(n)` 只表示本次读了 n 字节。即使还没到文件末尾，n 也可能小于缓冲区长度。不能把未填满的缓冲区传给解码器，更不能让初始零值补成一条正常记录。

- 已知必须读满固定长度的字段或记录时，用 `read_exact`，只在成功后解码。不足长度要按截断处理；其他 I/O 错误不冒充正常结束。若协议允许在记录边界正常结束，要在开始读记录时单独区分无记录和已开始却不足长度。
- 如果协议以变长片段推进，按实际 `n` 累积并判断边界；不要把每一次读取当成一条记录，也不要为等未知长度而无条件读到流结束。读取失败可能已经消费一部分，不能假设再次调用会回到记录起点。

验收让读取器分几次返回一条合法记录，再测尾部截断、读取错误及完整记录。使用 [Rust Read](https://doc.rust-lang.org/std/io/trait.Read.html) 的实际返回语义。

### 读取到 Vec 前要设置实际长度

要用 `read_exact` 读取合同给定且已校验上限的字节数时，用 `vec![0u8; width]` 创建长度为 `width` 的缓冲区；复用现有 `Vec<u8>` 时，可先用 `resize(width, 0)`。只调用 `Vec::with_capacity(width)` 会预留空间，但长度仍为 0。此时传入的是空切片，`read_exact` 可以成功而不读取字节。不要用容量替代长度，也不靠不安全代码跳过初始化。

走实际文件读取入口验收正常和包含零字节的记录、空输入、截断及超出允许的宽度；失败不覆盖旧结果。验证完整字节和长度，不只看读取是否成功。参见 [Rust Vec.with_capacity](https://doc.rust-lang.org/std/vec/struct.Vec.html#method.with_capacity) 和 [Read.read_exact](https://doc.rust-lang.org/std/io/trait.Read.html#method.read_exact)。

### 已有完整切片时核对定长尾块

输入已经在内存中，且合同只接受完整定长记录时，先确认块宽大于零。使用 `let chunks = bytes.chunks_exact(width);` 后，在解码或输出前检查 `chunks.remainder().is_empty()`；迭代器只产出完整块，尾部不足一块不会自动报错。余段非空按截断处理，不丢弃后继续报告整批成功。若合同允许短尾块，改用 `chunks` 并显式处理短块。

用实际入口验收空输入、完整多块、只剩短块及完整块之后有残余；要求整批成功时，失败后旧结果不变。参见 [Rust slice.chunks_exact](https://doc.rust-lang.org/std/primitive.slice.html#method.chunks_exact)。

## 固定宽度整数按文件约定读写字节序

如果二进制文件规定整数的位宽、符号和字节序，读写两端都按该合同选择类型与方法。例如大端有符号 32 位使用 `i32::from_be_bytes` 和 `i32::to_be_bytes`；小端使用对应的 `from_le_bytes` 和 `to_le_bytes`。不能用本机字节序方法 `*_ne_bytes` 代替，除非文件格式本来就明确绑定本机字节序。解码前仍按上文拒绝不完整的字段；字节序转换不替代范围校验、完整性检查或版本识别。

用独立于本代码生成的预期字节验收实际导入和导出，覆盖顺序一反就变值的整数、零、负数和边界。两端都选错也可能往返成功，因此分别比对导出的原始字节和导入的数值，不只检查往返。截断或超限按合同拒绝，整批失败时保留旧结果。参见 [Rust i32 大端](https://doc.rust-lang.org/std/primitive.i32.html#method.from_be_bytes) 与 [小端](https://doc.rust-lang.org/std/primitive.i32.html#method.from_le_bytes)。

## 按记录读取时保留原始行尾

合同要求逐行处理且保留输入字节（例如保留换行的归档）时，用 `BufRead::read_until(b'\n', &mut bytes)` 读取记录。该方法追加字节并包含读到的分隔符；复用缓冲区时每轮先清空。返回 `Ok(0)` 才是无更多字节，返回正数但没有换行表示读到无换行的末记录，是否接受由契约决定。遇到读取错误，即使缓冲区已有追加字节，也不能把它当成完整记录。

`BufRead::lines()` 适合只需 UTF-8 行内容、不保留 LF 或 CRLF 的场景。只需原样复制整个流时不必切行，直接用 `std::io::copy`。行长可能未受限制时，先落实记录大小上限，不无界等待分隔符。用真实小文件验收 LF、CRLF、空行、无换行的尾行、空文件，以及允许的非 UTF-8 字节，核对每条记录的实际字节。参见 [Rust BufRead](https://doc.rust-lang.org/std/io/trait.BufRead.html)。

### 读完头部后用同一个 BufReader 继续读正文

同一输入先读头部再读正文时，把原来的 `BufReader` 传给下一步，例如头部读取与验证成功后调用 `std::io::copy(&mut reader, &mut output)`。缓冲器可能已从底层预读正文。此时用 `into_inner()` 拆掉缓冲器、通过 `get_mut()` 直接读底层，或丢弃缓冲器后从同一底层位置新建一个，都可能丢掉已预读但尚未消费的正文。只有不再需要后续字节，或有经实际验证的定位与交接合同，才丢弃该缓冲状态。

从实际文件或流入口验证头部、紧随其后的短正文、跨缓冲区的长正文和合法空正文；逐字节比较输出。另测错误或截断的头部不会替换旧结果。参见 [Rust BufReader](https://doc.rust-lang.org/std/io/struct.BufReader.html) 与 [into_inner](https://doc.rust-lang.org/std/io/struct.BufReader.html#method.into_inner)。

## 全部字节写入后才能确认输出完整

对实现了 `std::io::Write` 的输出，`write(bytes)` 返回 `Ok(n)` 只证明写了前 `n` 个字节。要求整段输出时直接用 `write_all(bytes)?`；它处理短写并重试被中断的写入，尚有剩余但不能推进时返回错误。不要用 `write(bytes)?` 后丢弃字节数；若协议本来要求单次尝试，则按返回的 `n` 推进，不把短写当成整段完成。

失败前可能已经写出部分数据。文件合同要求旧结果不变时，先写候选文件，全部写入及必要的刷新成功后才发布；不能指望 `write_all` 回滚。用真实输出入口注入分段短写、中断后恢复、写零和写出部分后出错，核对最终字节和失败后保留的旧结果。缓冲输出仍按下一节处理。参见 [Rust Write.write_all](https://doc.rust-lang.org/std/io/trait.Write.html#method.write_all)。

### 整份重写不能保留候选文件的旧尾部

已有完整字节且需要重写整份文件时，用 `std::fs::write` 写入本次独占的候选路径；若需要自己设置打开选项，用 `OpenOptions::new().write(true).create(true).truncate(true)` 再完成写入。只设置 `write(true)` 不会截断已有文件：较短的新内容可能留下旧尾部，空内容也可能没清空。确实只更新局部位置或追加时，不套用截断写法。

要求失败保留上一份结果时，不在正式路径上直接截断；候选写入及必要检查通过后再按项目约定发布。验收打开实际输出比较字节，覆盖比旧内容短、空内容、相同长度、首次写入、含零字节及写入或发布前检查失败。参见 [Rust fs::write](https://doc.rust-lang.org/std/fs/fn.write.html) 与 [OpenOptions::truncate](https://doc.rust-lang.org/std/fs/struct.OpenOptions.html#method.truncate)。

## 缓冲写入完成后再报告成功

用 `BufWriter` 输出文件或数据流时，`write_all` 成功可能只代表数据已进入内存缓冲区。函数要报告本次输出成功前，显式执行 `writer.flush()?` 并处理返回的错误；`BufWriter` 被释放时会尝试写出，但会忽略此时发生的错误。完整输出已经写到下一层，不等于断电后可恢复，也不等于远端已收到。只有业务明确要求时，才另做对应的持久化或送达验证。

至少让一份小于缓冲区容量的输出在最后写出时失败，确认调用方收到错误而非成功；另测下层写入成功但其 `flush` 失败，以及正常文件中的完整内容。参考 [Rust BufWriter](https://doc.rust-lang.org/std/io/struct.BufWriter.html)。

## 批量解析不能把错误静默变成缺项

如果每条输入都必须成功解析，保留每条记录的 `Result`，用 `collect::<Result<Vec<_>, _>>()` 在首个错误处停止，并按需附上行号或记录标识。`filter_map(Result::ok)` 会丢弃错误，不能用于验证整批成功。如果业务明确允许跳过坏行，单独记录被跳过的原因和数量，用部分成功结果报告。

一批必须全部合法才可交付时，先完成解析再发布；这不保证后续 I/O 原子性，也不能回滚解析前已发生的副作用。验收在首位、中间和末尾各放一条非法记录，检查错误位置和旧结果未被替换，再验空批及完整成功。参见 [Rust Result 模块](https://doc.rust-lang.org/std/result/index.html)。

## 检查清单
- [ ] 生产路径零 `.unwrap()` / `.expect()`，零 `unsafe`
- [ ] 严格遵守 `BE-101` 至 `BE-108` 与 `COM-013` 至 `COM-018`
