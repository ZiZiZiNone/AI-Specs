# Java 异常处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 何时读
改动业务拒绝、异常、需要关闭的资源、本地子进程或 HTTP 错误响应时读这页。

## 怎么做
- 领域异常携带稳定业务码，例如 `DomainException`；不要让业务逻辑依赖 HTTP 或具体框架。
- HTTP 入口集中把异常转成状态码和 `common/rules/api-contract.md` 的响应格式。失败时 `data` 为 `null`，不返回内部堆栈或存储细节。不用空 `catch` 吞异常，不调用 `e.printStackTrace()`。
- 从实际 HTTP 入口发一次应被拒绝的请求，核对状态码、业务码、`data` 和请求编号。只看到 Java 抛异常不算接口验收。

## 同时发生操作失败和关闭失败时，保留两者

当前方法拥有的资源实现了 `AutoCloseable` 时，优先用 try-with-resources。业务块先抛出异常、关闭随后也失败时，业务异常仍是主异常，关闭异常保存在 `getSuppressed()` 中。直接在 `finally` 中调用可能抛出异常的 `close()`，反而可能用关闭异常替换原原因。业务块成功而关闭失败时，关闭异常就是本次失败；不要把成功报告或依赖完整写出的文件发布放在资源块结束前。

诊断保留主异常和关闭异常，不把异常内容直接暴露给 HTTP 调用方。当前方法只借用资源时，不自行接管关闭。用实际导出或读写入口可控地触发仅操作失败、仅关闭失败、两者都失败及两者都成功；同时核对返回原因、关闭次数和旧输出是否被替换。通过这类测试不能推断断电持久性。参见 [Java 语言规范：try-with-resources](https://docs.oracle.com/javase/specs/jls/se21/html/jls-14.html#jls-14.20.3) 和 [Throwable.getSuppressed](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Throwable.html#getSuppressed())。

## 延迟读取的文件流要在消费时处理读取错误

用 `Files.lines(path, charset)` 处理文本时，打开文件的失败可以抛 `IOException`；成功取得流只证明打开成功，遍历期间的读取或解码失败会包装成 `UncheckedIOException`。把打开、消费和关闭放在同一个 try-with-resources 与错误处理边界；需要把这类失败转成稳定的导入错误时，处理两种异常并保留原因。不用只围住打开操作的 `catch IOException`，也不把中途失败当空文件或正常结束。

整份必须完整才发布时，把结果留在隔离候选中，遍历、校验和关闭都成功后再发布。只读取首行或取样时，不以流未报错证明其余内容有效。走实际导入入口验收文件打不开、空文件、正常末行及前面已有有效行但后面解码失败；防止失败被报为成功，核对旧结果未被替换。参见 [Java Files.lines](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html#lines(java.nio.file.Path,java.nio.charset.Charset))。

## 读取可选文件时不要把未知状态当成缺失

允许缺失时用默认值的可选文件，直接尝试读取；只在收到 `NoSuchFileException` 且该路径缺失属于合同规定的可选情况时用默认值。其他 `IOException` 保留原因并报告读取失败。不要先用 `!Files.exists(path)` 判缺失：这个结果也可能意味着无法确定状态，且预查成功不保证紧接着的读取仍成功。若文件系统没有把错误明确报告为缺失，不猜测、不吞掉。空文件是否有效由内容合同决定，不自动用默认值覆盖。

在真实入口验收可读文件、允许缺失、空文件及无法读取（例如中间路径分量是普通文件）。比较调用结果和已发布内容：只对明确允许的缺失用默认值，读取失败保留旧结果。参见 [Java Files.exists](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html#exists(java.nio.file.Path,java.nio.file.LinkOption...)) 与 [NoSuchFileException](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/NoSuchFileException.html)。

## 等待子进程退出前先安排读取输出

Java 启动本地数据处理程序时，默认的标准输出和标准错误都使用有容量上限的管道。若先 `waitFor()` 再读，任一管道写满都会拖住子进程；在同一线程先完整读一条管道再读另一条也可能互相等待。只需最终产物时，在启动前用 `ProcessBuilder.redirectOutput` 指向本次独占的候选文件，标准错误另行重定向到诊断文件，按任务限制输出大小。需要流式消费时，让两路同时得到消费；只有合同允许混合正文和诊断时才合并两路。子进程不读输入时应关闭其标准输入，避免任务等待 EOF。

等待使用业务约定的时限；超时进入显式停止并确认进程结束的路径，不能只停止等待便报告任务已结束。退出码和输出检查通过才发布，不把部分候选当成成功。用实际子进程验收大量标准输出、单独大量标准错误、同时输出、非零退出和超时，断言正文与诊断分开且旧成品完好。参见 [Java Process](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/Process.html) 与 [ProcessBuilder](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/ProcessBuilder.html)。
