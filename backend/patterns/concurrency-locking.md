# 并发数据安全与锁模式（BE-107，全后端语言通用）

路径基准：本文所有裸路径相对规范库根 `<SPEC_ROOT>` 解析。见 `<SPEC_ROOT>/README.md`「路径基准」。

**重要纠正**：并发写竞争并非单一语言独有——Go 协程、PHP-FPM 多进程 / Laravel Octane / Swoole 协程、Python asyncio / 多进程、Node.js 事件循环、Java 线程与 Rust 异步任务，在并发处理同一用户的双击/重试或热点请求时，同样会引发超卖、丢失更新与死锁。本模式约束全部后端语言与并发模型。

## 选型决策

| 场景 | 推荐机制 | 说明 |
|---|---|---|
| 库存扣减、余额扣减、计数器 | **条件原子更新** | `UPDATE stock SET qty = qty - ? WHERE sku_id = ? AND qty >= ?`，检查 `affected_rows == 1` |
| 读多写少、低冲突状态更新 | **乐观锁（CAS）** | 表加 `version` 列：`UPDATE ... SET status = ?, version = version + 1 WHERE id = ? AND version = ?`；影响 0 行表示条件未命中；再按业务契约处理 |
| 写冲突激烈、多表强一致 | **悲观行锁** | 事务内 `SELECT ... FROM ... WHERE id = ? FOR UPDATE`；多行加锁**必须按主键升序排序**防止死锁 |
| 跨服务/跨存储互斥（如防重复调第三方支付） | **分布式锁 + Fencing Token** | 锁必须带唯一 owner 标识、合理 TTL、Lua 原子释放（校验 owner 后删）；写入存储时校验单调递增 Fencing Token |

## 条件更新未命中不等于已判定版本冲突

`WHERE id = ? AND version = ?` 更新 0 行时，至少有两种可能：记录不存在，或记录存在但版本不同。单凭行数不能区分。接口若对所有未命中统一返回一个状态，按其契约处理；若区分未找到与版本冲突，则在该接口要求的一致性边界内核对目标状态。不能把更新后随手做的另一次查询当成并发下更新瞬间的证明；发生删除或新增时，按契约要求选择事务隔离或锁并实测。只有确认是版本冲突后，才返回该接口约定的冲突状态。

在目标数据库用实际更新入口验收：目标存在且版本匹配时更新并核对新版本；目标存在但版本过期、目标不存在时均不得产生写入；若合同区分两个原因，还要分别核对版本冲突和未找到。若原本就允许统一返回未命中，不强行加一次查询。参见 [PostgreSQL UPDATE](https://www.postgresql.org/docs/17/sql-update.html) 与 [SQLite RETURNING](https://sqlite.org/lang_returning.html)。

## 死锁与锁超时防护
- 严禁在持有数据库行锁或分布式锁期间发起慢外部 HTTP/RPC 调用。
- 事务内锁定多条记录时，强制按 `id ASC` 统一加锁顺序。
- 数据库会话须配置合理 `lock_wait_timeout`（如 3–5 秒），避免慢锁拖垮整个连接池。

## 检查清单

- [ ] 无“先 `SELECT` 读出余额/库存 → 应用层判断 → 再 `UPDATE` 写回”的无锁丢失更新代码
- [ ] 多行 `FOR UPDATE` 已按固定键顺序加锁防死锁
- [ ] 分布式锁具备 owner 校验释放与超时机制，且锁内无长耗时外部调用
