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

参见 [Python 标准库 csv 文档](https://docs.python.org/3.13/library/csv.html)。

## 跨语言 JSON 不发送非有限数值

接口使用标准 JSON 时，Python 标准库输出用 `json.dumps(..., allow_nan=False)`，让 `NaN` 和正负无穷报错，而不是输出其他语言的标准解析器可能拒绝的记号。若业务允许缺测，只有接口约定明确时才将该状态编码为 `null`；不要悄悄改成 0 或抹掉异常。

读取标准 JSON 时，可给 `json.loads` 传入会抛出异常的 `parse_constant`，拒绝这些非标准记号。它不会处理语法合法却超出运行时浮点范围的数字，例如 `1e400`。如果字段约定为有限数值，解析后仍按字段合同检查类型与范围，并对浮点值确认有限。验收写出的正文能被目标消费者解析；另测合法 0、缺测、非标准记号和超出范围的有限文本。参见 [Python json 标准库](https://docs.python.org/3/library/json.html) 与 [JSON 数字语法](https://www.rfc-editor.org/rfc/rfc8259#section-6)。

## 按位置一一配对时核对长度

两路输入按位置配对且合同要求等长时，使用 `zip(left, right, strict=True)`。默认 `zip` 在较短输入结束时停止，会丢弃较长输入的剩余项。严格模式在迭代到长度不一致时才抛出 `ValueError`；仅构造迭代器或只读前几项，不能证明等长。若配对依据是业务键而不是位置，先按键校验并配对，等长不能证明对齐。

若合同要求整批成功才写入，先完整验证再提交：小批量可先在内存物化；大批量可写入可丢弃的临时结果，或使用能回滚整个批次的事务。不能在循环中逐项提交，再依赖严格模式撤回已生效的写入。用实际入口验收等长、左边多一项、右边多一项，以及允许的空批次；不等长时确认旧结果不变。参见 [Python 标准库 zip 文档](https://docs.python.org/3/library/functions.html#zip)。
