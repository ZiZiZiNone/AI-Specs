# 数据库迁移与在线 DDL 模式（BE-108 / COM-016）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

## 1. 大表在线 DDL 锁表防护
- 变更前必须评估目标表数据量与 QPS；百万行以上或核心高频表严禁直接执行会触发表级拷贝/长 Metadata Lock（MDL）的原生 `ALTER TABLE`。
- MySQL 优先确认 `ALGORITHM=INPLACE, LOCK=NONE` 兼容性，大表改结构使用 `gh-ost` / `pt-online-schema-change`；生产高频表在 PostgreSQL 上验证 `CREATE INDEX CONCURRENTLY`，单独调度在事务块之外。

## 2. Expand-Contract 渐进演进
- **新增列**：优先设为 `NULL` 或轻量默认值，避免全表重写锁表；先发新 Schema，再发读写新列的应用代码。
- **改名/改类型/删列**：严格按 `common/rules/compatibility.md` 四步执行（加新列 + 双写 → 分批限速回填 → 切读新列 → 确认无旧实例后删旧列）。
- **分批回填**：单批 500–2000 行、按主键范围游标推进、批间休眠（如 50–200ms）并监控主从复制延迟（Replication Lag），禁止单条大事务 `UPDATE` 锁全表。

## 3. 读写分离与主从延迟治理
- **写后即读（Read-Your-Own-Writes）** 与 **幂等冲突回读** 必须强制路由到**主库**，严禁走从库导致读不到刚写入的数据或误判幂等冲突。

## 必填值用 NOT NULL，取值范围用 CHECK

如果字段必须提供且值不得为负，以 PostgreSQL 和 SQLite 为例，同时声明 `NOT NULL` 与 `CHECK (quantity >= 0)`。比较遇到 SQL 的 `NULL` 会得出未知，而不是假；这两个引擎的 `CHECK` 都不会因此拒绝该行。若业务允许缺省但不允许负数，才保留字段可空。若字段有默认值，省略字段与显式写入 `NULL` 也要分别验收。

给已有表收紧约束时，先查出存量空值并按业务约定修复或排除，这一步不默认把空值补成 0；按现有迁移规则，使用目标引擎与版本验证变更。验收分别写入显式 0、负值、显式 `NULL` 和省略字段，从数据库读回确认实际结果。参见 [PostgreSQL 约束](https://www.postgresql.org/docs/17/ddl-constraints.html) 与 [SQLite CREATE TABLE](https://sqlite.org/lang_createtable.html#check_constraints)。

### SQLite 要求存储整数时另验类型

普通 SQLite 表的 `INTEGER` 列使用整数亲和性；还是可能存入无法转换的文本或 BLOB。此时 `CHECK (quantity >= 0)` 不是整数类型检查。新表若目标版本支持 SQLite 3.37.0+ 且表设计允许，优先使用 `STRICT` 表，并保留已有的 `NOT NULL` 与非负范围检查。需要保留普通表时，可同时约束 `CHECK (typeof(quantity) = 'integer' AND quantity >= 0)`。二者检查数据库实际存储的类型，不要求客户端原始输入就是整数：例如数字文本可被无损转换。接口如果不能接受文本，在输入边界另验。

迁移前用实际存量检查类型与范围，不能靠强制转换把坏文本变成 0。以目标版本用真实写入和读回验收合法零、可转换文本、非法文本、BLOB、小数和越界值；迁移验证含坏行的旧表不被替换，干净旧表可成功迁移。参见 [SQLite STRICT 表](https://www.sqlite.org/stricttables.html) 与 [SQLite 存储类型和比较](https://www.sqlite.org/datatype3.html#sort_order)。


## PostgreSQL 17：按约束类型选择分步上线方式

PostgreSQL 17 的 `ADD ... NOT VALID` 只适用于可延后验证的外键和 `CHECK`，不是所有约束的通用后缀。它可以先不扫描历史行，但新插入或修改仍受约束；处理历史冲突后执行 `VALIDATE CONSTRAINT`，读回验证状态，不能把成功添加但未验证当成迁移完成。

- **列必须非空**：先用 `CHECK (col IS NOT NULL) NOT VALID` 阻止新的空值，修复存量并验证该检查，再 `ALTER COLUMN col SET NOT NULL`。临时检查仅在正式非空约束生效后移除。检查通过能避免部分重复扫描，不等于 DDL 不需要锁。
- **整列唯一**：不要用 `UNIQUE NOT VALID`。先处理历史重复；在高频表按已验收的在线方式建立适用的唯一索引，并确认有效。如果还需要表约束，可用 `ADD CONSTRAINT ... UNIQUE USING INDEX ...` 接管符合条件的现有索引。部分索引、表达式索引不适用这一步；部分索引本身可以强制其条件内的唯一性。

验收用目标版本验证不合格新写入、历史冲突阻止验证、修复后验证通过，以及最终约束真正拒绝非法输入。在线建索引另在符合上线条件的环境验证锁与失败恢复；索引无效不能宣称约束已上线。参见 [PostgreSQL 17 ALTER TABLE](https://www.postgresql.org/docs/17/sql-altertable.html) 和 [CREATE INDEX](https://www.postgresql.org/docs/17/sql-createindex.html)。

## 只对满足条件的行强制唯一

当合同允许同一库位有多条历史分配、但只允许一条生效分配时，在支持部分索引的 PostgreSQL 和 SQLite 中，用部分唯一索引。示例假定库位编号 `bin_id` 与状态 `state` 均不能为空，且 `live` 是唯一计入的状态：

```sql
CREATE UNIQUE INDEX allocations_one_live_per_bin
    ON allocations (bin_id) WHERE state = 'live';
```

它同时约束新插入和更新为生效状态的记录。仅由应用先查再写不能代替数据库约束；全表唯一也不符合需求，会挡住合法历史。同一库位更换生效记录且要求原子完成时，在同一事务中先结束旧分配，再启用新分配；失败时回滚。若业务要求至少有一条生效记录，或编号可空且空值也要参与唯一判断，不能只依靠此例。

在存量表先用同一条件筛选后按库位分组，查出 `COUNT(*) > 1` 的冲突并按业务规则处理；实际建索引仍须成功才算约束已生效。上例展示约束形状，不是生产上线命令；已有大表按本页迁移要求选实际建索引方式。验收同时覆盖第二条生效记录的插入、从历史改为生效、不同库位各一条、合法的多条历史、结束旧记录后替换，以及存量冲突时拒绝建索引。参见 [PostgreSQL 部分索引](https://www.postgresql.org/docs/17/indexes-partial.html) 与 [SQLite 部分索引](https://www.sqlite.org/partialindex.html)。

## 唯一键里的空值是否占一个名额

先写清空值的业务含义。例如分配表的 `scope_id` 非空、`slot_no` 可空；同一范围内每个已编号位置只允许一行，未编号也只允许一行。普通 `UNIQUE (scope_id, slot_no)` 在 PostgreSQL 和 SQLite 默认允许同一范围出现多行空编号，不符合这个合同。

- PostgreSQL 15+ 可用 `UNIQUE NULLS NOT DISTINCT (scope_id, slot_no)`。
- SQLite 可用下面的两个部分唯一索引。这对应一个可空键列且范围列非空的例子。不要把空值替换为可能是合法编号的 0。

```sql
CREATE UNIQUE INDEX numbered_slots
    ON slot_assignments (scope_id, slot_no) WHERE slot_no IS NOT NULL;
CREATE UNIQUE INDEX unnumbered_slot
    ON slot_assignments (scope_id) WHERE slot_no IS NULL;
```

如果空编号允许重复，保留普通唯一约束；如果编号必填，则用 `NOT NULL` 表达另一个合同。收紧现有约束前，按目标范围及编号分组，查出带空编号在内的重复并按业务规则处理。实测第二个空编号插入、把已有行更新为空或移动范围、不同范围各一条空编号、合法 0 和重复非空编号，以及存量重复阻止添加约束。索引上线仍按本页的目标版本和迁移条件验证。参见 [PostgreSQL 15 唯一约束](https://www.postgresql.org/docs/15/ddl-constraints.html) 与 [SQLite 部分唯一索引](https://www.sqlite.org/partialindex.html#unique_partial_indexes)。

## 可选的复合外键要明确是否允许只填一部分

如果关系允许「未关联」或「两个字段都填且指向同一条父记录」，不能只声明普通复合外键：按默认规则，子键任一列为 `NULL` 就无需匹配父表。PostgreSQL 可以在复合外键上声明 `MATCH FULL`；SQLite 接受该语法但不执行其语义。需要同一规则覆盖两种数据库时，在普通复合外键之外加一条行级检查，例如：

```sql
CHECK ((region_id IS NULL AND location_id IS NULL)
    OR (region_id IS NOT NULL AND location_id IS NOT NULL))
```

如果关系必须存在，则两列都用 `NOT NULL`，再保留复合外键。若部分空值确实是允许状态，不套用这条全有或全无检查；按合同另定列间约束。SQLite 仍须在实际连接启用外键。新增约束前检查历史半空记录和非空孤儿；用目标库的插入、更新验收全空、两边分别半空、匹配父键、各字段存在但组合不存在（包括合法键值 0），核对拒绝后旧行不变。参见 [PostgreSQL 外键](https://www.postgresql.org/docs/17/ddl-constraints.html#DDL-CONSTRAINTS-FK) 和 [SQLite 不支持的外键特性](https://www.sqlite.org/foreignkeys.html#fk_unsupported)。

## SQLite 同名索引不代表预期索引已经存在

版本化迁移需要创建一个具有新业务约束的索引时，通常让迁移系统记录版本，并直接执行 `CREATE UNIQUE INDEX`，让名称冲突显式失败。只有明确要兼容已应用的迁移或多种初始库状态时，才使用 `IF NOT EXISTS`。在 SQLite 中，同名索引已存在时，带这个子句的命令可以成功返回却不比较定义；同名普通索引不能替代唯一索引。

需要兼容重跑时，在同一迁移事务内读取实际定义并确认符合预期，再记为成功。对于普通列上的完整索引，可用 `PRAGMA index_list` 在目标表上核对名称、唯一性及是否为部分索引，再用 `PRAGMA index_xinfo` 核对真正的键列、顺序和排序规则，忽略辅助列。表达式或部分索引还需核对实际表达式或条件，不能只比元数据标志。若不一致，停止迁移并报差异，不在重跑分支里静默删除旧索引。

走实际迁移再重新连接验收：首次创建、定义匹配时重复执行、同名但非唯一、键列不同或在另一张表、同名部分索引、已有重复数据。验收新约束拦住不合格的实际插入并接受合法插入；冲突时不记录迁移成功。参见 [SQLite CREATE INDEX](https://www.sqlite.org/lang_createindex.html) 与 [SQLite PRAGMA index_xinfo](https://www.sqlite.org/pragma.html#pragma_index_xinfo)。

## SQLite 外部整数文本先校验，再绑定整数

导入件数或库存等字段时，若合同要求源文本是完整的十进制整数，先在输入边界验证原文字符、长度和符号，再精确转换并核对业务与 SQLite 整数的取值范围。把通过校验的整数作为参数绑定；已有整数类型的输入按类型和范围验证，无须转成字符串再解析。

不要把 `CAST(value AS INTEGER)` 当作格式或范围校验。SQLite 可以把 `'12x'` 变为 12，把无数字前缀的文本变为 0，还会把超出整数范围的结果压到界限。转换之后才检查非负或写入 `STRICT` 表，看到的已经是不含原始错误的整数。确实要允许空白、前导零或符号时，按合同显式允许，不从 CAST 的行为反推合同。

从实际读写入口验证合法 0、前导零（如允许）、范围上界及超界、部分匹配、空文本、指数和小数。整批必须成功时，用新连接确认失败后旧数据未被替换。参见 [SQLite CAST 表达式](https://www.sqlite.org/lang_expr.html#castexpr) 与 [SQLite STRICT 表](https://www.sqlite.org/stricttables.html)。

## 保留 SQLite 输入的值和存储类型时用 STRICT 表的 ANY

只有明确需要同一列保存不同类型、并且要保留绑定值的类型和内容时，才在支持的 SQLite 版本（3.37.0 起）使用 `STRICT` 表中的 `ANY` 列。普通表也接受 `ANY`，但会尝试把数字样式的文本转成数值，例如将 `'000123'` 保存成整数 `123`。这会丢掉前导零，也会把原来不同的值混在一起。

如果字段只允许文本编号，按合同校验输入确实为字符串，再绑定到 `TEXT` 列，不为这一种类型使用 `ANY`。如果输入在绑定前已被转成数值，`STRICT ANY` 也无法恢复曾有的文本。已有数据迁移时，从仍保存原值的来源重导或明确标记缺失，不从数值猜原文本；先核对所有数据库客户端的版本。

用实际导入和新连接验收：同样的文本 `'000123'`、文本 `'123'` 和整数 `123` 读回仍有区别，另测允许的空字符串、`NULL` 和二进制值。比较内容及 `typeof(column)`，不只看界面上的格式。参见 [SQLite STRICT 表与 ANY](https://www.sqlite.org/stricttables.html#the_any_datatype)。

## 检查清单

- [ ] Schema 变更已纳入版本化迁移脚本并附回滚方案
- [ ] 大表 DDL 已评估锁表风险并使用在线方式，PG 索引带 `CONCURRENTLY`
- [ ] 历史数据回填采用分批限速游标，无全表长事务更新
- [ ] 写后即读与幂等冲突回读明确强制走主库
