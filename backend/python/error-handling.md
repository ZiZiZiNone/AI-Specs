# Python 错误与异常处理规范

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 核心规则
1. **禁裸 `except:` 与空吞异常**：永远捕获精确异常类型；禁止 `except Exception: pass`；向上重抛保留因果链 `raise DomainError(...) from exc`。
2. **统一领域异常基类**：定义 `DomainError(error_code: int, message: str, context: dict)`，入口层统一映射为 `common/rules/api-contract.md` 信封（`data: None`）。

## 清理代码不能用 return 把失败改成成功

Python 用 `finally` 做收尾时，让控制流从清理块正常结束，不从该块向外 `return`、`break` 或 `continue`。这些跳转会丢弃待抛出的异常，也可能覆盖 `try` 中原有的返回。需要返回成功时，放在所有必需操作与收尾成功之后；能用上下文管理器的文件等资源，优先用 `with` 管理。清理步骤本身若可能失败，按合同保留业务主失败及收尾信息，不把它们改成空结果。

通过实际入口让操作分别成功和失败，核对清理仍执行、原始失败能到达调用者、失败时旧结果未被替换；空批次也要能与坏输入区分。参见 [Python finally 的控制流](https://docs.python.org/3.13/reference/compound_stmts.html#the-try-statement)。

## 必须执行的校验不用 assert

外部输入、业务约束以及写入前必须满足的条件，用显式条件检查并返回错误或抛出相应异常。不要把这些校验写成 `assert`：Python 在 `-O` 模式下省略断言，也不会执行断言表达式。必须执行的操作也不要放在断言里。内部调试断言可以保留，但程序的正常错误处理不能依赖它。

从与实际交付一致的入口验证正常输入、合法边界和无效输入，确认无效输入得到失败结果且没有提交本次写入；如果部署支持优化模式，再以 `python -O` 跑同样的业务验收。参见 [Python assert 语句](https://docs.python.org/3/reference/simple_stmts.html#the-assert-statement)。

## 清单必须完整时，不忽略目录读取错误

例如生成交付文件清单时，目录不存在、不可读或子目录读取失败，都不能当成「没有匹配文件」成功发布。Python 3.13 的 `Path.glob()` 和 `Path.rglob()` 会忽略扫描目录时的 `OSError`；较早版本也会忽略其中一些错误。即使返回了部分正常文件，也不能据此判断扫描完整。

在需要发现这些错误的 Python 3.11+ 项目中，可用 `os.walk(root, onerror=raise_scan_error)`，由回调重新抛出收到的 `OSError`；不传回调时，`os.walk()` 默认也会忽略扫描错误。Python 3.12+ 也可用 `Path.walk(on_error=raise_scan_error)`。按合同筛选文件、决定是否跟随符号链接；改用 walk 时也要核对原有的隐藏项与路径匹配语义。遍历成功后再发布；失败时保留旧清单，并报告失败位置和原因。允许尽力扫描的合同应把部分清单标明为不完整。遍历没有报错也不等于获得了目录的固定快照。

走实际输出入口验收空目录、完整目录、根路径不存在及不可读、部分目录已读后发现不可读子目录。失败时确认旧文件不变。参见 [Python os.walk](https://docs.python.org/3.13/library/os.html#os.walk) 和 [Path.glob 的错误处理](https://docs.python.org/3.13/library/pathlib.html#pathlib.Path.glob)。

## 子进程超时的部分输出不当作成功结果

使用 `subprocess.run(..., capture_output=True, encoding="utf-8", timeout=...)` 时，成功结果的输出是文本；`TimeoutExpired.stdout` 和 `.stderr` 若有捕获数据则是字节，也可能为 `None`。不要直接与字符串拼接或交给只收文本的报告代码。捕获超时后先确定失败结果；仅在需要展示诊断时，按子进程约定的编码解码所需的字节。若超时可能截断字符，允许对诊断用 `errors="replace"`，不以替换字符修复待发布的数据。不把超时前的部分输出发布为成品；对外只保留允许披露的诊断。

通过实际子进程验收成功、非零退出、无输出超时和已有部分输出的超时。部分输出应包括多字节字符和截断边界；核对仍报告超时，没有额外类型或编码异常掩盖主因，旧成品保持不变。参见 [Python subprocess.TimeoutExpired](https://docs.python.org/3.13/library/subprocess.html#subprocess.TimeoutExpired)。
