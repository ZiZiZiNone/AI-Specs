# 多表写事务

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

多表写按本页的事务规则确定边界，由服务层负责。遇到单条 SQL 的更新行为（如来源表更新、冲突时保留字段），只读对应小节；不因此给单条语句再套一个事务。

## 结构落点

分层唯一来源见 `backend/README.md`「分层原则（PHP / Go 共用）」。事务规则源按语言取用：Go 见 `backend/go/transaction.md`「规则」；PHP 见 `backend/php/transaction.md`「规则」。

本页分工：

- 入口：参数绑定、调业务、写响应，不开事务。
- 业务：显式开启事务，失败分支全部回滚，早退路径不漏回滚。
- 数据：接收事务对象执行读写，不私开跨界事务。
- 迁移与回填随本次变更同交付：迁移可执行可回滚，回填脚本幂等。

## 规则

- 是否额外开启显式事务，见 `backend/protocol/decision-trees.md`「二、事务边界决策」；业务写与必须一同保存的去重记录不可分开提交。
- 事务开启点唯一且在服务层，数据层只接收事务对象。
- 失败分支全部回滚，提交前校验已通过。
- 外部操作与提交后投递遵循 `backend/rules/core-principles.md` 的 `BE-103`。
- 由服务层按完整业务用例编排事务，见 `backend/rules/core-principles.md` 的 `BE-103`；跨用例不扩大事务边界。
- 修共享业务与共享仓储时查所有调用方，见 `common/protocol/task-boundary.md`「修共享函数时必须一并改真实受影响的调用方」。

## SQLite 外键约束按连接验收

如果业务依靠 SQLite 外键阻止孤儿记录，建表时写了 `REFERENCES` 不足以证明约束正在执行。在连接工厂对每个新物理连接显式启用外键约束：用驱动提供的选项，或在没有活动事务时执行 `PRAGMA foreign_keys = ON`。不要假定驱动默认值，也不要等到业务事务启动后再切换；事务内切换可能不生效。用同一连接查询 `PRAGMA foreign_keys`，只有返回 `1` 才允许该连接承接这类写入。

验收至少打开两个独立物理连接，从实际业务连接写入合法关联和不存在父记录的关联：前者应成功，后者必须报外键错误，且重新读取时没有新增孤儿。若数据库已经有历史数据，单独运行 `PRAGMA foreign_key_check` 盘点违反约束的记录；启用约束不会自动修复旧数据。参考 [SQLite 外键文档](https://www.sqlite.org/foreignkeys.html#fk_enable)。

### 延迟外键以外层事务成功提交为准

SQLite 使用延迟外键时，插入子记录或释放内层保存点可以成功，但父记录仍必须在外层提交前补齐。不能在内层 `RELEASE` 后就发成功回执或发布报告。正常路径要等外层 `COMMIT` 成功；如果直接用 `SAVEPOINT` 开始最外层事务，释放那个保存点等同于提交，不能与内层保存点混用。

外键导致 SQLite 提交失败时，事务仍可能打开；不打算在这次事务内按合同补齐关系并重试时，立即回滚并保留原失败，再决定是否复用连接。提交成功只证明数据库写入成功，不保证外部通知可靠送达。走实际入口验收：同一事务稍后补父记录能成功、遗漏父记录时内层释放成功但提交失败、最外层保存点释放失败，以及失败后没有成功回执、旧结果与已提交行不变。参见 [SQLite 延迟外键](https://www.sqlite.org/foreignkeys.html#fk_deferred)。

## 允许批次部分成功时，用保存点撤销失败的单项

先确定提交合同。整批必须成功时，任一项失败就回滚整个事务，不用保存点把失败变成部分成功。只有批次明确允许跳过某些业务失败时，才在**外层显式事务**内为每项创建保存点，并把这一项的所有写入都放在保存点之后。

一项写入主表后，明细表校验失败，不能只捕获错误就继续：旧主表行可能留下，某些引擎还会拒绝后续语句。对合同明确允许跳过且可识别的错误，先 `ROLLBACK TO SAVEPOINT` 撤销该项已执行的写入，再 `RELEASE SAVEPOINT` 并继续；对未知错误或保存点操作失败，终止并回滚整批。成功项也释放保存点，但它们仍由外层事务最终提交或回滚。不要先报告单项已持久化。保存点不能撤回外部操作。

用目标数据库执行「第一项成功、第二项在第二条写入失败、第三项成功」，提交后核对只有第一与第三项、失败项没有残留；另测全部成功但外层最后回滚，确认释放保存点没有让任何项提前持久化。参见 [PostgreSQL ROLLBACK TO SAVEPOINT](https://www.postgresql.org/docs/17/sql-rollback-to.html) 与 [SQLite 保存点](https://sqlite.org/lang_savepoint.html)。

## 用来源表更新时，先保证每个目标只匹配一行

在 PostgreSQL 和 SQLite 的 `UPDATE ... FROM` 中，同一个目标行若匹配多个来源行，不会为每条来源执行一次更新，也不保证选择哪条。若合同要求累计一批已验证的入库变动，先按目标键合成一行，再用同一个键更新：

```sql
UPDATE inventory AS target
SET quantity = target.quantity + changes.delta
FROM (
    SELECT item_id, SUM(quantity_delta) AS delta
    FROM accepted_movements
    GROUP BY item_id
) AS changes
WHERE target.item_id = changes.item_id;
```

示例假定数量非空、汇总可表示、每条已接收变动都应累计，且无匹配时保持原值。若合同是每个目标只接受一个来源值，就用来源表的唯一约束或预先拒绝重复，不为掩盖冲突而取任意第一条或求和。按租户或其他字段区分目标时，聚合和连接都含同一完整键。通过目标数据库写后读回多条匹配、改变来源顺序、单条、无匹配和空批次；不能只看更新了几行。参见 [PostgreSQL UPDATE](https://www.postgresql.org/docs/17/sql-update.html#SQL-UPDATE-NOTES) 和 [SQLite UPDATE FROM](https://www.sqlite.org/lang_update.html#update_from)。

## 插入冲突后局部更新要保留字段的提供状态

同一入口可插入新行、也可在主键冲突时更新已有行，而且合同规定「省略备注则保留、传 `null` 则清空」时，在入口同时保留提供状态和字段值，绑定成两个参数。PostgreSQL 与 SQLite 的 `excluded.note` 是尝试插入的值，不能告诉你调用方是否提供过字段。只赋 `excluded.note` 会把省略当清空；用 `COALESCE(excluded.note, catalog.note)` 又会吞掉明确清空。

冲突分支可用 `CASE WHEN <已提供参数> THEN excluded.note ELSE catalog.note END`。PostgreSQL 绑定布尔，SQLite 示例可绑定 1 或 0。插入分支另按合同处理：省略时要用数据库默认值就选择不列出该列的插入语句，不把绑定 `NULL` 当成启用默认值；默认值就是 `NULL` 的可空字段可显式绑定。若合同是完整替换，而不是局部更新，则按合同替换字段，不保留未提供值。

用目标数据库实际写入后读回，覆盖已有行的省略、显式 `null`、合法空字符串和非空值；新行也覆盖省略与上述有效值。非法类型在执行语句前拒绝，并确认已有行不变。参见 [PostgreSQL INSERT](https://www.postgresql.org/docs/17/sql-insert.html#SQL-ON-CONFLICT) 与 [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html)。

### SQLite 局部更新不能用 INSERT OR REPLACE 代替

按唯一业务键找到已有行后，若合同要求保留行身份、关联明细和未指定字段，用 `INSERT ... ON CONFLICT(业务键) DO UPDATE SET ...`，只更新准许的列。SQLite 的 `INSERT OR REPLACE` 在唯一键冲突时会删除冲突行再插入；即使返回成功，也可能改变行标识、重设未提供列，并在已启用外键、定义了级联删除时删除关联明细。不要把这个行为当作普通更新，也不要关闭外键来保住明细。只有业务确实要删除并重建，且已验收关联行为时，才按该合同实现。

用实际数据库及正确的外键配置验收新行和冲突行；提交后从新连接分别查看原主键、此次更新的列、未指定的列和关联明细。另测违反其他约束时旧行与明细不变。参见 [SQLite 冲突处理](https://www.sqlite.org/lang_conflict.html)、[SQLite UPSERT](https://www.sqlite.org/lang_upsert.html) 和 [SQLite 外键动作](https://www.sqlite.org/foreignkeys.html#fk_actions)。

### SQLite 跳过冲突的插入不返回上次的行号

单条 `INSERT ... ON CONFLICT(业务键) DO NOTHING` 必须区分「本次插入」和「已有行而跳过」时，在支持 `RETURNING` 的 SQLite 上用 `RETURNING id`，读完这条语句的返回结果。一行是本次插入的编号，零行是没有插入；语句出错则处理错误。不要用连接的 `last_insert_rowid()` 或驱动提供的同类属性判定：跳过不会设置新的行号，读到的可能是该连接更早插入的编号，也可能是初始值。

如果业务还需要跳过时已有行的编号，在事务或并发语义明确的情况下按完整业务键读取，不把历史行号当作该编号。写入结果依赖事务时，提交成功后才报告完成。这里不把 `DO UPDATE` 的返回行当成新建证据。通过实际入口测试首次插入、同键跳过、同一连接先插入其他行或其他表、换到新连接后的跳过，并核对实际保留的行与编号。参见 [SQLite RETURNING](https://www.sqlite.org/lang_returning.html) 和 [last_insert_rowid](https://www.sqlite.org/c3ref/last_insert_rowid.html)。

## 正例指针

- `backend/examples/golden/service-slice.md`「2. 服务承载规则与事务边界」：闭包定界、同事务落子、冲突后外部回读。
- `backend/examples/golden/service-slice.md`「4. 配套断言覆盖行为与回滚」：失败分支回滚断言。

## 反例指针

- `backend/examples/golden/anti-examples.md`「5. 事务内调用外部网络」：外部调用不能包在事务内。
- `backend/examples/golden/anti-examples.md`「2. 服务直连数据库」：业务层绕开数据层拼 SQL。

## 自检指针

- `backend/checklists/detailed-check.md`「事务检查」：边界、回滚、隔离、迁移。
- `backend/checklists/detailed-check.md`「测试检查」：事务回滚与幂等重放断言。
