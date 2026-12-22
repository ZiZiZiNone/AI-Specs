# Python 事务边界规范（BE-103）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 通过 `with tx.transaction():` / `async with uow:` 上下文管理器在 Service 层统一界定事务边界；异常自动回滚，拦截非法嵌套事务；事务内严禁同步调用外部 HTTP/LLM API。

## 使用标准库 sqlite3 时区分事务和连接

`with conn:` 处理已有事务的提交或回滚，不负责关闭连接，也不在进入时开启事务。对于本次操作自己创建的短期连接，将连接关闭放在外层，将事务放在内层，先结束事务再关闭。下面的例子针对 Python 3.12 及以上，显式使用 `autocommit=False`（Python 3.11 无 `autocommit` 参数，沿用默认 `isolation_level=""` 启用事务；切勿设 `isolation_level=None` 开启自动提交）：

```python
import sqlite3
from contextlib import closing

def save_item(path: str, name: str) -> None:
    with closing(sqlite3.connect(path, autocommit=False)) as conn:
        with conn:
            conn.execute("INSERT INTO items (name) VALUES (?)", (name,))
```

借用上层或连接池提供的连接时，不自行关闭；按拥有方约定归还。验收分别证明：成功后新连接可读到写入；事务内异常后新连接读不到失败写入；成功和异常后，原短期连接都无法再执行查询。只看数据提交或回滚，不能证明原连接已经关闭。参考 [Python sqlite3 连接上下文](https://docs.python.org/3.12/library/sqlite3.html#how-to-use-the-connection-context-manager)。

### 整批失败时，在事务块外转换异常

使用启用了事务的 `sqlite3` 连接时，如果整批都必须成功，把用于返回业务失败结果的 `except` 放到 `with conn:` 外面。先让异常离开事务块触发回滚，再按合同转换为错误响应。不要在块内捕获写入异常后直接 `return`：事务块会看到一次正常退出，仍可能提交出错语句之前的成功写入。普通 `UNIQUE` 冲突不等于整笔事务都已回滚。遇到业务校验失败但没有数据库异常时，也要保证退出前回滚（例如抛出明确的领域异常，到外层转换）。

这里要求整批原子，不适用于明确允许部分成功的合同；后者要为成功与失败定义清楚的写入边界。此写法依赖实际存在的事务，不适用于以 `autocommit=True` 逐条自动提交的连接。验收实际入口在首条失败、后续失败和合法批次时的返回与数据库结果；尤其要从新连接确认后续失败未留下前面已成功的写入。参见 [Python sqlite3 连接事务上下文](https://docs.python.org/3.13/library/sqlite3.html#how-to-use-the-connection-context-manager) 和 [SQLite 冲突处理](https://www.sqlite.org/lang_conflict.html)。

### 批量写入需要返回逐条结果时，不用 executemany 读取 RETURNING

SQLite 支持 `RETURNING`，但 Python 标准库的 `sqlite3.Cursor.executemany()` 不提供逐条返回结果；官方文档约定丢弃语句产生的行。不能把它与 RETURNING 组合来收集生成的编号。确实需要把每项结果与原输入对应时，在一个事务内逐项用参数化的 `execute(... RETURNING ...)`，逐次取完该语句的返回行。若合同允许有些输入不写入（例如 `ON CONFLICT DO NOTHING`），返回零行要记为该输入未写入，不能把后续返回的编号往前移。事务成功后再交付结果；中途失败按整批合同回滚。

不需要读取返回行的批量写入仍可使用 `executemany`。验收用实际数据库核对多条输入和生成编号的对应关系，并覆盖空批、重复项、首项冲突、后续项失败；用新连接确认成功写入和失败回滚。参见 [Python sqlite3.Cursor.executemany](https://docs.python.org/3.13/library/sqlite3.html#sqlite3.Cursor.executemany)。
