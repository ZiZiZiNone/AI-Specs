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
