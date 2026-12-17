# Python 事务边界规范（BE-103）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 规则
- 通过 `with tx.transaction():` / `async with uow:` 上下文管理器在 Service 层统一界定事务边界；异常自动回滚，拦截非法嵌套事务；事务内严禁同步调用外部 HTTP/LLM API。

## 使用标准库 sqlite3 时区分事务和连接

`with conn:` 处理已有事务的提交或回滚，不负责关闭连接，也不在进入时开启事务。对于本次操作自己创建的短期连接，将连接关闭放在外层，将事务放在内层，先结束事务再关闭。下面的例子针对 Python 3.12 及以上，显式使用 `autocommit=False`：

```python
import sqlite3
from contextlib import closing

def save_item(path: str, name: str) -> None:
    with closing(sqlite3.connect(path, autocommit=False)) as conn:
        with conn:
            conn.execute("INSERT INTO items (name) VALUES (?)", (name,))
```

借用上层或连接池提供的连接时，不自行关闭；按拥有方约定归还。验收分别证明：成功后新连接可读到写入；事务内异常后新连接读不到失败写入；成功和异常后，原短期连接都无法再执行查询。只看数据提交或回滚，不能证明原连接已经关闭。参考 [Python sqlite3 连接上下文](https://docs.python.org/3.12/library/sqlite3.html#how-to-use-the-connection-context-manager)。
