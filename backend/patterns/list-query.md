# 列表查询

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

定位：只管"带过滤 + 分页的列表查询"这一种读链路，方向固定为入口 → 业务 → 数据。

## 结构落点

分层唯一来源见 `backend/README.md`「分层原则（PHP / Go 共用）」：GoFrame 为 `controller → service → dao`；Laravel 为 `Controller → Service → Repository → Model`。

本页分工：

- 入口：参数绑定、调业务、写响应，无业务分支。
- 业务：过滤字段白名单、分页参数整形、排序字段与方向双白名单判定。
- 数据：查询组装与执行，循环内重复查询合并为批量查询。
- 参数和响应形状以 [分页与排序契约](../../common/rules/api-contract.md#分页与排序契约) 为准。

不要为查询增加无职责的纯转发层。先按[分层落位示例](../protocol/decision-trees.md#一分层落位决策)确认该层是否承担协议转换、业务编排或数据访问，再决定是否删除。

## 规则

- 过滤字段走白名单，未声明字段按参数错误拒绝并归属到字段，不静默忽略；错误落点见 `backend/checklists/detailed-check.md`「接口契约检查」。
- 按所选分页方式校验参数和限制最大条数；空结果返回空数组与该方式的分页信息，不返回 404。
- 同一查询只实现一份，循环内查询合并为批量，空结果同样走统一形状。
- 排序键直拼即注入，非白名单排序按参数错误拒绝。
- 新增查询有索引对照，大结果集有用索引支撑。

## 普通搜索词按字面匹配

若搜索框承诺「包含输入的文字」，而查询用 `LIKE`，先在搜索词里转义模式字符，再拼查询自身的首尾通配符。比如选 `!` 为转义字符，逐字符把 `!`、`%`、`_` 分别变成 `!!`、`!%`、`!_`，然后得到完整模式，通过参数绑定给 `LIKE :pattern ESCAPE '!'`（占位符按驱动改写）。只绑定原词不会改变 `%` 和 `_` 的模式含义；也不要把这一步变成拼 SQL 文本。若产品明确允许通配搜索，则按该合同处理，不一律转义。

空词是否取消筛选、大小写及排序规则按搜索合同决定，转义不改变这些选择。验收从查询入口检查普通词、`%`、`_`、所选转义字符和它们相邻时的结果；准备会被通配符误匹配的对照记录。参见 [PostgreSQL LIKE](https://www.postgresql.org/docs/17/functions-matching.html#FUNCTIONS-LIKE) 与 [SQLite LIKE](https://www.sqlite.org/lang_expr.html#the_like_glob_regexp_match_and_extract_operators)。

## 怎样选择分页方式

- 用户必须按页码跳转，或已公开的接口以页码为契约时，用偏移分页。深页经常使用时，测目标数据库的查询计划和耗时；不能为提高性能静默改掉页码契约。
- 只需要「加载更多」，列表常有新记录或会翻到深处时，优先比较游标分页。用稳定的排序列和唯一键确定顺序，例如按 `created_at DESC, id DESC`，下页从上页最后一条的两个值之后继续；索引和比较方向要与实际排序匹配；排序列允许空值时，明确空值的位置和下一页比较规则，并单独测试。
- 游标不等于数据快照：排序字段变化或记录删除时，后续结果仍可能变化。若产品要求全程看到同一批数据，另定并实测一致性方案。用户改变过滤或排序时，从第一页开始重新取游标。
- 用固定宽度整数算偏移时，不能先乘再判断。若已知道本次查询所用的确切总页数，超出末页时按接口契约返回空页；否则先限制支持的页码范围或检查偏移能否表示，不得把超范围偏移当成正常页。不要为了这个判断给原本不返回总数的接口强行增加计数查询。
- 验收至少包含排序值相同、页间新增记录、末页和空列表。偏移分页另验超出末页和接口允许的最大页码，核对没有返回错误的页。比较深页性能时，使用目标引擎和代表性数据量，不将一种数据库的结果推广到所有项目。

## 排查空页

- 合法空页不是故障。若需要定位，用响应中的请求标识关联现有的结构化日志或追踪；只记录解析后的页码、每页条数及可确认的结果原因。已有同一次查询的确切总数或分页信息，才据此区分「没有匹配记录」与「超过末页」；不能确认时只记「空页」，不额外计数，也不把猜测写成原因。
- 无效页码按接口契约返回参数错误；依赖拒绝、超时或查询异常按实际故障返回，不能伪装成成功空页。不要为正常空页新增错误告警，也不要记录完整筛选载荷。日志级别、关联标识与脱敏见 [可观测性与日志脱敏规范](../../common/rules/observability.md)。
- 用同一个请求标识核对响应和诊断记录。验收至少覆盖：已知总数为零、已知有记录但超末页、总量未知的空页、无效页码、查询失败。

## 可空排序列如何接续

在支持该语法的数据库中，明确写出空值位置。例如合同是 `ORDER BY rank ASC NULLS LAST, id ASC`，且 `id` 非空且唯一。下一页按游标分支（冒号参数按所用驱动绑定）：

- 上一条的 `rank` 非空：`rank > :rank OR (rank = :rank AND id > :id) OR rank IS NULL`。
- 上一条的 `rank` 为空：`rank IS NULL AND id > :id`。

这是升序、空值最后的完整后续条件，需要与其他筛选组合时把整段条件加括号。第一页没有游标，不能与「有游标且其 rank 为空」混用。普通元组比较遇到 `NULL` 不能替代上述条件。其他排序方向或空值位置要按相应顺序重写比较条件，不能原样照搬。验收翻到结束并核对完整顺序，包含重复非空值、非空组切换到空值组、空值组内翻页、只有空值及空结果。此验证不证明数据快照或索引性能。见 [PostgreSQL 排序](https://www.postgresql.org/docs/17/queries-order.html) 和 [SQLite ORDER BY](https://sqlite.org/lang_select.html#orderby)。

## 列出没有合格明细的记录

筛选「没有已发货明细的订单」时，优先用关联的 `NOT EXISTS`。关联要包含父子键，且把「已发货」这类资格条件写在子查询内。只要存在一条匹配明细就排除该订单；没有匹配明细则保留。

```sql
SELECT o.id
FROM orders o
WHERE NOT EXISTS (
    SELECT 1
    FROM shipments s
    WHERE s.order_id = o.id AND s.state = 'shipped'
);
```

若 `NOT IN` 的子查询可能返回 `NULL`，未匹配的非空值也会得到「未知」而被 `WHERE` 排除。只有确认两边比较值都不为空且语义相同时，才把 `NOT IN` 当作等价备选。若父侧使用可空业务键，先明确「缺键」记录应保留、排除还是与空键匹配；普通等号不会把两个空值视为匹配。用目标数据库验收空子表、多条合格明细、仅有不合格明细、子侧空键，以及父侧可空时的处理。参考 [PostgreSQL 子查询表达式](https://www.postgresql.org/docs/17/functions-subquery.html)、[SQLite 表达式](https://www.sqlite.org/lang_expr.html#the_in_and_not_in_operators)。

### 排除业务记录，不要按展示名称做差集

列表要求「每条未匹配的记录保留一行」时，按记录的完整业务键做上面的 `NOT EXISTS`，筛完再选展示字段。例如两张订单显示同一个客户名，一张已发货不应把另一张一起排除；两张都未发货时也应保留两行。不要对显示名称直接用 `EXCEPT`：它按选出的整行值做集合差集，并去掉重复结果。合同确实要比较不同值的集合时仍可用 `EXCEPT`；也可对唯一非空记录键求差集后按键读回记录，但要保留相同资格条件和排序。

用目标数据库验收两条不同记录显示同名：一条匹配、两条都不匹配、两条都匹配；另测多个匹配子项和允许的空展示值，核对列表行数和完整内容。参见 [PostgreSQL 集合操作](https://www.postgresql.org/docs/17/queries-union.html) 与 [SQLite 复合查询](https://sqlite.org/lang_select.html#compound_select_statements)。

## 汇总行的展示字段来自确定的记录

如果一行按业务编号分组，但还要展示当前名称，不要在同一分组查询里直接取明细的历史名称。SQLite 允许未聚合且未分组的列出现在结果里，但一般不能指定它来自组内哪条记录；PostgreSQL 通常拒绝此类查询，存在它能证明的函数依赖时例外。`MAX(名称)` 也不能代表当前名称，按名称一并分组还可能把一个编号拆成多行。

合同要求当前名称时，先按稳定业务键汇总，再用同一完整键连接每键最多一条的当前记录。缺名称时保留还是排除该汇总行，由合同选择左连接或内连接；若要求事件当时的名称，另外定义快照或历史取值规则，不套用当前记录。从目标数据库验收同键不同历史名称、变更插入先后、缺当前记录和空明细，核对名称、行数和汇总值。参见 [SQLite 分组查询的裸列](https://sqlite.org/lang_select.html#bareagg) 和 [PostgreSQL GROUP BY](https://www.postgresql.org/docs/17/sql-select.html#SQL-GROUPBY)。

### 可选的单条关联先证明至多匹配一条

合同要求每条父记录最多关联一条合格记录时，优先由数据库的唯一性约束保证完整关联键及适用范围内至多一条，再用该键关联。无关联与关联行的可空字段为空需要区分时，读取关联行的非空主键，不用字段是否为 `NULL` 代替存在判断。

如果输入来自暂存表、尚未能保证唯一，先按完整关联键统计合格记录数，用同一查询结果区分 0、1 和多条。例如单项可空文本可在计数恰为 1 时通过 `CASE WHEN COUNT(关联非空主键) = 1 THEN MIN(文本值) END` 取值，同时返回计数。未匹配的左连接占位行不计数；不要按可空值计数。多条按合同报告冲突，要求整份成功时保留旧结果，不发布新结果。SQLite 的标量子查询直接取首行，PostgreSQL 会报多行错误；都不能靠 `LIMIT 1` 证明唯一。合同原本允许多条且明确要择优时，另用带唯一决胜键的确定排序，不套用冲突规则。

用目标库验收无匹配、唯一行值为零或空、同值及异值重复、只有不合格行和不同父记录各一条；确认出现冲突后没有覆盖旧结果。参见 [SQLite 子查询表达式](https://www.sqlite.org/lang_expr.html#subquery_expressions) 与 [PostgreSQL 标量子查询](https://www.postgresql.org/docs/17/sql-expressions.html#SQL-SYNTAX-SCALAR-SUBQUERIES)。

## 列表同时返回多张明细表的汇总

- 先写清一行结果对应什么。若一行对应一个订单，付款和发货是两组独立明细，不要先把两组多行明细直接连在一起再求和：两笔付款和两次发货会组合成四行，付款金额就会算两遍。也不要用 `SUM(DISTINCT amount)` 补救，两笔金额相同的真实付款都应计入。
- 单张明细表只要计数时，可用 `LEFT JOIN` 加 `COUNT(明细非空主键)`；`COUNT(*)` 也会计入没有明细的占位行。若合同要求保留没有合格明细的订单，对明细的过滤放在连接条件或明细子查询里，不放在连接之后的 `WHERE`。
- 多组独立明细要同时汇总时，先各按订单汇总到至多一行，再连接到订单。也可用独立的关联子查询；选哪一种要看本次父记录数量、索引和目标数据库的实际查询计划。若指标统计的是付款与发货之间的配对，这个按订单分别汇总的办法不适用。仅在合同允许把该指标的所有空结果都视作零时，才直接用 `COALESCE(指标, 0)`。

示例：只汇总已完成付款，且每笔的金额非空、按整数最小货币单位存储。发货次数独立计数；没有合格明细的订单仍保留，金额按此合同显示为 0。

```sql
SELECT o.id, COALESCE(p.n, 0) AS payment_count,
       COALESCE(p.total, 0) AS paid_amount,
       COALESCE(s.n, 0) AS shipment_count
FROM orders o
LEFT JOIN (
    SELECT parent_id, COUNT(*) AS n, SUM(amount) AS total
    FROM payments WHERE state = 'final' GROUP BY parent_id
) p ON p.parent_id = o.id
LEFT JOIN (
    SELECT parent_id, COUNT(*) AS n
    FROM shipments GROUP BY parent_id
) s ON s.parent_id = o.id
ORDER BY o.id;
```

用目标数据库验收最终查询：同一订单两笔相同金额、多个发货记录时，笔数、独立求和和发货次数均正确；另测订单没有任何明细、只有不合格付款、仅有一侧明细。不要把样例正确当作大数据量性能证据。行为参考：[PostgreSQL 表表达式](https://www.postgresql.org/docs/17/queries-table-expressions.html)、[SQLite 聚合函数](https://sqlite.org/lang_aggfunc.html)。

### 无明细、金额未知与实际为零分别处理

如果合同规定「无明细显示 0，有任一明细金额未知则合计未知」，对参与汇总的同一组明细同时统计真实行数和已知金额数。连接后的写法如下（`detail.id` 在真实明细行中非空）：

```sql
CASE
    WHEN COUNT(detail.id) = 0 THEN 0
    WHEN COUNT(detail.amount) < COUNT(detail.id) THEN NULL
    ELSE SUM(detail.amount)
END
```

先汇总再连接时，按是否找到汇总行判断无明细，不按总和是否是 `NULL` 判断。直接对 `SUM` 补零会把全未知和无明细混在一起；普通 `SUM` 也会跳过部分未知值。若合同只统计已知金额，可有意保留部分和，但应与完整合计区分。验收从实际查询核对无明细、全未知、部分未知、真实零（含正负抵消）及非零。参见 [PostgreSQL 聚合函数](https://www.postgresql.org/docs/17/functions-aggregate.html) 与 [SQLite 聚合函数](https://www.sqlite.org/lang_aggfunc.html)。

### SQLite 精确整数求和不回退到浮点数

合计要求以分、克等整数单位逐位准确时，先确认参与求和的非空值按整数存储。只有累加中间值不会超出有符号 64 位范围，才直接用 SQLite `SUM`。例如每项非负时，可以用单项上限和最多参与行数证明范围；允许正负抵消时，最终值在范围内不代表中间值也在范围内。不要捕获溢出后改用 `TOTAL` 或先转 `REAL`：浮点近似可能丢掉整数低位，且 `TOTAL` 会把无已知值变成 `0.0`。

无法保证中间范围时，按合同选择能保留整数精度的累加方式。例如从同一查询流式读取已验证的整数，由宿主的任意精度整数逐项累加，不把所有明细装入内存。若读取明细的成本超出预算，按真实数据量验证数据库内的精确计算方案。单独约定目标字段能承载的范围或精确十进制文本格式；禁止把超界值舍入后发布。

实际报表验收应区分无记录、全空与真实零，并覆盖 64 位边界、最终值越界、中途溢出后可抵消，以及超过浮点精确整数区间的一单位差。参见 [SQLite sum 与 total](https://www.sqlite.org/lang_aggfunc.html#sumunc)。

### 分组表达式的别名不要与来源列重名

如果报表把记录按计算后的分类分组，而来源表已经有同名列，不在同一层写 `SELECT CASE … END AS stage … GROUP BY stage`。这里看似在按计算值分组，但名称可能解析成来源的 `stage`。例如 PostgreSQL 在此类歧义中优先用输入列；按错列后，有的引擎会拒绝未分组的表达式，有的会返回看似正常的错误汇总。

把表达式明确写在分组里，或先在子查询中命名为无冲突的 `report_bucket`，外层用限定名 `GROUP BY tagged.report_bucket`，只在最终输出时改成展示需要的 `stage`。用目标库实测来源同值但计算分类不同、来源不同但属于同一分类、零和空值、空输入及反向插入；核对每组及行数，不能只对总计。参见 [PostgreSQL GROUP BY 名称解析](https://www.postgresql.org/docs/17/sql-select.html#SQL-GROUPBY) 与 [SQLite SELECT](https://www.sqlite.org/lang_select.html#bareagg)。

## 统计满足条件的行，而不是统计条件表达式有值的行

当同一报表要分开统计不同状态，且保留原分组时，在支持 `FILTER` 的 PostgreSQL 和 SQLite 中，优先写 `COUNT(*) FILTER (WHERE state = 'shipped')`。不支持该语法的目标版本可用 `COUNT(CASE WHEN state = 'shipped' THEN 1 END)`。不要给这个 `CASE` 加 `ELSE 0`：`COUNT` 统计非空值，0 也会被计入。如果计的是符合条件且某字段不为空的行，才有意改用 `COUNT(column)`。

需要保留无明细的父记录时，不把某个指标的条件移到外层 `WHERE`。对于会匹配空值的指标，例如统计状态未知的真实明细，要同时要求明细的非空主键存在，避免把 `LEFT JOIN` 生成的占位行当成明细。若合同要把完全没有记录的汇总显示为 0，直接对空集合聚合的 `COUNT` 返回 0；没有结果组的分组查询不会替你补一行。

用实际报表查询核对一组内有符合、不符合、条件未知和无明细的情形；至少一条符合记录的非必填字段为空时，确认没有被误删。另验无记录汇总。参见 [PostgreSQL 聚合表达式](https://www.postgresql.org/docs/17/sql-expressions.html#SYNTAX-AGGREGATES) 和 [SQLite 聚合函数](https://www.sqlite.org/lang_aggfunc.html)。

### SQLite 的 JSON 缺字段不等于明确写入 null

报表要分别统计已校验 JSON 对象中的「缺字段」「有字段但值为 JSON `null`」「有值」时，用 `json_type(payload, '$.field')`。返回 SQL `NULL` 代表路径不存在；返回文本 `'null'` 代表路径存在且值是 JSON `null`。不要只用 `json_extract(...) IS NULL`，因为这两种情况都会成立。若整份列可以是 SQL `NULL`，而「没有文档」也是独立状态，先判断 `payload IS NULL`。需要字段值时再提取；空字符串、零和布尔假不等于缺失。

该分类假设文档已按合同验证，不能把解析错误计为缺字段。走实际查询覆盖没有文档、空对象、显式 `null`、合法空串、零、假和邻近路径的同名字段，核对逐条分类及各状态计数。若合同不区分显式空值与缺字段，才可合并统计。参见 [SQLite json_type](https://www.sqlite.org/json1.html#the_json_type_function) 和 [json_extract](https://www.sqlite.org/json1.html#the_json_extract_function)。

### SQLite 非 ASCII 的忽略大小写比较要选对规则

产品若承诺名称支持 Unicode 默认的不区分大小写和规范等价，不能用 SQLite 内置 `COLLATE NOCASE` 冒充该规则：它只处理 ASCII 的大小写。例如 `Straße` 和 `STRASSE` 是否等价，应由搜索合同决定，不靠数据库默认行为。

一种可控做法是应用按同一规则生成查询键与存储键，并在 SQLite 上按二进制规则比较键；显示仍用原来的名称。例如合同选择 Unicode 规范无大小写匹配时，先做 NFD，再做 Unicode 默认 case folding，然后再做 NFD。Python 可用 `unicodedata.normalize` 和 `str.casefold`。固定所用规则与 Unicode 版本；变更时确认历史键有一致的重算方案。不要默认删重音、合并宽度、模拟某个语言的特殊大小写或把同键记录当成同一条。验收实际查询和原文读回：ASCII、非 ASCII 大小写、组合字符、只差重音、多个同键记录及无匹配。参见 [SQLite NOCASE](https://sqlite.org/datatype3.html#collation) 与 [Unicode 规范无大小写匹配 D145](https://www.unicode.org/versions/Unicode17.0.0/core-spec/chapter-3/)。

### 多字段组合按列去重，再统计组合数量

一个业务组合由多个字段共同决定时，用 `SELECT COUNT(*) FROM (SELECT DISTINCT a, b FROM source WHERE …) AS combinations`，在内层用完整字段去重，再统计行数。不要用 `COUNT(DISTINCT a || '|' || b)`：`('A|B', 'C')` 与 `('A', 'B|C')` 拼接后相同；若任一字段为 `NULL`，拼接结果也可能被 `COUNT` 忽略。

先按合同决定是否把缺失字段的组合计入。允许计入且相同位置的 `NULL` 属于同一组合时，SQLite 和 PostgreSQL 的 `SELECT DISTINCT` 可保留一组；不允许时在内层过滤，并明确是否拒绝输入。字符串大小写等相等规则仍由字段与排序规则决定。用实际报表验收空输入、重复组合、分隔符出现在不同字段、空字符串与 `NULL`、过滤前后数量。参见 [SQLite SELECT DISTINCT](https://www.sqlite.org/lang_select.html#distinct) 与 [PostgreSQL DISTINCT](https://www.postgresql.org/docs/17/queries-select-lists.html#QUERIES-DISTINCT)。

## 合并多来源明细前明确哪些行算同一笔

来源覆盖不同事件、每条真实记录都必须计入时，用 `UNION ALL` 合并明细，再统计条数或金额。不要用 `UNION` 误去重：它比较的是查询输出的整行，而非业务身份。例如只选金额时，不同订单里两笔同额付款会被合成一行。

若来源可能覆盖同一事件，先定义可跨来源识别的业务键，再明确相同键但字段不一致时如何处理。不能靠 `UNION` 假装已按业务键去重，也不能不检查重叠就直接汇总 `UNION ALL`。用目标数据库核对两笔同额但独立的事件、同一事件跨来源重复、冲突和空来源；需要顺序时另写最终 `ORDER BY`。参见 [PostgreSQL 集合运算](https://www.postgresql.org/docs/17/queries-union.html) 和 [SQLite 复合查询](https://sqlite.org/lang_select.html#compound_select_statements)。

## 相邻统计窗口不重复计入边界

当到达边界的记录应归入下一段（例如逐日报表），查询采用开始含、结束不含：`occurred_at >= :start AND occurred_at < :end`，占位符按驱动绑定。相邻窗口使用同一个边界值作为上一段结束和下一段开始；`BETWEEN` 包含两端，会在两个窗口都计入恰好落在边界的记录。不要把结束时间改成「减一毫秒」；列和参数的精度不同时可能漏数据。

边界参数与字段必须使用同一时间含义和兼容类型。按当地自然日统计时，先在业务时区分别确定两个日界，再转换为查询所用的时间点；不要假定下一日界等于开始时间加 24 小时。如果业务明确包含末端或要查询一个封闭区间，则遵守该合同，不改用半开区间。

用目标数据库执行查询，核对开始点、紧邻结束前、恰好结束、连续两窗口无重叠且并集不漏、无数据，以及业务允许的时间精度。若提供本地日界，另验夏令时变化日。见 [PostgreSQL 比较运算](https://www.postgresql.org/docs/17/functions-comparison.html) 与 [SQLite BETWEEN](https://sqlite.org/lang_expr.html#the_between_operator)。

### SQLite 的文本时间键先统一时区与精度

当 SQLite 用文本列按实际时刻排序、判等或筛选区间时，不直接比较不同偏移或不同小数位宽的原文。若继续用 TEXT，在写入边界校验并转换成同一种固定宽度 UTC 表示，例如微秒合同统一为 `YYYY-MM-DDTHH:MM:SS.ffffff+00:00`；查询边界也用同一种表示，列以 `BINARY` 排序规则比较。相同时刻按稳定业务键打破排序并列。若需展示原偏移，另保留原文，不把它当作时间键。合同只接受明确偏移时，不用服务器本地时区补缺。

需要微秒精确时，不靠 `julianday()`、`datetime()` 或格式化文本的默认精度区分紧邻时刻；也可使用单位与范围已约定的整数时间键。不适用于本来只比较日历日期、以本地钟表时间排序或已经使用其他引擎原生时刻类型的合同。走实际数据库验收：同一时刻不同偏移应判等，跨日后原文顺序与实际时刻不一致时仍排对，半开区间及相邻微秒不混为同一时刻。参见 [SQLite 时间函数及输入精度](https://www.sqlite.org/lang_datefunc.html) 和 [文本排序规则](https://www.sqlite.org/datatype3.html#collating_sequences)。

## 报表比例保留小数，区分零和无分母

当报表要求显示小数比例（例如已完成件数 ÷ 总件数），不要先用两个整数做除法再转类型。先转换一个操作数，再做除法：

- PostgreSQL：`CAST(done AS numeric) / NULLIF(total, 0)`。若要固定小数位，按业务规则在输出时舍入。
- SQLite：近似比例可用 `CAST(done AS REAL) / NULLIF(total, 0)`。`CAST(done AS NUMERIC)` 可能仍保留整数，不能靠它避免整除。若业务要求精确，保留分子和分母，用已核实的十进制计算规则求值；不要把易维护的近似比例写法用于精确结算。

此例约定分母为零或未知时比例不可计算，返回 `NULL`。不能把它和「分母为正、已完成件数为零」混成同一个 0；若产品明确规定替代值，再在接口或展示边界统一转换。验收从实际报表查询核对部分完成（如 1/3）、全部完成、真实的零、分母为零及分母未知。参考 [PostgreSQL 算术运算](https://www.postgresql.org/docs/17/functions-math.html)、[PostgreSQL NULLIF](https://www.postgresql.org/docs/17/functions-conditional.html) 和 [SQLite 运算与类型转换](https://www.sqlite.org/lang_expr.html)。

### 用分组结果计算全体平均值

目标是「每条有效记录权重相同」时，能读明细就直接用 `AVG(value)`。只留分组结果时，每组保存 `SUM(value)` 和 `COUNT(value)`；各组必须不重叠，且使用相同过滤条件和空值规则。汇总后用总和除以总有效数，沿用上面的除法类型与零分母处理。总有效数为零时返回 `NULL`，真实平均值为零时仍返回零。不要拿 `COUNT(*)` 当分母把空值也算进去。

例如一组只有一个 10，另一组有三个 30；组均值再平均是 20，全体四条记录的平均值是 25。只有报表明确要求每组权重相同，才对组均值求平均，并单独约定空组是否参与。只保存已四舍五入的组均值不能精确还原全体均值；要求精确时保留未舍入的和与计数，最后再按合同舍入。以直接对明细求平均为对照，测试组大小不等、缺失值、合法零、全空值和无记录。参见 [PostgreSQL 聚合函数](https://www.postgresql.org/docs/17/functions-aggregate.html) 与 [SQLite 聚合函数](https://www.sqlite.org/lang_aggfunc.html)。

## 逐条累计时，用稳定顺序和逐行窗口

如果报表要求每条记录展示「处理到本条时」的累计值，窗口内按业务顺序排序，并用唯一且稳定的次键打破并列（例如 `ORDER BY occurred_at, event_id`）。明确写 `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`。只按时间排序并省略窗口范围时，PostgreSQL 和 SQLite 的默认范围会同时纳入与当前排序值相同的行；同一时刻先记 4 再记 7，第一条可能直接显示 11。

需要每个账户或分组单独累计时，在窗口内加相应的 `PARTITION BY`；最终结果也按合同显式排序，不靠窗口排序决定显示顺序。若业务要求同一时刻的记录共享该时刻累计值，不改成逐行窗口；也可先按时刻聚合再算累计。验收用相同时间戳、不同金额、至少两个分组与反向插入顺序，核对每一行而不只检查最终合计。参见 [PostgreSQL 窗口函数](https://www.postgresql.org/docs/17/tutorial-window.html) 与 [SQLite 窗口函数](https://www.sqlite.org/windowfunctions.html)。

### 保留每条历史记录，同时显示组内最终值

若报表需要保留每条历史记录，并在每行显示该组最后一条记录的值，沿用组内稳定顺序，但将 `LAST_VALUE` 的窗口范围扩到整组：

```sql
LAST_VALUE(status) OVER (
    PARTITION BY shipment_id
    ORDER BY occurred_at, event_id
    ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
)
```

省略范围时，带排序的默认窗口只到当前排序值的最后一个并列项；即使加了唯一的次键，较早的行仍不会看到整组的最后一行。上例保留最后一条的 `NULL`，不回退到此前非空值。如果合同要的是最后一个已知值，另行定义参与选择的记录；如果每组只输出一行，用下文的「每组只取一条最新记录」。报告只显示某一页、但最终值应来自整段历史时，先在完整的合格记录集上计算，再在外层分页。验收核对每一行，覆盖同一时刻的不同事件号、单记录组、终值为 `NULL` 或 0、空输入和逆序插入。参见 [PostgreSQL 窗口函数定义](https://www.postgresql.org/docs/17/functions-window.html)与 [SQLite 窗口函数定义](https://www.sqlite.org/windowfunctions.html)。

## 拼接组内文本时给聚合本身排序

如果每组拼接后的文本必须遵守业务顺序，把排序写在聚合调用中，不只写在查询末尾。以 PostgreSQL 17 和支持该语法的 SQLite 为例：`string_agg(label, ' / ' ORDER BY step, id)`。外层 `ORDER BY` 只排列分组结果，不能决定组内文本顺序。按业务顺序键排序，再用组内唯一且非空的键打破并列；允许排序字段为空时明确它排在哪边。

验收从实际报表读取完整字符串，打乱插入顺序，覆盖顺序键并列、应保留的重复文字、空文本或 `NULL`（按合同分别处理）和无记录。若输出不要求组内顺序，不额外为它排序。参见 [PostgreSQL 聚合函数](https://www.postgresql.org/docs/17/functions-aggregate.html) 和 [SQLite 聚合函数](https://www.sqlite.org/lang_aggfunc.html)。

## 正例指针

- `backend/examples/golden/service-slice.md`「3. 仓储收敛查询实现」：查询组装收敛在数据层，业务层只传过滤结构。
- `backend/examples/golden/service-slice.md`「1. 控制器只做组装与转发」：入口只做绑定、调用与响应。

## 反例指针

- `backend/examples/golden/anti-examples.md`「1. 胖控制器」：过滤与分页拼装落在入口。
- `backend/examples/golden/anti-examples.md`「2. 服务直连数据库」：业务层拼 SQL 字符串。

## 自检指针

- `backend/checklists/detailed-check.md`「接口契约检查」：分页参数与上限、空页形状。
- `backend/checklists/detailed-check.md`「性能检查」：循环内查询、索引对照。

## 每组只取一条最新记录

如果合同要求每个分组只返回一行，先定义哪些记录可参与，以及时间相同时谁胜出。例如「每个订单最后一次已完成的发货事件」先筛已完成事件，再组内按非空事件时间降序；时间相同时，若合同指定事件号大的优先，再按唯一事件号降序。用 `ROW_NUMBER()` 选组内第一行，时间和其他字段从该行一起取出：

```sql
WITH ranked AS (
    SELECT order_id, event_id, event_at, carrier,
           ROW_NUMBER() OVER (
               PARTITION BY order_id ORDER BY event_at DESC, event_id DESC
           ) AS row_no
    FROM shipment_events
    WHERE state = 'completed'
)
SELECT order_id, event_id, event_at, carrier
FROM ranked
WHERE row_no = 1;
```

只按 `MAX(event_at)` 回连，在时间并列时可能返回多行；也不要在聚合查询里顺带取未经聚合的承运人。若需求是「最新事件本身已完成」，应先在全部事件里排名，再判断第一行状态；这与「最后一次已完成」不同。需要保留无合格事件的订单时，从订单侧左连接排名结果；需要输出顺序时另加外层 `ORDER BY`。在目标库验收并列、最新但不合格、没有合格事件和空表，核对数量与所选记录的完整字段。参见 [PostgreSQL 窗口函数](https://www.postgresql.org/docs/17/tutorial-window.html) 和 [SQLite 聚合查询](https://sqlite.org/lang_select.html#bareagg)。

## 并列排名先明确要几档、几名还是几行

如果榜单要显示「每组前两个不同分数，所有同分记录都保留」，用 `DENSE_RANK() OVER (PARTITION BY group_id ORDER BY score DESC)`，在外层筛排名不大于 2。若规则要求比赛名次（例如同为第 1 的两人之后是第 3），用 `RANK()`；若最多只能返回两行，就用 `ROW_NUMBER()` 并在窗口排序中加入确定的唯一决胜键。这三种合同不能互换。

需要并列时，窗口内只放定义同名次的比较字段；仅为稳定展示而加的记录 ID 放在外层 `ORDER BY`，否则同分也会变成不并列。用目标数据库覆盖最高分并列、边界分数并列、多组、单条和空结果，打乱插入顺序，核对每组返回的完整记录和显示顺序。参见 [PostgreSQL 窗口函数](https://www.postgresql.org/docs/17/functions-window.html) 与 [SQLite 窗口函数](https://www.sqlite.org/windowfunctions.html)。
